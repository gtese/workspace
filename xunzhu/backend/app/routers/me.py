"""当前用户资料与孩子列表。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import client_ip, get_current_user
from app.errors import bad_request, forbidden
from app.models import Mistake, ParentStudent, User
from app.routers._common import child_payload
from app.schemas import MeOut, ProfilePatchIn, UserOut
from app.services import audit

router = APIRouter(prefix="/api", tags=["me"])


def _children(db: Session, current: User) -> list:
    if current.role != "parent":
        return []
    rows = (
        db.query(ParentStudent, User)
        .join(User, User.id == ParentStudent.student_id)
        .filter(ParentStudent.parent_id == current.id)
        .order_by(ParentStudent.is_primary.desc(), User.id)
        .all()
    )
    return [child_payload(student, bool(link.is_primary)) for link, student in rows]


def _unread_mistakes(db: Session, current: User) -> int:
    if current.role == "parent":
        child_ids = [
            row.student_id
            for row in db.query(ParentStudent.student_id).filter(ParentStudent.parent_id == current.id).all()
        ]
        if not child_ids:
            return 0
        return int(
            db.query(func.count(Mistake.id))
            .filter(Mistake.user_id.in_(child_ids), Mistake.mastered.is_(False))
            .scalar()
            or 0
        )
    if current.role != "student":
        return 0
    return int(
        db.query(func.count(Mistake.id))
        .filter(Mistake.user_id == current.id, Mistake.mastered.is_(False))
        .scalar()
        or 0
    )


def _me_payload(db: Session, current: User) -> MeOut:
    return MeOut(
        user=UserOut.model_validate(current),
        children=_children(db, current),
        unread_mistakes=_unread_mistakes(db, current),
    )


@router.get("/me", response_model=MeOut)
def get_me(current: User = Depends(get_current_user), db: Session = Depends(get_db)) -> MeOut:
    return _me_payload(db, current)


@router.patch("/me", response_model=MeOut)
def patch_me(
    payload: ProfilePatchIn,
    request: Request,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeOut:
    provided = payload.model_fields_set
    changed: dict = {}

    if "name" in provided and payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise bad_request("昵称不能为空", "invalid_name")
        current.name = name[:64]
        changed["name"] = current.name

    # grade/edition：非管理员只有当前为空时才能自设，之后由管理员维护。
    for field in ("grade", "edition"):
        if field not in provided:
            continue
        value = getattr(payload, field)
        if value is None:
            continue
        value = value.strip()
        if not value:
            raise bad_request("字段不能为空", "invalid_profile")
        old = getattr(current, field)
        if current.role != "admin" and old:
            raise forbidden("年级/教材版本已锁定，请联系管理员修改", "profile_locked")
        setattr(current, field, value)
        changed[field] = {"before": old, "after": value}

    if "relation" in provided and payload.relation is not None:
        relation = payload.relation.strip()
        if relation:
            current.relation = relation[:16]
            changed["relation"] = current.relation

    if changed:
        audit.record(
            db,
            current.id,
            "profile.update",
            target=str(current.id),
            detail={"changed": changed},
            ip=client_ip(request),
        )
        db.commit()
        db.refresh(current)
    return _me_payload(db, current)
