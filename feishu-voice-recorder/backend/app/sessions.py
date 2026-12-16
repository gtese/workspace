"""服务端会话：HttpOnly Cookie 会话可吊销，兼容旧的无状态 Bearer 会话。

- 网页登录签发随机 token，数据库只存 SHA-256 摘要；
- 退出登录/单用户吊销写会话 revoked_at 与 session_revocations.revoked_before，
  旧的无状态 Bearer token 也按 iat 一刀切失效。
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from .models import SessionRevocation, UserSession, new_id

COOKIE_NAME = "fm_session"


def utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def create_session(
    db: Session, open_id: str, ttl_seconds: int, ip: str = "", ua: str = ""
) -> str:
    raw = secrets.token_urlsafe(32)
    now = utcnow_naive()
    db.add(
        UserSession(
            id=new_id("ses_"),
            open_id=open_id,
            token_hash=token_hash(raw),
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
            ip=ip[:64],
            ua=ua[:300],
        )
    )
    db.commit()
    return raw


def resolve_session(db: Session, raw: str) -> str | None:
    if not raw:
        return None
    row = (
        db.query(UserSession)
        .filter(UserSession.token_hash == token_hash(raw))
        .one_or_none()
    )
    if row is None or row.revoked_at is not None:
        return None
    if row.expires_at < utcnow_naive():
        return None
    return row.open_id


def revoke_session(db: Session, raw: str) -> bool:
    if not raw:
        return False
    row = (
        db.query(UserSession)
        .filter(UserSession.token_hash == token_hash(raw))
        .one_or_none()
    )
    if row is None or row.revoked_at is not None:
        return False
    row.revoked_at = utcnow_naive()
    db.commit()
    return True


def revoke_all_sessions(db: Session, open_id: str) -> int:
    """吊销某个用户的全部会话（Cookie 会话 + 无状态 Bearer）。返回吊销的会话数。"""
    now = utcnow_naive()
    rows = (
        db.query(UserSession)
        .filter(UserSession.open_id == open_id, UserSession.revoked_at.is_(None))
        .all()
    )
    for row in rows:
        row.revoked_at = now
    cutoff = db.get(SessionRevocation, open_id)
    if cutoff is None:
        db.add(SessionRevocation(open_id=open_id, revoked_before=now))
    else:
        cutoff.revoked_before = now
    db.commit()
    return len(rows)


def revoked_before(db: Session, open_id: str) -> datetime | None:
    row = db.get(SessionRevocation, open_id)
    return row.revoked_before if row else None


def set_cookie(response, raw: str, ttl_seconds: int, secure: bool) -> None:  # noqa: ANN001
    response.set_cookie(
        COOKIE_NAME,
        raw,
        max_age=ttl_seconds,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )


def clear_cookie(response) -> None:  # noqa: ANN001
    response.delete_cookie(COOKIE_NAME, path="/")
