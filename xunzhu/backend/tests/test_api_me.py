"""/me 与 /me PATCH 权限测试。"""
from __future__ import annotations

from app.models import AuditLog, User


def test_me_requires_login(client):
    assert client.get("/api/me").status_code == 401
    assert client.patch("/api/me", json={"name": "x"}).status_code == 401


def test_student_cannot_override_existing_grade(client, student, auth, db):
    headers = auth(student.feishu_open_id)
    resp = client.patch("/api/me", headers=headers, json={"grade": "高二"})
    assert resp.status_code == 403
    assert resp.json()["code"] == "profile_locked"
    db.expire_all()
    assert db.get(User, student.id).grade == "高一"


def test_student_can_set_grade_when_empty(client, make_user, auth, db):
    user = make_user(open_id="dev-nograde", grade=None)
    headers = auth(user.feishu_open_id)
    resp = client.patch("/api/me", headers=headers, json={"grade": "初一"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["grade"] == "初一"
    assert resp.json()["user"]["edition"] == "人教版"
    assert (
        db.query(AuditLog)
        .filter(AuditLog.action == "profile.update", AuditLog.target == str(user.id))
        .count()
        == 1
    )


def test_admin_can_set_grade_anytime(client, admin, auth, db):
    headers = auth(admin.feishu_open_id)
    resp = client.patch("/api/me", headers=headers, json={"grade": "高三"})
    assert resp.status_code == 200
    assert resp.json()["user"]["grade"] == "高三"


def test_me_children_and_unread_for_parent(client, student, parent, db):
    from app.models import ParentStudent

    db.add(ParentStudent(parent_id=parent.id, student_id=student.id, is_primary=True))
    db.commit()
    login = client.post("/api/auth/dev", json={"open_id": parent.feishu_open_id})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    me = client.get("/api/me", headers=headers)
    assert me.status_code == 200
    body = me.json()
    assert [child["id"] for child in body["children"]] == [student.id]
    assert body["children"][0]["is_primary"] is True


def test_name_patch_is_allowed(client, student, auth):
    headers = auth(student.feishu_open_id)
    resp = client.patch("/api/me", headers=headers, json={"name": "小明明"})
    assert resp.status_code == 200
    assert resp.json()["user"]["name"] == "小明明"


def test_profile_validation_rejects_blank_name(client, student, auth):
    headers = auth(student.feishu_open_id)
    assert client.patch("/api/me", headers=headers, json={"name": "   "}).status_code == 400
