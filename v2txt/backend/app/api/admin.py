"""运营后台 API：用户、订单确认、手工调额度、用量毛利。"""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, mailer
from ..accounts import hash_password, password_problem, revoke_all_sessions
from ..audit import ACTIONS
from ..billing import credit, org_summary
from ..config import get_settings
from ..db import get_db
from ..models import (
    AuditEvent,
    Membership,
    Order,
    Org,
    Plan,
    Recording,
    Subscription,
    UsageRecord,
    User,
    utcnow,
)
from .deps import require_ops, require_platform_admin

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class FeishuAppIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    app_id: str = Field(min_length=5, max_length=64)
    app_secret: str = Field(min_length=8, max_length=200)
    slug: str = Field(default="", max_length=40)


class StatusIn(BaseModel):
    status: str
    reason: str = ""


class GrantIn(BaseModel):
    minutes: float = Field(gt=0, le=100000)
    note: str = Field(default="运营调整", max_length=200)


class PasswordIn(BaseModel):
    password: str = Field(min_length=8, max_length=128)


class ConfirmIn(BaseModel):
    minutes: float | None = None
    note: str = ""


@router.get("/overview")
def overview(
    admin: User = Depends(require_ops()), db: Session = Depends(get_db)
) -> dict:
    since = utcnow() - timedelta(days=30)
    users = db.scalar(select(func.count()).select_from(User)) or 0
    orgs = db.scalar(select(func.count()).select_from(Org)) or 0
    recs = db.scalar(select(func.count()).select_from(Recording)) or 0
    recs30 = (
        db.scalar(
            select(func.count()).select_from(Recording).where(Recording.created_at >= since)
        )
        or 0
    )
    pending = (
        db.scalar(select(func.count()).select_from(Order).where(Order.status == "pending")) or 0
    )
    usage = db.scalars(select(UsageRecord).where(UsageRecord.created_at >= since)).all()
    minutes = sum(u.billed_minutes for u in usage)
    cost = sum(u.asr_cost_cny + u.llm_cost_cny for u in usage)
    revenue = 0.0
    for order in db.scalars(select(Order).where(Order.status == "confirmed")).all():
        revenue += order.amount if order.currency == "USD" else order.amount / 7.2
    return {
        "users": users,
        "orgs": orgs,
        "recordings": recs,
        "recordings_30d": recs30,
        "pending_orders": pending,
        "billed_minutes_30d": round(minutes, 1),
        "cost_cny_30d": round(cost, 2),
        "revenue_usd": round(revenue, 2),
        "gross_margin_usd": round(revenue - cost / 7.2, 2),
        "admin": admin.email,
    }


@router.get("/users")
def list_users(
    q: str = "",
    limit: int = 50,
    admin: User = Depends(require_ops()),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(User).order_by(User.created_at.desc()).limit(min(max(limit, 1), 200))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(User.email.like(like) | User.name.like(like))
    rows = db.scalars(stmt).all()
    items = []
    for user in rows:
        org_sum = org_summary(db, user.default_org_id) if user.default_org_id else {"minutes": 0}
        items.append(
            {
                "id": user.id,
                "email": user.email,
                "name": user.name,
                "status": user.status,
                "email_verified": user.email_verified_at is not None,
                "created_at": user.created_at.isoformat(),
                "org_id": user.default_org_id,
                "minutes": org_sum.get("minutes", 0),
            }
        )
    return {"items": items}


@router.post("/users/{user_id}/status")
def set_user_status(
    user_id: str,
    body: StatusIn,
    admin: User = Depends(require_ops("support","superadmin")),
    db: Session = Depends(get_db),
) -> dict:
    if body.status not in ("active", "disabled"):
        raise HTTPException(status_code=400, detail="状态只能是 active 或 disabled")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.status = body.status
    db.commit()
    audit.record(db, "admin.user.status", user_id=admin.id, actor=admin.email, target=user.email,
                 detail={"status": body.status, "reason": body.reason[:200]})
    return {"ok": True, "status": user.status}


@router.post("/users/{user_id}/password")
def reset_user_password(
    user_id: str,
    body: PasswordIn,
    admin: User = Depends(require_ops("support","superadmin")),
    db: Session = Depends(get_db),
) -> dict:
    """运营侧重置密码（邮件服务未开通时，用户忘记密码的唯一出路）。"""
    problem = password_problem(body.password)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.password_hash = hash_password(body.password)
    db.commit()
    revoke_all_sessions(db, user.id)
    audit.record(db, "admin.user.password", user_id=admin.id, actor=admin.email, target=user.email)
    return {"ok": True, "email": user.email, "message": "密码已重置，该用户需重新登录"}


@router.get("/orders")
def list_orders(
    status: str = "",
    admin: User = Depends(require_ops()),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Order).order_by(Order.created_at.desc()).limit(200)
    if status in ("pending", "confirmed", "canceled"):
        stmt = stmt.where(Order.status == status)
    rows = db.scalars(stmt).all()
    items = []
    for order in rows:
        org = db.get(Org, order.org_id)
        user = db.get(User, order.user_id) if order.user_id else None
        items.append(
            {
                "id": order.id,
                "org_id": order.org_id,
                "org_name": org.name if org else "",
                "user_email": user.email if user else "",
                "kind": order.kind,
                "plan_code": order.plan_code,
                "minutes": order.minutes,
                "amount": order.amount,
                "currency": order.currency,
                "status": order.status,
                "payer_name": order.payer_name,
                "note": order.note,
                "created_at": order.created_at.isoformat(),
            }
        )
    return {"items": items}


@router.post("/orders/{order_id}/confirm")
def confirm_order(
    order_id: str,
    body: ConfirmIn,
    admin: User = Depends(require_ops("finance","superadmin")),
    db: Session = Depends(get_db),
) -> dict:
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="订单不存在")
    if order.status != "pending":
        raise HTTPException(status_code=400, detail="该订单已处理")
    minutes = body.minutes if body.minutes is not None else order.minutes
    if minutes <= 0:
        raise HTTPException(status_code=400, detail="到账分钟数必须大于 0")

    if order.kind == "subscription" and order.plan_code:
        plan = db.get(Plan, order.plan_code)
        if plan is not None:
            current = db.scalars(
                select(Subscription).where(
                    Subscription.org_id == order.org_id, Subscription.status == "active"
                )
            ).all()
            for old in current:
                old.status = "canceled"
            start = utcnow()
            db.add(
                Subscription(
                    org_id=order.org_id,
                    plan_code=plan.code,
                    status="active",
                    period_start=start,
                    period_end=start + timedelta(days=plan.period_days),
                )
            )
            db.commit()

    credit(
        db,
        order.org_id,
        minutes,
        kind="topup",
        note=f"订单 {order.id} 确认到账" + (f"（{body.note}）" if body.note else ""),
        order_id=order.id,
        operator_id=admin.id,
    )
    order.status = "confirmed"
    order.confirmed_by = admin.id
    order.confirmed_at = utcnow()
    db.commit()

    audit.record(db, "billing.order.confirm", org_id=order.org_id, user_id=admin.id,
                 actor=admin.email, target=order.id,
                 detail={"minutes": minutes, "kind": order.kind, "note": body.note[:200]})
    owner = db.get(User, order.user_id) if order.user_id else None
    if owner is not None:
        mailer.send_order_email(owner.email, order.id, minutes, order.amount, order.currency)
    return {"ok": True, "order_id": order.id, "minutes": minutes}


@router.post("/orgs/{org_id}/grant")
def grant_minutes(
    org_id: str,
    body: GrantIn,
    admin: User = Depends(require_ops("finance","superadmin")),
    db: Session = Depends(get_db),
) -> dict:
    org = db.get(Org, org_id)
    if org is None:
        raise HTTPException(status_code=404, detail="团队不存在")
    credit(db, org.id, body.minutes, kind="adjust", note=body.note, operator_id=admin.id)
    audit.record(db, "billing.grant", org_id=org.id, user_id=admin.id, actor=admin.email,
                 detail={"minutes": body.minutes, "note": body.note[:200]})
    return {"ok": True, "minutes": org_summary(db, org.id)["minutes"]}


@router.get("/usage")
def usage_report(
    days: int = 30,
    admin: User = Depends(require_ops()),
    db: Session = Depends(get_db),
) -> dict:
    since = utcnow() - timedelta(days=min(max(days, 1), 365))
    rows = db.scalars(select(UsageRecord).where(UsageRecord.created_at >= since)).all()
    per_org: dict[str, dict] = {}
    for row in rows:
        bucket = per_org.setdefault(
            row.org_id, {"minutes": 0.0, "cost_cny": 0.0, "tasks": 0}
        )
        bucket["minutes"] += row.billed_minutes
        bucket["cost_cny"] += row.asr_cost_cny + row.llm_cost_cny
        bucket["tasks"] += 1
    items = []
    for org_id, bucket in per_org.items():
        org = db.get(Org, org_id)
        settings = get_settings()
        revenue = bucket["minutes"] * settings.price_per_minute_usd
        items.append(
            {
                "org_id": org_id,
                "org_name": org.name if org else "",
                "tasks": bucket["tasks"],
                "minutes": round(bucket["minutes"], 1),
                "cost_cny": round(bucket["cost_cny"], 2),
                "revenue_usd": round(revenue, 2),
                "margin_usd": round(revenue - bucket["cost_cny"] / 7.2, 2),
            }
        )
    items.sort(key=lambda x: x["minutes"], reverse=True)
    return {"days": days, "items": items}


@router.post("/feishu-apps")
def create_feishu_app(
    body: FeishuAppIn,
    admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict:
    """登记一个企业客户的飞书自建应用，返回该企业的专属登录地址。"""
    from ..models import FeishuApp

    slug = (body.slug or "").strip()
    if not slug:
        slug = body.app_id[-6:].lower()
    if db.scalars(select(FeishuApp).where(FeishuApp.slug == slug)).first() is not None:
        raise HTTPException(status_code=409, detail="slug 已存在")
    row = FeishuApp(slug=slug, name=body.name.strip(), app_id=body.app_id.strip(),
                    app_secret=body.app_secret.strip())
    db.add(row)
    db.commit()
    audit.record(db, "admin.feishu_app.create", user_id=admin.id, actor=admin.email,
                 target=slug, detail={"name": row.name, "app_id": row.app_id})
    base = get_settings().public_base_url.rstrip("/")
    return {"id": row.id, "slug": slug, "name": row.name,
            "login_url": f"{base}/login?app={slug}"}


@router.get("/orgs")
def list_orgs(
    q: str = "",
    limit: int = 100,
    offset: int = 0,
    admin: User = Depends(require_ops()),
    db: Session = Depends(get_db),
) -> dict:
    """团队/租户列表（含成员数、余额、套餐）。"""
    stmt = select(Org).order_by(Org.created_at.desc())
    if q:
        stmt = stmt.where(Org.name.like(f"%{q.strip()}%"))
    rows = db.scalars(stmt.limit(min(max(limit, 1), 500)).offset(max(offset, 0))).all()
    items = []
    for org in rows:
        members = db.scalars(select(Membership).where(Membership.org_id == org.id)).all()
        summary = org_summary(db, org.id)
        items.append(
            {
                "id": org.id,
                "name": org.name,
                "kind": org.kind,
                "feishu_tenant_key": org.feishu_tenant_key,
                "members": len(members),
                "minutes": summary["minutes"],
                "plan": (summary["plan"] or {}).get("name", "Free"),
                "created_at": org.created_at.isoformat(),
            }
        )
    return {"items": items}


@router.get("/feishu-apps")
def list_feishu_apps(
    admin: User = Depends(require_ops()), db: Session = Depends(get_db)
) -> dict:
    from ..models import FeishuApp

    base = get_settings().public_base_url.rstrip("/")
    rows = db.scalars(select(FeishuApp).order_by(FeishuApp.created_at.desc())).all()
    return {
        "items": [
            {"slug": r.slug, "name": r.name, "app_id": r.app_id, "enabled": r.enabled,
             "login_url": f"{base}/login?app={r.slug}"}
            for r in rows
        ]
    }


@router.get("/events")
def list_events(
    action: str = "",
    result: str = "",
    q: str = "",
    hours: int = 168,
    limit: int = 100,
    offset: int = 0,
    admin: User = Depends(require_ops()),
    db: Session = Depends(get_db),
) -> dict:
    """安全/用户事件查询（默认近 7 天）。"""
    since = utcnow() - timedelta(hours=min(max(hours, 1), 24 * 365))
    stmt = select(AuditEvent).where(AuditEvent.created_at >= since)
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    if result in ("ok", "fail", "denied"):
        stmt = stmt.where(AuditEvent.result == result)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            AuditEvent.actor.like(like) | AuditEvent.ip.like(like)
            | AuditEvent.target.like(like) | AuditEvent.detail.like(like)
        )
    rows = db.scalars(
        stmt.order_by(AuditEvent.created_at.desc())
        .limit(min(max(limit, 1), 500))
        .offset(max(offset, 0))
    ).all()
    return {
        "items": [
            {
                "id": r.id,
                "created_at": r.created_at.isoformat(),
                "action": r.action,
                "action_label": ACTIONS.get(r.action, r.action),
                "result": r.result,
                "org_id": r.org_id,
                "user_id": r.user_id,
                "actor": r.actor,
                "ip": r.ip,
                "ua": r.ua,
                "target": r.target,
                "detail": r.detail,
            }
            for r in rows
        ],
        "actions": [{"value": k, "label": v} for k, v in ACTIONS.items()],
    }


@router.get("/events/summary")
def events_summary(
    days: int = 7,
    admin: User = Depends(require_ops()),
    db: Session = Depends(get_db),
) -> dict:
    since = utcnow() - timedelta(days=min(max(days, 1), 365))
    rows = db.scalars(select(AuditEvent).where(AuditEvent.created_at >= since)).all()
    by_action: dict[str, int] = {}
    by_result: dict[str, int] = {}
    actors: set[str] = set()
    ips: set[str] = set()
    for row in rows:
        by_action[row.action] = by_action.get(row.action, 0) + 1
        by_result[row.result] = by_result.get(row.result, 0) + 1
        if row.actor:
            actors.add(row.actor)
        if row.ip:
            ips.add(row.ip)
    top = sorted(by_action.items(), key=lambda x: x[1], reverse=True)[:12]
    return {
        "days": days,
        "total": len(rows),
        "by_result": by_result,
        "unique_actors": len(actors),
        "unique_ips": len(ips),
        "top_actions": [
            {"action": a, "label": ACTIONS.get(a, a), "count": c} for a, c in top
        ],
    }


@router.get("/orgs/{org_id}/members")
def org_members(
    org_id: str,
    admin: User = Depends(require_ops()),
    db: Session = Depends(get_db),
) -> dict:
    rows = db.scalars(select(Membership).where(Membership.org_id == org_id)).all()
    return {
        "items": [
            {
                "user_id": row.user_id,
                "role": row.role,
                "email": (db.get(User, row.user_id).email if db.get(User, row.user_id) else ""),
            }
            for row in rows
        ]
    }


# ---------------------------------------------------------------- 安全审计
SECURITY_PREFIXES = ("auth.", "admin.")
SECURITY_ACTIONS: dict[str, str] = {
    k: v for k, v in ACTIONS.items() if k.startswith(SECURITY_PREFIXES)
}

# 告警阈值（同一窗口内计数）
ALERT_RULES = {
    "brute_ip": 10,      # 同一 IP 登录失败次数
    "brute_actor": 5,    # 同一账号登录失败次数
    "denied_ip": 3,      # 同一 IP 越权访问运营接口
    "ratelimit_ip": 5,   # 同一 IP 触发限流
}
SECURITY_WINDOW_MAX_HOURS = 24 * 90


def _security_since(hours: int):  # noqa: ANN202
    return utcnow() - timedelta(hours=min(max(hours, 1), SECURITY_WINDOW_MAX_HOURS))


def _security_rows(db: Session, hours: int) -> list[AuditEvent]:
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.created_at >= _security_since(hours))
        .where(AuditEvent.action.in_(tuple(SECURITY_ACTIONS)))
        .order_by(AuditEvent.created_at.desc())
    )
    return list(db.scalars(stmt.limit(20000)).all())


@router.get("/security/summary")
def security_summary(
    hours: int = 24,
    admin: User = Depends(require_ops()),
    db: Session = Depends(get_db),
) -> dict:
    """安全概览：登录失败/越权/限流、独立 IP 与账号、逐小时趋势。"""
    rows = _security_rows(db, hours)
    counts = {"login_ok": 0, "login_fail": 0, "denied": 0, "ratelimit": 0}
    ips: set[str] = set()
    actors: set[str] = set()
    hourly: dict[str, int] = {}
    for row in rows:
        if row.action == "auth.login":
            counts["login_ok"] += 1
        elif row.action == "auth.login.failed":
            counts["login_fail"] += 1
        elif row.action == "admin.denied":
            counts["denied"] += 1
        elif row.action == "auth.ratelimit":
            counts["ratelimit"] += 1
        if row.ip:
            ips.add(row.ip)
        if row.actor:
            actors.add(row.actor)
        if row.action in ("auth.login.failed", "admin.denied", "auth.ratelimit"):
            key = row.created_at.strftime("%Y-%m-%d %H:00")
            hourly[key] = hourly.get(key, 0) + 1
    return {
        "hours": hours,
        "total": len(rows),
        "counts": counts,
        "unique_ips": len(ips),
        "unique_actors": len(actors),
        "hourly": [{"hour": k, "count": v} for k, v in sorted(hourly.items())],
    }


@router.get("/security/events")
def security_events(
    action: str = "",
    result: str = "",
    q: str = "",
    ip: str = "",
    hours: int = 24,
    limit: int = 200,
    offset: int = 0,
    admin: User = Depends(require_ops()),
    db: Session = Depends(get_db),
) -> dict:
    """安全日志明细（只含认证与后台操作类事件）。"""
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.created_at >= _security_since(hours))
        .where(AuditEvent.action.in_(tuple(SECURITY_ACTIONS)))
    )
    if action and action in SECURITY_ACTIONS:
        stmt = stmt.where(AuditEvent.action == action)
    if result in ("ok", "fail", "denied"):
        stmt = stmt.where(AuditEvent.result == result)
    if ip:
        stmt = stmt.where(AuditEvent.ip == ip.strip())
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            AuditEvent.actor.like(like)
            | AuditEvent.ip.like(like)
            | AuditEvent.target.like(like)
            | AuditEvent.detail.like(like)
        )
    rows = db.scalars(
        stmt.order_by(AuditEvent.created_at.desc())
        .limit(min(max(limit, 1), 1000))
        .offset(max(offset, 0))
    ).all()
    return {
        "items": [
            {
                "id": r.id,
                "created_at": r.created_at.isoformat(),
                "action": r.action,
                "action_label": SECURITY_ACTIONS.get(r.action, r.action),
                "result": r.result,
                "actor": r.actor,
                "user_id": r.user_id,
                "ip": r.ip,
                "ua": r.ua,
                "target": r.target,
                "detail": r.detail,
            }
            for r in rows
        ],
        "actions": [{"value": k, "label": v} for k, v in SECURITY_ACTIONS.items()],
        "hours": hours,
    }


@router.get("/security/alerts")
def security_alerts(
    hours: int = 24,
    admin: User = Depends(require_ops()),
    db: Session = Depends(get_db),
) -> dict:
    """按规则识别可疑行为：暴力破解、越权探测、限流撞击。"""
    rows = _security_rows(db, hours)
    buckets: dict[tuple[str, str], list[AuditEvent]] = {}
    for row in rows:
        if row.action == "auth.login.failed" and row.ip:
            buckets.setdefault(("brute_ip", row.ip), []).append(row)
        if row.action == "auth.login.failed" and row.actor:
            buckets.setdefault(("brute_actor", row.actor), []).append(row)
        if row.action == "admin.denied" and row.ip:
            buckets.setdefault(("denied_ip", row.ip), []).append(row)
        if row.action == "auth.ratelimit" and row.ip:
            buckets.setdefault(("ratelimit_ip", row.ip), []).append(row)

    level_of = {
        "brute_ip": "high",
        "brute_actor": "medium",
        "denied_ip": "high",
        "ratelimit_ip": "medium",
    }
    title_of = {
        "brute_ip": "同一 IP 多次登录失败",
        "brute_actor": "账号被反复试错",
        "denied_ip": "越权访问运营接口",
        "ratelimit_ip": "触发接口限流",
    }
    items = []
    for (rule, subject), events in buckets.items():
        threshold = ALERT_RULES[rule]
        if len(events) < threshold:
            continue
        ordered = sorted(events, key=lambda r: r.created_at)
        items.append(
            {
                "rule": rule,
                "level": level_of[rule],
                "title": title_of[rule],
                "subject": subject,
                "count": len(ordered),
                "threshold": threshold,
                "first_at": ordered[0].created_at.isoformat(),
                "last_at": ordered[-1].created_at.isoformat(),
                "sample": [
                    {
                        "created_at": e.created_at.isoformat(),
                        "action": e.action,
                        "actor": e.actor,
                        "ip": e.ip,
                        "detail": e.detail,
                    }
                    for e in ordered[-5:]
                ],
            }
        )
    items.sort(key=lambda x: (x["level"] != "high", -x["count"]))
    return {"hours": hours, "thresholds": ALERT_RULES, "items": items}
