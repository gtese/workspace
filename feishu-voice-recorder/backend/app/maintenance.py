"""后台维护：过期音频清理、孤儿文件回收、数据库+音频备份。"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import storage
from .config import get_settings
from .db import SessionLocal
from .models import Recording

log = logging.getLogger(__name__)
_stop = threading.Event()


def cleanup_expired(days: int | None = None) -> int:
    """删除超过保留期的音频文件与分段记录，返回处理的录音数。"""
    days = days or get_settings().retention_days
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)
    db = SessionLocal()
    count = 0
    try:
        rows = db.query(Recording).filter(Recording.created_at < cutoff).all()
        for rec in rows:
            shutil.rmtree(storage.recording_dir(rec.id), ignore_errors=True)
            rec.segments.clear()  # cascade 删除分段记录，纪要正文保留
            count += 1
        db.commit()
        if count:
            log.info("清理 %d 条过期音频（>%d 天）", count, days)
        return count
    finally:
        db.close()


def cleanup_stale_sessions(hours: int = 24, abandon_hours: int = 24 * 7) -> tuple[int, int]:
    """清理僵尸录音。

    1. 超过 N 小时没有任何分段的空录音（点了开始但没上传）→ 直接删除
    2. 有分段但超过 N 天没动静的「录音中」→ 标记 failed，避免列表里永久显示录音中

    返回 (删除条数, 标记失败条数)。
    """
    now = datetime.now(UTC).replace(tzinfo=None)
    cutoff = now - timedelta(hours=hours)
    abandon_cutoff = now - timedelta(hours=abandon_hours)
    db = SessionLocal()
    removed = abandoned = 0
    try:
        rows = (
            db.query(Recording)
            .filter(
                Recording.status.in_(("created", "recording")),
                Recording.updated_at < cutoff,
            )
            .all()
        )
        for rec in rows:
            if rec.segments:
                if rec.updated_at < abandon_cutoff:
                    rec.status = "failed"
                    rec.error = f"录音未完成（超过 {abandon_hours // 24} 天没有新的分段上传）"
                    abandoned += 1
                continue
            shutil.rmtree(storage.recording_dir(rec.id), ignore_errors=True)
            db.delete(rec)
            removed += 1
        db.commit()
        if removed or abandoned:
            log.info("清理空录音 %d 条（>%d 小时未上传），中断录音标记失败 %d 条", removed, hours, abandoned)
        return removed, abandoned
    finally:
        db.close()


def _loop(interval_seconds: int) -> None:
    while not _stop.is_set():
        try:
            maybe_scheduled_backup()
            cleanup_expired()
            cleanup_stale_sessions(24)
        except Exception:  # noqa: BLE001
            log.exception("后台维护失败")
        if _stop.wait(interval_seconds):
            break


def start_maintenance() -> None:
    interval = get_settings().retention_check_seconds
    threading.Thread(target=_loop, args=(interval,), name="fm-maintenance", daemon=True).start()


def stop_maintenance() -> None:
    _stop.set()


def cleanup_orphan_files(older_than_days: int = 1) -> int:
    """删除 data/recordings 下没有数据库记录、且超过 N 天的目录（异常中断残留）。"""
    db = SessionLocal()
    try:
        ids = {rid for (rid,) in db.query(Recording.id).all()}
    finally:
        db.close()

    root = get_settings().data_dir / "recordings"
    if not root.exists():
        return 0
    cutoff = time.time() - older_than_days * 86400
    count = 0
    for d in root.iterdir():
        if not d.is_dir() or d.name in ids:
            continue
        if d.stat().st_mtime > cutoff:
            continue
        shutil.rmtree(d, ignore_errors=True)
        count += 1
    if count:
        log.info("回收孤儿录音目录 %d 个", count)
    return count


def backups_dir(settings=None) -> Path:  # noqa: ANN001
    s = settings or get_settings()
    if s.backup_dir:
        return Path(s.backup_dir)
    return s.data_dir / "backups"


def _write_backup_state(out_dir: Path, state: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / ".last-backup.json.tmp"
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(out_dir / ".last-backup.json")


def backup_state(settings=None) -> dict:  # noqa: ANN001
    """读取最近一次备份的状态（存在 data/backups/.last-backup.json）。"""
    path = backups_dir(settings) / ".last-backup.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        at = data.get("at")
        if at:
            try:
                data["at_dt"] = datetime.fromisoformat(at).replace(tzinfo=None)
            except ValueError:
                data["at_dt"] = None
        return data
    except Exception:  # noqa: BLE001
        return {}


def backup(out_dir: Path | None = None, keep: int = 7) -> Path:
    """打包数据库 + 音频到 tar.gz，保留最近 keep 份。"""
    s = get_settings()
    out_dir = out_dir or backups_dir(s)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    tmp = out_dir / f".tmp-{ts}"
    tmp.mkdir()

    try:
        if s.is_sqlite:
            db_file = Path(s.db_url.removeprefix("sqlite:///"))
            if db_file.exists():
                src = sqlite3.connect(str(db_file))
                dst = sqlite3.connect(str(tmp / "app.db"))
                with dst:
                    src.backup(dst)
                src.close()
                dst.close()
        else:
            subprocess.run(
                ["pg_dump", "-Fc", "-f", str(tmp / "fm.dump"), s.database_url],
                check=True,
            )
        recordings = s.data_dir / "recordings"
        if recordings.exists():
            shutil.copytree(recordings, tmp / "recordings")
        archive = out_dir / f"fm-backup-{ts}.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(tmp, arcname=".")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    archives = sorted(out_dir.glob("fm-backup-*.tar.gz"), key=lambda p: p.stat().st_mtime)
    for old in archives[:-keep] if keep > 0 else []:
        old.unlink(missing_ok=True)
    log.info("备份完成: %s (%.1f MB)", archive, archive.stat().st_size / 1048576)
    return archive


def scheduled_backup() -> Path:
    """执行一次备份并写入状态文件（供定时任务与看门狗观测）。失败也会留痕后抛出。"""
    s = get_settings()
    out_dir = backups_dir(s)
    try:
        archive = backup(out_dir, s.backup_keep)
    except Exception as exc:  # noqa: BLE001
        _write_backup_state(
            out_dir, {"ok": False, "at": datetime.now(UTC).isoformat(), "error": str(exc)[:300]}
        )
        raise
    _write_backup_state(
        out_dir,
        {
            "ok": True,
            "at": datetime.now(UTC).isoformat(),
            "archive": archive.name,
            "size": archive.stat().st_size,
        },
    )
    return archive


def maybe_scheduled_backup() -> bool:
    """定时备份：距离上次成功备份超过 backup_interval_seconds（或从未备份）时执行。"""
    s = get_settings()
    if not s.backup_enabled:
        return False
    state = backup_state(s)
    last = state.get("at_dt")
    if state.get("ok") and last is not None:
        if (datetime.now(UTC).replace(tzinfo=None) - last).total_seconds() < s.backup_interval_seconds:
            return False
    try:
        scheduled_backup()
        return True
    except Exception:  # noqa: BLE001
        log.exception("定时备份失败")
        return False


def verify_backup(archive: Path) -> dict:
    """恢复演练/校验：解压到临时目录，校验 DB 完整性、音频文件与文档映射一致。"""
    archive = Path(archive)
    report: dict = {
        "ok": False,
        "archive": str(archive),
        "db_integrity": "",
        "recordings": 0,
        "segments": 0,
        "documents": 0,
        "drive_folders": 0,
        "missing_audio": [],
        "orphan_docs": [],
        "error": "",
    }
    if not archive.exists():
        report["error"] = "备份文件不存在"
        return report
    with tempfile.TemporaryDirectory(prefix="tv-restore-") as tmp:
        root = Path(tmp)
        try:
            with tarfile.open(archive, "r:gz") as tar:
                try:
                    tar.extractall(root, filter="data")
                except TypeError:  # 旧 Python 无 filter 参数
                    tar.extractall(root)
        except Exception as exc:  # noqa: BLE001
            report["error"] = f"解压失败: {exc}"
            return report
        db_file = root / "app.db"
        if not db_file.exists():
            report["error"] = "备份中缺少 app.db"
            return report
        try:
            conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
            try:
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                report["db_integrity"] = str(integrity)
                if str(integrity).lower() != "ok":
                    report["error"] = f"数据库完整性校验失败: {integrity}"
                    return report
                rec_ids = {r[0] for r in conn.execute("SELECT id FROM recordings")}
                report["recordings"] = len(rec_ids)
                seg_rows = list(conn.execute("SELECT recording_id, path FROM segments"))
                report["segments"] = len(seg_rows)
                for rec_id, seg_path in seg_rows:
                    normalized = (seg_path or "").replace("\\", "/")
                    marker = f"/recordings/{rec_id}/"
                    idx = normalized.find(marker)
                    if idx < 0:
                        # 非 data/recordings 下的历史路径不参与一致性判断
                        continue
                    name = normalized[idx + len(marker):]
                    rec_dir = root / "recordings" / rec_id
                    if (
                        not name
                        or not (rec_dir / name).exists()
                        and not (rec_dir / "merged.m4a").exists()
                        and not (rec_dir / "merged.wav").exists()
                    ):
                        report["missing_audio"].append(f"{rec_id}/{name}")
                docs = list(conn.execute("SELECT recording_id, doc_id FROM documents"))
                report["documents"] = len(docs)
                for rec_id, doc_id in docs:
                    if rec_id not in rec_ids:
                        report["orphan_docs"].append(f"{rec_id}/{doc_id}")
                report["drive_folders"] = conn.execute(
                    "SELECT COUNT(*) FROM drive_folders"
                ).fetchone()[0]
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            report["error"] = f"数据库校验失败: {exc}"
            return report
    report["ok"] = not report["missing_audio"] and not report["orphan_docs"] and not report["error"]
    return report


def restore_archive(archive: Path, target: Path) -> dict:
    """校验通过后把备份解压到 target（用于恢复演练或实际恢复目录）。"""
    report = verify_backup(archive)
    if not report.get("ok"):
        return report
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(Path(archive), "r:gz") as tar:
        try:
            tar.extractall(target, filter="data")
        except TypeError:
            tar.extractall(target)
    report["restored_to"] = str(target)
    return report
