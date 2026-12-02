"""鉴权路由测试：开发登录、刷新轮换、登出、飞书 state 与失败码。"""
from __future__ import annotations

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx

import app.routers.auth as auth_module
from app.config import settings
from app.models import AuthState, User
from app.security import now_utc


def _enable_feishu(monkeypatch) -> None:
    monkeypatch.setattr(settings, "feishu_app_id", "cli_test", raising=False)
    monkeypatch.setattr(settings, "feishu_app_secret", "super-secret-value", raising=False)
    monkeypatch.setattr(
        settings,
        "feishu_redirect_uri",
        "http://testserver/api/auth/feishu/callback",
        raising=False,
    )


def _new_state(client, monkeypatch) -> str:
    _enable_feishu(monkeypatch)
    resp = client.get("/api/auth/feishu/login", params={"next": "/qa"}, follow_redirects=False)
    assert resp.status_code == 302
    location = resp.headers["location"]
    assert location.startswith("https://open.feishu.cn/")
    return parse_qs(urlparse(location).query)["state"][0]


def test_dev_login_creates_user_and_returns_tokens(client):
    resp = client.post("/api/auth/dev", json={"open_id": "dev-new", "name": "新同学", "role": "student"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"] and body["refresh_token"]
    me = client.get("/api/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["user"]["name"] == "新同学"


def test_dev_login_does_not_overwrite_existing_role_or_grade(client, make_user):
    student = make_user(open_id="dev-existing", role="student", grade="高一", name="原名")
    resp = client.post(
        "/api/auth/dev",
        json={"open_id": "dev-existing", "name": "改名", "role": "admin"},
    )
    assert resp.status_code == 200
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    me = client.get("/api/me", headers=headers).json()
    assert me["user"]["id"] == student.id
    assert me["user"]["role"] == "student"
    assert me["user"]["grade"] == "高一"
    assert me["user"]["name"] == "改名"
    assert client.get("/api/admin/users", headers=headers).status_code == 403


def test_dev_login_disabled(client, monkeypatch):
    monkeypatch.setattr(settings, "dev_auth", False, raising=False)
    resp = client.post("/api/auth/dev", json={"open_id": "dev-off"})
    assert resp.status_code == 403
    assert resp.json()["code"] == "dev_auth_disabled"


def test_refresh_rotates_and_old_token_is_revoked(client):
    login = client.post("/api/auth/dev", json={"open_id": "dev-rotate"}).json()
    first = client.post("/api/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert first.status_code == 200, first.text
    rotated = first.json()
    assert rotated["refresh_token"] != login["refresh_token"]

    stale = client.post("/api/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert stale.status_code == 401
    fresh = client.post("/api/auth/refresh", json={"refresh_token": rotated["refresh_token"]})
    assert fresh.status_code == 200
    access = fresh.json()["access_token"]
    assert client.get("/api/me", headers={"Authorization": f"Bearer {access}"}).status_code == 200


def test_logout_revokes_refresh_token(client):
    login = client.post("/api/auth/dev", json={"open_id": "dev-logout"}).json()
    resp = client.post("/api/auth/logout", json={"refresh_token": login["refresh_token"]})
    assert resp.status_code == 204
    retry = client.post("/api/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert retry.status_code == 401


def test_unauthenticated_requests_are_401(client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/textbooks").status_code == 401
    assert client.get("/api/exercises").status_code == 401
    assert client.get("/api/jobs/x").status_code == 401


def test_feishu_login_creates_ten_minute_state(client, db, monkeypatch):
    state = _new_state(client, monkeypatch)
    row = db.get(AuthState, state)
    assert row is not None
    assert row.used_at is None
    remaining = row.expires_at.replace(tzinfo=now_utc().tzinfo) - now_utc()
    assert timedelta(minutes=9) < remaining <= timedelta(minutes=10, seconds=5)


def test_feishu_login_not_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "feishu_app_id", "", raising=False)
    monkeypatch.setattr(settings, "feishu_app_secret", "", raising=False)
    resp = client.get("/api/auth/feishu/login", follow_redirects=False)
    assert resp.status_code == 503


def test_feishu_callback_success_and_state_is_one_time(client, db, monkeypatch):
    state = _new_state(client, monkeypatch)

    def fake_info(code: str) -> dict:
        assert code == "auth-code"
        return {"open_id": "feishu-1", "name": "飞书同学", "union_id": "union-1"}

    monkeypatch.setattr(auth_module, "fetch_feishu_user", fake_info)
    resp = client.post("/api/auth/feishu/callback", json={"code": "auth-code", "state": state})
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    me = client.get("/api/me", headers=headers).json()
    assert me["user"]["name"] == "飞书同学"
    assert db.query(User).filter(User.feishu_open_id == "feishu-1").one().id == me["user"]["id"]

    replay = client.post("/api/auth/feishu/callback", json={"code": "auth-code", "state": state})
    assert replay.status_code == 401


def test_feishu_callback_expired_state(client, db):
    db.add(
        AuthState(
            state="expired-state",
            next_path="/",
            expires_at=now_utc() - timedelta(minutes=1),
        )
    )
    db.commit()
    resp = client.post("/api/auth/feishu/callback", json={"code": "c", "state": "expired-state"})
    assert resp.status_code == 401
    assert resp.json()["code"] == "state_invalid"


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        return self._payload


class _RejectCodeClient:
    """app_access_token 成功，但 code 换取 user token 被拒绝。"""

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, **kwargs):
        if "app_access_token" in url:
            return _FakeResponse(200, {"code": 0, "app_access_token": "app-token"})
        return _FakeResponse(200, {"code": 20003, "msg": "invalid code"})

    def get(self, url, **kwargs):  # pragma: no cover - 不应走到
        raise AssertionError("unexpected get")


def test_feishu_callback_bad_code_returns_401_without_secret(client, monkeypatch):
    state = _new_state(client, monkeypatch)
    monkeypatch.setattr(auth_module.httpx, "Client", _RejectCodeClient)
    resp = client.post("/api/auth/feishu/callback", json={"code": "bad", "state": state})
    assert resp.status_code == 401
    assert "super-secret-value" not in resp.text


class _BoomClient:
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, *args, **kwargs):
        raise httpx.ConnectError("connection refused")


def test_feishu_callback_upstream_failure_returns_502(client, monkeypatch):
    state = _new_state(client, monkeypatch)
    monkeypatch.setattr(auth_module.httpx, "Client", _BoomClient)
    resp = client.post("/api/auth/feishu/callback", json={"code": "c", "state": state})
    assert resp.status_code == 502
    assert "super-secret-value" not in resp.text
    assert resp.json()["code"] == "feishu_upstream_error"


def test_feishu_browser_callback_redirects_with_code(client, db):
    from datetime import timedelta

    from app.models import AuthState
    from app.security import now_utc

    state = "s" * 20
    db.add(AuthState(state=state, expires_at=now_utc() + timedelta(minutes=5)))
    db.commit()
    resp = client.get(
        "/api/auth/feishu/callback",
        params={"code": "c1", "state": state},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "#/login?" in resp.headers["location"]
    assert "code=c1" in resp.headers["location"]
    # state 未知 / 过期
    assert client.get("/api/auth/feishu/callback", params={"code": "c1", "state": "nope"}).status_code == 401


def test_public_config_exposes_feishu_app_id(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "feishu_app_id", "cli_test_public", raising=False)
    resp = client.get("/api/public/config")
    assert resp.status_code == 200
    body = resp.json()
    assert body["feishu_app_id"] == "cli_test_public"
    assert "app_name" in body
