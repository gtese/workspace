from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from .. import sessions
from ..config import get_settings
from ..db import get_db
from ..security import is_loopback_host, session_claims


def mock_exposed(settings) -> bool:  # noqa: ANN001
    """mock 身份模式是否被暴露在非本地地址（启动时应已被拒绝，运行时再兜底）。"""
    parts = urlsplit(settings.public_base_url or "")
    return settings.feishu_mode == "mock" and (
        parts.scheme != "http" or not is_loopback_host(parts.hostname)
    )


def current_open_id(
    request: Request,
    authorization: str | None = Header(default=None),
    x_employee_open_id: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> str:
    """身份来源：HttpOnly Cookie 会话 > 无状态 Bearer（兼容旧客户端）> 本地 mock。"""
    settings = get_settings()
    if mock_exposed(settings):
        raise HTTPException(status_code=503, detail="服务配置不安全：mock 模式禁止在非本地地址使用")
    raw = request.cookies.get(sessions.COOKIE_NAME)
    if raw:
        open_id = sessions.resolve_session(db, raw)
        if open_id:
            return open_id
    if authorization and authorization.lower().startswith("bearer fm_"):
        claims = session_claims(authorization.split(" ", 1)[1].strip())
        if claims:
            open_id = str(claims.get("oid") or "")
            iat = int(claims.get("iat") or 0)
            cutoff = sessions.revoked_before(db, open_id) if open_id else None
            if open_id and (
                cutoff is None
                or datetime.fromtimestamp(iat, UTC).replace(tzinfo=None) > cutoff
            ):
                return open_id
    if settings.feishu_mode == "real":
        # 生产环境必须登录飞书，不再接受自报 open_id
        raise HTTPException(status_code=401, detail="请登录飞书后使用")
    if x_employee_open_id:
        return x_employee_open_id
    return "demo"
