"""把 Recording 序列化为 API 输出（含签名音频 URL）。"""

import json
from datetime import UTC

from .. import storage
from ..coverage import capture_gap
from ..models import Recording
from ..schemas import RecordingOut
from ..security import signed_url


def speaker_map(rec: Recording) -> dict[str, str]:
    return {s.speaker: s.name for s in (rec.speaker_names or [])}


def iso_utc(value) -> str:
    """SQLite 里存的是 naive UTC，补上时区，前端才能正确本地化。"""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


def to_out(rec: Recording, include_detail: bool = False) -> RecordingOut:
    span, gap, warning = capture_gap(rec)
    data = RecordingOut(
        id=rec.id,
        title=rec.title,
        scene=rec.scene,
        status=rec.status,
        duration_sec=rec.duration_sec,
        session_span_seconds=span,
        capture_gap_seconds=gap,
        capture_warning=warning,
        created_at=iso_utc(rec.created_at),
        segment_count=len(rec.segments),
        next_segment_index=max((s.idx for s in rec.segments), default=-1) + 1,
        error=rec.error,
        attempt_count=rec.attempt_count or 0,
        max_attempts=rec.max_attempts or 3,
        next_retry_at=iso_utc(rec.next_attempt_at) if rec.next_attempt_at else None,
        cancel_requested=bool(rec.cancel_requested),
        updated_at=iso_utc(rec.updated_at) if rec.updated_at else None,
        sensitivity=rec.sensitivity or "normal",
        share_mode=rec.share_mode or "private",
        summary_version=(
            max((r.version for r in rec.summary_revisions), default=0)
            if hasattr(rec, "summary_revisions")
            else 0
        ),
        summary_edited=False,
    )
    if include_detail:
        data.transcript = (
            json.loads(rec.transcript_json).get("segments") if rec.transcript_json else None
        )
        if data.transcript:
            names = speaker_map(rec)
            data.transcript = [
                {**seg, "speaker": names.get(seg.get("speaker", ""), seg.get("speaker", ""))}
                for seg in data.transcript
            ]
        data.summary = json.loads(rec.summary_json) if rec.summary_json else None
        revisions = (
            sorted(rec.summary_revisions, key=lambda r: r.version)
            if hasattr(rec, "summary_revisions")
            else []
        )
        if revisions:
            data.summary_version = revisions[-1].version
            data.summary_edited = revisions[-1].source != "ai"
        idxs = sorted(s.idx for s in rec.segments)
        data.segment_indexes = idxs
        if idxs:
            data.gaps = [i for i in range(idxs[0], idxs[-1] + 1) if i not in set(idxs)]
        docs = rec.documents or []
        if docs:
            data.doc_url = docs[-1].url
        feishu_logs = [d for d in (rec.deliveries or []) if d.channel == "feishu"]
        if feishu_logs:
            data.feishu_status = feishu_logs[-1].status
        data.doc_conflict = any(
            d.channel == "feishu_doc_conflict" and d.status == "failed"
            for d in (rec.deliveries or [])
        )
        m4a = storage.merged_m4a_path(rec.id)
        wav = storage.merged_path(rec.id)
        audio_file = m4a if m4a.exists() else wav if wav.exists() else None
        if audio_file is not None:
            data.audio_url = signed_url(storage.rel_media_path(audio_file))
    return data
