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
