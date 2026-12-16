"""DB 队列 worker：租约认领、心跳续租、超时恢复、自动重试与死信。

- 认领：`UPDATE ... WHERE status='queued' AND (next_attempt_at IS NULL OR <= now)`，
  或租约过期的 transcribing/summarizing（进程崩溃/卡死后的自动恢复）。
- 每次认领 attempt_count += 1；超过 max_attempts 不再重试，落为 failed（死信）。
- 处理过程由 pipeline 定期刷新 lease_expires_at/heartbeat_at；看门狗可观测。
- 保留 2 秒轮询；单进程多线程下靠 rowcount 保证不重复认领。
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update

from .config import get_settings
from .db import SessionLocal
from .models import (
    STATUS_FAILED,
    STATUS_QUEUED,
    STATUS_SUMMARIZING,
    STATUS_TRANSCRIBING,
    Recording,
)
from .pipeline import process_recording

log = logging.getLogger(__name__)

ACTIVE = (STATUS_TRANSCRIBING, STATUS_SUMMARIZING)


def naive_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Worker:
    def __init__(self, poll_seconds: float = 2.0, worker_id: str = "") -> None:
        self.poll_seconds = poll_seconds
        self.worker_id = worker_id or f"w-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="fm-worker", daemon=True)
        self._thread.start()
        log.info("worker 已启动 %s", self.worker_id)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def process_one(self) -> bool:
        """原子认领并处理一个任务；没有可处理任务返回 False。"""
        settings = get_settings()
        for _ in range(5):  # 过期且已到重试上限的任务直接落死信，继续找下一个
            db = SessionLocal()
            try:
                now = naive_now()
                due = or_(
                    and_(
                        Recording.status == STATUS_QUEUED,
                        or_(
                            Recording.next_attempt_at.is_(None),
                            Recording.next_attempt_at <= now,
                        ),
                    ),
                    and_(
                        Recording.status.in_(ACTIVE),
                        or_(
                            Recording.lease_expires_at.is_(None),
                            Recording.lease_expires_at < now,
                        ),
                    ),
                )
                row = db.execute(
                    select(Recording.id, Recording.status, Recording.attempt_count, Recording.max_attempts)
                    .where(due)
                    .order_by(Recording.created_at)
                    .limit(1)
                ).first()
                if row is None:
                    return False
                rid, status, attempts, max_attempts = row
                if status in ACTIVE and (attempts or 0) >= (max_attempts or 3):
                    res = db.execute(
                        update(Recording)
                        .where(
                            Recording.id == rid,
                            Recording.status == status,
                            (Recording.lease_expires_at.is_(None))
                            | (Recording.lease_expires_at < now),
                        )
                        .values(
                            status=STATUS_FAILED,
                            error=f"处理超时且已重试 {attempts} 次，已转入失败（可人工重试）",
                            lease_owner="",
                            lease_expires_at=None,
                            heartbeat_at=None,
                        )
                    )
                    db.commit()
                    if res.rowcount:
                        log.warning("任务 %s 租约过期且达到重试上限，标记失败", rid)
                    continue
                values = {
                    "status": STATUS_TRANSCRIBING,
                    "lease_owner": self.worker_id,
                    "lease_expires_at": now + timedelta(seconds=settings.worker_lease_seconds),
                    "heartbeat_at": now,
                    "attempt_count": Recording.attempt_count + 1,
                    "next_attempt_at": None,
                }
                if status == STATUS_QUEUED:
                    cond = and_(
                        Recording.id == rid,
                        Recording.status == STATUS_QUEUED,
                        or_(
                            Recording.next_attempt_at.is_(None),
                            Recording.next_attempt_at <= now,
                        ),
                    )
                else:
                    cond = and_(
                        Recording.id == rid,
                        Recording.status == status,
                        or_(
                            Recording.lease_expires_at.is_(None),
                            Recording.lease_expires_at < now,
                        ),
                    )
                res = db.execute(update(Recording).where(cond).values(**values))
                db.commit()
                if res.rowcount == 0:  # 被其他 worker 抢先
                    return False
            finally:
                db.close()
            process_recording(rid, worker_id=self.worker_id)
            return True
        return False

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                if self.process_one():
                    continue
            except Exception:  # noqa: BLE001
                log.exception("worker 处理异常")
            self._stop.wait(self.poll_seconds)


_workers: list[Worker] = []


def start_worker() -> list[Worker]:
    global _workers
    if not get_settings().worker_enabled:
        return []
    if not _workers:
        for _ in range(max(1, get_settings().worker_count)):
            w = Worker()
            w.start()
            _workers.append(w)
    return _workers


def stop_worker() -> None:
    global _workers
    for w in _workers:
        w.stop()
    _workers = []


def worker_alive() -> bool:
    """进程内 worker 线程存活情况（健康快照用）。"""
    return any(w._thread and w._thread.is_alive() for w in _workers)
