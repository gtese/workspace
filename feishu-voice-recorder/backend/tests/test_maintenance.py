import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
from app.maintenance import cleanup_expired, cleanup_orphan_files  # noqa: E402
from app.models import Recording, Segment  # noqa: E402
from app.storage import recording_dir  # noqa: E402


def test_cleanup_removes_audio_keeps_minutes(tmp_path: Path) -> None:
    db = SessionLocal()
    try:
        rec = Recording(owner_open_id="u_cleanup", title="老录音", scene="meeting")
        rec.transcript_json = '{"segments": []}'
        rec.summary_json = '{"summary": "保留的纪要"}'
        rec.created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=120)
        db.add(rec)
        db.commit()
        db.refresh(rec)
        d = recording_dir(rec.id)
        audio = d / "seg_000.wav"
        audio.write_bytes(b"RIFF....WAVE")
        db.add(Segment(recording_id=rec.id, idx=0, path=str(audio), size=12))
        db.commit()
        rid = rec.id
    finally:
        db.close()

    assert cleanup_expired(90) >= 1
    assert not d.exists()

    db = SessionLocal()
    try:
        rec = db.get(Recording, rid)
        assert rec is not None
        assert rec.summary_json and "保留的纪要" in rec.summary_json
        assert len(rec.segments) == 0
    finally:
        db.close()


def test_cleanup_keeps_recent() -> None:
    db = SessionLocal()
    try:
        rec = Recording(owner_open_id="u_recent", title="新录音", scene="memo")
        db.add(rec)
        db.commit()
        rid = rec.id
    finally:
        db.close()

    cleanup_expired(90)

    db = SessionLocal()
    try:
        assert db.get(Recording, rid) is not None
    finally:
        db.close()


def test_cleanup_orphan_dirs(tmp_path: Path) -> None:
    import os
    import time

    from app.storage import data_dir

    root = data_dir() / "recordings"
    root.mkdir(parents=True, exist_ok=True)

    orphan = root / "rec_orphan_xyz"
    orphan.mkdir(exist_ok=True)
    old = time.time() - 3 * 86400
    os.utime(orphan, (old, old))

    fresh = root / "rec_fresh_xyz"
    fresh.mkdir(exist_ok=True)

    removed = cleanup_orphan_files(older_than_days=1)
    assert removed >= 1
    assert not orphan.exists()
    assert fresh.exists()
    fresh.rmdir()


def test_backup_archive(tmp_path: Path) -> None:
    from app.maintenance import backup

    archive = backup(tmp_path / "bak", keep=3)
    assert archive.exists()
    assert archive.stat().st_size > 0

    import tarfile

    with tarfile.open(archive) as tar:
        names = tar.getnames()
    assert any(n.endswith("app.db") for n in names)
    from app.storage import data_dir

    if (data_dir() / "recordings").exists():
        assert any("recordings" in n for n in names)


def test_cleanup_stale_sessions_removes_empty_only() -> None:
    """停在上传前、又超过 24 小时的空录音要清掉；有分段的记录保留。"""
    from app.maintenance import cleanup_stale_sessions

    old = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2)
    db = SessionLocal()
    try:
        empty = Recording(owner_open_id="u_stale", title="空录音", scene="meeting")
        empty.created_at = old
        empty.updated_at = old
        db.add(empty)
        with_seg = Recording(
            owner_open_id="u_stale", title="有分段", scene="meeting", status="recording"
        )
        with_seg.created_at = old
        with_seg.updated_at = old
        db.add(with_seg)
        db.commit()
        db.refresh(with_seg)
        audio = with_seg_dir = recording_dir(with_seg.id) / "seg_000.wav"
        with_seg_dir.parent.mkdir(parents=True, exist_ok=True)
        audio.write_bytes(b"RIFF....WAVE")
        db.add(Segment(recording_id=with_seg.id, idx=0, path=str(audio), size=12))
        db.commit()
        empty_id, seg_id = empty.id, with_seg.id
    finally:
        db.close()

    removed, abandoned = cleanup_stale_sessions(24)
    assert (removed, abandoned) == (1, 0)

    db = SessionLocal()
    try:
        assert db.get(Recording, empty_id) is None
        assert db.get(Recording, seg_id) is not None
    finally:
        db.close()


def test_restore_drill_checks_db_audio_and_docs(tmp_path: Path) -> None:
    from app.db import SessionLocal
    from app.maintenance import backup, verify_backup
    from app.models import Document
    from app.storage import recording_dir

    db = SessionLocal()
    try:
        rec = Recording(owner_open_id="u_drill", title="恢复演练", scene="meeting", status="done")
        db.add(rec)
        db.commit()
        db.refresh(rec)
        audio = recording_dir(rec.id) / "seg_000.wav"
        audio.parent.mkdir(parents=True, exist_ok=True)
        audio.write_bytes(b"RIFF....WAVE")
        db.add(Segment(recording_id=rec.id, idx=0, path=str(audio), size=12))
        db.add(Document(recording_id=rec.id, doc_id="doc_x", url="https://example.com/x"))
        db.commit()
        rid = rec.id
    finally:
        db.close()

    archive = backup(tmp_path / "bak", keep=2)
    report = verify_backup(archive)
    assert report["ok"] is True, report
    assert report["db_integrity"] == "ok"
    assert report["recordings"] >= 1
    assert report["segments"] >= 1
    assert report["documents"] >= 1
    assert not report["missing_audio"]
    assert not report["orphan_docs"]

    # 损坏的备份必须判失败
    bad = tmp_path / "bad.tar.gz"
    bad.write_bytes(b"not a tar")
    assert verify_backup(bad)["ok"] is False

    db = SessionLocal()
    try:
        db.delete(db.get(Recording, rid))
        db.commit()
    finally:
        db.close()


def test_verify_backup_detects_missing_audio(tmp_path: Path) -> None:
    import sqlite3
    import tarfile

    from app.maintenance import verify_backup

    root = tmp_path / "src"
    root.mkdir()
    conn = sqlite3.connect(root / "app.db")
    try:
        conn.executescript(
            """
            CREATE TABLE recordings (id TEXT PRIMARY KEY);
            CREATE TABLE segments (recording_id TEXT, path TEXT);
            CREATE TABLE documents (recording_id TEXT, doc_id TEXT);
            CREATE TABLE drive_folders (open_id TEXT);
            INSERT INTO recordings VALUES ('rec_1');
            INSERT INTO segments VALUES ('rec_1', '/app/data/recordings/rec_1/seg_000.wav');
            INSERT INTO documents VALUES ('rec_1', 'doc_1');
            """
        )
        conn.commit()
    finally:
        conn.close()
    archive = tmp_path / "fm-backup-bad.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(root / "app.db", arcname="app.db")
    report = verify_backup(archive)
    assert report["ok"] is False
    assert report["missing_audio"] == ["rec_1/seg_000.wav"]


def test_scheduled_backup_writes_state_and_interval(monkeypatch, tmp_path: Path) -> None:
    from app import maintenance
    from app.config import get_settings

    settings = get_settings().model_copy(
        update={
            "backup_dir": str(tmp_path / "bak"),
            "backup_enabled": True,
            "backup_keep": 1,
            "backup_interval_seconds": 3600,
        }
    )
    monkeypatch.setattr(maintenance, "get_settings", lambda: settings)
    archive = maintenance.scheduled_backup()
    assert archive.exists()
    state = maintenance.backup_state(settings)
    assert state["ok"] is True
    assert state["archive"] == archive.name
    assert maintenance.maybe_scheduled_backup() is False  # 未到间隔
    # 把状态改成 2 小时前，应该再次触发
    from datetime import UTC, datetime, timedelta

    maintenance._write_backup_state(
        tmp_path / "bak",
        {"ok": True, "at": (datetime.now(UTC) - timedelta(hours=2)).isoformat()},
    )
    assert maintenance.maybe_scheduled_backup() is True


def test_monitoring_exposes_business_metrics() -> None:
    from app.monitoring import snapshot

    s = snapshot()
    for key in (
        "stuck_jobs", "failed_rate_24h", "dead_letter_24h", "retry_rate_24h",
        "folder_miss_24h", "doc_conflict_24h", "creds_ok", "backup_age_hours",
        "asr_p50_seconds", "asr_p95_seconds", "summary_p50_seconds",
        "summary_p95_seconds", "completion_rate_30d", "version",
    ):
        assert key in s, key
    assert "feishu_app_secret" not in s and "aliyun_api_key" not in s
