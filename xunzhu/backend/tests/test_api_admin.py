"""管理端角色强校验、用户修改审计与统计测试。"""
from __future__ import annotations

from app.models import AuditLog, Exercise, UsageLog


def _headers(client, user) -> dict[str, str]:
    token = client.post("/api/auth/dev", json={"open_id": user.feishu_open_id}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_student_and_parent_forbidden_from_admin(client, student, parent):
    for user in (student, parent):
        headers = _headers(client, user)
        assert client.get("/api/admin/users", headers=headers).status_code == 403
        patched = client.patch(
            f"/api/admin/users/{student.id}", headers=headers, json={"grade": "高二"}
        )
        assert patched.status_code == 403
        assert client.get("/api/admin/stats", headers=headers).status_code == 403
        assert client.get("/api/admin/usage", headers=headers).status_code == 403
        assert client.get("/api/admin/audit", headers=headers).status_code == 403


def test_admin_users_list_filters_and_pagination(client, admin, make_user):
    make_user(open_id="dev-p1", name="家长甲", role="parent", grade=None)
    make_user(open_id="dev-s2", name="学生乙", role="student", grade="高二")
    headers = _headers(client, admin)

    all_users = client.get("/api/admin/users", headers=headers)
    assert all_users.status_code == 200
    assert len(all_users.json()) == 3

    by_role = client.get("/api/admin/users", headers=headers, params={"role": "parent"}).json()
    assert len(by_role) == 1
    assert by_role[0]["name"] == "家长甲"

    by_q = client.get("/api/admin/users", headers=headers, params={"q": "学生乙"}).json()
    assert len(by_q) == 1

    assert client.get("/api/admin/users", headers=headers, params={"limit": 101}).status_code == 422
    assert client.get("/api/admin/users", headers=headers, params={"role": "root"}).status_code == 422


def test_admin_patch_user_writes_audit(client, admin, student, db):
    headers = _headers(client, admin)
    resp = client.patch(
        f"/api/admin/users/{student.id}",
        headers=headers,
        json={"grade": "高二", "edition": "北师大版"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["grade"] == "高二"
    assert resp.json()["edition"] == "北师大版"

    db.expire_all()
    row = (
        db.query(AuditLog)
        .filter(AuditLog.action == "admin.user.update", AuditLog.target == str(student.id))
        .one()
    )
    assert row.detail["after"]["grade"] == "高二"
    assert row.detail["before"]["grade"] == "高一"

    audit = client.get("/api/admin/audit", headers=headers)
    assert audit.status_code == 200
    assert any(item["action"] == "admin.user.update" for item in audit.json())
    assert client.get("/api/admin/audit", headers=headers, params={"limit": 201}).status_code == 422


def test_admin_patch_user_validation_and_missing(client, admin):
    headers = _headers(client, admin)
    assert (
        client.patch("/api/admin/users/9999", headers=headers, json={"grade": "高三"}).status_code == 404
    )
    assert (
        client.patch("/api/admin/users/1", headers=headers, json={"role": "root"}).status_code == 422
    )


def test_admin_stats_and_usage(client, admin, student, db):
    headers = _headers(client, admin)
    db.add(Exercise(user_id=student.id, image_keys=[], image_sha256="b" * 64, status="uploaded"))
    db.add(
        UsageLog(
            user_id=student.id,
            kind="qa",
            model="qwen-plus",
            input_tokens=1000,
            output_tokens=1000,
            cost_cny=0.5,
        )
    )
    db.commit()

    stats = client.get("/api/admin/stats", headers=headers)
    assert stats.status_code == 200, stats.text
    body = stats.json()
    assert body["users"]["total"] == 2
    assert body["textbooks"]["total"] == 0
    assert body["exercises"] == 1
    assert body["failed_jobs"] == 0
    assert body["today_cost_cny"] == 0.5

    usage = client.get("/api/admin/usage", headers=headers, params={"days": 7})
    assert usage.status_code == 200
    days = usage.json()
    assert len(days) == 7
    assert days[-1]["cost_cny"] == 0.5
    assert days[-1]["calls"] == 1
    assert client.get("/api/admin/usage", headers=headers, params={"days": 0}).status_code == 422
    assert client.get("/api/admin/usage", headers=headers, params={"days": 366}).status_code == 422
