from __future__ import annotations

import logging
import uuid

from app.db import session_scope
from app.models import Job, Textbook
from app.services.pdf_parser import parse_textbook

logger = logging.getLogger(__name__)


def _current_rq_job_id() -> str | None:
    try:
        from rq import get_current_job

        job = get_current_job()
        return job.id if job is not None else None
    except Exception:  # rq 不在 worker 上下文或未安装
        return None


def _resolve_job(db, textbook_id: int, job_id: str | None) -> Job:
    job = db.get(Job, job_id) if job_id else None
    if job is None:
        # 同步执行（REDIS_URL 为空）时 router 可能已建 queued 记录，按 ref_id 取最新一条
        job = (
            db.query(Job)
            .filter(Job.kind.in_(("parse", "parse_textbook")), Job.ref_id == textbook_id)
            .order_by(Job.created_at.desc())
            .first()
        )
    if job is None:
        job = Job(
            id=job_id or uuid.uuid4().hex,
            kind="parse_textbook",
            ref_id=textbook_id,
            status="queued",
            progress=0,
            total=0,
        )
        db.add(job)
        db.flush()
    return job


def parse_textbook_job(textbook_id: int, job_id: str | None = None) -> dict:
    """解析教材并维护 jobs 状态：queued → running → done/failed。"""
    with session_scope() as db:
        job = _resolve_job(db, textbook_id, job_id or _current_rq_job_id())
        job.status = "running"
        job.error = None
        job.progress = 0
        textbook = db.get(Textbook, textbook_id)
        if textbook is not None and textbook.page_count:
            job.total = int(textbook.page_count)
        db.commit()
        job_id = job.id

        def _progress(done: int, total: int) -> None:
            with session_scope() as progress_db:
                row = progress_db.get(Job, job_id)
                if row is None:
                    return
                row.status = "running"
                row.progress = int(done)
                row.total = int(total)
                progress_db.commit()

        try:
            stats = parse_textbook(db, textbook_id, progress=_progress)
        except Exception as exc:
            logger.exception("parse_textbook_job failed textbook=%s", textbook_id)
            db.rollback()
            job = db.get(Job, job_id)
            if job is not None:
                job.status = "failed"
                job.error = str(exc)[:2000]
                db.commit()
            return {"ok": False, "error": str(exc)}

        job = db.get(Job, job_id)
        if job is not None:
            if textbook is not None:
                db.refresh(textbook)
                job.total = int(textbook.page_count or job.total or 0)
            job.progress = int(stats.get("processed") or job.progress or 0)
            failed = int(stats.get("failed") or 0)
            total_pages = int(stats.get("total_pages") or 0)
            fatal = stats.get("fatal_error") or stats.get("chunks_error")
            if fatal or (total_pages and failed >= total_pages):
                job.status = "failed"
                job.error = str(fatal or "全部页面解析失败")[:2000]
                job.result = {"parse_stats": stats}
                db.commit()
                return {"ok": False, "error": job.error, "parse_stats": stats}
            job.status = "done"
            job.result = {"parse_stats": stats}
            job.error = None
            db.commit()
        return {"ok": True, "parse_stats": stats}
