import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402
from app.security import issue_session, verify_session  # noqa: E402


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_session_roundtrip() -> None:
    token = issue_session("ou_abc")
    assert token.startswith("fm_")
    assert verify_session(token) == "ou_abc"


def test_session_tampered() -> None:
    token = issue_session("ou_abc")
    body, _, sig = token[3:].partition(".")
    tampered = "fm_" + body + "." + ("0" * len(sig))
    assert verify_session(tampered) is None


def test_session_expired() -> None:
    token = issue_session("ou_abc", ttl=-5)
    assert verify_session(token) is None


def test_session_garbage() -> None:
    assert verify_session("") is None
    assert verify_session("fm_") is None
    assert verify_session("not-a-token") is None


def test_mock_login_and_me(client: TestClient) -> None:
    r = client.get("/api/v1/feishu/app-id")
    assert r.status_code == 200
    assert r.json() == {"app_id": "", "mode": "mock"}

    r = client.post("/api/v1/auth/feishu-login", json={"code": "any-code"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mock"] is True
    assert "token" not in body, "cookie 会话不应把 token 暴露给前端 JS"
    assert "fm_session" in r.cookies

    r = client.get("/api/v1/me")
    assert r.status_code == 200
    assert r.json()["open_id"] == "demo"


def test_bearer_takes_precedence_over_header(client: TestClient) -> None:
    token = issue_session("ou_real")
    r = client.post(
        "/api/v1/recordings",
        json={"title": "t", "scene": "meeting"},
        headers={"Authorization": f"Bearer {token}", "X-Employee-Open-Id": "spoof"},
    )
    assert r.status_code == 200
    rid = r.json()["id"]
    r = client.get(f"/api/v1/recordings/{rid}", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_bad_bearer_falls_back_to_default(client: TestClient) -> None:
    r = client.get("/api/v1/me", headers={"Authorization": "Bearer fm_bad.token"})
    assert r.status_code == 200
    assert r.json()["open_id"] == "demo"


def test_expired_bearer_rejected(client: TestClient) -> None:
    token = issue_session("ou_x", ttl=-1)
    r = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    # 过期 token 不作为身份，回落到默认 demo
    assert r.json()["open_id"] == "demo"


def test_real_mode_requires_feishu_login(client: TestClient, monkeypatch) -> None:
    from app.api import deps
    from app.config import get_settings
    from app.security import issue_session

    real = get_settings().model_copy(update={"feishu_mode": "real"})
    monkeypatch.setattr(deps, "get_settings", lambda: real)

    assert client.get("/api/v1/recordings").status_code == 401
    assert client.get("/api/v1/recordings", headers={"X-Employee-Open-Id": "demo"}).status_code == 401
    assert client.get("/api/v1/me").status_code == 401

    token = issue_session("ou_real_user")
    r = client.get("/api/v1/recordings", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    r = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["open_id"] == "ou_real_user"


def test_real_mode_health_stays_public(client: TestClient, monkeypatch) -> None:
    from app.api import deps
    from app.config import get_settings

    real = get_settings().model_copy(update={"feishu_mode": "real"})
    monkeypatch.setattr(deps, "get_settings", lambda: real)
    assert client.get("/health").status_code == 200
    body = client.get("/health").json()
    assert "asr_provider" not in body and "llm_provider" not in body
    assert body["status"] == "ok" and "version" in body


def test_cookie_session_flags_and_logout(client: TestClient) -> None:
    r = client.post("/api/v1/auth/feishu-login", json={"code": "c"})
    assert r.status_code == 200
    set_cookie = r.headers.get("set-cookie", "")
    assert "fm_session=" in set_cookie
    assert "HttpOnly" in set_cookie and "SameSite=lax" in set_cookie
    # 登录后 cookie 可用
    assert client.get("/api/v1/me").json()["open_id"] == "demo"
    # 退出登录后 cookie 被清除且会话失效
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 200
    assert client.get("/api/v1/me").status_code == 200  # mock 模式回落到 demo，但会话已被吊销
    from app.db import SessionLocal
    from app.models import UserSession

    db = SessionLocal()
    try:
        assert db.query(UserSession).filter(UserSession.revoked_at.is_not(None)).count() >= 1
    finally:
        db.close()


def test_revoked_session_cookie_rejected(client: TestClient) -> None:
    from app import sessions
    from app.db import SessionLocal

    r = client.post("/api/v1/auth/feishu-login", json={"code": "c"})
    raw = r.cookies.get("fm_session")
    db = SessionLocal()
    try:
        assert sessions.resolve_session(db, raw) == "demo"
        sessions.revoke_all_sessions(db, "demo")
        assert sessions.resolve_session(db, raw) is None
    finally:
        db.close()


def test_mock_mode_exposed_refuses_identity(monkeypatch) -> None:
    """即使启动闸漏过，mock + 非环回公网地址也拒绝任何身份请求。"""
    from app.api import auth, deps
    from app.config import get_settings

    exposed = get_settings().model_copy(
        update={"feishu_mode": "mock", "public_base_url": "https://voice.example.com:5266"}
    )
    monkeypatch.setattr(deps, "get_settings", lambda: exposed)
    monkeypatch.setattr(auth, "get_settings", lambda: exposed)
    from app.main import app
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        assert c.get("/api/v1/recordings").status_code == 503
        assert c.post("/api/v1/auth/feishu-login", json={"code": "x"}).status_code == 503


def test_validate_runtime_config_rejects_mock_public() -> None:
    import pytest
    from app.config import get_settings
    from app.security import validate_runtime_config

    s = get_settings()
    validate_runtime_config(s.model_copy(update={"feishu_mode": "mock"}))
    with pytest.raises(RuntimeError):
        validate_runtime_config(
            s.model_copy(
                update={"feishu_mode": "mock", "public_base_url": "https://voice.example.com:5266"}
            )
        )
    with pytest.raises(RuntimeError):
        validate_runtime_config(
            s.model_copy(update={"feishu_mode": "mock", "public_base_url": "http://10.0.0.5:8000"})
        )
    validate_runtime_config(
        s.model_copy(update={"feishu_mode": "real", "public_base_url": "https://voice.example.com:5266"})
    )
