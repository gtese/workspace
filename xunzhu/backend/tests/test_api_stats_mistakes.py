"""错题复习调度与学情统计测试。"""
from __future__ import annotations

from datetime import timedelta

from app.models import Attempt, Exercise, KnowledgePoint, KpMastery, Mistake
from app.security import now_utc


def _headers(client, user) -> dict[str, str]:
    token = client.post("/api/auth/dev", json={"open_id": user.feishu_open_id}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _seed_attempt(db, user, q_no=1, is_correct=True, status="done") -> Attempt:
    exercise = db.query(Exercise).filter(Exercise.user_id == user.id).first()
    if exercise is None:
        exercise = Exercise(
            user_id=user.id,
            image_keys=[],
            image_sha256=f"{q_no}".ljust(64, "a"),
            status="done",
        )
        db.add(exercise)
        db.flush()
    attempt = Attempt(
        exercise_id=exercise.id,
        user_id=user.id,
        q_no=q_no,
        stem=f"第 {q_no} 题",
        is_correct=is_correct,
        status=status,
    )
    db.add(attempt)
    db.flush()
    return attempt


def test_overview_counts_and_streak(client, student, db):
    headers = _headers(client, student)
    empty = client.get("/api/stats/overview", headers=headers)
    assert empty.status_code == 200
    assert empty.json() == {
        "exercises": 0,
        "attempts": 0,
        "correct_rate": 0.0,
        "mistakes_open": 0,
        "streak_days": 0,
    }

    correct = _seed_attempt(db, student, q_no=1, is_correct=True)
    wrong = _seed_attempt(db, student, q_no=2, is_correct=False)
    db.add(Mistake(user_id=student.id, attempt_id=wrong.id, next_review_at=now_utc()))
    db.commit()

    body = client.get("/api/stats/overview", headers=headers).json()
    assert body["exercises"] == 1
    assert body["attempts"] == 2
    assert body["correct_rate"] == 0.5
    assert body["mistakes_open"] == 1
    assert body["streak_days"] == 1
    assert correct.id != wrong.id


def test_mastery_items_and_weak_fallback(client, student, db):
    headers = _headers(client, student)
    kp1 = KnowledgePoint(name="牛顿第二定律", subject="physics")
    kp2 = KnowledgePoint(name="摩擦力", subject="physics")
    db.add_all([kp1, kp2])
    db.flush()
    db.add_all(
        [
            KpMastery(user_id=student.id, kp_id=kp1.id, total=10, wrong=2, mastery=0.8),
            KpMastery(user_id=student.id, kp_id=kp2.id, total=5, wrong=4, mastery=0.2),
        ]
    )
    db.commit()

    resp = client.get("/api/stats/mastery", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["items"]) == 2
    assert body["items"][0]["kp_name"] == "摩擦力"
    assert body["items"][0]["mastery"] == 0.2
    assert body["weak"][0]["kp_name"] == "摩擦力"


def test_mistakes_list_filters_and_review_plan(client, student, db):
    headers = _headers(client, student)
    kp = KnowledgePoint(name="匀变速直线运动")
    db.add(kp)
    db.flush()
    attempt = _seed_attempt(db, student, q_no=1, is_correct=False)
    due = Mistake(
        user_id=student.id,
        attempt_id=attempt.id,
        kp_id=kp.id,
        next_review_at=now_utc() - timedelta(days=1),
    )
    db.add(due)
    db.commit()

    listed = client.get("/api/mistakes", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["kp_name"] == "匀变速直线运动"
    assert listed.json()[0]["stem"] == "第 1 题"

    assert client.get("/api/mistakes", headers=headers, params={"mastered": True}).json() == []
    assert client.get("/api/mistakes", headers=headers, params={"kp_id": kp.id}).json()[0]["id"] == due.id
    assert client.get("/api/mistakes", headers=headers, params={"kp_id": 9999}).json() == []

    plan = client.get("/api/mistakes/review-plan", headers=headers)
    assert plan.status_code == 200
    assert [item["id"] for item in plan.json()] == [due.id]


def test_review_schedule_and_ownership(client, student, make_user, db):
    headers = _headers(client, student)
    attempt = _seed_attempt(db, student, q_no=1, is_correct=False)
    mistake = Mistake(
        user_id=student.id,
        attempt_id=attempt.id,
        next_review_at=now_utc() - timedelta(days=1),
    )
    db.add(mistake)
    db.commit()
    db.refresh(mistake)

    again = client.post(
        f"/api/mistakes/{mistake.id}/review", headers=headers, json={"result": "again"}
    )
    assert again.status_code == 200, again.text
    assert again.json()["review_count"] == 0
    first_due = again.json()["next_review_at"]

    easy = client.post(
        f"/api/mistakes/{mistake.id}/review", headers=headers, json={"result": "easy"}
    )
    assert easy.status_code == 200
    assert easy.json()["review_count"] == 1
    assert easy.json()["mastered"] is False
    assert easy.json()["next_review_at"] != first_due

    db.expire_all()
    stored = db.get(Mistake, mistake.id)
    assert stored.last_result == "easy"

    other = make_user(open_id="dev-other-mistake", name="别人", grade="高一")
    other_headers = _headers(client, other)
    assert (
        client.post(
            f"/api/mistakes/{mistake.id}/review", headers=other_headers, json={"result": "good"}
        ).status_code
        == 404
    )

    bad = client.post(f"/api/mistakes/{mistake.id}/review", headers=headers, json={"result": "nope"})
    assert bad.status_code == 422


def test_mistakes_pagination_cap(client, student):
    headers = _headers(client, student)
    assert client.get("/api/mistakes", headers=headers, params={"limit": 101}).status_code == 422
    assert client.get("/api/mistakes", headers=headers, params={"offset": -1}).status_code == 422
    assert client.get("/api/mistakes/review-plan", headers=headers, params={"limit": 101}).status_code == 422
