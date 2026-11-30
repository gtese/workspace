"""mastery / 错题调度 / 周报单测。"""
# ruff: noqa: E402,I001
from __future__ import annotations

import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone

if "DATABASE_URL" not in os.environ:
    _TMP = tempfile.mkdtemp(prefix="xunzhu-svc-")
    os.environ.update(
        {
            "APP_ENV": "test",
            "AI_MOCK": "1",
            "DEV_AUTH": "1",
            "APP_SECRET_KEY": "test-secret-key-not-for-production",
            "DATABASE_URL": f"sqlite:///{_TMP}/test.db",
            "STORAGE_LOCAL_DIR": f"{_TMP}/files",
            "REDIS_URL": "",
        }
    )

import pytest  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import (  # noqa: E402
    Attempt,
    Exercise,
    KnowledgePoint,
    KpMastery,
    Mistake,
    User,
)
from app.services import mastery, weekly  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _utc(value: datetime | None) -> datetime:
    if value is None:
        raise AssertionError("时间字段为空")
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _user(db, name="小明") -> User:
    user = User(
        feishu_open_id=f"u-{uuid.uuid4().hex[:8]}",
        name=name,
        role="student",
        grade="高一",
        edition="人教版",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _attempt(
    db,
    user,
    *,
    is_correct: bool | None,
    kp_tags: list[str] | None = None,
    created_at: datetime | None = None,
    superseded: bool = False,
) -> Attempt:
    exercise = Exercise(
        user_id=user.id,
        image_keys=["exercises/x.jpg"],
        image_sha256=uuid.uuid4().hex * 2,
        status="done",
        created_at=created_at or datetime.now(timezone.utc),
    )
    db.add(exercise)
    db.commit()
    db.refresh(exercise)
    attempt = Attempt(
        exercise_id=exercise.id,
        user_id=user.id,
        q_no=1,
        stem="题干",
        student_ans="作答",
        is_correct=is_correct,
        kp_tags=kp_tags or [],
        status="done",
        superseded=superseded,
        created_at=created_at or datetime.now(timezone.utc),
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return attempt


def test_mastery_and_mistake_lifecycle(db):
    user = _user(db)
    wrong = _attempt(db, user, is_correct=False, kp_tags=["牛顿第二定律"])
    mastery.apply_attempt_to_mastery(db, wrong)
    db.commit()

    row = db.query(KpMastery).one()
    assert row.total == 1 and row.wrong == 1
    assert float(row.mastery) == 0.0
    mistake = db.query(Mistake).one()
    delta = _utc(mistake.next_review_at) - datetime.now(timezone.utc)
    assert timedelta(hours=23) <= delta <= timedelta(days=1, minutes=5)
    assert mistake.mastered is False and mistake.last_result == "wrong"

    # 第一次答对：total 增加，错题仍待复习
    first_good = _attempt(db, user, is_correct=True, kp_tags=["牛顿第二定律"])
    mastery.apply_attempt_to_mastery(db, first_good)
    db.commit()
    row = db.query(KpMastery).one()
    assert row.total == 2 and row.wrong == 1
    assert float(row.mastery) == 0.5
    mistake = db.query(Mistake).one()
    assert mistake.mastered is False and mistake.last_result == "good"

    # 连续第二次答对：标记掌握
    second_good = _attempt(db, user, is_correct=True, kp_tags=["牛顿第二定律"])
    mastery.apply_attempt_to_mastery(db, second_good)
    db.commit()
    row = db.query(KpMastery).one()
    assert row.total == 3 and row.wrong == 1
    assert round(float(row.mastery), 3) == 0.667
    assert db.query(Mistake).one().mastered is True


def test_multiple_kp_wrong_only_one_mistake(db):
    user = _user(db)
    attempt = _attempt(db, user, is_correct=False, kp_tags=["牛顿第二定律", "摩擦力"])
    mastery.apply_attempt_to_mastery(db, attempt)
    db.commit()
    assert db.query(KpMastery).count() == 2
    assert db.query(Mistake).count() == 1  # mistakes.attempt_id 唯一
    assert all(float(row.mastery) == 0.0 for row in db.query(KpMastery).all())


def test_weak_points_orders_enough_samples_first(db):
    user = _user(db)
    low = KnowledgePoint(name="样本少", subject="物理")
    high = KnowledgePoint(name="样本多", subject="物理")
    db.add_all([low, high])
    db.commit()
    db.add_all(
        [
            KpMastery(user_id=user.id, kp_id=low.id, total=1, wrong=1, mastery=0.0),
            KpMastery(user_id=user.id, kp_id=high.id, total=5, wrong=2, mastery=0.6),
        ]
    )
    db.commit()
    weak = mastery.weak_points(db, user.id, limit=3)
    assert [item["kp_name"] for item in weak] == ["样本多", "样本少"]
    assert weak[0]["sample_enough"] is True
    assert weak[1]["sample_enough"] is False


def test_review_schedule_levels_and_cap(db):
    user = _user(db)
    before = datetime.now(timezone.utc)
    for result, days in (("again", 1), ("hard", 2), ("good", 4), ("easy", 7)):
        attempt = _attempt(db, user, is_correct=False, kp_tags=["力学"])
        mistake = Mistake(
            user_id=user.id,
            attempt_id=attempt.id,
            kp_id=None,
            review_count=0,
            next_review_at=before,
            mastered=False,
            last_result="wrong",
        )
        db.add(mistake)
        db.commit()
        mastery.review_mistake(db, mistake, result)
        db.commit()
        # again 表示完全忘记：间隔回到 1 天并重置计数；其余等级计数递增
        assert mistake.review_count == (0 if result == "again" else 1)
        delta = _utc(mistake.next_review_at) - before
        assert abs(delta.total_seconds() - days * 86400) < 120

    # 复习次数递增且封顶 15 天
    attempt = _attempt(db, user, is_correct=False, kp_tags=["力学"])
    mistake = Mistake(
        user_id=user.id,
        attempt_id=attempt.id,
        review_count=20,
        next_review_at=before,
        mastered=False,
    )
    db.add(mistake)
    db.commit()
    mastery.review_mistake(db, mistake, "easy")
    db.commit()
    delta = _utc(mistake.next_review_at) - datetime.now(timezone.utc)
    assert timedelta(days=14) <= delta <= timedelta(days=15, minutes=5)

    # 连续 2 次 good 才 mastered
    mistake.last_result = "good"
    mistake.mastered = False
    mastery.review_mistake(db, mistake, "good")
    db.commit()
    assert mistake.mastered is True


def test_weekly_report_window_and_suggestion(db):
    user = _user(db)
    now = datetime.now(timezone.utc)
    _attempt(db, user, is_correct=True, kp_tags=["牛顿第二定律"], created_at=now)
    _attempt(db, user, is_correct=False, kp_tags=["牛顿第二定律"], created_at=now)
    _attempt(db, user, is_correct=True, kp_tags=["牛顿第二定律"], created_at=now - timedelta(days=30))
    _attempt(
        db,
        user,
        is_correct=True,
        kp_tags=["牛顿第二定律"],
        created_at=now,
        superseded=True,
    )

    report = weekly.build_weekly_report(db, user.id, week_start=now)
    assert report["student_id"] == user.id
    assert report["student_name"] == "小明"
    assert report["exercises"] == 3  # 旧作业不计入本窗口；superseded attempt 的作业仍计入
    assert report["attempts"] == 2  # superseded 不计入
    assert report["correct_rate"] == 0.5
    assert "本周数据较少" in report["suggestion"]
    assert isinstance(report["top_weak"], list)

    for _ in range(2):
        _attempt(db, user, is_correct=True, kp_tags=["牛顿第二定律"], created_at=now)
    report = weekly.build_weekly_report(db, user.id, week_start=now.date().isoformat())
    assert report["attempts"] == 4
    assert "本周数据较少" not in report["suggestion"]
    assert report["week_start"] == weekly._monday(now.date()).date().isoformat()


def test_weekly_report_without_student(db):
    report = weekly.build_weekly_report(db, 99999)
    assert report["student_name"] is None
    assert report["attempts"] == 0
    assert "数据较少" in report["suggestion"]
