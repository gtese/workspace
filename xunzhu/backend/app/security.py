"""鉴权原语：JWT、刷新会话、邀请码、文件签名 URL。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import jwt
from sqlalchemy.orm import Session

from app.config import settings
from app.errors import unauthorized
from app.models import AuthSession, User

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def hash_password(password: str) -> str:
    """scrypt 哈希（stdlib，无额外依赖）；格式 scrypt$n$r$p$salt$hash。"""
    if not password or len(password) < 8:
        raise ValueError("密码至少 8 位")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    b64 = lambda b: base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")  # noqa: E731
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${b64(salt)}${b64(digest)}"


def verify_password(password: str, encoded: str | None) -> bool:
    if not password or not encoded:
        return False
    try:
        scheme, n, r, p, salt_b64, hash_b64 = encoded.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_b64 + "=" * (-len(salt_b64) % 4))
        expected = base64.urlsafe_b64decode(hash_b64 + "=" * (-len(hash_b64) % 4))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# 用于不存在的用户名也执行一次等价开销，降低时序枚举
DUMMY_PASSWORD_HASH = hash_password("xunzhu-dummy-password-not-used")


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def hmac_hex(secret: str, data: str) -> str:
    return hmac.new(secret.encode("utf-8"), data.encode("utf-8"), hashlib.sha256).hexdigest()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(dt: datetime) -> datetime:
    # SQLite 读回的是 naive datetime，比较前统一补时区
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def create_access_token(user: User) -> tuple[str, int]:
    expires_in = settings.access_token_ttl_minutes * 60
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "typ": "access",
        "jti": secrets.token_urlsafe(12),
        "iat": now_utc(),
        "exp": now_utc() + timedelta(seconds=expires_in),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256"), expires_in


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise unauthorized("登录已过期，请重新登录", "token_expired") from exc
    except jwt.PyJWTError as exc:
        raise unauthorized("无效的登录凭证", "token_invalid") from exc
    if payload.get("typ") != "access":
        raise unauthorized("无效的登录凭证", "token_invalid")
    return payload


def new_refresh_token(db: Session, user: User, user_agent: str | None = None) -> tuple[str, AuthSession]:
    jti = secrets.token_urlsafe(24)
    secret = secrets.token_urlsafe(32)
    raw = f"{jti}.{secret}"
    session = AuthSession(
        user_id=user.id,
        jti=jti,
        refresh_hash=sha256_hex(secret),
        user_agent=(user_agent or "")[:250] or None,
        expires_at=now_utc() + timedelta(days=settings.refresh_token_ttl_days),
    )
    db.add(session)
    db.flush()
    return raw, session


def rotate_refresh_token(db: Session, raw: str, user_agent: str | None = None) -> tuple[User, str, AuthSession]:
    try:
        jti, secret = raw.split(".", 1)
    except ValueError as exc:
        raise unauthorized("无效的刷新凭证", "refresh_invalid") from exc
    session = db.query(AuthSession).filter(AuthSession.jti == jti).one_or_none()
    if session is None or session.revoked_at is not None:
        raise unauthorized("会话已失效，请重新登录", "refresh_revoked")
    if _as_aware(session.expires_at) < now_utc():
        raise unauthorized("会话已过期，请重新登录", "refresh_expired")
    if not hmac.compare_digest(session.refresh_hash, sha256_hex(secret)):
        raise unauthorized("无效的刷新凭证", "refresh_invalid")
    user = db.get(User, session.user_id)
    if user is None or user.status != "active":
        raise unauthorized("账号不可用", "user_disabled")
    session.revoked_at = now_utc()
    raw_new, new_session = new_refresh_token(db, user, user_agent)
    return user, raw_new, new_session


def revoke_session(db: Session, raw: str) -> None:
    try:
        jti, _ = raw.split(".", 1)
    except ValueError:
        return
    session = db.query(AuthSession).filter(AuthSession.jti == jti).one_or_none()
    if session and session.revoked_at is None:
        session.revoked_at = now_utc()


def make_state() -> str:
    return secrets.token_urlsafe(24)


def invite_code_hmac(code: str) -> str:
    return hmac_hex(settings.invite_secret, code.strip().upper())


def new_invite_code() -> str:
    """8 位易读邀请码（去掉易混字符）。"""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


def sign_file(key: str, user_id: int, ttl_seconds: int | None = None) -> str:
    exp = int(now_utc().timestamp()) + (ttl_seconds or settings.signed_url_ttl_seconds)
    msg = f"{key}|{user_id}|{exp}"
    return f"{exp}.{hmac_hex(settings.file_secret, msg)}"


def verify_file_sig(key: str, user_id: int, exp: int, sig: str) -> bool:
    if exp < int(now_utc().timestamp()):
        return False
    msg = f"{key}|{user_id}|{exp}"
    return hmac.compare_digest(hmac_hex(settings.file_secret, msg), sig)


def signed_file_url(key: str, user_id: int) -> str:
    exp = int(now_utc().timestamp()) + settings.signed_url_ttl_seconds
    msg = f"{key}|{user_id}|{exp}"
    sig = hmac_hex(settings.file_secret, msg)
    return f"/api/files/{key}?{urlencode({'uid': user_id, 'exp': exp, 'sig': sig})}"
