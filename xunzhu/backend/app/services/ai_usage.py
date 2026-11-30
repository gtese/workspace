"""模型调用用量落库的安全封装。

业务失败、用量落库失败都不能影响主流程；这里用 SAVEPOINT 隔离，
避免把外层事务（讲解/解析）一起回滚。
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.ai.client import AIResult

logger = logging.getLogger(__name__)


def estimate_result(model: str, input_text: str = "", output_text: str = "") -> AIResult:
    """流式/embedding/TTS 等拿不到 usage 的接口：按字符数粗略估算。"""
    return AIResult(
        text=output_text or "",
        model=model,
        input_tokens=max(1, len(input_text or "") // 2),
        output_tokens=max(1, len(output_text or "") // 2) if output_text else 0,
    )


def record_ai_usage(db: Session, user_id: int | None, kind: str, result: AIResult | None) -> None:
    """落一条 usage_log；任何异常只记日志，不改变调用方事务结果。"""
    if result is None:
        return
    try:
        with db.begin_nested():
            from app.services.usage import record_usage

            record_usage(db, user_id, kind, result)
    except Exception:  # pragma: no cover - 数据库异常路径
        logger.warning(
            "记录 AI 用量失败 kind=%s model=%s", kind, getattr(result, "model", "?"), exc_info=True
        )
