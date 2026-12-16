import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _probe_module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "ops_probe.py"
    spec = importlib.util.spec_from_file_location("ops_probe", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_probe_flags_business_problems() -> None:
    probe = _probe_module()
    ops = {
        "db_ok": True,
        "stuck_jobs": 2,
        "failed_24h": 5,
        "failed_rate_24h": 0.5,
        "folder_miss_24h": 1,
        "doc_conflict_24h": 1,
        "disk_free_gb": 2,
        "feishu_mode": "real",
        "creds_ok": False,
        "worker_alive": False,
        "last_backup_ok": True,
        "backup_age_hours": 50,
    }
    problems = probe.evaluate({"status": "ok", "db_ok": True}, ops)
    joined = "；".join(problems)
    for needle in ("任务滞留", "失败率", "文档未落位", "人工修改", "磁盘", "凭据", "worker", "备份"):
        assert needle in joined, needle


def test_probe_passes_healthy_snapshot() -> None:
    probe = _probe_module()
    ops = {
        "db_ok": True, "stuck_jobs": 0, "failed_24h": 0, "failed_rate_24h": 0,
        "folder_miss_24h": 0, "doc_conflict_24h": 0, "disk_free_gb": 100,
        "feishu_mode": "real", "creds_ok": True, "worker_alive": True,
        "last_backup_ok": True, "backup_age_hours": 2,
    }
    assert probe.evaluate({"status": "ok", "db_ok": True}, ops) == []


def test_ops_revoke_sessions_endpoint(monkeypatch, tmp_path) -> None:
    from app import main as main_mod
    from app.config import get_settings
    from app.main import app
    from fastapi.testclient import TestClient

    settings = get_settings().model_copy(update={"ops_token": "ops-secret"})
    monkeypatch.setattr(main_mod, "get_settings", lambda: settings)
    with TestClient(app) as client:
        assert client.post("/api/v1/ops/revoke-sessions", json={"open_id": "ou_x"}).status_code == 404
        r = client.post(
            "/api/v1/ops/revoke-sessions",
            json={"open_id": "ou_x"},
            headers={"X-Ops-Token": "ops-secret"},
        )
        assert r.status_code == 200
        assert r.json()["open_id"] == "ou_x"
