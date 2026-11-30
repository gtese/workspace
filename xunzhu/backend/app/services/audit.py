from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AuditLog


def record(
    db: Session,
    user_id: int | None,
    action: str,
    target: str | None = None,
    detail: dict | None = None,
    ip: str | None = None,
) -> AuditLog:
    row = AuditLog(user_id=user_id, action=action, target=target, detail=detail or {}, ip=ip)
    db.add(row)
    db.flush()
    return row
