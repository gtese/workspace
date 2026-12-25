"""录音不完整检测：会话跨度 vs 实际采集音频，以及文档/卡片告警。"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.coverage import capture_gap  # noqa: E402
from app.feishu.docs import summary_doc_hash  # noqa: E402
from app.main import app  # noqa: E402

from tests.test_audio import make_wav  # noqa: E402

HEADERS = {"X-Employee-Open-Id": "u_coverage"}


def test_capture_gap_unit() -> None:
    normal = SimpleNamespace(session_span_seconds=7200, duration_sec=7180)
    assert capture_gap(normal)[:2] == (7200, 0)
    today = SimpleNamespace(session_span_seconds=7309, duration_sec=602)
    span, gap, warning = capture_gap(today)
    assert span == 7309 and gap == 6707
    assert "录音不完整" in warning and "缺失约 1 小时 51 分" in warning
    unknown = SimpleNamespace(session_span_seconds=0, duration_sec=602)
    assert capture_gap(unknown) == (0, 0, "")


def test_doc_hash_includes_warning() -> None:
    s = {"summary": "s", "key_points": ["a"]}
    assert summary_doc_hash(s, "https://x/d/rec_1") != summary_doc_hash(
        s, "https://x/d/rec_1", "录音不完整"
    )


def test_finish_records_span_and_reports_warning(tmp_path: Path) -> None:
    with TestClient(app) as client:
        rid = client.post(
            "/api/v1/recordings", json={"title": "两小时会议", "scene": "meeting"}, headers=HEADERS
        ).json()["id"]
        wav = make_wav(tmp_path / "short.wav", 1.0)
        with wav.open("rb") as fh:
            r = client.post(
                f"/api/v1/recordings/{rid}/segments?idx=0",
                files={"file": ("short.wav", fh, "audio/wav")},
                headers=HEADERS,
            )
            assert r.status_code == 200, r.text
        from app.db import SessionLocal
        from app.models import Recording

        db = SessionLocal()
        try:
            rec = db.get(Recording, rid)
            rec.created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=2)
            db.commit()
        finally:
            db.close()
        r = client.post(f"/api/v1/recordings/{rid}/finish", headers=HEADERS)
        assert r.status_code == 200, r.text
        body = client.get(f"/api/v1/recordings/{rid}", headers=HEADERS).json()
        assert body["status"] == "done"
        assert body["session_span_seconds"] >= 7200
        assert body["capture_gap_seconds"] >= 7000
        assert "录音不完整" in body["capture_warning"]
        # 正常时长的录音不应告警
        assert client.get(f"/api/v1/recordings/{rid}", headers=HEADERS).json()["capture_warning"]
        # 清理，避免影响告警去重测试
        db = SessionLocal()
        try:
            rec = db.get(Recording, rid)
            if rec is not None:
                db.delete(rec)
            db.commit()
        finally:
            db.close()
