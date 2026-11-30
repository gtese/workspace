"""邀请码一次性/过期与家长越权测试。"""
from __future__ import annotations

from datetime import timedelta

import pytest

import app.routers.parent as parent_module
from app.models import Attempt, Exercise, InviteCode
from app.security import invite_code_hmac, now_utc


def _headers(client, user) -> dict[str, str]:
    token = client.post("/api/auth/dev", json={"open_id": user.feishu_open_id}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _bind(client, parent, student) -> tuple[dict, dict]:
    parent_headers = _headers(client, parent)
    student_headers = _headers(client, student)
    invite = client.post("/api/invites", headers=student_headers)
    assert invite.status_code == 201, invite.text
    bind = client.post("/api/parent/bind", headers=parent_headers, json={"code": invite.json()["code"]})
    assert bind.status_code == 200, bind.text
    return parent_headers, student_headers


def test_invite_plaintext_returned_once_and_hmac_stored(client, student, db):
    headers = _headers(client, student)
    created = client.post("/api/invites", headers=headers)
    assert created.status_code == 201, created.text
    code = created.json()["code"]
    assert len(code) == 8

    row = db.query(InviteCode).one()
    assert row.code_hmac == invite_code_hmac(code)
    assert code not in row.code_hmac

    listed = client.get("/api/invites", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["code"] is None


def test_invite_is_one_time(client, student, parent):
    parent_headers = _headers(client, parent)
    student_headers = _headers(client, student)
    code = client.post("/api/invites", headers=student_headers).json()["code"]

    assert client.post("/api/parent/bind", headers=parent_headers, json={"code": code}).status_code == 200
    second = client.post("/api/parent/bind", headers=parent_headers, json={"code": code})
    assert second.status_code == 400
    assert second.json()["code"] == "invite_used"
    assert client.get("/api/parent/children", headers=parent_headers).json()[0]["id"] == student.id


def test_invite_expired_and_invalid(client, student, parent, db):
    parent_headers = _headers(client, parent)
    expired_code = "EXPIRED1"
    db.add(
        InviteCode(
            student_id=student.id,
            code_hmac=invite_code_hmac(expired_code),
            created_by=student.id,
            expires_at=now_utc() - timedelta(hours=1),
        )
    )
    db.commit()
    expired = client.post("/api/parent/bind", headers=parent_headers, json={"code": expired_code})
    assert expired.status_code == 400
    assert expired.json()["code"] == "invite_expired"

    invalid = client.post("/api/parent/bind", headers=parent_headers, json={"code": "NOPE1234"})
    assert invalid.status_code == 404


def test_invite_roles(client, student, parent, admin, make_user, db):
    other = make_user(open_id="dev-other-invite", name="另一个学生", grade="高一")
    student_headers = _headers(client, student)
    parent_headers = _headers(client, parent)
    admin_headers = _headers(client, admin)

    assert (
        client.post("/api/invites", headers=student_headers, json={"student_id": other.id}).status_code
        == 403
    )
    assert client.post("/api/invites", headers=parent_headers).status_code == 403
    assert client.post("/api/invites", headers=admin_headers, json={}).status_code == 400

    created = client.post("/api/invites", headers=admin_headers, json={"student_id": other.id})
    assert created.status_code == 201
    assert created.json()["code"]

    listed = client.get("/api/invites", headers=admin_headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["student_id"] == other.id


def test_student_cannot_bind(client, student, parent):
    student_headers = _headers(client, student)
    code = client.post("/api/invites", headers=student_headers).json()["code"]
    resp = client.post("/api/parent/bind", headers=student_headers, json={"code": code})
    assert resp.status_code == 403


def test_parent_bound_child_endpoints(client, student, parent, db, monkeypatch):
    monkeypatch.setattr(
        parent_module,
        "build_weekly_report",
        lambda db, student_id, week_start=None: {
            "exercises": 2,
            "attempts": 3,
            "correct_rate": 0.5,
            "top_weak": [],
            "suggestion": "多练习",
        },
    )
    parent_headers, _ = _bind(client, parent, student)
    exercise = Exercise(user_id=student.id, image_keys=[], image_sha256="a" * 64, status="done")
    db.add(exercise)
    db.flush()
    attempt = Attempt(exercise_id=exercise.id, user_id=student.id, q_no=1, status="done")
    db.add(attempt)
    db.commit()
    db.refresh(exercise)
    db.refresh(attempt)

    children = client.get("/api/parent/children", headers=parent_headers)
    assert children.status_code == 200
    assert children.json()[0]["id"] == student.id

    base = f"/api/parent/children/{student.id}"
    assert client.get(base, headers=parent_headers).status_code == 200
    assert client.get(f"{base}/exercises", headers=parent_headers).json()[0]["id"] == exercise.id
    assert client.get(f"{base}/attempts/{attempt.id}", headers=parent_headers).status_code == 200
    assert client.get(f"{base}/mistakes", headers=parent_headers).json() == []
    mastery = client.get(f"{base}/mastery", headers=parent_headers)
    assert mastery.status_code == 200
    assert mastery.json()["items"] == []
    weekly = client.get(f"{base}/weekly-report", headers=parent_headers)
    assert weekly.status_code == 200, weekly.text
    assert weekly.json()["student_id"] == student.id
    assert weekly.json()["suggestion"] == "多练习"


@pytest.mark.parametrize(
    "suffix",
    [
        "",
        "/exercises",
        "/mistakes",
        "/mastery",
        "/weekly-report",
        "/attempts/1",
    ],
)
def test_parent_cannot_access_unbound_student(client, student, parent, make_user, suffix):
    other = make_user(open_id="dev-other-perm", name="别人家孩子", grade="高一")
    parent_headers, _ = _bind(client, parent, student)
    resp = client.get(f"/api/parent/children/{other.id}{suffix}", headers=parent_headers)
    assert resp.status_code == 404


def test_student_cannot_use_parent_endpoints(client, student, parent):
    student_headers = _headers(client, student)
    resp = client.get(f"/api/parent/children/{student.id}/exercises", headers=student_headers)
    assert resp.status_code == 403


def test_parent_cannot_access_admin(client, parent):
    headers = _headers(client, parent)
    assert client.get("/api/admin/users", headers=headers).status_code == 403


def test_admin_can_read_child_endpoints_via_parent_scope(client, student, admin):
    """角色矩阵：管理员可看全部学生的错题/掌握度。"""
    headers = _headers(client, admin)
    base = f"/api/parent/children/{student.id}"
    assert client.get(base, headers=headers).status_code == 200
    assert client.get(f"{base}/exercises", headers=headers).status_code == 200
    assert client.get(f"{base}/mistakes", headers=headers).status_code == 200
    assert client.get(f"{base}/mastery", headers=headers).status_code == 200
