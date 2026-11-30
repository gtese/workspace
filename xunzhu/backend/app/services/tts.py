"""语音朗读：LaTeX → 中文口语 → TTS，按口语文本哈希缓存。"""
from __future__ import annotations

import hashlib
import logging
import re

import httpx
from sqlalchemy.orm import Session

from app.ai.client import get_ai
from app.config import settings
from app.services.ai_usage import estimate_result, record_ai_usage
from app.storage import get_storage

logger = logging.getLogger(__name__)

_GREEK = {
    "alpha": "阿尔法",
    "beta": "贝塔",
    "gamma": "伽马",
    "delta": "德尔塔",
    "epsilon": "艾普西龙",
    "theta": "西塔",
    "lambda": "兰姆达",
    "mu": "缪",
    "nu": "纽",
    "pi": "派",
    "rho": "柔",
    "sigma": "西格玛",
    "tau": "套",
    "phi": "斐",
    "omega": "欧米伽",
}
_SYMBOLS = {
    "times": "乘以",
    "div": "除以",
    "cdot": "乘以",
    "pm": "正负",
    "mp": "负正",
    "le": "小于等于",
    "leq": "小于等于",
    "ge": "大于等于",
    "geq": "大于等于",
    "ne": "不等于",
    "neq": "不等于",
    "approx": "约等于",
    "infty": "无穷大",
    "sin": "正弦",
    "cos": "余弦",
    "tan": "正切",
    "cot": "余切",
    "log": "对数",
    "ln": "自然对数",
    "lim": "极限",
    "sum": "求和",
    "prod": "求积",
    "int": "积分",
    "to": "趋于",
    "rightarrow": "趋于",
    "Rightarrow": "推出",
    "Leftrightarrow": "等价于",
    "angle": "角",
    "triangle": "三角形",
    "parallel": "平行于",
    "perp": "垂直于",
    "because": "因为",
    "therefore": "所以",
    "in": "属于",
    "notin": "不属于",
    "cup": "并集",
    "cap": "交集",
    "subset": "包含于",
    "subseteq": "包含于",
    "emptyset": "空集",
    "degree": "度",
    "circ": "度",
    "quad": " ",
    "qquad": " ",
}


def _read_group(text: str, start: int) -> tuple[str, int]:
    """读取 ``{...}`` 分组（支持嵌套），返回内容与结束位置。"""
    if start >= len(text) or text[start] != "{":
        return "", start
    depth = 0
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i], i + 1
        i += 1
    return text[start + 1 :], len(text)


def _replace_frac(text: str) -> str:
    out = []
    i = 0
    while i < len(text):
        if text.startswith("\\frac", i):
            num, pos = _read_group(text, i + 5)
            if not num and pos == i + 5:
                out.append("\\frac")
                i += 5
                continue
            den, pos2 = _read_group(text, pos)
            if not den:
                out.append(f"{num} 分之")
                i = pos
                continue
            num_s = spoken_text(num).strip(" 。，；：")
            den_s = spoken_text(den).strip(" 。，；：")
            if num_s.strip() == "1" and den_s.strip() in ("2", "二"):
                out.append("二分之一")
            else:
                out.append(f"{den_s} 分之 {num_s}")
            i = pos2
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _replace_sqrt(text: str) -> str:
    out = []
    i = 0
    while i < len(text):
        if text.startswith("\\sqrt", i):
            pos = i + 5
            index = ""
            if pos < len(text) and text[pos] == "[":
                end = text.find("]", pos)
                if end > pos:
                    index = spoken_text(text[pos + 1 : end])
                    pos = end + 1
            body, pos2 = _read_group(text, pos)
            if not body:
                out.append("\\sqrt")
                i = pos
                continue
            body_s = spoken_text(body).strip(" 。，；：")
            out.append(f"{index} 次根号 {body_s}" if index else f"根号 {body_s}")
            i = pos2
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _replace_powers(text: str) -> str:
    def repl(match: re.Match) -> str:
        exp = match.group(1).strip()
        if exp in ("2", "２"):
            return "的平方"
        if exp in ("3", "３"):
            return "的立方"
        if exp in ("-1", "−1"):
            return "的负一次方"
        if exp in ("\\circ", "circ", "°"):
            return "度"
        return f"的 {exp} 次方"

    text = re.sub(r"\^\{([^{}]*)\}", repl, text)
    text = re.sub(r"\^([+-]?\d+(?:\.\d+)?)(?![0-9A-Za-z])", repl, text)
    text = re.sub(r"\^([A-Za-z](?![A-Za-z0-9]))", repl, text)
    return text


def _replace_commands(text: str) -> str:
    # \text{...} / \mathrm{...} / \mathbf{...} 等只保留内容
    text = re.sub(r"\\(?:text|mathrm|mathbf|mathit|operatorname|mbox)\{([^{}]*)\}", r"\1", text)
    # 希腊字母
    for name, reading in _GREEK.items():
        text = re.sub(rf"\\{name}(?![A-Za-z])", reading, text)
    # 常见符号
    for name, reading in _SYMBOLS.items():
        text = re.sub(rf"\\{name}(?![A-Za-z])", reading, text)
    # \left / \right / 间距命令
    text = re.sub(r"\\left\s*|\\right\s*", "", text)
    text = re.sub(r"\\[,;:!]", "", text)
    text = re.sub(r"\\quad|\\qquad", " ", text)
    # 其它未知命令去掉反斜杠保留可读部分
    text = re.sub(r"\\([A-Za-z]+)", r"\1", text)
    return text


def spoken_text(markdown: str) -> str:
    """剥离 Markdown 与 LaTeX，转换为可朗读中文。"""
    text = markdown or ""
    # Markdown 结构
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*>\s?", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.M)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)
    text = re.sub(r"__([^_]+)__", r"\1", text)
    text = re.sub(r"~~([^~]+)~~", r"\1", text)
    # 讲解里的引用/未溯源提示不朗读
    text = re.sub(r"\[教材[^\]]*\]", "", text)
    text = re.sub(r"^\s*>?\s*引用[:：].*$", "", text, flags=re.M)
    text = re.sub(r"^\s*>?\s*未溯源[:：].*$", "", text, flags=re.M)

    # LaTeX 结构
    text = text.replace("\\(", "").replace("\\)", "")
    text = text.replace("\\[", " ").replace("\\]", " ")
    text = text.replace("$$", " ")
    text = re.sub(r"\\begin\{[^}]*\}", " ", text)
    text = re.sub(r"\\end\{[^}]*\}", " ", text)
    text = _replace_frac(text)
    text = _replace_sqrt(text)
    text = _replace_powers(text)
    text = _replace_commands(text)

    # 常见运算符
    text = text.replace("≠", "不等于").replace("≤", "小于等于").replace("≥", "大于等于")
    text = text.replace("±", "正负").replace("×", "乘以").replace("÷", "除以")
    text = text.replace("²", "的平方").replace("³", "的立方").replace("√", "根号")
    text = text.replace("π", "派").replace("μ", "缪")
    text = re.sub(r"(?<![<>=!])=(?!=)", " 等于 ", text)
    text = text.replace("+", " 加 ").replace("−", " 减 ").replace("->", " 趋于 ")
    text = re.sub(r"(?<=[0-9A-Za-z\u4e00-\u9fff])-(?=[0-9A-Za-z\u4e00-\u9fff])", " 减 ", text)

    # 清理
    text = text.replace("$", "")
    text = re.sub(r"[*_#`~^{}]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", "。", text)
    text = re.sub(r"。{2,}", "。", text)
    text = re.sub(r"\s+([，。；：！？、])", r"\1", text)
    text = re.sub(r"([，。；：！？、])\1+", r"\1", text)
    return text.strip(" 。\n") + ("。" if text.strip() else "")


def _speech_source(attempt) -> str:
    if attempt is None:
        return ""
    parts: list[str] = []
    analysis = getattr(attempt, "analysis_md", None)
    if analysis:
        parts.append(str(analysis))
    steps = getattr(attempt, "steps", None) or []
    for step in steps:
        if isinstance(step, dict):
            parts.append(str(step.get("title") or ""))
            parts.append(str(step.get("content_md") or ""))
    return "\n".join(p for p in parts if p)


def _dashscope_tts(text: str) -> bytes | None:
    """真实模式尝试 DashScope 语音合成；接口不可用时不阻断主流程。"""
    if not settings.dashscope_api_key:
        return None
    payload = {
        "model": settings.tts_model,
        "input": text,
        "voice": settings.tts_voice,
        "response_format": "mp3",
    }
    try:
        url = f"{settings.dashscope_base_url.rstrip('/')}/audio/speech"
        with httpx.Client(timeout=60) as client:
            resp = client.post(
                url, json=payload, headers={"Authorization": f"Bearer {settings.dashscope_api_key}"}
            )
        if resp.status_code == 200 and resp.content:
            return resp.content
        logger.warning("tts endpoint returned %s", resp.status_code)
    except Exception:
        logger.warning("tts synthesis unavailable", exc_info=True)
    return None


def synthesize_tts(db: Session, attempt, user_id: int) -> str | None:
    """生成并缓存音频，返回对象 key；Mock 模式返回 None。"""
    if attempt is None:
        return None
    speech = spoken_text(_speech_source(attempt))
    if not speech:
        return None
    storage = get_storage()
    digest = hashlib.sha1(speech.encode("utf-8")).hexdigest()
    key = f"tts/{digest}.mp3"

    attempt.audio_text = speech
    if storage.exists(key):
        attempt.audio_key = key
        db.commit()
        return key

    if settings.ai_mock:
        # Mock：不生成音频，但把朗读文案落库，前端可降级为纯文字朗读
        db.commit()
        return None

    audio = get_ai().tts(speech)
    if not audio:
        audio = _dashscope_tts(speech)
    record_ai_usage(db, user_id, "tts", estimate_result(settings.tts_model, input_text=speech))
    if not audio:
        db.commit()
        return None
    storage.save_bytes(key, audio)
    attempt.audio_key = key
    db.commit()
    return key
