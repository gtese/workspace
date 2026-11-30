"""错题本与复习调度。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import client_ip, get_current_user
from app.errors import not_found
from app.models import Attempt, KnowledgePoint, Mistake, User
from app.routers._common import mistake_payload
from app.schemas import MistakeOut, ReviewIn
from app.security import now_utc
from app.services import audit, mastery

router = APIRouter(prefix="/api/mistakes", tags=["mistakes"])

# 复习间隔（天）：again 重置，hard/good/easy 递进；第 5 次起进入 15 天档。
_BASE_INTERVALS = {"again": 1, "hard": 2, "good": 4, "easy": 7}
_LONG_INTERVAL = 15


def _rows(db: Session, user_id: int, mastered: bool | None, kp_id: int | None):
    query = (
        db.query(Mistake, Attempt, KnowledgePoint)
        .join(Attempt, Attempt.id == Mistake.attempt_id)
        .outerjoin(KnowledgePoint, KnowledgePoint.id == Mistake.kp_id)
        .filter(Mistake.user_id == user_id)
    )
    if mastered is not None:
        query = query.filter(Mistake.mastered.is_(mastered))
    if kp_id is not None:
        query = query.filter(Mistake.kp_id == kp_id)
    return query


def _payloads(rows) -> list[MistakeOut]:
    return [
        mistake_payload(mistake, attempt, kp.name if kp is not None else None)
        for mistake, attempt, kp in rows
    ]


@router.get("", response_model=list[MistakeOut])
def list_mistakes(
    mastered: bool | None = Query(default=None),
    kp_id: int | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MistakeOut]:
    rows = (
        _rows(db, current.id, mastered, kp_id)
        .order_by(Mistake.next_review_at.asc(), Mistake.id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return _payloads(rows)


@router.get("/review-plan", response_model=list[MistakeOut])
def review_plan(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MistakeOut]:
    rows = (
        _rows(db, current.id, False, None)
        .filter(Mistake.next_review_at <= now_utc())
        .order_by(Mistake.next_review_at.asc(), Mistake.id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return _payloads(rows)


@router.post("/{mistake_id}/review", response_model=MistakeOut)
def review_mistake(
    mistake_id: int,
    payload: ReviewIn,
    request: Request,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MistakeOut:
    mistake = db.get(Mistake, mistake_id)
    if mistake is None or mistake.user_id != current.id:
        raise not_found("错题不存在")
    attempt = db.get(Attempt, mistake.attempt_id)
    kp = db.get(KnowledgePoint, mistake.kp_id) if mistake.kp_id else None

    mastery.review_mistake(db, mistake, payload.result)
    audit.record(
        db,
        current.id,
        "mistake.review",
        target=str(mistake.id),
        detail={"result": payload.result, "review_count": mistake.review_count},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(mistake)
    return mistake_payload(mistake, attempt, kp.name if kp is not None else None)
