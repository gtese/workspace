"""RQ Worker 入口：两个队列（parse / realtime）。

用法：
    python -m app.workers.worker parse
    python -m app.workers.worker realtime
    python -m app.workers.worker all
"""
from __future__ import annotations

import argparse
import logging
import sys

from app.config import settings
from app.workers.runner import QUEUE_PARSE, QUEUE_REALTIME

logger = logging.getLogger("xunzhu.worker")


def _redis():
    from redis import Redis

    return Redis.from_url(settings.redis_url, decode_responses=False)


def _queues(names: list[str]):
    from rq import Queue

    connection = _redis()
    return [Queue(name, connection=connection, default_timeout=settings.parse_job_timeout) for name in names]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="xunzhu RQ worker")
    parser.add_argument(
        "queue",
        nargs="?",
        default="all",
        choices=["parse", "realtime", "all"],
        help="监听哪个队列（默认 all）",
    )
    parser.add_argument("--burst", action="store_true", help="处理完当前队列后退出（测试/批处理）")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    if not settings.redis_url:
        logger.error("REDIS_URL 为空：worker 无法启动（本地请直接同步执行解析任务）")
        return 2

    names = [QUEUE_PARSE, QUEUE_REALTIME] if args.queue == "all" else [args.queue]
    try:
        from rq import Worker

        connection = _redis()
        worker = Worker(
            _queues(names),
            connection=connection,
            name=f"xunzhu-{args.queue}",
        )
        logger.info("worker 启动：queues=%s redis=%s", names, settings.redis_url.split("@")[-1])
        worker.work(burst=args.burst, with_scheduler=False)
    except Exception:
        logger.exception("worker 异常退出")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
