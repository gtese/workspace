"""飞书免登 / 开发登录 / JWT 刷新与吊销。"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.deps import client_ip
from app.errors import AppError, bad_request, forbidden, unauthorized
from app.models import AuditLog, AuthState, User
from app.schemas import DevLoginIn, FeishuCallbackIn, PasswordLoginIn, RefreshIn, TokenPair
from app.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    make_state,
    new_refresh_token,
    now_utc,
    revoke_session,
    rotate_refresh_token,
    verify_password,
)
from app.services import audit

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)

FEISHU_AUTHORIZE_URL = "https://open.feishu.cn/open-apis/authen/v1/authorize"
FEISHU_APP_TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/app_access_token/internal"
FEISHU_OIDC_TOKEN_URL = "https://open.feishu.cn/open-apis/authen/v1/oidc/access_token"
FEISHU_USER_INFO_URL = "https://open.feishu.cn/open-apis/authen/v1/user_info"
STATE_TTL_MINUTES = 10


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _safe_next(next_path: str | None) -> str:
    """仅允许站内相对路径，避免开放重定向。"""
    if not next_path or not next_path.startswith("/") or next_path.startswith("//"):
        return "/"
    return next_path[:256]


def _redirect_uri() -> str:
    if settings.feishu_redirect_uri:
        return settings.feishu_redirect_uri
    return f"{settings.public_base_url.rstrip('/')}/api/auth/feishu/callback"


def _json(resp: httpx.Response) -> dict:
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _token_pair(db: Session, user: User, user_agent: str | None) -> TokenPair:
    access_token, expires_in = create_access_token(user)
    refresh_token, _session = new_refresh_token(db, user, user_agent)
    return TokenPair(access_token=access_token, refresh_token=refresh_token, expires_in=expires_in)


def fetch_feishu_user(code: str) -> dict:
    """用授权 code 换取 user_access_token 与 user_info；失败只抛业务错误，不泄露密钥。"""
    app_id = settings.feishu_app_id
    app_secret = settings.feishu_app_secret
    if not app_id or not app_secret:
        raise AppError(503, "飞书登录未配置", "feishu_not_configured")
    try:
        with httpx.Client(timeout=10.0) as client:
            app_resp = client.post(
                FEISHU_APP_TOKEN_URL,
                json={"app_id": app_id, "app_secret": app_secret},
            )
            app_data = _json(app_resp)
            app_token = app_data.get("app_access_token")
            if app_resp.status_code != 200 or app_data.get("code") not in (0, None) or not app_token:
                logger.warning(
                    "feishu app_access_token failed: status=%s code=%s",
                    app_resp.status_code,
                    app_data.get("code"),
                )
                raise AppError(502, "飞书登录服务暂不可用", "feishu_upstream_error")

            token_resp = client.post(
                FEISHU_OIDC_TOKEN_URL,
                json={"grant_type": "authorization_code", "code": code},
                headers={"Authorization": f"Bearer {app_token}"},
            )
            token_data = _json(token_resp)
            if token_resp.status_code != 200:
                raise AppError(502, "飞书登录服务暂不可用", "feishu_upstream_error")
            data = token_data.get("data") or {}
            if token_data.get("code") not in (0, None) or not data.get("access_token"):
                logger.warning("feishu code exchange rejected: code=%s", token_data.get("code"))
                raise AppError(401, "飞书授权已失效，请重新登录", "feishu_auth_failed")

            info_resp = client.get(
                FEISHU_USER_INFO_URL,
                headers={"Authorization": f"Bearer {data['access_token']}"},
            )
            info_data = _json(info_resp)
            if info_resp.status_code != 200:
                raise AppError(502, "飞书登录服务暂不可用", "feishu_upstream_error")
            info = info_data.get("data") or {}
            if info_data.get("code") not in (0, None) or not info.get("open_id"):
                logger.warning("feishu user_info failed: code=%s", info_data.get("code"))
                raise AppError(502, "飞书用户信息获取失败", "feishu_upstream_error")
            return info
    except AppError:
        raise
    except httpx.HTTPError as exc:
        logger.warning("feishu http error: %s", type(exc).__name__)
        raise AppError(502, "飞书登录服务暂不可用", "feishu_upstream_error") from exc
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("feishu response malformed")
        raise AppError(502, "飞书登录服务返回异常", "feishu_upstream_error") from exc


@router.get("/feishu/login")
def feishu_login(next: str = "/", db: Session = Depends(get_db)) -> RedirectResponse:
    if not settings.feishu_app_id or not settings.feishu_app_secret:
        raise AppError(503, "飞书登录未配置", "feishu_not_configured")
    state = make_state()
    db.add(
        AuthState(
            state=state,
            next_path=_safe_next(next),
            expires_at=now_utc() + timedelta(minutes=STATE_TTL_MINUTES),
        )
    )
    db.commit()
    query = urlencode(
        {
            "app_id": settings.feishu_app_id,
            "redirect_uri": _redirect_uri(),
            "state": state,
            "response_type": "code",
        }
    )
    return RedirectResponse(f"{FEISHU_AUTHORIZE_URL}?{query}", status_code=302)


@router.get("/feishu/state")
def feishu_state(db: Session = Depends(get_db)) -> dict:
    """为 JS-SDK 免登流程下发一次性 state（10 分钟），SDK 只返回 code，不返回 state。"""
    state = make_state()
    db.add(
        AuthState(
            state=state,
            next_path="/",
            expires_at=now_utc() + timedelta(minutes=STATE_TTL_MINUTES),
        )
    )
    db.commit()
    return {"state": state, "expires_in": STATE_TTL_MINUTES * 60}


@router.get("/feishu/callback")
def feishu_callback_browser(
    code: str,
    state: str | None = None,
    db: Session = Depends(get_db),
) -> RedirectResponse:
    """飞书浏览器授权回跳（GET）。

    不在后端直接签发 token（避免把长期凭据放进 URL）：校验 state 后把 code
    放到前端 hash 片段，由前端调用 POST /auth/feishu/callback 完成换 token。
    """
    if not code or not state:
        raise unauthorized("登录参数缺失，请重新发起登录", "state_invalid")
    state_row = db.get(AuthState, state)
    if (
        state_row is None
        or state_row.used_at is not None
        or _aware(state_row.expires_at) < now_utc()
    ):
        raise unauthorized("登录状态无效或已过期，请重新发起登录", "state_invalid")
    query = urlencode({"code": code, "state": state})
    return RedirectResponse(f"{settings.frontend_base}/#/login?{query}", status_code=302)


@router.post("/feishu/callback", response_model=TokenPair)
def feishu_callback(
    payload: FeishuCallbackIn,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenPair:
    state_row = db.get(AuthState, payload.state) if payload.state else None
    if (
        state_row is None
        or state_row.used_at is not None
        or _aware(state_row.expires_at) < now_utc()
    ):
        raise unauthorized("登录状态无效或已过期，请重新发起登录", "state_invalid")
    # state 一次性：先消费再换 token，避免重放。
    state_row.used_at = now_utc()
    db.commit()

    info = fetch_feishu_user(payload.code)
    open_id = str(info["open_id"])
    user = db.query(User).filter(User.feishu_open_id == open_id).one_or_none()
    if user is None:
        role = "admin" if settings.dev_admin_open_id and open_id == settings.dev_admin_open_id else "student"
        user = User(
            feishu_open_id=open_id,
            name=(info.get("name") or open_id)[:64],
            role=role,
            grade=None,
            edition="人教版",
            status="active",
        )
        db.add(user)
        db.flush()
    else:
        if user.status != "active":
            raise unauthorized("账号不可用", "user_disabled")
        if info.get("name"):
            user.name = str(info["name"])[:64]
        if info.get("avatar_url"):
            user.avatar_url = str(info["avatar_url"])[:512]
        if info.get("union_id"):
            user.union_id = str(info["union_id"])[:128]
    user.last_login_at = now_utc()
    pair = _token_pair(db, user, request.headers.get("user-agent"))
    db.commit()
    return pair


@router.post("/password", response_model=TokenPair)
def password_login(
    payload: PasswordLoginIn,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenPair:
    """本地管理员账号密码登录（仅用于管理员引导与应急后台）。"""
    username = payload.username.strip().lower()
    if not username:
        raise bad_request("请输入用户名", "invalid_username")
    ip = client_ip(request) or "-"
    target = f"{username}@{ip}"
    since = now_utc() - timedelta(minutes=10)
    fails = (
        db.query(func.count(AuditLog.id))
        .filter(
            AuditLog.action == "auth.password.fail",
            AuditLog.target == target,
            AuditLog.created_at >= since,
        )
        .scalar()
        or 0
    )
    if fails >= 5:
        raise AppError(429, "尝试次数过多，请 10 分钟后再试", "login_locked")

    user = db.query(User).filter(func.lower(User.username) == username).one_or_none()
    if not verify_password(payload.password, user.password_hash if user else DUMMY_PASSWORD_HASH):
        audit.record(db, None, "auth.password.fail", target=target, detail={"username": username}, ip=ip)
        db.commit()
        raise unauthorized("用户名或密码错误", "bad_credentials")
    if user is None or user.status != "active":
        raise forbidden("账号不可用", "user_disabled")
    audit.record(db, user.id, "auth.password.ok", target=username, ip=ip)
    user.last_login_at = now_utc()
    pair = _token_pair(db, user, request.headers.get("user-agent"))
    db.commit()
    return pair


@router.post("/dev", response_model=TokenPair)
def dev_login(
    payload: DevLoginIn,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenPair:
    if not settings.dev_auth:
        raise forbidden("开发登录未启用", "dev_auth_disabled")
    role = payload.role or "student"
    if role not in {"student", "parent", "admin"}:
        raise bad_request("不支持的角色", "invalid_role")
    if settings.dev_admin_open_id and payload.open_id == settings.dev_admin_open_id:
        role = "admin"
    user = db.query(User).filter(User.feishu_open_id == payload.open_id).one_or_none()
    if user is None:
        user = User(
            feishu_open_id=payload.open_id,
            name=(payload.name or payload.open_id)[:64],
            role=role,
            grade=None,
            edition="人教版",
            status="active",
        )
        db.add(user)
        db.flush()
    else:
        if user.status != "active":
            raise unauthorized("账号不可用", "user_disabled")
        # 已有用户不允许开发登录覆盖角色/年级，避免误改线上数据。
        if payload.name:
            user.name = payload.name[:64]
    user.last_login_at = now_utc()
    pair = _token_pair(db, user, request.headers.get("user-agent"))
    db.commit()
    return pair


@router.post("/refresh", response_model=TokenPair)
def refresh_tokens(
    payload: RefreshIn,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenPair:
    user, raw_refresh, _session = rotate_refresh_token(
        db, payload.refresh_token, request.headers.get("user-agent")
    )
    access_token, expires_in = create_access_token(user)
    db.commit()
    return TokenPair(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=expires_in,
    )


@router.post("/logout", status_code=204)
def logout(payload: RefreshIn, db: Session = Depends(get_db)) -> Response:
    revoke_session(db, payload.refresh_token)
    db.commit()
    return Response(status_code=204)
