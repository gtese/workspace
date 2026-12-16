"""媒体 URL 签名：/media/<path>?exp=<unix>&sig=<hmac>，默认 1 小时有效。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import time
from urllib.parse import urlsplit

from .config import get_settings

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def is_loopback_host(host: str | None) -> bool:
    return (host or "").strip().lower() in LOOPBACK_HOSTS


def _listen_hosts() -> list[str]:
    """从 uvicorn 启动参数/环境里提取监听地址（用于 mock 模式 fail-closed）。"""
    hosts: list[str] = []
    argv = sys.argv
    for i, arg in enumerate(argv):
        if arg == "--host" and i + 1 < len(argv):
            hosts.append(argv[i + 1])
        elif arg.startswith("--host="):
            hosts.append(arg.split("=", 1)[1])
    env_host = __import__("os").environ.get("FM_LISTEN_HOST", "")
    if env_host:
        hosts.append(env_host)
    return hosts


def validate_runtime_config(settings) -> None:  # noqa: ANN001
    """生产环境安全闸：mock 身份模式只能绑定环回地址 + 本地 HTTP。

    违反时直接拒绝启动（fail-closed），避免公网/生产误配 FM_FEISHU_MODE=mock
    造成"任何人自报 open_id 即可读写"的身份绕过。
    """
    if settings.feishu_mode != "mock":
        return
    parts = urlsplit(settings.public_base_url or "")
    if parts.scheme != "http" or not is_loopback_host(parts.hostname):
        raise RuntimeError(
            "拒绝启动：FM_FEISHU_MODE=mock 只允许在本地 HTTP（localhost/127.0.0.1）运行；"
            "生产/公网必须使用 FM_FEISHU_MODE=real。"
        )
    bad_hosts = [h for h in _listen_hosts() if not is_loopback_host(h)]
    if bad_hosts:
        raise RuntimeError(
            f"拒绝启动：FM_FEISHU_MODE=mock 不能监听非环回地址 {bad_hosts}；"
            "请改为 FM_FEISHU_MODE=real 或只监听 127.0.0.1。"
        )


def _sign(path: str, exp: int) -> str:
    secret = get_settings().secret_key.encode()
    msg = f"{path}:{exp}".encode()
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()[:32]


def signed_url(path: str, ttl: int | None = None) -> str:
    settings = get_settings()
    exp = int(time.time()) + (ttl or settings.media_url_ttl_seconds)
    sig = _sign(path, exp)
    return f"{settings.public_base_url.rstrip('/')}{path}?exp={exp}&sig={sig}"


def verify(path: str, exp: str | int, sig: str) -> bool:
    try:
        exp_i = int(exp)
    except (TypeError, ValueError):
        return False
    if exp_i < int(time.time()):
        return False
    return hmac.compare_digest(_sign(path, exp_i), sig)


# ---- 分享链接：/s/<rid>?exp=<unix>&sig=<hmac>，默认 30 天 ----

def share_signature(rid: str, exp: int) -> str:
    secret = get_settings().secret_key.encode()
    msg = f"share:{rid}:{exp}".encode()
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()[:32]


def share_url(rid: str, ttl: int | None = None) -> str:
    settings = get_settings()
    ttl = ttl or settings.share_ttl_days * 86400
    exp = int(time.time()) + ttl
    sig = share_signature(rid, exp)
    return f"{settings.public_base_url.rstrip('/')}/s/{rid}?exp={exp}&sig={sig}"


def share_url_until(rid: str, exp: int) -> str:
    """按指定过期时间生成外部分享链接。"""
    settings = get_settings()
    sig = share_signature(rid, int(exp))
    return f"{settings.public_base_url.rstrip('/')}/s/{rid}?exp={int(exp)}&sig={sig}"


def verify_share(rid: str, exp: str | int, sig: str) -> bool:
    try:
        exp_i = int(exp)
    except (TypeError, ValueError):
        return False
    if exp_i < int(time.time()):
        return False
    return hmac.compare_digest(share_signature(rid, exp_i), sig)


def hmac_sha256_hex(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def detail_url(rid: str) -> str:
    """站内详情页地址（需要登录，不携带匿名签名）。"""
    return f"{get_settings().public_base_url.rstrip('/')}/d/{rid}"


# ---- 会话 token（网页应用免登后签发，不存服务器状态） ----

SESSION_PREFIX = "fm_"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_session(open_id: str, ttl: int = 7 * 24 * 3600) -> str:
    now = int(time.time())
    payload = {"oid": open_id, "iat": now, "exp": now + ttl}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    body = _b64(raw)
    sig = hmac.new(
        get_settings().secret_key.encode(), body.encode(), hashlib.sha256
    ).hexdigest()[:32]
    return f"{SESSION_PREFIX}{body}.{sig}"


def session_claims(token: str) -> dict | None:
    if not token.startswith(SESSION_PREFIX):
        return None
    body, _, sig = token[len(SESSION_PREFIX):].partition(".")
    if not body or not sig:
        return None
    expected = hmac.new(
        get_settings().secret_key.encode(), body.encode(), hashlib.sha256
    ).hexdigest()[:32]
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        payload = json.loads(_unb64(body))
    except ValueError:
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    return payload


def verify_session(token: str) -> str | None:
    payload = session_claims(token)
    if not payload:
        return None
    return str(payload.get("oid") or "") or None
