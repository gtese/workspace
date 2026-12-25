"""告警去重：同一问题不反复推送；不完整录音只提醒一次。"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import monitoring  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import AlertState, Recording  # noqa: E402


def _cleanup(rid: str | None = None) -> None:
    db = SessionLocal()
    try:
        if rid:
            rec = db.get(Recording, rid)
            if rec is not None:
                db.delete(rec)
        for row in db.query(AlertState).all():
            db.delete(row)
        db.commit()
    finally:
        db.close()


def test_incomplete_capture_alerts_only_once(monkeypatch) -> None:
    alerts: list[str] = []
    monkeypatch.setattr(monitoring, "_alert", lambda msg: alerts.append(msg))
    now = datetime.now(UTC).replace(tzinfo=None)
    db = SessionLocal()
    try:
        rec = Recording(
            owner_open_id="u_alert", title="完整性告警", scene="meeting", status="done",
            duration_sec=602, session_span_seconds=7309, updated_at=now,
        )
        db.add(rec)
        db.commit()
        rid = rec.id
    finally:
        db.close()

    try:
        problems = monitoring.check_once()
        assert any("疑似不完整" in p for p in problems)
        assert len(alerts) == 1 and "疑似不完整" in alerts[0]
        # 同一录音第二次检查不再告警
        problems2 = monitoring.check_once()
        assert not any("疑似不完整" in p for p in problems2)
        assert len(alerts) == 1
    finally:
        _cleanup(rid)


def test_general_alert_dedup_and_signature_change(monkeypatch) -> None:
    from app.config import get_settings

    alerts: list[str] = []
    monkeypatch.setattr(monitoring, "_alert", lambda msg: alerts.append(msg))
    settings = get_settings().model_copy(
        update={"alert_repeat_seconds": 3600, "backup_enabled": False,
                "worker_enabled": False, "monthly_budget_yuan": 0}
    )
    monkeypatch.setattr(monitoring, "get_settings", lambda: settings)
    snap = {"db_ok": True, "stuck_jobs": 1}
    monkeypatch.setattr(monitoring, "snapshot", lambda: snap)
    try:
        monitoring.check_once()
        assert len(alerts) == 1 and "任务滞留" in alerts[0]
        monitoring.check_once()
        assert len(alerts) == 1  # 同签名冷却期内不重复
        snap["stuck_jobs"] = 2
        monitoring.check_once()
        assert len(alerts) == 2  # 问题加重（签名变化）立即告警
    finally:
        _cleanup()
