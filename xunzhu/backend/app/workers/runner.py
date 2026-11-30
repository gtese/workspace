"""任务入口：Redis 可用时投递 RQ，否则同步执行（本地开发/测试）。"""
from __future__ import annotations

import logging

from app.config import settings

logger = logging.getLogger(__name__)

QUEUE_PARSE = "parse"
QUEUE_REALTIME = "realtime"


def _redis():
    from redis import Redis

    return Redis.from_url(settings.redis_url, decode_responses=False)


def enqueue_parse(textbook_id: int) -> str:
    from app.workers.jobs import parse_textbook_job

    if settings.queue_enabled:
        from rq import Queue

        q = Queue(QUEUE_PARSE, connection=_redis(), default_timeout=settings.parse_job_timeout)
        job = q.enqueue(parse_textbook_job, textbook_id, job_timeout=settings.parse_job_timeout)
        return job.id
    parse_textbook_job(textbook_id)
    return "inline"


def enqueue_realtime(fn, *args) -> str:
    if settings.queue_enabled:
        from rq import Queue

        q = Queue(QUEUE_REALTIME, connection=_redis(), default_timeout=300)
        job = q.enqueue(fn, *args, job_timeout=300)
        return job.id
    fn(*args)
    return "inline"
