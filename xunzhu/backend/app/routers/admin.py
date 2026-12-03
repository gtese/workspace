"""管理端：用户管理、全局统计、用量与审计。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import client_ip, require_roles
from app.errors import bad_request, conflict, not_found
from app.models import (
    Attempt,
    AuditLog,
    Exercise,
    Job,
    Textbook,
    UsageLog,
    User,
)
from app.schemas import (
    AdminPasswordResetIn,
    AdminStatsOut,
    AdminUserCreateIn,
    AdminUserOut,
    AdminUserPatchIn,
    AuditOut,
    UsageDay,
)
from app.security import hash_password
from app.services import audit, usage

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _month_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


@router.get("/users", response_model=list[AdminUserOut])
def list_users(
    role: str | None = Query(default=None, pattern="^(student|parent|admin)$"),
    q: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> list[User]:
    query = db.query(User)
    if role:
        query = query.filter(User.role == role)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                User.name.ilike(like),
                User.username.ilike(like),
                User.feishu_open_id.ilike(like),
            )
        )
    return query.order_by(User.id.asc()).offset(offset).limit(limit).all()


@router.post("/users", response_model=AdminUserOut, status_code=201)
def create_user(
    payload: AdminUserCreateIn,
    request: Request,
    current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> User:
    """创建网站账号（本地用户名+密码），学生/家长/管理员均可。"""
    username = payload.username.strip()
    if payload.role == "student" and not payload.grade:
        raise bad_request("学生账号必须设置年级", "grade_required")
    exists = (
        db.query(User)
        .filter(
            or_(
                func.lower(User.username) == username.lower(),
                User.feishu_open_id == f"local:{username}",
            )
        )
        .first()
    )
    if exists is not None:
        raise conflict("用户名已存在", "username_taken")
    user = User(
        feishu_open_id=f"local:{username}",
        username=username,
        name=(payload.name or username)[:64],
        role=payload.role,
        grade=payload.grade,
        edition=payload.edition or "人教版",
        relation=payload.relation,
        status="active",
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.flush()
    audit.record(
        db,
        current.id,
        "admin.user.create",
        target=str(user.id),
        detail={"username": username, "role": payload.role},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(user)
    return user


@router.post("/users/{user_id}/password", response_model=AdminUserOut)
def reset_user_password(
    user_id: int,
    payload: AdminPasswordResetIn,
    request: Request,
    current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> User:
    """为已有账号设置网站登录密码（飞书账号也可补设用户名后网站登录）。"""
    target = db.get(User, user_id)
    if target is None:
        raise not_found("用户不存在")
    username = (payload.username or target.username or "").strip()
    if not username:
        raise bad_request("请为该用户设置用户名", "username_required")
    dup = (
        db.query(User)
        .filter(func.lower(User.username) == username.lower(), User.id != target.id)
        .first()
    )
    if dup is not None:
        raise conflict("用户名已存在", "username_taken")
    target.username = username
    target.password_hash = hash_password(payload.password)
    audit.record(
        db,
        current.id,
        "admin.user.password",
        target=str(target.id),
        detail={"username": username},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(target)
    return target


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def patch_user(
    user_id: int,
    payload: AdminUserPatchIn,
    request: Request,
    current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise not_found("用户不存在")
    provided = payload.model_fields_set
    before = {
        "grade": target.grade,
        "edition": target.edition,
        "role": target.role,
        "status": target.status,
    }
    for field in ("grade", "edition", "role", "status"):
        if field in provided:
            setattr(target, field, getattr(payload, field))
    after = {
        "grade": target.grade,
        "edition": target.edition,
        "role": target.role,
        "status": target.status,
    }
    if before != after:
        audit.record(
            db,
            current.id,
            "admin.user.update",
            target=str(target.id),
            detail={"before": before, "after": after},
            ip=client_ip(request),
        )
    db.commit()
    db.refresh(target)
    return target


@router.get("/stats", response_model=AdminStatsOut)
def admin_stats(
    _current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminStatsOut:
    def count(model, *filters) -> int:
        return int(db.query(func.count(model.id)).filter(*filters).scalar() or 0)

    users = {
        "total": count(User),
        "students": count(User, User.role == "student"),
        "parents": count(User, User.role == "parent"),
        "admins": count(User, User.role == "admin"),
        "active": count(User, User.status == "active"),
    }
    textbooks = {
        "total": count(Textbook),
        "ready": count(Textbook, Textbook.status == "ready"),
        "pending": count(Textbook, Textbook.status == "pending"),
        "parsing": count(Textbook, Textbook.status == "parsing"),
        "failed": count(Textbook, Textbook.status == "failed"),
        "active": count(Textbook, Textbook.is_active.is_(True)),
    }
    month_cost = (
        db.query(func.coalesce(func.sum(UsageLog.cost_cny), 0.0))
        .filter(UsageLog.created_at >= _month_start())
        .scalar()
        or 0.0
    )
    return AdminStatsOut(
        users=users,
        textbooks=textbooks,
        exercises=count(Exercise),
        attempts=count(Attempt),
        today_cost_cny=round(usage.today_cost(db), 6),
        month_cost_cny=round(float(month_cost), 6),
        failed_jobs=count(Job, Job.status == "failed"),
    )


@router.get("/usage", response_model=list[UsageDay])
def admin_usage(
    days: int = Query(default=30, ge=1, le=365),
    _current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> list[UsageDay]:
    today = datetime.now(timezone.utc).date()
    start_day = today - timedelta(days=days - 1)
    since = datetime.combine(start_day, datetime.min.time(), tzinfo=timezone.utc)
    rows = (
        db.query(UsageLog.created_at, UsageLog.cost_cny)
        .filter(UsageLog.created_at >= since)
        .all()
    )
    buckets: dict[str, dict] = {}
    for created_at, cost in rows:
        if created_at is None:
            continue
        day = created_at.date().isoformat()
        bucket = buckets.setdefault(day, {"cost": 0.0, "calls": 0})
        bucket["cost"] += float(cost or 0.0)
        bucket["calls"] += 1
    result: list[UsageDay] = []
    for offset in range(days):
        day = (start_day + timedelta(days=offset)).isoformat()
        bucket = buckets.get(day, {"cost": 0.0, "calls": 0})
        result.append(UsageDay(day=day, cost_cny=round(bucket["cost"], 6), calls=bucket["calls"]))
    return result


@router.get("/audit", response_model=list[AuditOut])
def admin_audit(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> list[AuditLog]:
    return (
        db.query(AuditLog)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
