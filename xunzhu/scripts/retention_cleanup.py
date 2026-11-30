#!/usr/bin/env python3
"""按保留期清理作业图片与讲解音频（供 cron 调用）。

运行方式（推荐在 edu-api 容器内，复用镜像依赖与 .env）：
  docker compose exec -T edu-api python /app/scripts/retention_cleanup.py --dry-run
  docker compose exec -T edu-api python /app/scripts/retention_cleanup.py

规则：
  - Exercise.created_at 早于 RETENTION_IMAGE_DAYS → 删除 image_keys 对应文件并清空列表
  - Attempt.created_at 早于 RETENTION_AUDIO_DAYS → 删除 audio_key 对应文件并置空
  - 仅处理本地存储（STORAGE_BACKEND=local）；删除失败的文件保留 key 以便下次重试
  - 默认 dry-run=false；失败（含部分删除错误）退出码 1，便于 cron 告警
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _locate_backend() -> Path | None:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[1],                 # 容器内 /app（scripts/ 的上级）
        here.parents[1] / "backend",     # 宿主机 /opt/edu-tutor/backend
        here.parents[2] / "backend" if len(here.parents) > 2 else None,
        Path("/app"),
    ]
    for candidate in candidates:
        if candidate and (candidate / "app" / "__init__.py").is_file():
            return candidate
    return None


def _human_bytes(num: int) -> str:
    value = float(num)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{num} B"


def main() -> int:
    parser = argparse.ArgumentParser(description="清理过期作业图片与音频")
    parser.add_argument("--image-days", type=int, default=None, help="作业图片保留天数（默认读 RETENTION_IMAGE_DAYS）")
    parser.add_argument("--audio-days", type=int, default=None, help="音频保留天数（默认读 RETENTION_AUDIO_DAYS）")
    parser.add_argument("--batch-size", type=int, default=100, help="每批处理记录数")
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()

    backend_dir = _locate_backend()
    if backend_dir is None:
        print("[cleanup][FAIL] 找不到 backend/app 包；请在 edu-api 容器内运行", file=sys.stderr)
        return 2
    sys.path.insert(0, str(backend_dir))

    try:
        from app.config import settings
        from app.db import SessionLocal
        from app.models import Attempt, Exercise
        from app.storage import get_storage
    except Exception as exc:  # pragma: no cover - 运行环境问题
        print(f"[cleanup][FAIL] 加载后端模块失败：{exc}", file=sys.stderr)
        return 2

    image_days = args.image_days if args.image_days is not None else settings.retention_image_days
    audio_days = args.audio_days if args.audio_days is not None else settings.retention_audio_days
    if image_days < 0 or audio_days < 0:
        print("[cleanup][FAIL] 保留天数不能为负", file=sys.stderr)
        return 2

    if settings.storage_backend != "local":
        print(
            f"[cleanup][FAIL] 当前 STORAGE_BACKEND={settings.storage_backend}，"
            "本脚本只实现 local 存储清理（S3 请用生命周期规则）",
            file=sys.stderr,
        )
        return 2

    now = datetime.now(timezone.utc)
    image_cutoff = now - timedelta(days=image_days)
    audio_cutoff = now - timedelta(days=audio_days)
    storage = get_storage()

    stats = {
        "scanned_exercises": 0,
        "cleared_exercises": 0,
        "deleted_images": 0,
        "scanned_attempts": 0,
        "cleared_attempts": 0,
        "deleted_audio": 0,
        "freed_bytes": 0,
        "errors": 0,
    }

    def remove_key(key: str) -> bool:
        try:
            path = storage.path(key)
            if not path.exists():
                return True
            size = path.stat().st_size if path.is_file() else 0
            if not args.dry_run:
                storage.delete(key)
            stats["freed_bytes"] += size
            return True
        except Exception as exc:  # 单文件失败不影响批处理
            stats["errors"] += 1
            print(f"[cleanup][WARN] 删除失败 {key!r}: {exc}", file=sys.stderr)
            return False

    print(
        f"[cleanup] 开始：图片>{image_days}天（{image_cutoff.isoformat()}），"
        f"音频>{audio_days}天（{audio_cutoff.isoformat()}），dry_run={args.dry_run}"
    )

    db = SessionLocal()
    try:
        last_id = 0
        while True:
            rows = (
                db.query(Exercise)
                .filter(Exercise.id > last_id, Exercise.created_at < image_cutoff)
                .order_by(Exercise.id)
                .limit(args.batch_size)
                .all()
            )
            if not rows:
                break
            for exercise in rows:
                keys = list(exercise.image_keys or [])
                if not keys:
                    continue
                stats["scanned_exercises"] += 1
                remaining = []
                for key in keys:
                    if remove_key(str(key)):
                        stats["deleted_images"] += 1
                    else:
                        remaining.append(key)
                if not args.dry_run:
                    exercise.image_keys = remaining
                if len(remaining) < len(keys):
                    stats["cleared_exercises"] += 1
            if not args.dry_run:
                db.commit()
            last_id = rows[-1].id
        if not args.dry_run:
            db.commit()

        last_id = 0
        while True:
            rows = (
                db.query(Attempt)
                .filter(
                    Attempt.id > last_id,
                    Attempt.created_at < audio_cutoff,
                    Attempt.audio_key.isnot(None),
                )
                .order_by(Attempt.id)
                .limit(args.batch_size)
                .all()
            )
            if not rows:
                break
            for attempt in rows:
                key = attempt.audio_key
                if not key:
                    continue
                stats["scanned_attempts"] += 1
                if remove_key(str(key)):
                    stats["deleted_audio"] += 1
                    if not args.dry_run:
                        attempt.audio_key = None
                    stats["cleared_attempts"] += 1
            if not args.dry_run:
                db.commit()
            last_id = rows[-1].id
        if not args.dry_run:
            db.commit()
    except Exception as exc:
        db.rollback()
        print(f"[cleanup][FAIL] 数据库处理失败：{exc}", file=sys.stderr)
        return 1
    finally:
        db.close()

    print(
        "[cleanup] 完成："
        f"作业记录 {stats['scanned_exercises']} 条 / 图片 {stats['deleted_images']} 个，"
        f"音频记录 {stats['scanned_attempts']} 条 / 音频 {stats['deleted_audio']} 个，"
        f"释放 {_human_bytes(stats['freed_bytes'])}，错误 {stats['errors']} 个"
    )
    if not args.dry_run:
        print(
            f"[cleanup] 清空引用：作业 {stats['cleared_exercises']} 条，音频 {stats['cleared_attempts']} 条"
        )
    return 1 if stats["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
