"""邀请码：学生为自己生成，管理员可指定学生；明文只返回一次。"""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.deps import client_ip, get_current_user, get_student_or_404
from app.errors import bad_request, forbidden
from app.models import InviteCode, User
from app.schemas import InviteOut
from app.security import invite_code_hmac, new_invite_code, now_utc
from app.services import audit

router = APIRouter(prefix="/api", tags=["invites"])



class InviteCreateIn(BaseModel):
    student_id: int | None = None


class InviteMetaOut(BaseModel):
    id: int
    student_id: int
    code: str | None = None
    expires_at: datetime
    used_at: datetime | None = None
    used_by: int | None = None
    created_at: datetime | None = None


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=now_utc().tzinfo)


def _meta(invite: InviteCode) -> InviteMetaOut:
    return InviteMetaOut(
        id=invite.id,
        student_id=invite.student_id,
        code=None,
        expires_at=invite.expires_at,
        used_at=invite.used_at,
        used_by=invite.used_by,
        created_at=invite.created_at,
    )


@router.post("/invites", response_model=InviteOut, status_code=201)
def create_invite(
    request: Request,
    payload: InviteCreateIn | None = None,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InviteOut:
    student_id = payload.student_id if payload is not None else None
    if current.role == "student":
        if student_id is not None and student_id != current.id:
            raise forbidden("只能为自己生成邀请码", "forbidden")
        student = current
    elif current.role == "admin":
        if student_id is None:
            raise bad_request("请指定学生", "invalid_student")
        student = get_student_or_404(db, student_id)
    else:
        raise forbidden("当前角色不能生成邀请码", "forbidden")

    expires_at = now_utc() + timedelta(hours=settings.invite_ttl_hours)
    code = ""
    invite: InviteCode | None = None
    for _ in range(5):
        code = new_invite_code()
        code_hmac = invite_code_hmac(code)
        if db.query(InviteCode.id).filter(InviteCode.code_hmac == code_hmac).first() is None:
            invite = InviteCode(
                student_id=student.id,
                code_hmac=code_hmac,
                created_by=current.id,
                expires_at=expires_at,
            )
            db.add(invite)
            break
    if invite is None:  # pragma: no cover - 8 位码碰撞概率极低
        raise bad_request("邀请码生成失败，请重试", "invite_generate_failed")
    db.flush()
    audit.record(
        db,
        current.id,
        "invite.create",
        target=str(invite.id),
        detail={"student_id": student.id},
        ip=client_ip(request),
    )
    db.commit()
    # 明文只在这里返回一次，数据库只存 HMAC。
    return InviteOut(code=code, expires_at=expires_at)


@router.get("/invites", response_model=list[InviteMetaOut])
def list_invites(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[InviteMetaOut]:
    if current.role == "admin":
        rows = (
            db.query(InviteCode)
            .order_by(InviteCode.created_at.desc(), InviteCode.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return [_meta(row) for row in rows]
    if current.role != "student":
        raise forbidden("当前角色不能查看邀请码", "forbidden")
    # 明文不可恢复，这里只返回本人未过期且未使用的记录元数据。
    rows = (
        db.query(InviteCode)
        .filter(
            InviteCode.student_id == current.id,
            InviteCode.used_at.is_(None),
        )
        .order_by(InviteCode.created_at.desc(), InviteCode.id.desc())
        .all()
    )
    rows = [row for row in rows if _aware(row.expires_at) >= now_utc()]
    return [_meta(row) for row in rows[offset : offset + limit]]
