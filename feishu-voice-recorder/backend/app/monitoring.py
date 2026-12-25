"""健康快照与看门狗告警。

快照是可外部观测的"业务成功指标"，不只是容器存活：
任务滞留/失败率/死信/重试率、文档落位失败与人工修改冲突、磁盘、
凭据是否可读（只报告布尔值，不输出任何密钥）、备份新鲜度、处理耗时分布。
"""

from __future__ import annotations

import logging
import shutil
import threading
from datetime import UTC, datetime, timedelta

from .config import APP_VERSION, get_settings
from .coverage import capture_gap
from .db import SessionLocal
from .feishu.client import FeishuClient
from .maintenance import backup_state
from .models import AlertState, DeliveryLog, Recording, ShareAccess, SummaryRevision, UsageEvent

log = logging.getLogger(__name__)
_stop = threading.Event()

ACTIVE = ("queued", "transcribing", "summarizing")
RUNNING = ("transcribing", "summarizing")


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * pct))))
    return round(ordered[idx], 2)


def _creds_ok(settings) -> bool:  # noqa: ANN001
    ok = True
    if settings.feishu_mode == "real":
        ok = ok and bool(settings.feishu_app_id and settings.feishu_app_secret)
    if settings.asr_provider == "aliyun":
        ok = ok and bool(settings.aliyun_api_key)
    elif settings.asr_provider == "tencent":
        ok = ok and bool(settings.tencent_secret_id and settings.tencent_secret_key)
    if settings.llm_provider == "aliyun":
        ok = ok and bool(settings.aliyun_api_key)
    elif settings.llm_provider == "deepseek":
        ok = ok and bool(settings.deepseek_api_key)
    if settings.email_mode == "real":
        ok = ok and bool(settings.smtp_host and settings.smtp_user)
    return ok


def snapshot() -> dict:
    settings = get_settings()
    now = _now()
    cutoff24 = now - timedelta(hours=24)
    cutoff30 = now - timedelta(days=30)
    db = SessionLocal()
    try:
        rows = db.query(Recording.status).all()
        counts: dict[str, int] = {}
        for (status,) in rows:
            counts[status] = counts.get(status, 0) + 1
        done_24h = (
            db.query(Recording)
            .filter(Recording.status == "done", Recording.updated_at >= cutoff24)
            .count()
        )
        failed_24h = (
            db.query(Recording)
            .filter(
                Recording.status == "failed",
                Recording.updated_at >= cutoff24,
                ~Recording.error.like("录音未完成%"),
            )
            .count()
        )
        finished_24h = done_24h + failed_24h
        failed_rate_24h = round(failed_24h / finished_24h, 3) if finished_24h else 0.0
        dead_letter_24h = (
            db.query(Recording)
            .filter(
                Recording.status == "failed",
                Recording.updated_at >= cutoff24,
                Recording.attempt_count >= Recording.max_attempts,
            )
            .count()
        )
        retried_24h = (
            db.query(Recording)
            .filter(
                Recording.status.in_(("done", "failed")),
                Recording.updated_at >= cutoff24,
                Recording.attempt_count > 1,
            )
            .count()
        )
        retry_rate_24h = round(retried_24h / finished_24h, 3) if finished_24h else 0.0
        folder_miss_24h = (
            db.query(DeliveryLog)
            .filter(
                DeliveryLog.channel == "feishu_doc_folder",
                DeliveryLog.status == "failed",
                DeliveryLog.created_at >= cutoff24,
            )
            .count()
        )
        doc_conflict_24h = (
            db.query(DeliveryLog)
            .filter(
                DeliveryLog.channel == "feishu_doc_conflict",
                DeliveryLog.status == "failed",
                DeliveryLog.created_at >= cutoff24,
            )
            .count()
        )
        active_rows = (
            db.query(
                Recording.status,
                Recording.created_at,
                Recording.lease_expires_at,
                Recording.heartbeat_at,
            )
            .filter(Recording.status.in_(ACTIVE))
            .all()
        )
        stuck_jobs = 0
        oldest_queued_minutes = None
        oldest_active_minutes = None
        for status, created_at, lease_expires, heartbeat_at in active_rows:
            if created_at is None:
                continue
            age_min = (now - created_at).total_seconds() / 60
            if oldest_active_minutes is None or age_min > oldest_active_minutes:
                oldest_active_minutes = round(age_min, 1)
            if status == "queued":
                if oldest_queued_minutes is None or age_min > oldest_queued_minutes:
                    oldest_queued_minutes = round(age_min, 1)
                if age_min * 60 > 300:
                    stuck_jobs += 1
                continue
            stale_lease = lease_expires is None or lease_expires < now
            stale_heartbeat = (
                heartbeat_at is not None
                and (now - heartbeat_at).total_seconds() > settings.heartbeat_stale_seconds
            )
            if stale_lease or stale_heartbeat:
                stuck_jobs += 1
        recent = (
            db.query(
                Recording.asr_seconds,
                Recording.summary_seconds,
                Recording.cost_yuan,
                Recording.status,
                Recording.duration_sec,
            )
            .filter(Recording.created_at >= cutoff30)
            .all()
        )
        asr_vals = sorted(x[0] for x in recent if x[0] and x[0] > 0)
        sum_vals = sorted(x[1] for x in recent if x[1] and x[1] > 0)
        cost_vals = [x[2] for x in recent if x[2] is not None]
        edits_30d = (
            db.query(SummaryRevision)
            .filter(SummaryRevision.source != "ai", SummaryRevision.created_at >= cutoff30)
            .count()
        )
        share_accesses_30d = (
            db.query(ShareAccess).filter(ShareAccess.created_at >= cutoff30).count()
        )
        done_30d = sum(1 for x in recent if x[3] == "done")
        failed_30d = sum(1 for x in recent if x[3] == "failed")
        long_rows = [x for x in recent if (x[4] or 0) >= 5400]
        long_done = sum(1 for x in long_rows if x[3] == "done")
        long_finished = sum(1 for x in long_rows if x[3] in ("done", "failed"))
        failure_rows = (
            db.query(Recording.error)
            .filter(Recording.status == "failed", Recording.updated_at >= cutoff30)
            .all()
        )
        reason_counts: dict[str, int] = {}
        for (err,) in failure_rows:
            reason = (err or "未知错误").splitlines()[0][:60]
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
        failure_reasons = [
            {"reason": k, "count": v}
            for k, v in sorted(reason_counts.items(), key=lambda kv: -kv[1])[:5]
        ]
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        month_costs = (
            db.query(Recording.cost_yuan)
            .filter(Recording.created_at >= month_start, Recording.cost_yuan.is_not(None))
            .all()
        )
        month_cost = sum(x[0] for x in month_costs) if month_costs else None
        usage_30d = (
            db.query(
                UsageEvent.input_tokens,
                UsageEvent.output_tokens,
                UsageEvent.audio_seconds,
                UsageEvent.cost_yuan,
            )
            .filter(UsageEvent.created_at >= cutoff30)
            .all()
        )
        usage_cost = [u[3] for u in usage_30d if u[3] is not None]
        if usage_cost and month_cost is None:
            month_cost = round(sum(usage_cost), 2)
        incomplete_rows = [
            r
            for r in db.query(Recording).filter(Recording.updated_at >= cutoff24).all()
            if capture_gap(r)[1] > 0
        ]
        incomplete_capture_24h = len(incomplete_rows)
        incomplete_capture_new = [
            r.id for r in incomplete_rows if r.capture_alerted_at is None
        ]
        db_ok = True
    except Exception as exc:  # noqa: BLE001
        log.exception("健康快照失败")
        return {"db_ok": False, "error": str(exc)[:200]}
    finally:
        db.close()

    disk = shutil.disk_usage(settings.data_dir) if settings.data_dir.exists() else None
    bstate = backup_state(settings)
    last_at = bstate.get("at_dt")
    backup_age = round((now - last_at).total_seconds() / 3600, 2) if last_at else None
    worker_alive = None
    if settings.worker_enabled:
        try:
            from .worker import worker_alive as _alive

            worker_alive = _alive()
        except Exception:  # noqa: BLE001
            worker_alive = None
    return {
        "db_ok": db_ok,
        "recordings": counts,
        "active": sum(counts.get(s, 0) for s in ACTIVE),
        "stuck_jobs": stuck_jobs,
        "done_24h": done_24h,
        "failed_24h": failed_24h,
        "failed_rate_24h": failed_rate_24h,
        "dead_letter_24h": dead_letter_24h,
        "retry_rate_24h": retry_rate_24h,
        "folder_miss_24h": folder_miss_24h,
        "doc_conflict_24h": doc_conflict_24h,
        "incomplete_capture_24h": incomplete_capture_24h,
        "incomplete_capture_new": incomplete_capture_new,
        "oldest_queued_minutes": oldest_queued_minutes,
        "oldest_active_minutes": oldest_active_minutes,
        "disk_free_gb": round(disk.free / 1024**3, 1) if disk else None,
        "disk_used_pct": round(disk.used / disk.total * 100, 1) if disk else None,
        "worker_count": settings.worker_count,
        "worker_alive": worker_alive,
        "creds_ok": _creds_ok(settings),
        "last_backup_at": bstate.get("at"),
        "last_backup_ok": bstate.get("ok"),
        "backup_age_hours": backup_age,
        "backup_error": bstate.get("error", ""),
        "asr_p50_seconds": _percentile(asr_vals, 0.50),
        "asr_p95_seconds": _percentile(asr_vals, 0.95),
        "summary_p50_seconds": _percentile(sum_vals, 0.50),
        "summary_p95_seconds": _percentile(sum_vals, 0.95),
        "completion_rate_30d": (
            round(done_30d / (done_30d + failed_30d), 3) if (done_30d + failed_30d) else None
        ),
        "long_meeting_total_30d": len(long_rows),
        "long_meeting_completion_30d": (
            round(long_done / long_finished, 3) if long_finished else None
        ),
        "failure_reasons_30d": failure_reasons,
        "summary_edits_30d": edits_30d,
        "share_accesses_30d": share_accesses_30d,
        "cost_30d_yuan": round(sum(cost_vals), 2) if cost_vals else None,
        "cost_note": "" if cost_vals else "未接入真实账单字段，成本暂不可用",
        "month_cost_yuan": round(month_cost, 2) if month_cost is not None else None,
        "monthly_budget_yuan": settings.monthly_budget_yuan or None,
        "unit_cost_per_done_yuan": (
            round(month_cost / done_30d, 2)
            if (month_cost is not None and done_30d)
            else None
        ),
        "llm_input_tokens_30d": sum(u[0] or 0 for u in usage_30d),
        "llm_output_tokens_30d": sum(u[1] or 0 for u in usage_30d),
        "asr_audio_seconds_30d": round(sum(u[2] or 0 for u in usage_30d), 1),
        "monthly_minutes_per_user": settings.monthly_minutes_per_user or None,
        "version": APP_VERSION,
        "build_sha": settings.build_sha,
        "asr_provider": settings.asr_provider,
        "llm_provider": settings.llm_provider,
        "feishu_mode": settings.feishu_mode,
        "time": datetime.now(UTC).isoformat(),
    }


def _alert(message: str) -> None:
    settings = get_settings()
    log.warning("监控告警: %s", message)
    ids = [x.strip() for x in settings.alert_open_ids.split(",") if x.strip()]
    if not ids:
        return
    for open_id in ids:
        try:
            FeishuClient().send_text(open_id, f"[Trace Voice 告警] {message}")
        except Exception:  # noqa: BLE001
            log.exception("告警发送失败")


def _filter_and_record_alerts(
    items: list[tuple[str, str, str]], settings
) -> list[tuple[str, str, str]]:  # noqa: ANN001
    """按类别+签名去重：相同问题在冷却期内只推送一次；问题消失后清除状态。"""
    db = SessionLocal()
    now = datetime.now(UTC).replace(tzinfo=None)
    due: list[tuple[str, str, str]] = []
    try:
        existing = {row.key: row for row in db.query(AlertState).all()}
        active = {key for key, _, _ in items}
        for key, sig, msg in items:
            row = existing.get(key)
            if (
                row is None
                or row.signature != sig
                or (now - row.last_sent_at).total_seconds() >= settings.alert_repeat_seconds
            ):
                due.append((key, sig, msg))
        for key, row in existing.items():
            if key not in active:
                db.delete(row)
        for key, sig, _msg in due:
            row = existing.get(key)
            if row is None:
                db.add(AlertState(key=key, signature=sig, last_sent_at=now))
            else:
                row.signature = sig
                row.last_sent_at = now
        db.commit()
    finally:
        db.close()
    return due


def check_once() -> list[str]:
    s = snapshot()
    settings = get_settings()
    problems: list[str] = []
    items: list[tuple[str, str, str]] = []

    def add(key: str, sig: str, msg: str) -> None:
        problems.append(msg)
        items.append((key, sig, msg))

    if not s.get("db_ok", True):
        add("database", "down", "数据库不可用")
    if s.get("stuck_jobs", 0) > 0:
        add("stuck_jobs", str(s["stuck_jobs"]), f"{s['stuck_jobs']} 个任务滞留（租约/心跳超时或排队过久）")
    if (s.get("oldest_active_minutes") or 0) > 60:
        add("oldest_active", str(s["oldest_active_minutes"]), f"最早未完成任务已等待 {s['oldest_active_minutes']} 分钟")
    if (s.get("failed_24h", 0) >= 3) and (s.get("failed_rate_24h") or 0) > 0.2:
        add(
            "failed_rate",
            f"{s['failed_24h']}:{s['failed_rate_24h']}",
            f"24 小时内失败 {s['failed_24h']} 条（失败率 {s['failed_rate_24h']:.0%}）",
        )
    if s.get("dead_letter_24h", 0) > 0:
        add("dead_letter", str(s["dead_letter_24h"]), f"{s['dead_letter_24h']} 个任务重试耗尽转入失败，需人工重试")
    if s.get("folder_miss_24h", 0) > 0:
        add("folder_miss", str(s["folder_miss_24h"]), f"{s['folder_miss_24h']} 条纪要未能放入「AI录音」目录")
    if s.get("doc_conflict_24h", 0) > 0:
        add("doc_conflict", str(s["doc_conflict_24h"]), f"{s['doc_conflict_24h']} 篇飞书文档被人工修改，已跳过覆盖")
    new_incomplete = [rid for rid in (s.get("incomplete_capture_new") or []) if rid]
    if new_incomplete:
        sig = ",".join(sorted(new_incomplete))
        add(
            "incomplete_capture",
            sig,
            f"{len(new_incomplete)} 条录音疑似不完整（会话跨度远大于采集音频）",
        )
    if s.get("disk_free_gb") is not None and s["disk_free_gb"] < 10:
        add("disk_free", str(s["disk_free_gb"]), f"磁盘剩余 {s['disk_free_gb']} GB")
    if settings.feishu_mode == "real" and not s.get("creds_ok", True):
        add("creds", "unreadable", "飞书/转写/纪要凭据不可读（检查 ~/.mm 挂载与 SELinux 标签，勿输出密钥）")
    if settings.worker_enabled and s.get("worker_alive") is False:
        add("worker", "dead", "worker 线程未运行")
    if settings.backup_enabled:
        age = s.get("backup_age_hours")
        if s.get("last_backup_ok") is False:
            add("backup", f"failed:{s.get('backup_error', '')}", f"最近一次备份失败：{s.get('backup_error', '')}")
        elif age is None:
            add("backup", "missing", "尚未发现成功的备份记录")
        elif age > settings.backup_max_age_hours:
            add("backup", f"age:{age}", f"最近一次备份已是 {age} 小时前")
    if settings.monthly_budget_yuan and (s.get("month_cost_yuan") or 0) > settings.monthly_budget_yuan:
        add("budget", str(s.get("month_cost_yuan")), f"本月成本 {s['month_cost_yuan']} 元已超出预算 {settings.monthly_budget_yuan} 元")

    due = _filter_and_record_alerts(items, settings)
    if due:
        _alert("；".join(msg for _, _, msg in due))
    # 不完整录音只提醒一次（无接收人/发送失败也不重复刷）；缺失状态仍保留在页面和指标中
    if new_incomplete:
        db = SessionLocal()
        try:
            now = datetime.now(UTC).replace(tzinfo=None)
            for rid in new_incomplete:
                rec = db.get(Recording, rid)
                if rec is not None and rec.capture_alerted_at is None:
                    rec.capture_alerted_at = now
            db.commit()
        finally:
            db.close()
    return problems


def _loop(interval: int) -> None:
    while not _stop.wait(interval):
        try:
            check_once()
        except Exception:  # noqa: BLE001
            log.exception("看门狗执行失败")


def start_watchdog() -> None:
    s = get_settings()
    if not s.monitoring_enabled:
        return
    threading.Thread(target=_loop, args=(s.watchdog_seconds,), name="fm-watchdog", daemon=True).start()


def stop_watchdog() -> None:
    _stop.set()
