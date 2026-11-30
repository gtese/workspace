"""管理员用户名/密码登录测试。"""
from __future__ import annotations

from app.security import hash_password, verify_password

PASSWORD = "test-pass-123456"


def _admin(make_user, **kw):
    return make_user(
        open_id="local:admin",
        name="admin",
        role="admin",
        username="admin",
        password_hash=hash_password(PASSWORD),
        **kw,
    )


def test_password_login_success(client, make_user):
    _admin(make_user)
    resp = client.post("/api/auth/password", json={"username": "admin", "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["user"]["role"] == "admin"


def test_password_login_accepts_case_insensitive_username(client, make_user):
    _admin(make_user)
    resp = client.post("/api/auth/password", json={"username": "ADMIN", "password": PASSWORD})
    assert resp.status_code == 200


def test_password_login_rejects_wrong_or_unknown(client, make_user):
    _admin(make_user)
    assert (
        client.post("/api/auth/password", json={"username": "admin", "password": "wrong-pass"}).status_code
        == 401
    )
    assert (
        client.post("/api/auth/password", json={"username": "ghost", "password": PASSWORD}).status_code
        == 401
    )


def test_password_login_lockout_after_failures(client, make_user):
    _admin(make_user)
    for _ in range(5):
        assert (
            client.post(
                "/api/auth/password", json={"username": "admin", "password": "wrong-pass"}
            ).status_code
            == 401
        )
    locked = client.post("/api/auth/password", json={"username": "admin", "password": PASSWORD})
    assert locked.status_code == 429
    assert locked.json()["code"] == "login_locked"


def test_password_login_disabled_user(client, make_user):
    _admin(make_user, status="disabled")
    resp = client.post("/api/auth/password", json={"username": "admin", "password": PASSWORD})
    assert resp.status_code == 403


def test_password_hash_roundtrip():
    encoded = hash_password("another-pass-123")
    assert encoded.startswith("scrypt$")
    assert verify_password("another-pass-123", encoded)
    assert not verify_password("another-pass-124", encoded)
    assert not verify_password("", encoded)
    assert not verify_password("x", None)
