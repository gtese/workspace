"""纪要生成：DeepSeek（OpenAI 兼容）或阿里云 MaaS，或 mock。

- 输出固定 JSON 结构；
- 每条要点/决策/待办/风险要求标注来源引用 ``〔seg N〕``（N 为转写行号，从 0 开始）；
- 支持注入个人术语表；
- 返回 provider 真实 usage（没有真实账单字段时 cost_yuan 为 None，不用配置价臆算）。
"""

from __future__ import annotations

import json
import logging
import re

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)

SCENE_LABELS = {"meeting": "内部会议", "client": "客户沟通", "memo": "语音速记"}

SCENE_HINTS = {
    "meeting": "重点关注：议题进展、做出的决策、待办与负责人、风险与阻塞。",
    "client": "重点关注：客户诉求与痛点、客户异议、我方承诺与下一步、关键决策人、下次沟通时间。",
    "memo": "这是个人语音速记，重点关注：待办事项、想法与结论、时间点；摘要可以更短。",
}

SYSTEM_PROMPT = (
    "你是严谨的中文会议纪要助手。根据转写文本生成结构化纪要，"
    "只输出一个 JSON 对象，不要输出任何解释或 Markdown 代码块。"
    "JSON 字段：summary(字符串，100-200字)、key_points(字符串数组，3-8条)、"
    "decisions(字符串数组，0-5条)、todos(对象数组，每项 owner/item/due，due 可为空字符串)、"
    "risks(字符串数组，0-4条)。不要编造转写中没有的信息，人名保持原文。"
    "除 summary 外，每条内容末尾必须带来源引用，格式为 〔seg N〕，"
    "其中 N 是转写行首 [seg N] 的编号；不确定来源的不写引用。"
)

CITE_RE = re.compile(r"〔seg\s*(\d+)〕")


def _user_prompt(title: str, scene: str, transcript: str, glossary: list[str] | None = None) -> str:
    label = SCENE_LABELS.get(scene, "会议")
    hint = SCENE_HINTS.get(scene, SCENE_HINTS["meeting"])
    gloss = ""
    if glossary:
        gloss = "\n术语表（保持以下写法）：" + "；".join(glossary[:200]) + "\n"
    return (
        f"会议标题：{title}\n场景类型：{label}\n{hint}\n{gloss}\n"
        f"转写文本（每行以 [seg N] 开头，含时间戳与说话人）：\n{transcript[:60000]}\n\n"
        "请生成纪要 JSON。"
    )


def _normalize(data: dict) -> dict:
    def as_list(v) -> list:
        return v if isinstance(v, list) else []

    todos = []
    for item in as_list(data.get("todos")):
        if isinstance(item, dict):
            todos.append(
                {
                    "owner": str(item.get("owner", "") or ""),
                    "item": str(item.get("item", "") or ""),
                    "due": str(item.get("due", "") or ""),
                }
            )
        elif isinstance(item, str) and item.strip():
            todos.append({"owner": "", "item": item.strip(), "due": ""})
    return {
        "summary": str(data.get("summary", "") or "").strip(),
        "key_points": [str(x).strip() for x in as_list(data.get("key_points")) if str(x).strip()],
        "decisions": [str(x).strip() for x in as_list(data.get("decisions")) if str(x).strip()],
        "todos": todos,
        "risks": [str(x).strip() for x in as_list(data.get("risks")) if str(x).strip()],
    }


def _mock(title: str, transcript: str) -> dict:
    lines = [ln for ln in transcript.splitlines() if ln.strip()]
    refs = []
    for ln in lines:
        m = re.match(r"\[seg\s*(\d+)\]", ln)
        refs.append(m.group(1) if m else str(len(refs)))
    cite = lambda i: f" 〔seg {refs[i] if i < len(refs) else 0}〕"  # noqa: E731
    head = lines[0].split("：", 1)[-1] if lines else ""
    return {
        "summary": f"（mock 纪要）{title}：{head} 会议共 {len(lines)} 条发言，讨论了进展、风险与待办。",
        "key_points": [ln.split("：", 1)[-1] + cite(i + 1) for i, ln in enumerate(lines[1:4])]
        or ["（mock）无更多要点" + cite(0)],
        "decisions": ["（mock）按原计划推进，下周同步进展" + cite(0)],
        "todos": [
            {"owner": "待定", "item": "（mock）确认排期与预算" + cite(0), "due": "本周五"}
        ],
        "risks": ["（mock）交付时间存在风险" + cite(0)],
    }


def _post_json(system: str, user: str, settings, provider: str) -> tuple[dict, dict]:  # noqa: ANN001
    if provider == "deepseek":
        url = f"{settings.deepseek_base_url.rstrip('/')}/chat/completions"
        key = settings.deepseek_api_key
        model = settings.llm_model
        timeout = 120
    else:
        url = f"{settings.aliyun_base_url.rstrip('/')}/chat/completions"
        key = settings.aliyun_api_key
        model = settings.llm_model
        timeout = 180
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
        "max_tokens": 2000,
    }
    resp = httpx.post(
        url,
        headers={"Authorization": f"Bearer {key}"},
        json=payload,
        timeout=timeout,
    )
    resp.raise_for_status()
    body = resp.json()
    content = body["choices"][0]["message"]["content"]
    usage = body.get("usage") or {}
    meta = {
        "provider": provider,
        "model": model,
        "prompt_tokens": int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
        "completion_tokens": int(
            usage.get("completion_tokens") or usage.get("output_tokens") or 0
        ),
        # 供应商只返回 token 用量、不返回账单金额时，成本保持未知，不用配置价代替账单
        "cost_yuan": None,
        "cost_source": "unavailable",
    }
    return _normalize(json.loads(content)), meta


def summarize_with_meta(
    transcript: str,
    title: str,
    scene: str,
    glossary: list[str] | None = None,
    only_section: str | None = None,
    instruction: str = "",
) -> tuple[dict, dict]:
    settings = get_settings()
    system = SYSTEM_PROMPT
    user = _user_prompt(title, scene, transcript, glossary)
    if instruction:
        user += f"\n\n补充要求：{instruction[:500]}"
    if only_section:
        system = (
            "你是严谨的中文会议纪要助手。只输出一个 JSON 对象，只包含指定字段 "
            f"\"{only_section}\"，字段格式同会议纪要约定；其他字段不要输出。"
            "除 summary 外每条末尾标注来源引用 〔seg N〕；不要编造。"
        )
    if settings.llm_provider == "deepseek" and settings.deepseek_api_key:
        summary, meta = _post_json(system, user, settings, "deepseek")
    elif settings.llm_provider == "aliyun" and settings.aliyun_api_key:
        summary, meta = _post_json(system, user, settings, "aliyun")
    else:
        log.info("LLM 使用 mock 模式")
        mock = _mock(title, transcript)
        if only_section:
            mock = {only_section: mock.get(only_section, "")}
        summary, meta = mock, {
            "provider": "mock",
            "model": "mock",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cost_yuan": None,
            "cost_source": "unavailable",
        }
    if only_section:
        summary = {only_section: _normalize_section(only_section, summary.get(only_section))}
    return summary, meta


def _normalize_section(section: str, value):
    normalized = _normalize({section: value})
    return normalized.get(section, value)


def summarize(transcript: str, title: str, scene: str) -> dict:
    summary, _ = summarize_with_meta(transcript, title, scene)
    return summary
