"""家长周报：按周聚合做题数、正确率、薄弱知识点与一句建议。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import Attempt, Exercise, User
from app.services.mastery import weak_points

WEEK_DAYS = 7
_LOW_SAMPLE = 3


def _as_week_start(value) -> datetime:
    """把 date/datetime/ISO 字符串规整为周一 00:00（UTC）。"""
    if value is None:
        today = datetime.now(timezone.utc).date()
        return _monday(today)
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        moment = datetime.combine(value, time.min)
    else:
        raw = str(value).strip()
        try:
            moment = datetime.fromisoformat(raw)
        except ValueError:
            today = datetime.now(timezone.utc).date()
            return _monday(today)
    monday = _monday(moment.date())
    return monday


def _monday(day: date) -> datetime:
    start = day - timedelta(days=day.weekday())
    return datetime.combine(start, time.min, tzinfo=timezone.utc)


def build_weekly_report(db: Session, student_id: int, week_start=None) -> dict:
    """返回 WeeklyReportOut 兼容 dict；样本不足时 suggestion 说明数据太少。"""
    start = _as_week_start(week_start)
    end = start + timedelta(days=WEEK_DAYS)

    student = db.get(User, student_id)
    student_name = student.name if student is not None else None

    exercises = (
        db.query(func.count(Exercise.id))
        .filter(
            Exercise.user_id == student_id,
            Exercise.created_at >= start,
            Exercise.created_at < end,
        )
        .scalar()
        or 0
    )
    attempts = (
        db.query(func.count(Attempt.id))
        .filter(
            Attempt.user_id == student_id,
            Attempt.superseded.is_(False),
            Attempt.created_at >= start,
            Attempt.created_at < end,
        )
        .scalar()
        or 0
    )
    judged = (
        db.query(func.count(Attempt.id))
        .filter(
            Attempt.user_id == student_id,
            Attempt.superseded.is_(False),
            Attempt.is_correct.isnot(None),
            Attempt.created_at >= start,
            Attempt.created_at < end,
        )
        .scalar()
        or 0
    )
    correct = (
        db.query(func.count(Attempt.id))
        .filter(
            Attempt.user_id == student_id,
            Attempt.superseded.is_(False),
            Attempt.is_correct.is_(True),
            Attempt.created_at >= start,
            Attempt.created_at < end,
        )
        .scalar()
        or 0
    )
    correct_rate = round(float(correct) / judged, 3) if judged else 0.0

    top_weak = weak_points(db, student_id, limit=3)
    low_sample = judged < _LOW_SAMPLE or attempts < _LOW_SAMPLE
    if low_sample:
        suggestion = "本周数据较少，建议先完成并确认几份作业，再一起看薄弱点。"
    elif top_weak:
        names = "、".join(item["kp_name"] for item in top_weak if item.get("sample_enough")) or top_weak[0][
            "kp_name"
        ]
        suggestion = f"本周正确率 {correct_rate:.0%}，建议重点复习「{names}」，并重做对应错题。"
    else:
        suggestion = "本周表现稳定，建议保持练习节奏，并按时完成错题复习。"

    return {
        "student_id": student_id,
        "student_name": student_name,
        "week_start": start.date().isoformat(),
        "exercises": int(exercises),
        "attempts": int(attempts),
        "correct_rate": correct_rate,
        "top_weak": top_weak,
        "suggestion": suggestion,
    }
