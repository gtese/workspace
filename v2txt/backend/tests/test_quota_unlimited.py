"""不限额度模式：开启后任何账号都能开始任务，且不扣额度但保留用量记录。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import billing  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import UsageRecord, Wallet  # noqa: E402


def _wallet(db, org_id: str) -> float:
    row = db.get(Wallet, org_id)
    return round(row.minutes, 3) if row else 0.0


def test_unlimited_allows_zero_balance(monkeypatch, client) -> None:
    data = client.post(
        "/api/v1/auth/register",
        json={"email": "nolimit@example.com", "password": "Goodpass123", "name": "nolimit"},
    ).json()
    org_id = data["user"]["default_org_id"]
    headers = {"Authorization": "Bearer " + data["token"], "X-Org-Id": org_id}

    db = SessionLocal()
    try:
        db.query(Wallet).filter(Wallet.org_id == org_id).delete()
        db.commit()
        assert not billing.can_start_task(db, org_id)  # 0 额度：受限模式下会被拦
    finally:
        db.close()

    settings = get_settings()
    monkeypatch.setattr(settings, "quota_unlimited", True)

    db = SessionLocal()
    try:
        assert billing.can_start_task(db, org_id) is True
    finally:
        db.close()

    r = client.post("/api/v1/recordings", json={"title": "unlimited"}, headers=headers)
    assert r.status_code == 200, r.text
    rec_id = r.json()["id"]

    # 结算：不限额度时不扣额度，但 UsageRecord 仍然要写
    db = SessionLocal()
    try:
        before = _wallet(db, org_id)
        billing.charge_task(db, org_id, rec_id, 90.0, asr_cost_cny=0.02, llm_cost_cny=0.01)
        assert _wallet(db, org_id) == before
        usage = db.query(UsageRecord).filter(UsageRecord.recording_id == rec_id).first()
        assert usage is not None and usage.billed_minutes > 0
    finally:
        db.close()


def test_summary_flags_unlimited(monkeypatch, client) -> None:
    data = client.post(
        "/api/v1/auth/register",
        json={"email": "nolimit2@example.com", "password": "Goodpass123", "name": "nolimit2"},
    ).json()
    org_id = data["user"]["default_org_id"]
    headers = {"Authorization": "Bearer " + data["token"], "X-Org-Id": org_id}

    monkeypatch.setattr(get_settings(), "quota_unlimited", True)
    summary = client.get("/api/v1/billing/summary", headers=headers).json()
    assert summary["unlimited"] is True
    assert summary["low_balance"] is False

    me = client.get("/api/v1/me", headers=headers).json()
    assert me["unlimited"] is True
