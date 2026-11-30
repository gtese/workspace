"""家长端：绑定、孩子列表与只读学情。"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import client_ip, ensure_access_to_student, get_current_user, require_roles
from app.errors import bad_request, conflict, forbidden, not_found
from app.models import (
    Attempt,
    Exercise,
    InviteCode,
    KnowledgePoint,
    Mistake,
    ParentStudent,
    User,
)
from app.routers._common import (
    attempt_payload,
    child_payload,
    exercise_detail,
    mastery_payload,
    mistake_payload,
)
from app.schemas import BindIn, ChildOut, ExerciseDetail, MasteryOut, MistakeOut, WeeklyReportOut
from app.security import invite_code_hmac, now_utc
from app.services import audit
from app.services.weekly import build_weekly_report

router = APIRouter(prefix="/api/parent", tags=["parent"])


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _parent_or_admin(current: User = Depends(get_current_user)) -> User:
    """孩子数据只读接口：家长走绑定关系，管理员按角色矩阵可看全部。"""
    if current.role not in {"parent", "admin"}:
        raise forbidden("需要家长或管理员权限", "forbidden")
    return current


def _link(db: Session, parent_id: int, student_id: int) -> ParentStudent | None:
    return (
        db.query(ParentStudent)
        .filter(ParentStudent.parent_id == parent_id, ParentStudent.student_id == student_id)
        .one_or_none()
    )


@router.post("/bind", response_model=ChildOut)
def bind(
    payload: BindIn,
    request: Request,
    current: User = Depends(require_roles("parent")),
    db: Session = Depends(get_db),
) -> ChildOut:
    invite = (
        db.query(InviteCode)
        .filter(InviteCode.code_hmac == invite_code_hmac(payload.code))
        .one_or_none()
    )
    if invite is None:
        raise not_found("邀请码无效")
    if invite.used_at is not None:
        raise bad_request("邀请码已被使用", "invite_used")
    if _aware(invite.expires_at) < now_utc():
        raise bad_request("邀请码已过期", "invite_expired")
    student = db.get(User, invite.student_id)
    if student is None or student.role != "student":
        raise not_found("学生不存在")
    if _link(db, current.id, student.id) is not None:
        raise conflict("已绑定该学生", "already_bound")

    existing = db.query(ParentStudent).filter(ParentStudent.parent_id == current.id).count()
    link = ParentStudent(parent_id=current.id, student_id=student.id, is_primary=existing == 0)
    invite.used_at = now_utc()
    invite.used_by = current.id
    db.add(link)
    db.flush()
    audit.record(
        db,
        current.id,
        "parent.bind",
        target=str(student.id),
        detail={"invite_id": invite.id, "student_id": student.id},
        ip=client_ip(request),
    )
    db.commit()
    return child_payload(student, bool(link.is_primary))


@router.get("/children", response_model=list[ChildOut])
def list_children(
    current: User = Depends(require_roles("parent")),
    db: Session = Depends(get_db),
) -> list[ChildOut]:
    rows = (
        db.query(ParentStudent, User)
        .join(User, User.id == ParentStudent.student_id)
        .filter(ParentStudent.parent_id == current.id)
        .order_by(ParentStudent.is_primary.desc(), User.id)
        .all()
    )
    return [child_payload(student, bool(link.is_primary)) for link, student in rows]


@router.get("/children/{student_id}", response_model=ChildOut)
def get_child(
    student_id: int,
    current: User = Depends(_parent_or_admin),
    db: Session = Depends(get_db),
) -> ChildOut:
    student = ensure_access_to_student(db, current, student_id)
    link = _link(db, current.id, student_id)
    return child_payload(student, bool(link.is_primary) if link else False)


@router.get("/children/{student_id}/exercises", response_model=list[ExerciseDetail])
def child_exercises(
    student_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: User = Depends(_parent_or_admin),
    db: Session = Depends(get_db),
) -> list[ExerciseDetail]:
    ensure_access_to_student(db, current, student_id)
    rows = (
        db.query(Exercise)
        .filter(Exercise.user_id == student_id)
        .order_by(Exercise.created_at.desc(), Exercise.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [exercise_detail(db, row, current.id) for row in rows]


@router.get("/children/{student_id}/attempts/{attempt_id}")
def child_attempt(
    student_id: int,
    attempt_id: int,
    current: User = Depends(_parent_or_admin),
    db: Session = Depends(get_db),
) -> dict:
    ensure_access_to_student(db, current, student_id)
    attempt = db.get(Attempt, attempt_id)
    if attempt is None:
        raise not_found("讲解不存在")
    exercise = db.get(Exercise, attempt.exercise_id)
    if exercise is None or exercise.user_id != student_id:
        raise not_found("讲解不存在")
    return attempt_payload(attempt, current.id)


@router.get("/children/{student_id}/mistakes", response_model=list[MistakeOut])
def child_mistakes(
    student_id: int,
    mastered: bool | None = Query(default=None),
    kp_id: int | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: User = Depends(_parent_or_admin),
    db: Session = Depends(get_db),
) -> list[MistakeOut]:
    ensure_access_to_student(db, current, student_id)
    query = (
        db.query(Mistake, Attempt, KnowledgePoint)
        .join(Attempt, Attempt.id == Mistake.attempt_id)
        .outerjoin(KnowledgePoint, KnowledgePoint.id == Mistake.kp_id)
        .filter(Mistake.user_id == student_id)
    )
    if mastered is not None:
        query = query.filter(Mistake.mastered.is_(mastered))
    if kp_id is not None:
        query = query.filter(Mistake.kp_id == kp_id)
    rows = (
        query.order_by(Mistake.next_review_at.asc(), Mistake.id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [
        mistake_payload(mistake, attempt, kp.name if kp is not None else None)
        for mistake, attempt, kp in rows
    ]


@router.get("/children/{student_id}/mastery", response_model=MasteryOut)
def child_mastery(
    student_id: int,
    current: User = Depends(_parent_or_admin),
    db: Session = Depends(get_db),
) -> MasteryOut:
    ensure_access_to_student(db, current, student_id)
    return mastery_payload(db, student_id)


@router.get("/children/{student_id}/weekly-report", response_model=WeeklyReportOut)
def child_weekly_report(
    student_id: int,
    week_start: date | None = Query(default=None),
    offset: int = Query(default=0, ge=-4, le=0),
    current: User = Depends(_parent_or_admin),
    db: Session = Depends(get_db),
) -> WeeklyReportOut:
    student = ensure_access_to_student(db, current, student_id)
    if week_start is None:
        today = datetime.now(timezone.utc).date()
        week_start = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
    report = dict(build_weekly_report(db, student.id, week_start) or {})
    report.setdefault("student_id", student.id)
    report.setdefault("student_name", student.name)
    report["week_start"] = str(report.get("week_start") or week_start.isoformat())
    return WeeklyReportOut(**report)
