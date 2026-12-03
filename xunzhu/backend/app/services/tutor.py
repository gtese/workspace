"""教学推理：教材问答流式生成、作业分步讲解。"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator

from sqlalchemy.orm import Session

from app.ai import prompts
from app.ai.client import AIResult, get_ai
from app.config import settings
from app.errors import conflict
from app.models import Attempt, Exercise, User
from app.services import mastery
from app.services.ai_usage import estimate_result, record_ai_usage
from app.services.retrieval import ChunkHit, search

logger = logging.getLogger(__name__)

REFUSAL_TEXT = "教材未覆盖该内容，建议查看对应章节。"
_CITATION_RE = re.compile(r"\[教材\s*P?(\d+)\s*[§#]?\s*([^\]]*)\]")
_MAX_STEP_CONTENT = 4000


# ------------------------------------------------------------------ 通用解析

_LATEX_COMMANDS = (
    "frac|dfrac|tfrac|sqrt|left|right|times|cdot|div|pm|mp|leq|geq|neq|approx|equiv|sim|"
    "propto|infty|alpha|beta|gamma|delta|epsilon|varepsilon|zeta|eta|theta|vartheta|iota|"
    "kappa|lambda|mu|nu|xi|pi|rho|sigma|tau|upsilon|phi|varphi|chi|psi|omega|Gamma|Delta|"
    "Theta|Lambda|Xi|Pi|Sigma|Phi|Psi|Omega|sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|"
    "log|ln|lg|exp|lim|sum|prod|int|iint|oint|to|rightarrow|leftarrow|Rightarrow|Leftarrow|"
    "leftrightarrow|quad|qquad|text|textrm|textbf|mathrm|mathbf|mathit|mathbb|mathcal|"
    "operatorname|overline|underline|vec|hat|bar|tilde|dot|ddot|angle|triangle|circ|"
    "degree|in|notin|subset|supset|subseteq|supseteq|cup|cap|setminus|emptyset|forall|"
    "exists|neg|land|lor|implies|iff|begin|end|binom|pmatrix|bmatrix|vmatrix|cases|aligned|"
    "array|label|tag|nonumber|displaystyle|textstyle|scriptstyle|limits|nolimits|cdots|"
    "ldots|vdots|ddots|partial|nabla|hbar|ell|Re|Im|max|min|sup|inf|det|dim|ker|deg|gcd|"
    "lcm|bmod|pmod|mod"
)
_LATEX_ESCAPE_RE = re.compile(r"(?<!\\)\\(?=(?:" + _LATEX_COMMANDS + r")\b)")


def _protect_latex_escapes(text: str) -> str:
    r"""把 JSON 字符串里未转义的 LaTeX 命令（\frac、\left...）补成 \\frac。

    大模型经常直接输出单反斜杠，json.loads 会把 \f 当换页符、\t 当制表符；
    这里只处理明确的 LaTeX 命令名，避免破坏正常的 \n、\t 换行/制表。
    """
    return _LATEX_ESCAPE_RE.sub(r"\\\\", text)


_INVALID_ESCAPE_RE = re.compile(r'\\(?![\\"/bfnrtu])')


def _fix_invalid_escapes(text: str) -> str:
    r"""把 JSON 中非法转义（如 \{、\%）补成合法转义。"""
    return _INVALID_ESCAPE_RE.sub(r"\\\\", text)


def _close_json(text: str) -> str:
    """补齐被 max_tokens 截断的 JSON：闭合字符串与括号、去掉尾逗号。"""
    stack: list[str] = []
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch in "{[":
                stack.append(ch)
            elif ch in "}]" and stack:
                stack.pop()
    result = text + ('"' if in_string else "")
    result = re.sub(r",\s*$", "", result)
    for opener in reversed(stack):
        result += "}" if opener == "{" else "]"
    return result


def _extract_json(raw: str) -> dict:
    r"""从模型输出中提取 JSON。

    大模型常把 LaTeX 的 rac / \left 直接写进 JSON 字符串（非法转义），
    或因 max_tokens 截断；先做 LaTeX 转义保护再严格解析，失败后用 json-repair 修复。
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("AI 未返回内容")
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()

    # 模型有时直接返回步骤数组（[{step,title,content_md}, ...]），而不是 {"steps": [...]}
    if text.startswith("["):
        end_arr = text.rfind("]")
        array_candidates = (text, text[: end_arr + 1]) if end_arr > 0 else (text,)
        for raw_array in array_candidates:
            protected = _protect_latex_escapes(raw_array)
            escaped = _fix_invalid_escapes(protected)
            for variant in (protected, escaped, _close_json(escaped)):
                try:
                    parsed = json.loads(variant)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, list):
                    logger.warning("model returned top-level step array, wrapped")
                    return {"steps": parsed}
        raise ValueError("模型返回的 JSON 无法解析")

    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型未返回 JSON 对象")
    source = text[start:]
    candidate = text[start : end + 1]
    # 顺序很重要：截断输出时 candidate 会丢掉后半段字段，优先尝试完整 source
    for raw in (source, candidate):
        protected = _protect_latex_escapes(raw)
        escaped = _fix_invalid_escapes(protected)
        for variant in (protected, escaped, _close_json(escaped)):
            try:
                parsed = json.loads(variant)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                if variant is not protected:
                    logger.warning("model JSON repaired (%s chars)", len(protected))
                return parsed
    raise ValueError("模型返回的 JSON 无法解析")


def _normalize(text_value: str) -> str:
    return re.sub(r"\s+", "", (text_value or "")).lower()


def _parse_citation(citation: str | None) -> tuple[int, str] | None:
    if not citation:
        return None
    m = _CITATION_RE.search(citation)
    if not m:
        return None
    page_no = int(m.group(1))
    heading = (m.group(2) or "").strip().lstrip("§").strip()
    return page_no, heading


def _citation_matches(page_no: int, heading: str, hits: list[ChunkHit]) -> bool:
    """citation 必须匹配本次命中的 page_no/heading_path。"""
    for hit in hits:
        if hit.page_no != page_no:
            continue
        if not heading:
            return True
        target = _normalize(heading)
        for h in hit.heading_path or []:
            cur = _normalize(h)
            if not cur:
                continue
            if target in cur or cur in target:
                return True
            # "2.3" 能匹配 "2.3 牛顿第二定律"
            target_head = re.split(r"[^\dA-Za-z\u4e00-\u9fff]", target, maxsplit=1)[0]
            if target_head and target_head in cur:
                return True
    return False


def _validate_steps(steps: list, hits: list[ChunkHit]) -> tuple[list[dict], list[dict], bool]:
    """校验步骤/引用；返回 (steps, citations, has_untraced)。"""
    cleaned: list[dict] = []
    citations: list[dict] = []
    seen_chunks: set[int] = set()
    has_untraced = False
    for idx, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            raise ValueError("steps 元素必须是对象")
        content = str(step.get("content_md") or "").strip()[:_MAX_STEP_CONTENT]
        title = str(step.get("title") or f"第 {idx} 步").strip()
        if not content:
            raise ValueError(f"第 {idx} 步缺少 content_md")
        citation = step.get("citation")
        parsed = _parse_citation(citation)
        if parsed is None or not _citation_matches(parsed[0], parsed[1], hits):
            if citation:
                has_untraced = True
                content = f"{content}\n\n> 未溯源：本步骤引用的教材位置不在本次检索命中的片段中。"
            citation = None
        else:
            for hit in hits:
                if hit.chunk_id in seen_chunks:
                    continue
                if hit.page_no == parsed[0] and _citation_matches(parsed[0], parsed[1], [hit]):
                    seen_chunks.add(hit.chunk_id)
                    citations.append(hit.as_citation())
                    break
        cleaned.append(
            {
                "no": int(step.get("no") or idx),
                "title": title,
                "content_md": content,
                "citation": citation,
            }
        )
    if len(cleaned) < 2:
        raise ValueError("讲解步骤不足 2 步")
    return cleaned, citations, has_untraced


def _analysis_md(steps: list[dict], final_answer: str | None) -> str:
    parts = []
    for step in steps:
        line = f"### {step.get('no', '')}. {step.get('title', '')}".strip()
        parts.append(f"{line}\n\n{step.get('content_md', '')}")
        if step.get("citation"):
            parts.append(f"> 引用：{step['citation']}")
    if final_answer:
        parts.append(f"### 最终答案\n\n{final_answer}")
    return "\n\n".join(parts).strip()


def _attempt_to_dict(attempt: Attempt) -> dict:
    created = attempt.created_at.isoformat() if attempt.created_at else None
    return {
        "id": attempt.id,
        "exercise_id": attempt.exercise_id,
        "q_no": attempt.q_no,
        "stem": attempt.stem,
        "student_ans": attempt.student_ans,
        "correct_ans": attempt.correct_ans,
        "is_correct": attempt.is_correct,
        "analysis_md": attempt.analysis_md,
        "steps": attempt.steps,
        "citations": attempt.citations,
        "kp_tags": attempt.kp_tags,
        "audio_key": attempt.audio_key,
        "status": attempt.status,
        "created_at": created,
    }


# ------------------------------------------------------------------ 问答

def stream_qa(db: Session, student: User, question: str, hits: list[ChunkHit]) -> Iterator[str]:
    """流式生成教材问答（纯文本增量）。引用由调用方从 hits 生成并落库。"""
    question = (question or "").strip()
    if not question:
        yield REFUSAL_TEXT
        return
    if not hits:
        yield REFUSAL_TEXT
        return
    context = prompts.build_context([h.as_context() for h in hits])
    messages = [
        {"role": "system", "content": prompts.QA_SYSTEM.format(context=context)},
        {"role": "user", "content": question},
    ]
    parts: list[str] = []
    try:
        for delta in get_ai().stream(messages, model=settings.llm_model, enable_thinking=False):
            if delta:
                parts.append(delta)
                yield delta
    except Exception:
        logger.exception("stream_qa failed")
        yield "\n\n（回答生成失败，请稍后重试。）"
    finally:
        # 流式接口拿不到 usage：按输入/输出字符数估算后落 usage_log
        input_text = messages[0]["content"] + question
        record_ai_usage(
            db,
            student.id,
            "qa",
            estimate_result(settings.llm_model, input_text=input_text, output_text="".join(parts)),
        )
        try:
            db.commit()
        except Exception:  # pragma: no cover - 用量落库失败不影响已生成内容
            logger.warning("qa usage commit failed", exc_info=True)
            db.rollback()


# ------------------------------------------------------------------ 作业讲解

def _stage(stage: str, message: str, **extra) -> dict:
    data = {"stage": stage, "message": message}
    data.update(extra)
    return {"event": "stage", "data": data}


def _error(message: str, **extra) -> dict:
    data = {"message": message}
    data.update(extra)
    return {"event": "error", "data": data}


def _json_chat(ai, db: Session, user_id: int, messages: list[dict]) -> AIResult:
    """讲解生成：关闭思考链并用更大预算重试空响应。

    该模型默认开启推理，长 context 下可能把 max_tokens 全部耗在 reasoning 上，
    返回空 content（finish_reason=length）。关闭 enable_thinking 后正常输出 JSON。
    """
    for budget in (3500, 6000):
        result = ai.chat(
            messages,
            model=settings.hard_model,
            json_mode=True,
            max_tokens=budget,
            enable_thinking=False,
        )
        record_ai_usage(db, user_id, "tutor", result)
        if (result.text or "").strip():
            return result
        finish = result.raw.get("finish_reason") if isinstance(result.raw, dict) else None
        logger.warning("empty tutor output (finish=%s), retry with %s tokens", finish, budget)
    raise ValueError("AI 未返回内容")


def _supersede_attempts(db: Session, exercise_id: int, q_no: int) -> None:
    for old in (
        db.query(Attempt)
        .filter(Attempt.exercise_id == exercise_id, Attempt.q_no == q_no, Attempt.superseded.is_(False))
        .all()
    ):
        old.superseded = True


def _kp_tags(db: Session, user_id: int, ai, question: str) -> list[str]:
    try:
        result = ai.chat(
            [{"role": "user", "content": prompts.KP_SYSTEM.format(question=question)}],
            model=settings.llm_model,
            json_mode=True,
            enable_thinking=False,
        )
        record_ai_usage(db, user_id, "tutor", result)
        body = _extract_json(result.text)
        tags = body.get("kp_tags") or []
        if isinstance(tags, str):
            tags = [tags]
        return [str(t).strip() for t in tags if str(t).strip()][:3]
    except Exception:
        logger.warning("kp extraction failed", exc_info=True)
        return []


def analyze_exercise(db: Session, exercise: Exercise) -> Iterator[dict]:
    """逐题生成分步讲解。

    yield {"event": "stage", "data": {"stage": "...", "message": "..."}}
    最后 yield {"event": "done", "data": {"attempts": [AttemptOut 兼容 dict]}}
    """
    if exercise is None:
        raise conflict("作业不存在")
    if exercise.status not in ("confirmed", "analyzing", "done", "failed"):
        raise conflict("作业尚未确认，不能生成讲解", "invalid_state")
    questions = list(exercise.questions or [])
    if not questions:
        raise conflict("作业没有可讲解的题目", "invalid_state")

    exercise_id = exercise.id
    user_id = exercise.user_id
    student = db.get(User, user_id)
    if student is None:
        raise conflict("学生不存在")

    exercise.status = "analyzing"
    db.commit()

    ai = get_ai()
    results: list[dict] = []
    yield _stage("ocr", "已读取确认后的题目，开始分析")

    for idx, item in enumerate(questions, start=1):
        tutor_result = None
        try:
            q_no = int(item.get("no") or idx)
        except (TypeError, ValueError):
            q_no = idx
        stem = str(item.get("stem") or "").strip()
        student_ans = item.get("student_answer")
        if not stem:
            yield _error(f"第 {q_no} 题缺少题干，已跳过", q_no=q_no)
            continue

        kp_tags: list[str] = []
        try:
            yield _stage("retrieval", f"第 {q_no} 题：提取知识点并检索教材", q_no=q_no)
            kp_tags = _kp_tags(db, user_id, ai, stem)
            query = "\n".join([stem, str(student_ans or ""), " ".join(kp_tags)]).strip()
            hits = search(db, student, query, top_k=6)
            yield _stage("generating", f"第 {q_no} 题：生成分步讲解", q_no=q_no)
            messages = [
                {
                    "role": "user",
                    "content": prompts.TUTOR_SYSTEM.format(
                        question=stem,
                        student_answer=student_ans or "（未识别）",
                        context=prompts.build_context([h.as_context() for h in hits]),
                    ),
                }
            ]
            result = _json_chat(ai, db, user_id, messages)
            tutor_result = result
            body = _extract_json(result.text)
            raw_steps = body.get("steps")
            if not isinstance(raw_steps, list):
                raise ValueError("模型未返回 steps 数组")
            steps, citations, _ = _validate_steps(raw_steps, hits)
            final_answer = body.get("final_answer")
            is_correct = body.get("is_correct")
            if not isinstance(is_correct, bool):
                is_correct = None

            _supersede_attempts(db, exercise_id, q_no)
            attempt = Attempt(
                exercise_id=exercise_id,
                user_id=user_id,
                q_no=q_no,
                stem=stem,
                student_ans=str(student_ans) if student_ans is not None else None,
                correct_ans=str(final_answer)[:2000] if final_answer else None,
                is_correct=is_correct,
                analysis_md=_analysis_md(steps, str(final_answer) if final_answer else None),
                steps=steps,
                citations=citations,
                kp_tags=kp_tags,
                status="done",
                superseded=False,
            )
            db.add(attempt)
            db.flush()
            mastery.apply_attempt_to_mastery(db, attempt)
            db.commit()
            results.append(_attempt_to_dict(attempt))
        except Exception as exc:
            logger.exception("analyze exercise q_no=%s failed", q_no)
            db.rollback()
            if tutor_result is not None:
                # 生成调用已经发生并计费：失败事务回滚后补记用量
                record_ai_usage(db, user_id, "tutor", tutor_result)
            detail = str(exc)
            if "未返回内容" in detail:
                detail = "AI 未返回内容，请点击「重试生成」"
            elif "JSON" in detail or "Expecting" in detail or "delimiter" in detail:
                detail = "AI 返回格式异常，请点击「重试生成」"
            message = f"第 {q_no} 题讲解生成失败：{detail[:300]}"
            try:
                _supersede_attempts(db, exercise_id, q_no)
                failed = Attempt(
                    exercise_id=exercise_id,
                    user_id=user_id,
                    q_no=q_no,
                    stem=stem,
                    student_ans=str(student_ans) if student_ans is not None else None,
                    status="failed",
                    steps=None,
                    citations=[],
                    kp_tags=kp_tags,
                    analysis_md=message,
                    superseded=False,
                )
                db.add(failed)
                db.commit()
                results.append(_attempt_to_dict(failed))
            except Exception:
                logger.exception("write failed attempt q_no=%s failed", q_no)
                db.rollback()
            yield _error(message, q_no=q_no)

    try:
        current = db.get(Exercise, exercise_id)
        if current is not None:
            ok = any(item.get("status") == "done" for item in results)
            current.status = "done" if ok else "failed"
            # 兼容契约：确认标记保留
            current.ocr_confirmed = True
            db.commit()
    except Exception:
        logger.exception("finalize exercise status failed")
        db.rollback()

    yield {"event": "done", "data": {"attempts": results}}
