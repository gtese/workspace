"""学情概览与知识点掌握度。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Attempt, Exercise, Mistake, User
from app.routers._common import mastery_payload
from app.schemas import MasteryOut, OverviewOut

router = APIRouter(prefix="/api/stats", tags=["stats"])


def _streak_days(db: Session, user_id: int) -> int:
    rows = db.query(Attempt.created_at).filter(Attempt.user_id == user_id).all()
    dates = sorted({row[0].date() for row in rows if row[0] is not None}, reverse=True)
    if not dates:
        return 0
    today = datetime.now(timezone.utc).date()
    cursor = today
    if dates[0] != today:
        if dates[0] == today - timedelta(days=1):
            cursor = dates[0]
        else:
            return 0
    streak = 0
    for value in dates:
        if value == cursor:
            streak += 1
            cursor -= timedelta(days=1)
        elif value < cursor:
            break
    return streak


@router.get("/overview", response_model=OverviewOut)
def overview(
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OverviewOut:
    exercises = (
        db.query(func.count(Exercise.id)).filter(Exercise.user_id == current.id).scalar() or 0
    )
    attempts = db.query(func.count(Attempt.id)).filter(Attempt.user_id == current.id).scalar() or 0
    graded = (
        db.query(func.count(Attempt.id))
        .filter(Attempt.user_id == current.id, Attempt.is_correct.is_not(None))
        .scalar()
        or 0
    )
    correct = (
        db.query(func.count(Attempt.id))
        .filter(Attempt.user_id == current.id, Attempt.is_correct.is_(True))
        .scalar()
        or 0
    )
    mistakes_open = (
        db.query(func.count(Mistake.id))
        .filter(Mistake.user_id == current.id, Mistake.mastered.is_(False))
        .scalar()
        or 0
    )
    return OverviewOut(
        exercises=int(exercises),
        attempts=int(attempts),
        correct_rate=round(correct / graded, 4) if graded else 0.0,
        mistakes_open=int(mistakes_open),
        streak_days=_streak_days(db, current.id),
    )


@router.get("/mastery", response_model=MasteryOut)
def mastery(
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MasteryOut:
    return mastery_payload(db, current.id)
