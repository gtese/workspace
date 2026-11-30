"""路由层共享工具：SSE 编码、输出序列化与只读聚合。

这里只放“把数据库对象转成契约响应”的薄逻辑，业务规则仍由 services/ 负责。
"""
from __future__ import annotations

import json

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import (
    Attempt,
    DocChunk,
    Exercise,
    KnowledgePoint,
    KpMastery,
    Mistake,
    Textbook,
    TextbookPage,
    User,
)
from app.schemas import (
    AttemptOut,
    ChildOut,
    ExerciseDetail,
    MasteryItem,
    MasteryOut,
    MistakeOut,
    TextbookDetail,
)
from app.security import signed_file_url

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def sse(event: str, data: dict) -> str:
    """SSE 单条事件；统一 UTF-8 中文与 datetime 序列化。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def signed_url(key: str, user_id: int) -> str:
    """签名 URL（security 已把 uid 写入查询串，可给 <img> 免登录使用）。"""
    return signed_file_url(key, user_id)


def child_payload(user: User, is_primary: bool = False) -> ChildOut:
    return ChildOut(
        id=user.id,
        name=user.name,
        grade=user.grade,
        edition=user.edition,
        is_primary=is_primary,
    )


def attempt_payload(attempt: Attempt, viewer_id: int) -> dict:
    """讲解详情：在 AttemptOut 之上附带当前访问者的签名音频 URL。"""
    data = AttemptOut.model_validate(attempt).model_dump(mode="json")
    data["audio_url"] = signed_url(attempt.audio_key, viewer_id) if attempt.audio_key else None
    return data


def exercise_detail(db: Session, exercise: Exercise, viewer_id: int) -> ExerciseDetail:
    detail = ExerciseDetail.model_validate(exercise)
    detail.image_urls = [signed_url(key, viewer_id) for key in (exercise.image_keys or [])]
    attempts = (
        db.query(Attempt)
        .filter(Attempt.exercise_id == exercise.id, Attempt.superseded.is_(False))
        .order_by(Attempt.q_no, Attempt.id)
        .all()
    )
    detail.attempts = [AttemptOut.model_validate(a) for a in attempts]
    return detail


def textbook_detail(db: Session, textbook: Textbook) -> TextbookDetail:
    pages_total = (
        db.query(func.count(TextbookPage.id)).filter(TextbookPage.textbook_id == textbook.id).scalar() or 0
    )
    pages_done = (
        db.query(func.count(TextbookPage.id))
        .filter(TextbookPage.textbook_id == textbook.id, TextbookPage.status == "done")
        .scalar()
        or 0
    )
    chunks = db.query(func.count(DocChunk.id)).filter(DocChunk.textbook_id == textbook.id).scalar() or 0
    detail = TextbookDetail.model_validate(textbook)
    detail.pages_total = int(pages_total)
    detail.pages_done = int(pages_done)
    detail.chunks = int(chunks)
    return detail


def mistake_payload(
    mistake: Mistake,
    attempt: Attempt | None = None,
    kp_name: str | None = None,
) -> MistakeOut:
    return MistakeOut(
        id=mistake.id,
        attempt_id=mistake.attempt_id,
        kp_id=mistake.kp_id,
        kp_name=kp_name,
        review_count=mistake.review_count,
        next_review_at=mistake.next_review_at,
        mastered=mistake.mastered,
        stem=attempt.stem if attempt is not None else None,
        q_no=attempt.q_no if attempt is not None else None,
    )


def mastery_payload(db: Session, user_id: int) -> MasteryOut:
    """知识点掌握度列表 + 薄弱 Top3（薄弱项优先取 services.mastery）。"""
    rows = (
        db.query(KpMastery, KnowledgePoint)
        .join(KnowledgePoint, KnowledgePoint.id == KpMastery.kp_id)
        .filter(KpMastery.user_id == user_id)
        .all()
    )
    items = [
        MasteryItem(
            kp_id=kp.id,
            kp_name=kp.name,
            total=int(row.total or 0),
            wrong=int(row.wrong or 0),
            mastery=float(row.mastery or 0),
            sample_enough=int(row.total or 0) >= 3,
        )
        for row, kp in rows
    ]
    items.sort(key=lambda item: (item.mastery, -item.total))

    weak: list[MasteryItem] = []
    try:
        from app.services.mastery import weak_points

        raw_weak = weak_points(db, user_id, 3)
    except NotImplementedError:
        # 服务层尚未实现时的安全降级：仅按已落库的掌握度排序，不做模型推理。
        raw_weak = None
    if raw_weak is None:
        weak = list(items[:3])
    else:
        for row in (raw_weak or [])[:3]:
            weak.append(
                MasteryItem(
                    kp_id=int(row.get("kp_id") or 0),
                    kp_name=str(row.get("kp_name") or ""),
                    total=int(row.get("total") or 0),
                    wrong=int(row.get("wrong") or 0),
                    mastery=float(row.get("mastery") or 0),
                    sample_enough=bool(row.get("sample_enough", True)),
                )
            )
    return MasteryOut(items=items, weak=weak)
