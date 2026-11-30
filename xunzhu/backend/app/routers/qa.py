"""教材问答 SSE。"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_db
from app.deps import require_roles
from app.models import User
from app.routers._common import sse
from app.schemas import QAIn
from app.services import usage
from app.services.retrieval import prepare_qa
from app.services.tutor import stream_qa

router = APIRouter(prefix="/api/qa", tags=["qa"])
logger = logging.getLogger(__name__)

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}
_NO_HIT_TEXT = "教材未覆盖该内容"


@router.post("/stream")
def qa_stream(
    payload: QAIn,
    current: User = Depends(require_roles("student")),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    usage.assert_budget(db)
    usage.check_rate_limit(db, current.id, "qa")

    user_id = current.id
    question = payload.question
    subject = payload.subject
    textbook_id = payload.textbook_id

    def event_stream():
        stream_db = SessionLocal()
        try:
            student = stream_db.get(User, user_id)
            if student is None:
                yield sse("error", {"message": "用户不存在"})
                return
            try:
                hits = prepare_qa(stream_db, student, question, subject, textbook_id)
            except Exception:
                logger.exception("问答检索失败 user=%s", user_id)
                yield sse("error", {"message": "教材检索失败，请稍后重试"})
                return

            if not hits:
                yield sse("meta", {"citations": [], "hits": 0})
                yield sse("delta", {"text": _NO_HIT_TEXT})
                yield sse("done", {"text": _NO_HIT_TEXT, "citations": []})
                return

            citations = [hit.as_citation() for hit in hits]
            yield sse("meta", {"citations": citations, "hits": len(hits)})
            parts: list[str] = []
            try:
                for delta in stream_qa(stream_db, student, question, hits):
                    if not delta:
                        continue
                    parts.append(delta)
                    yield sse("delta", {"text": delta})
            except Exception:
                logger.exception("问答生成失败 user=%s", user_id)
                yield sse("error", {"message": "回答生成失败，请稍后重试"})
                return
            yield sse("done", {"text": "".join(parts), "citations": citations})
        finally:
            stream_db.close()

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=_SSE_HEADERS)
