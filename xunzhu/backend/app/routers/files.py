"""鉴权文件出口：短签名 URL（可给 <img> 用）+ Bearer 会话双通道。

- 带 Bearer：签名必须绑定当前用户，并校验对象归属（教材仅管理员、作业图/语音按学生关系）。
- 不带 Bearer：必须提供签名里的 uid，签名通过后仍按该 uid 校验对象归属（5 分钟有效）。
"""
from __future__ import annotations

import mimetypes

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import ensure_access_to_student, get_optional_user
from app.errors import AppError, forbidden, not_found
from app.models import Attempt, Textbook, User
from app.security import verify_file_sig
from app.storage import get_storage, validate_key

router = APIRouter(prefix="/api/files", tags=["files"])


def _owner_candidates(db: Session, key: str) -> list[int]:
    """兼容旧的无 uid 签名 URL：从对象本身推断可能的签名主体。"""
    candidates: list[int] = []
    if key.startswith("exercises/"):
        segments = key.split("/")
        if len(segments) > 1 and segments[1].isdigit():
            candidates.append(int(segments[1]))
    attempt = db.query(Attempt).filter(Attempt.audio_key == key).one_or_none()
    if attempt is not None:
        candidates.append(attempt.user_id)
    textbook = db.query(Textbook).filter(Textbook.file_key == key).one_or_none()
    if textbook is not None and textbook.created_by:
        candidates.append(textbook.created_by)
    return list(dict.fromkeys(candidates))


def _resolve_viewer(
    db: Session,
    key: str,
    exp: int,
    sig: str,
    uid: int | None,
    current: User | None,
) -> User:
    """用签名反推出这条链接签发给谁；随后以该身份做对象归属校验。"""
    if current is not None:
        candidates = [current.id]
    elif uid is not None:
        candidates = [uid]
    else:
        # 兼容历史上未带 uid 的签名 URL；有显式身份时不做回退，避免越权。
        candidates = _owner_candidates(db, key)
    for candidate in candidates:
        if not verify_file_sig(key, candidate, exp, sig):
            continue
        user = db.get(User, candidate)
        if user is None or user.status != "active":
            raise forbidden("文件链接无效或已过期", "invalid_signature")
        return user
    raise forbidden("文件链接无效或已过期", "invalid_signature")


def _ensure_object_access(db: Session, current: User, key: str) -> None:
    """教材文件仅管理员；作业图/语音按学生归属（本人/绑定家长/管理员）。"""
    if current.role == "admin":
        return
    if key.startswith("textbooks/"):
        raise forbidden("仅管理员可访问教材文件", "forbidden")
    if key.startswith("exercises/"):
        segments = key.split("/")
        owner = segments[1] if len(segments) > 1 else ""
        if not owner.isdigit():
            raise not_found("文件不存在")
        ensure_access_to_student(db, current, int(owner))
        return
    # 语音等对象：用业务表的对象 key 反查归属。
    attempt = db.query(Attempt).filter(Attempt.audio_key == key).one_or_none()
    if attempt is not None:
        ensure_access_to_student(db, current, attempt.user_id)
        return
    textbook = db.query(Textbook).filter(Textbook.file_key == key).one_or_none()
    if textbook is not None:
        raise forbidden("仅管理员可访问教材文件", "forbidden")
    raise not_found("文件不存在")


@router.get("/{key:path}")
def get_file(
    key: str,
    exp: int = Query(...),
    sig: str = Query(...),
    uid: int | None = Query(default=None, ge=1),
    download: int = Query(default=0, ge=0, le=1),
    current: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    try:
        clean_key = validate_key(key)
    except AppError:
        raise
    viewer = _resolve_viewer(db, clean_key, exp, sig, uid, current)
    _ensure_object_access(db, viewer, clean_key)

    path = get_storage().path(clean_key)
    if not path.is_file():
        raise not_found("文件不存在")
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    disposition = "attachment" if download else "inline"
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'{disposition}; filename="{path.name}"',
            "Cache-Control": "private, max-age=60",
        },
    )
