"""FastAPI 依赖：身份、角色、家长关系校验、教材范围。"""
from __future__ import annotations

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import forbidden, not_found, unauthorized
from app.models import ParentStudent, Textbook, User
from app.security import decode_access_token


def client_ip(request: Request) -> str | None:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()[:64]
    return request.client.host if request.client else None


def get_current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized()
    token = authorization.split(" ", 1)[1].strip()
    payload = decode_access_token(token)
    try:
        user_id = int(payload.get("sub", ""))
    except (TypeError, ValueError) as exc:
        raise unauthorized("无效的登录凭证", "token_invalid") from exc
    user = db.get(User, user_id)
    if user is None or user.status != "active":
        raise unauthorized("账号不可用", "user_disabled")
    return user


def get_optional_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User | None:
    """用于签名文件出口：有 Bearer 则解析，无则返回 None（回退到 URL 签名）。"""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_access_token(token)
        user_id = int(payload.get("sub", ""))
    except Exception:
        return None
    user = db.get(User, user_id)
    if user is None or user.status != "active":
        return None
    return user


def require_roles(*roles: str):
    def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise forbidden("需要更高权限")
        return user

    return _dep


def get_student_or_404(db: Session, student_id: int) -> User:
    student = db.get(User, student_id)
    if student is None or student.role != "student":
        raise not_found("学生不存在")
    return student


def ensure_access_to_student(db: Session, current: User, student_id: int) -> User:
    """学生看自己 / 家长看已绑定孩子 / 管理员看任意学生。越权一律 404，避免枚举。"""
    student = get_student_or_404(db, student_id)
    if current.role == "admin":
        return student
    if current.role == "student" and current.id == student_id:
        return student
    if current.role == "parent":
        link = (
            db.query(ParentStudent)
            .filter(ParentStudent.parent_id == current.id, ParentStudent.student_id == student_id)
            .one_or_none()
        )
        if link is not None:
            return student
    raise not_found("学生不存在")


def scope_textbooks(db: Session, student: User) -> list[Textbook]:
    """检索范围：同一学生年级 + 教材版本 + 启用状态的教材。"""
    if not student.grade:
        return []
    q = db.query(Textbook).filter(
        Textbook.grade == student.grade,
        Textbook.is_active.is_(True),
        Textbook.status == "ready",
    )
    if student.edition:
        q = q.filter(Textbook.edition == student.edition)
    return q.all()


def scope_textbook_ids(db: Session, student: User) -> list[int]:
    return [t.id for t in scope_textbooks(db, student)]
