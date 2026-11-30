"""讲解详情与 TTS 语音。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import client_ip, ensure_access_to_student, get_current_user
from app.errors import not_found
from app.models import Attempt, User
from app.routers._common import attempt_payload, signed_url
from app.services import audit, usage
from app.services.tts import spoken_text, synthesize_tts

router = APIRouter(prefix="/api/attempts", tags=["attempts"])


def _visible_attempt(db: Session, current: User, attempt_id: int) -> Attempt:
    attempt = db.get(Attempt, attempt_id)
    if attempt is None:
        raise not_found("讲解不存在")
    ensure_access_to_student(db, current, attempt.user_id)
    return attempt


@router.get("/{attempt_id}")
def get_attempt(
    attempt_id: int,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    attempt = _visible_attempt(db, current, attempt_id)
    return attempt_payload(attempt, current.id)


@router.post("/{attempt_id}/tts")
def attempt_tts(
    attempt_id: int,
    request: Request,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    attempt = _visible_attempt(db, current, attempt_id)
    usage.assert_budget(db)
    usage.check_rate_limit(db, current.id, "tts")

    text = attempt.audio_text or ""
    if not text:
        text = spoken_text(attempt.analysis_md or "")
        attempt.audio_text = text or None
    key = synthesize_tts(db, attempt, current.id)
    if key:
        attempt.audio_key = key
    audit.record(
        db,
        current.id,
        "attempt.tts",
        target=str(attempt.id),
        detail={"cached": bool(key)},
        ip=client_ip(request),
    )
    db.commit()
    return {
        "audio_url": signed_url(key, current.id) if key else None,
        "text": text,
    }
