"""管理端创建网站账号 / 重置密码测试。"""
from __future__ import annotations


def _headers(client, user) -> dict[str, str]:
    token = client.post("/api/auth/dev", json={"open_id": user.feishu_open_id}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _create(client, headers, **overrides):
    payload = {
        "username": "stu01",
        "password": "student-pass-1",
        "name": "张三",
        "role": "student",
        "grade": "8年级",
        "edition": "沪教版",
    }
    payload.update(overrides)
    return client.post("/api/admin/users", json=payload, headers=headers)


def test_admin_creates_student_and_login_works(client, admin):
    headers = _headers(client, admin)
    resp = _create(client, headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["username"] == "stu01"
    assert body["role"] == "student"
    assert body["grade"] == "8年级"

    login = client.post("/api/auth/password", json={"username": "STU01", "password": "student-pass-1"})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["user"]["role"] == "student"


def test_create_user_validations(client, admin, student):
    headers = _headers(client, admin)
    assert _create(client, headers).status_code == 201
    assert _create(client, headers).status_code == 409  # 用户名重复
    assert _create(client, headers, username="stu02", grade=None).status_code == 400
    assert _create(client, headers, username="stu03", password="short").status_code == 422
    assert _create(client, headers, username="bad name").status_code == 422
    assert _create(client, _headers(client, student), username="stu04").status_code == 403


def test_reset_password(client, admin):
    headers = _headers(client, admin)
    user_id = _create(client, headers).json()["id"]
    resp = client.post(
        f"/api/admin/users/{user_id}/password",
        json={"password": "new-pass-1234"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert client.post(
        "/api/auth/password", json={"username": "stu01", "password": "student-pass-1"}
    ).status_code == 401
    assert client.post(
        "/api/auth/password", json={"username": "stu01", "password": "new-pass-1234"}
    ).status_code == 200


def test_reset_password_for_feishu_user_requires_username(client, admin, student):
    headers = _headers(client, admin)
    resp = client.post(
        f"/api/admin/users/{student.id}/password",
        json={"password": "web-login-1234"},
        headers=headers,
    )
    assert resp.status_code == 400
    resp = client.post(
        f"/api/admin/users/{student.id}/password",
        json={"password": "web-login-1234", "username": "xiaoming"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert client.post(
        "/api/auth/password", json={"username": "xiaoming", "password": "web-login-1234"}
    ).status_code == 200
