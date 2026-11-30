"""学情画像与错题复习调度。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import Attempt, KnowledgePoint, KpMastery, Mistake

# 复习档位 → 基础间隔（天）；review_count 递增，最多 15 天
REVIEW_INTERVALS = {"again": 1, "hard": 2, "good": 4, "easy": 7}
MAX_REVIEW_DAYS = 15
_WRONG_NEXT_DAYS = 1
_GOOD_NEXT_DAYS = 4
_MASTERED_GOOD_STREAK = 2


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clip_mastery(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 3)


def _get_or_create_kp(db: Session, name: str) -> KnowledgePoint:
    kp = (
        db.query(KnowledgePoint)
        .filter(KnowledgePoint.name == name)
        .order_by(KnowledgePoint.id)
        .first()
    )
    if kp is None:
        kp = KnowledgePoint(name=name)
        db.add(kp)
        db.flush()
    return kp


def _upsert_mastery(db: Session, user_id: int, kp_id: int, correct: bool | None) -> KpMastery:
    row = db.get(KpMastery, (user_id, kp_id))
    if row is None:
        row = KpMastery(user_id=user_id, kp_id=kp_id, total=0, wrong=0, mastery=0)
        db.add(row)
    row.total = int(row.total or 0) + 1
    if correct is False:
        row.wrong = int(row.wrong or 0) + 1
    row.mastery = _clip_mastery(1.0 - (int(row.wrong or 0) / max(1, int(row.total or 0))))
    db.flush()
    return row


def _find_open_mistake(db: Session, user_id: int, kp_id: int) -> Mistake | None:
    return (
        db.query(Mistake)
        .filter(Mistake.user_id == user_id, Mistake.kp_id == kp_id, Mistake.mastered.is_(False))
        .order_by(Mistake.id.desc())
        .first()
    )


def _record_wrong(db: Session, attempt: Attempt, kp_id: int) -> Mistake:
    mistake = _find_open_mistake(db, attempt.user_id, kp_id)
    next_review = _now() + timedelta(days=_WRONG_NEXT_DAYS)
    if mistake is None:
        mistake = Mistake(
            user_id=attempt.user_id,
            attempt_id=attempt.id,
            kp_id=kp_id,
            review_count=0,
            next_review_at=next_review,
            mastered=False,
            last_result="wrong",
        )
        db.add(mistake)
    else:
        mistake.attempt_id = attempt.id
        mistake.next_review_at = next_review
        mistake.mastered = False
        mistake.last_result = "wrong"
    db.flush()
    return mistake


def _record_correct(db: Session, attempt: Attempt, kp_id: int) -> None:
    """答对：保留错题待复习；连续 2 次 good 才标记 mastered。"""
    mistakes = (
        db.query(Mistake)
        .filter(Mistake.user_id == attempt.user_id, Mistake.kp_id == kp_id)
        .order_by(Mistake.id.desc())
        .all()
    )
    if not mistakes:
        return
    mistake = mistakes[0]
    # 本轮正确算一次 good；与上一次 good 连成 2 连才 mastery
    streak = 2 if mistake.last_result == "good" else 1
    mistake.last_result = "good"
    if streak >= _MASTERED_GOOD_STREAK:
        mistake.mastered = True
        mistake.next_review_at = _now() + timedelta(days=MAX_REVIEW_DAYS)
    else:
        mistake.mastered = False
        mistake.next_review_at = _now() + timedelta(days=_GOOD_NEXT_DAYS)
    db.flush()


def apply_attempt_to_mastery(db: Session, attempt) -> None:
    """把一次作答结果写入错题本与知识点掌握度。"""
    if attempt is None:
        return
    if getattr(attempt, "id", None) is None:
        db.flush()  # 保证 mistakes.attempt_id 有值
    tags = list(getattr(attempt, "kp_tags", None) or [])
    if not tags:
        # 没有知识点标签时仍记录错题（kp 为空），避免错题本漏题
        if attempt.is_correct is False:
            existing = (
                db.query(Mistake)
                .filter(Mistake.user_id == attempt.user_id, Mistake.attempt_id == attempt.id)
                .one_or_none()
            )
            if existing is None:
                db.add(
                    Mistake(
                        user_id=attempt.user_id,
                        attempt_id=attempt.id,
                        kp_id=None,
                        next_review_at=_now() + timedelta(days=_WRONG_NEXT_DAYS),
                        mastered=False,
                        last_result="wrong",
                    )
                )
                db.flush()
        return

    first_kp_id: int | None = None
    for tag in tags:
        name = str(tag).strip()
        if not name:
            continue
        kp = _get_or_create_kp(db, name)
        if first_kp_id is None:
            first_kp_id = kp.id
        _upsert_mastery(db, attempt.user_id, kp.id, attempt.is_correct)
        if attempt.is_correct is False:
            # mistakes.attempt_id 唯一：一次作答只落一条错题，其余知识点只更新掌握度
            if kp.id == first_kp_id:
                _record_wrong(db, attempt, kp.id)
        elif attempt.is_correct is True:
            _record_correct(db, attempt, kp.id)


def review_mistake(db: Session, mistake: Mistake, result: str) -> Mistake:
    """按 again/hard/good/easy 更新下次复习时间；good 连续 2 次标记已掌握。"""
    if result not in REVIEW_INTERVALS:
        raise ValueError(f"无效的复习结果: {result}")
    if result == "again":
        # 完全忘记：回到 1 天档并重置计数
        mistake.review_count = 0
        days = REVIEW_INTERVALS["again"]
    else:
        base = REVIEW_INTERVALS[result]
        days = min(MAX_REVIEW_DAYS, base + int(mistake.review_count or 0))
        mistake.review_count = int(mistake.review_count or 0) + 1
    mistake.next_review_at = _now() + timedelta(days=days)
    if result == "good" and mistake.last_result == "good":
        mistake.mastered = True
    elif result in ("again", "hard"):
        mistake.mastered = False
    mistake.last_result = result
    db.flush()
    return mistake


def weak_points(db: Session, user_id: int, limit: int = 3) -> list[dict]:
    """返回掌握度最低的知识点（样本不足的排在最后并标注）。"""
    rows = (
        db.query(KpMastery, KnowledgePoint)
        .join(KnowledgePoint, KnowledgePoint.id == KpMastery.kp_id)
        .filter(KpMastery.user_id == user_id, KpMastery.total >= 1)
        .all()
    )
    items: list[dict] = []
    for mastery, kp in rows:
        total = int(mastery.total or 0)
        wrong = int(mastery.wrong or 0)
        value = float(mastery.mastery or 0)
        items.append(
            {
                "kp_id": kp.id,
                "kp_name": kp.name,
                "total": total,
                "wrong": wrong,
                "mastery": _clip_mastery(value),
                "sample_enough": total >= 3,
            }
        )
    items.sort(key=lambda item: (not item["sample_enough"], item["mastery"], -item["total"], item["kp_id"]))
    return items[: max(0, limit)]
