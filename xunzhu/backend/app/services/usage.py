from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.ai.client import AIResult
from app.config import settings
from app.errors import AppError, too_many
from app.models import UsageLog


def _today_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def record_usage(db: Session, user_id: int | None, kind: str, result: AIResult) -> UsageLog:
    row = UsageLog(
        user_id=user_id,
        kind=kind,
        model=result.model,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cost_cny=result.cost_cny,
    )
    db.add(row)
    db.flush()
    return row


def today_cost(db: Session) -> float:
    total = (
        db.query(func.coalesce(func.sum(UsageLog.cost_cny), 0.0))
        .filter(UsageLog.created_at >= _today_start())
        .scalar()
    )
    return float(total or 0.0)


def assert_budget(db: Session) -> None:
    """全站日预算硬闸：达到即拒绝新的模型调用，避免账单失控。"""
    if today_cost(db) >= settings.daily_budget_cny:
        raise AppError(503, "今日 AI 预算已用尽，请联系管理员", "budget_exhausted")


def count_user_calls(db: Session, user_id: int, kind: str, since: datetime) -> int:
    return (
        db.query(func.count(UsageLog.id))
        .filter(UsageLog.user_id == user_id, UsageLog.kind == kind, UsageLog.created_at >= since)
        .scalar()
        or 0
    )


def check_rate_limit(db: Session, user_id: int, kind: str) -> None:
    minute_ago = datetime.now(timezone.utc).replace(microsecond=0)
    from datetime import timedelta

    minute_ago = minute_ago - timedelta(minutes=1)
    if count_user_calls(db, user_id, kind, minute_ago) >= settings.rate_limit_per_minute:
        raise too_many("请求过于频繁，请稍后再试", "rate_limited")


def check_daily_quota(db: Session, user_id: int, kind: str, limit: int) -> None:
    if limit <= 0:
        return
    if count_user_calls(db, user_id, kind, _today_start()) >= limit:
        raise too_many("今日额度已用完，明天再来吧", "quota_exhausted")
