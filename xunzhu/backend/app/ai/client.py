"""模型抽象层：DashScope 兼容接口 + 本地确定性 Mock。

AI_MOCK=1 时完全不发起外部请求，用于本地开发、自动化测试和演示；
生产设置 AI_MOCK=0 并注入 DASHSCOPE_API_KEY。
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

import httpx

from app.config import settings

# 近似单价（元 / 百万 token），仅用于预算与成本台账，实际以账单为准
PRICES: dict[str, tuple[float, float]] = {
    "qwen-plus": (0.8, 2.0),
    "qwen-max": (2.4, 9.6),
    "qwen-turbo": (0.3, 0.6),
    "qwen-vl-max": (3.0, 9.0),
    "qwen-vl-ocr": (0.5, 0.5),
    "text-embedding-v3": (0.5, 0.0),
    "cosyvoice-v1": (0.0, 0.0),
    # 2026 百炼在售模型（元/百万 token，估算值，用于预算与成本台账，实际以账单为准）
    "qwen3.8-max": (6.0, 24.0),
    "qwen3.8-flash": (0.5, 2.0),
    "qwen4-max": (10.0, 40.0),
    "qwen3.5-omni-plus": (4.0, 16.0),
    "qwen3.8-omni-flash": (1.0, 4.0),
    "qwen3.8-omni-flash-realtime": (1.0, 4.0),
}


class AIError(RuntimeError):
    """模型调用失败（可重试已耗尽或不可重试）。"""


class AIAuthError(AIError):
    """401/403：额度耗尽、密钥失效或模型未授权（不可重试）。"""


class AIModelError(AIError):
    """404：模型名不存在（不可重试）。"""


def _error_detail(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error") or {}
        message = str(err.get("message") or "")
        code = str(err.get("code") or "")
        if message:
            return f"{message}（{code}）" if code else message
    except Exception:
        pass
    return (resp.text or "")[:200]


@dataclass
class AIResult:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    raw: dict = field(default_factory=dict)

    @property
    def cost_cny(self) -> float:
        pin, pout = PRICES.get(self.model, (0.0, 0.0))
        return round(self.input_tokens / 1e6 * pin + self.output_tokens / 1e6 * pout, 6)


def _rough_tokens(text: str) -> int:
    return max(1, len(text) // 2)


def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm else vec


class MockAI:
    """确定性桩：embedding 用字符 n-gram 哈希，因此“字面相近”的文本余弦也相近。"""

    def __init__(self) -> None:
        self.dim = settings.embedding_dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            compact = re.sub(r"\s+", "", text or "")
            vec = [0.0] * self.dim
            grams = [compact[i : i + 2] for i in range(max(0, len(compact) - 1))] or [compact or "空"]
            for g in grams:
                h = int(hashlib.md5(g.encode("utf-8")).hexdigest(), 16)
                vec[h % self.dim] += 1.0
            out.append(_normalize(vec))
        return out

    def chat(
        self, messages: list[dict], model: str | None = None, json_mode: bool = False, **_kw
    ) -> AIResult:
        prompt = "\n".join(str(m.get("content", "")) for m in messages)
        model = model or settings.llm_model
        if "[[TASK:OCR]]" in prompt:
            body = {
                "questions": [
                    {
                        "no": 1,
                        "stem": "已知物体质量 m=2kg，受到水平恒力 F=6N，求物体加速度 a。",
                        "student_answer": "a = F/m = 3 m/s²",
                        "bbox": [0.05, 0.08, 0.95, 0.25],
                        "confidence": 0.94,
                    },
                    {
                        "no": 2,
                        "stem": "若摩擦系数 μ=0.2，g 取 10 m/s²，求此时加速度 a。",
                        "student_answer": "a = 3 m/s²",
                        "bbox": [0.05, 0.3, 0.95, 0.5],
                        "confidence": 0.61,
                    },
                ],
                "ocr_text": "1. 已知物体质量 m=2kg…… 2. 若摩擦系数 μ=0.2……",
            }  # noqa: E501
            return AIResult(json.dumps(body, ensure_ascii=False), model, _rough_tokens(prompt), 120)
        if "[[TASK:TUTOR]]" in prompt:
            body = {
                "steps": [
                    {
                        "no": 1,
                        "title": "受力分析与公式选择",
                        "content_md": "先对物体做受力分析，水平方向只有恒力 $F$。由牛顿第二定律 $F=ma$ 可得 $a=\\frac{F}{m}$。",  # noqa: E501
                        "citation": "[教材 P57 §2.3]",
                    },
                    {
                        "no": 2,
                        "title": "代入数值计算",
                        "content_md": "代入 $F=6\\,\\mathrm{N}$、$m=2\\,\\mathrm{kg}$，得 $a=3\\,\\mathrm{m/s^2}$，方向与 $F$ 相同。",  # noqa: E501
                        "citation": "[教材 P58 §2.3]",
                    },
                    {
                        "no": 3,
                        "title": "易错点提醒",
                        "content_md": "第二问存在摩擦时，合力应为 $F-\\mu mg$，需先判断摩擦力是否达到 $\\mu mg$。你写的 $a=3$ 漏掉了摩擦项。",  # noqa: E501
                        "citation": "[教材 P59 §2.4]",
                    },
                ],
                "final_answer": "第一问 a=3 m/s²；第二问需计入摩擦力，a=1 m/s²。",
                "is_correct": False,
                "kp_tags": ["牛顿第二定律", "摩擦力"],
            }
            return AIResult(json.dumps(body, ensure_ascii=False), model, _rough_tokens(prompt), 260)
        if "[[TASK:KP]]" in prompt:
            body = {"kp_tags": ["牛顿第二定律", "摩擦力"]}
            return AIResult(json.dumps(body, ensure_ascii=False), model, _rough_tokens(prompt), 24)
        if "[[TASK:TTS]]" in prompt:
            return AIResult("F 等于 m 乘以 a，代入数值得到加速度等于 3 米每二次方秒。", model, _rough_tokens(prompt), 40)  # noqa: E501
        text = (
            "根据教材内容，牛顿第二定律指出物体加速度与合外力成正比、与质量成反比，"
            "表达式为 $F=ma$ [教材 P57 §2.3]。当存在摩擦力时，合外力需要减去摩擦力。"
        )
        return AIResult(text, model, _rough_tokens(prompt), _rough_tokens(text))

    def stream(
        self, messages: list[dict], model: str | None = None, **_kw
    ) -> Iterator[str]:
        text = self.chat(messages, model).text
        step = 18
        for i in range(0, len(text), step):
            yield text[i : i + step]
            time.sleep(0.01)

    def vision(
        self, image_bytes: bytes, prompt: str, model: str | None = None, json_mode: bool = True
    ) -> AIResult:
        return self.chat([{"role": "user", "content": prompt}], model or settings.vlm_model, json_mode)

    def tts(self, text: str) -> bytes | None:
        return None  # Mock 模式不生成音频，前端降级为纯文字朗读文案


class DashScopeAI:
    def __init__(self) -> None:
        if not settings.dashscope_api_key:
            raise RuntimeError("AI_MOCK=0 时必须配置 DASHSCOPE_API_KEY")
        self.base = settings.dashscope_base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {settings.dashscope_api_key}"}

    def _post(self, path: str, payload: dict, timeout: float = 120) -> dict:
        url = f"{self.base}{path}"
        last_error: AIError | None = None
        for attempt in range(3):
            try:
                with httpx.Client(timeout=timeout) as client:
                    resp = client.post(url, json=payload, headers=self.headers)
            except httpx.HTTPError as exc:
                last_error = AIError(f"AI 服务网络错误：{type(exc).__name__}")
                if attempt == 2:
                    raise last_error from exc
                time.sleep(2 ** (attempt + 1))
                continue

            # 额度/权限/模型不存在：重试没有意义，立即失败，避免整册空转
            if resp.status_code in (401, 403):
                raise AIAuthError(f"AI 额度不足或无权限：{_error_detail(resp)}")
            if resp.status_code == 404:
                raise AIModelError(f"AI 模型不可用：{_error_detail(resp)}")
            if resp.status_code == 429 or resp.status_code >= 500:
                last_error = AIError(f"AI 服务暂时不可用：HTTP {resp.status_code}")
                if attempt == 2:
                    raise last_error
                time.sleep(2 ** (attempt + 1))
                continue
            if resp.status_code >= 400:
                raise AIError(f"AI 请求失败：HTTP {resp.status_code} {_error_detail(resp)}")
            return resp.json()
        raise last_error or AIError("DashScope 请求失败")

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), 10):  # 单请求最多 10 条
            batch = texts[i : i + 10]
            data = self._post(
                "/embeddings",
                {
                    "model": settings.embedding_model,
                    "input": batch,
                    "dimensions": settings.embedding_dim,
                    "encoding_format": "float",
                },
            )
            vectors.extend([item["embedding"] for item in data["data"]])
        return vectors

    def chat(
        self,
        messages: list[dict],
        model: str | None = None,
        json_mode: bool = False,
        temperature: float = 0.2,
        max_tokens: int = 2000,
        enable_thinking: bool | None = None,
    ) -> AIResult:
        model = model or settings.llm_model
        payload: dict = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if enable_thinking is not None:
            payload["enable_thinking"] = enable_thinking
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            data = self._post("/chat/completions", payload)
        except AIError as exc:
            # 部分模型要求 prompt 中出现 json 才允许 response_format，或干脆不支持；
            # 降级为普通文本再解析，避免整页失败。
            message = str(exc).lower()
            if "enable_thinking" in payload and "invalid_parameter" in message:
                payload.pop("enable_thinking", None)
                data = self._post("/chat/completions", payload)
            elif json_mode and ("response_format" in message or "must contain" in message):
                payload.pop("response_format", None)
                data = self._post("/chat/completions", payload)
            else:
                raise
        usage = data.get("usage", {})
        return AIResult(
            data["choices"][0]["message"]["content"],
            model,
            usage.get("prompt_tokens", 0),
            usage.get("completion_tokens", 0),
            data,
        )

    def stream(
        self,
        messages: list[dict],
        model: str | None = None,
        temperature: float = 0.3,
        enable_thinking: bool | None = None,
    ) -> Iterator[str]:
        model = model or settings.llm_model
        payload = {"model": model, "messages": messages, "temperature": temperature, "stream": True}
        if enable_thinking is not None:
            payload["enable_thinking"] = enable_thinking
        with httpx.Client(timeout=300) as client:
            with client.stream("POST", f"{self.base}/chat/completions", json=payload, headers=self.headers) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        delta = json.loads(chunk)["choices"][0]["delta"].get("content", "")
                    except (KeyError, json.JSONDecodeError):
                        continue
                    if delta:
                        yield delta

    def vision(
        self, image_bytes: bytes, prompt: str, model: str | None = None, json_mode: bool = True
    ) -> AIResult:
        model = model or settings.vlm_model
        b64 = base64.b64encode(image_bytes).decode("ascii")
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    {"type": "text", "text": prompt},
                ],
            }
        ]
        return self.chat(messages, model=model, json_mode=json_mode, max_tokens=3000)

    def tts(self, text: str) -> bytes | None:
        # DashScope 语音合成走异步任务接口，实现放在 services/tts.py；此处不重复实现
        return None


_client: MockAI | DashScopeAI | None = None


def get_ai() -> MockAI | DashScopeAI:
    global _client
    if _client is None:
        _client = MockAI() if settings.ai_mock else DashScopeAI()
    return _client
