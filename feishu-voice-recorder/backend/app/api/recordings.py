import json
import shutil
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import or_
from sqlalchemy.orm import Session

from .. import audio, storage
from ..config import get_settings
from ..db import get_db
from ..feishu import FeishuClient, build_minutes_card
from ..llm.summarize import SCENE_LABELS
from ..models import (
    STATUS_CANCELED,
    STATUS_CREATED,
    STATUS_FAILED,
    STATUS_QUEUED,
    STATUS_RECORDING,
    GlossaryTerm,
    Recording,
    Segment,
    SpeakerName,
    SummaryRevision,
)
from ..pipeline import process_recording
from ..ratelimit import enforce
from ..schemas import (
    FinishOut,
    GlossaryIn,
    PolicyIn,
    RecordingCreate,
    RecordingOut,
    SearchHit,
    SendIn,
    ShareCreateIn,
    SpeakerRenameIn,
    SummaryEditIn,
    SummaryRegenerateIn,
)
from ..security import detail_url, share_url_until
from .deps import current_open_id
from .serializers import iso_utc, to_out

router = APIRouter(prefix="/api/v1", tags=["recordings"])

MAX_SEGMENT_BYTES = 120 * 1024 * 1024


def _gaps(rec: Recording) -> list[int]:
    idxs = sorted(s.idx for s in rec.segments)
    if not idxs:
        return []
    present = set(idxs)
    return [i for i in range(idxs[0], idxs[-1] + 1) if i not in present]


def _check_quota(db: Session, open_id: str) -> None:
    """单用户月度录音配额（0/未配置表示不限制）。"""
    limit = get_settings().monthly_minutes_per_user
    if not limit or limit <= 0:
        return
    now = datetime.now(UTC).replace(tzinfo=None)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = (
        db.query(Recording.duration_sec)
        .filter(
            Recording.owner_open_id == open_id,
            Recording.created_at >= start,
            Recording.status.in_(("done", "queued", "transcribing", "transcribed", "summarizing", "recording")),
        )
        .all()
    )
    used_minutes = sum(r[0] or 0 for r in rows) / 60
    if used_minutes >= limit:
        raise HTTPException(
            status_code=429,
            detail=f"本月录音时长配额已用完（{used_minutes:.1f}/{limit:.0f} 分钟），请联系管理员",
        )


def _owned(db: Session, recording_id: str, open_id: str) -> Recording:
    rec = db.get(Recording, recording_id)
    if rec is None or rec.owner_open_id != open_id:
        raise HTTPException(status_code=404, detail="录音不存在")
    return rec


@router.post("/recordings", response_model=RecordingOut)
def create_recording(
    body: RecordingCreate,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> RecordingOut:
    enforce(open_id, "create")
    _check_quota(db, open_id)
    rec = Recording(owner_open_id=open_id, title=body.title, scene=body.scene)
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return to_out(rec)


@router.get("/recordings", response_model=list[RecordingOut])
def list_recordings(
    open_id: str = Depends(current_open_id), db: Session = Depends(get_db)
) -> list[RecordingOut]:
    rows = (
        db.query(Recording)
        .filter(Recording.owner_open_id == open_id)
        .order_by(Recording.created_at.desc())
        .limit(100)
        .all()
    )
    return [to_out(r) for r in rows]


@router.get("/search", response_model=list[SearchHit])
def search_recordings(
    q: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> list[SearchHit]:
    q = q.strip()
    if not q:
        return []
    like = f"%{q}%"
    rows = (
        db.query(Recording)
        .filter(
            Recording.owner_open_id == open_id,
            or_(
                Recording.title.like(like),
                Recording.transcript_json.like(like),
                Recording.summary_json.like(like),
            ),
        )
        .order_by(Recording.created_at.desc())
        .limit(50)
        .all()
    )
    hits: list[SearchHit] = []
    for rec in rows:
        text = rec.transcript_json or ""
        idx = text.find(q)
        snippet = ""
        if idx >= 0:
            snippet = text[max(0, idx - 30): idx + 90].replace("\\n", " ")
        elif rec.summary_json:
            idx = rec.summary_json.find(q)
            snippet = rec.summary_json[max(0, idx - 30): idx + 90] if idx >= 0 else ""
        hits.append(
            SearchHit(
                id=rec.id,
                title=rec.title,
                status=rec.status,
                created_at=iso_utc(rec.created_at),
                snippet=snippet,
            )
        )
    return hits


@router.put("/recordings/{recording_id}/speakers", response_model=RecordingOut)
def rename_speakers(
    recording_id: str,
    body: SpeakerRenameIn,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> RecordingOut:
    enforce(open_id, "rename")
    rec = _owned(db, recording_id, open_id)
    for speaker, name in body.mapping.items():
        speaker = speaker.strip()[:20]
        name = (name or "").strip()[:50]
        if not speaker:
            continue
        row = (
            db.query(SpeakerName)
            .filter(SpeakerName.recording_id == rec.id, SpeakerName.speaker == speaker)
            .first()
        )
        if name and row:
            row.name = name
        elif name:
            db.add(SpeakerName(recording_id=rec.id, speaker=speaker, name=name))
        elif row:
            db.delete(row)
    db.commit()
    db.refresh(rec)
    return to_out(rec, include_detail=True)


@router.get("/stats")
def stats(open_id: str = Depends(current_open_id), db: Session = Depends(get_db)) -> dict:
    rows = db.query(Recording).filter(Recording.owner_open_id == open_id).all()
    minutes = sum(r.duration_sec for r in rows) / 60
    costs = [r.cost_yuan for r in rows if r.cost_yuan is not None]
    return {
        "recordings": len(rows),
        "minutes": round(minutes, 1),
        "done": sum(1 for r in rows if r.status == "done"),
        "failed": sum(1 for r in rows if r.status == "failed"),
        # 只统计真实账单/计费字段；没有则返回 None，不用配置单价臆算
        "cost_yuan": round(sum(costs), 2) if costs else None,
        "cost_note": "" if costs else "真实账单未接入，成本暂不可用",
    }


@router.get("/recordings/{recording_id}", response_model=RecordingOut)
def get_recording(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> RecordingOut:
    return to_out(_owned(db, recording_id, open_id), include_detail=True)


@router.post("/recordings/{recording_id}/segments", response_model=RecordingOut)
async def upload_segment(
    recording_id: str,
    idx: int,
    file: UploadFile = File(...),
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> RecordingOut:
    enforce(open_id, "segment")
    rec = _owned(db, recording_id, open_id)
    if rec.status not in (STATUS_CREATED, STATUS_RECORDING, STATUS_FAILED, STATUS_CANCELED):
        raise HTTPException(status_code=409, detail=f"当前状态不允许上传分段: {rec.status}")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="空文件")
    if len(data) > MAX_SEGMENT_BYTES:
        raise HTTPException(status_code=413, detail="分段超过 80MB")

    raw, digest = storage.save_segment_raw(rec.id, idx, data)
    wav_path = storage.segment_path(rec.id, idx)
    try:
        if audio.is_wav(raw):
            raw.replace(wav_path)
            info = audio.inspect(wav_path)
        else:
            info = audio.convert_to_wav(raw, wav_path)
            raw.unlink(missing_ok=True)
    except audio.WavError as exc:
        raw.unlink(missing_ok=True)
        wav_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    existing = next((s for s in rec.segments if s.idx == idx), None)
    if existing:
        existing.path = str(wav_path)
        existing.size = len(data)
        existing.sha256 = digest
        existing.duration_sec = info["duration"]
    else:
        db.add(
            Segment(
                recording_id=rec.id,
                idx=idx,
                path=str(wav_path),
                size=len(data),
                sha256=digest,
                duration_sec=info["duration"],
            )
        )
    if rec.status in (STATUS_FAILED, STATUS_CANCELED):
        rec.error = ""
        rec.attempt_count = 0
        rec.cancel_requested = False
        rec.next_attempt_at = None
    rec.status = STATUS_RECORDING
    db.commit()
    db.refresh(rec)
    return to_out(rec)


@router.delete("/recordings/{recording_id}")
def delete_recording(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> dict:
    """移除录音记录：删除音频/分段/纪要/分享，并尝试清理飞书文档下游副本。"""
    from ..feishu.docs import FeishuDocClient
    from ..models import Document

    enforce(open_id, "delete")
    rec = _owned(db, recording_id, open_id)
    if rec.status in ("queued", "transcribing", "summarizing"):
        raise HTTPException(status_code=409, detail="正在处理中，请稍后再移除")
    docs = db.query(Document).filter(Document.recording_id == rec.id).all()
    sent_channels = {
        d.channel
        for d in rec.deliveries
        if d.status == "sent" and d.channel in ("feishu", "email", "website")
    }
    doc_results = []
    settings = get_settings()
    client = FeishuDocClient() if (settings.feishu_mode == "real" and docs) else None
    for doc in docs:
        deleted = False
        if client is not None and doc.doc_id:
            try:
                deleted = client.delete_file(doc.doc_id)
            except Exception:  # noqa: BLE001
                deleted = False
        doc_results.append({"doc_id": doc.doc_id, "url": doc.url, "deleted": deleted})
    shutil.rmtree(storage.recording_dir(rec.id), ignore_errors=True)
    db.delete(rec)
    db.commit()
    return {
        "deleted": True,
        "downstream": {
            "documents": doc_results,
            "feishu_cards_sent": "feishu" in sent_channels,
            "email_sent": "email" in sent_channels,
            "website_callback_sent": "website" in sent_channels,
            "note": "已发出的飞书卡片/邮件/网站回调无法撤回；飞书文档已尝试同步删除",
        },
    }


@router.get("/recordings/{recording_id}/share")
def get_share_link(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> dict:
    from ..models import ShareRevocation

    enforce(open_id, "share")
    rec = _owned(db, recording_id, open_id)
    revoked = db.get(ShareRevocation, rec.id) is not None
    if (
        (rec.share_mode or "private") == "private"
        and not revoked
        and rec.status == "done"
        and rec.sensitivity != "confidential"
    ):
        # 首次获取分享链接默认生成「组织内登录可见」，不再默认匿名外链
        default_mode = get_settings().share_default_mode
        if default_mode == "external" and get_settings().share_external_allowed:
            rec.share_mode = "external"
            rec.share_expires_at = datetime.now(UTC).replace(tzinfo=None) + timedelta(
                days=get_settings().share_ttl_days
            )
        else:
            rec.share_mode = "org"
            rec.share_expires_at = None
        db.commit()
        db.refresh(rec)
    return _share_payload(rec, revoked)


def _share_payload(rec: Recording, revoked: bool) -> dict:
    now = datetime.now(UTC).replace(tzinfo=None)
    mode = rec.share_mode or "private"
    expires_at = rec.share_expires_at
    url = ""
    expires_iso = None
    if mode == "external" and expires_at is not None and expires_at > now:
        exp = int(expires_at.replace(tzinfo=UTC).timestamp())
        url = share_url_until(rec.id, exp)
        expires_iso = iso_utc(expires_at)
    elif mode == "org" and not revoked:
        url = detail_url(rec.id)
    if mode == "external" and (expires_at is None or expires_at <= now):
        mode = "private"
    return {
        "url": url,
        "mode": mode,
        "revoked": revoked,
        "expires_at": expires_iso,
        "allow_download": bool(rec.share_allow_download),
        "allow_copy": bool(rec.share_allow_copy),
        "sensitivity": rec.sensitivity or "normal",
    }


@router.post("/recordings/{recording_id}/share")
def create_share(
    recording_id: str,
    body: ShareCreateIn,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> dict:
    """创建分享：组织内登录可见（默认）或外部限时链接（1/7/30 天）。"""
    from ..models import ShareRevocation

    enforce(open_id, "share")
    rec = _owned(db, recording_id, open_id)
    if rec.status != "done":
        raise HTTPException(status_code=409, detail="纪要生成完成后才能分享")
    if rec.sensitivity == "confidential":
        raise HTTPException(status_code=400, detail="机密纪要不可分享")
    settings = get_settings()
    if body.mode == "external":
        if not settings.share_external_allowed:
            raise HTTPException(status_code=403, detail="外部分享已被管理员关闭")
        if not (1 <= body.days <= settings.share_max_ttl_days):
            raise HTTPException(
                status_code=400,
                detail=f"外部分享有效期须在 1-{settings.share_max_ttl_days} 天之间",
            )
        if rec.sensitivity == "sensitive" and body.days > 7:
            raise HTTPException(status_code=400, detail="敏感纪要外部分享最长 7 天")
        rec.share_expires_at = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=body.days)
    else:
        rec.share_expires_at = None
    rec.share_mode = body.mode
    rec.share_allow_download = body.allow_download
    rec.share_allow_copy = body.allow_copy
    row = db.get(ShareRevocation, rec.id)
    if row is not None:
        db.delete(row)
    db.commit()
    db.refresh(rec)
    return _share_payload(rec, False)


@router.put("/recordings/{recording_id}/policy")
def update_policy(
    recording_id: str,
    body: PolicyIn,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> dict:
    """设置敏感等级；机密级会同时关闭已有分享。"""
    enforce(open_id, "share")
    rec = _owned(db, recording_id, open_id)
    rec.sensitivity = body.sensitivity
    if body.sensitivity == "confidential":
        rec.share_mode = "private"
        rec.share_expires_at = None
    db.commit()
    return {"sensitivity": rec.sensitivity, "share_mode": rec.share_mode}


@router.get("/recordings/{recording_id}/share/accesses")
def share_accesses(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> list[dict]:
    """分享访问审计（最近 50 条）。"""
    from ..models import ShareAccess

    enforce(open_id, "share")
    rec = _owned(db, recording_id, open_id)
    rows = (
        db.query(ShareAccess)
        .filter(ShareAccess.recording_id == rec.id)
        .order_by(ShareAccess.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "at": iso_utc(r.created_at),
            "mode": r.mode,
            "open_id": r.open_id,
            "ip": r.ip,
            "ua": r.ua,
        }
        for r in rows
    ]


@router.post("/recordings/{recording_id}/share/revoke")
def revoke_share(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> dict:
    from ..models import ShareRevocation

    enforce(open_id, "share")
    rec = _owned(db, recording_id, open_id)
    if db.get(ShareRevocation, rec.id) is None:
        db.add(ShareRevocation(recording_id=rec.id))
        db.commit()
    return {"revoked": True}


@router.delete("/recordings/{recording_id}/share/revoke")
def unrevoke_share(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> dict:
    from ..models import ShareRevocation

    enforce(open_id, "share")
    rec = _owned(db, recording_id, open_id)
    row = db.get(ShareRevocation, rec.id)
    if row is not None:
        db.delete(row)
        db.commit()
    return {"revoked": False}


@router.post("/recordings/{recording_id}/send")
def send_to_chat(
    recording_id: str,
    body: SendIn,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> dict:
    """把纪要卡片转发到指定会话/个人（默认发给自己）。"""
    import json as _json

    from ..models import DeliveryLog

    enforce(open_id, "send")
    rec = _owned(db, recording_id, open_id)
    if rec.status != "done":
        raise HTTPException(status_code=409, detail="纪要还没生成完成")
    summary = _json.loads(rec.summary_json) if rec.summary_json else {}
    doc_url = rec.documents[-1].url if rec.documents else ""
    card = build_minutes_card(
        rec.title, SCENE_LABELS.get(rec.scene, "会议"), summary, detail_url(rec.id), doc_url
    )
    target = body.receive_id or rec.owner_open_id
    try:
        result = FeishuClient().send_card(target, card, receive_id_type=body.receive_id_type)
        status, detail = "sent", _json.dumps(result, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        status, detail = "failed", str(exc)[:500]
    db.add(
        DeliveryLog(
            recording_id=rec.id, channel="feishu", target=target,
            status=status, detail=detail,
        )
    )
    db.commit()
    return {"status": status, "target": target, "detail": detail}


@router.post("/recordings/{recording_id}/finish", response_model=FinishOut)
def finish_recording(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> FinishOut:
    enforce(open_id, "finish")
    rec = _owned(db, recording_id, open_id)
    if not rec.segments:
        raise HTTPException(status_code=400, detail="还没有上传任何分段")
    if rec.status == "done":
        return FinishOut(
            id=rec.id, status=rec.status, segment_count=len(rec.segments), gaps=_gaps(rec)
        )
    if rec.status in ("queued", "transcribing", "summarizing"):
        raise HTTPException(status_code=409, detail=f"正在处理中：{rec.status}")
    if rec.status == STATUS_CANCELED:
        raise HTTPException(status_code=409, detail="录音已取消，请点「重试」恢复")
    _check_quota(db, open_id)
    if not rec.session_span_seconds:
        created = rec.created_at
        if created.tzinfo is not None:
            created = created.replace(tzinfo=None)
        now = datetime.now(UTC).replace(tzinfo=None)
        rec.session_span_seconds = int(max(0, (now - created).total_seconds()))
    rec.attempt_count = 0
    rec.cancel_requested = False
    rec.next_attempt_at = None
    rec.error = ""
    rec.status = STATUS_QUEUED
    db.commit()
    if get_settings().sync_pipeline:  # 测试/调试：同步跑完
        process_recording(rec.id)
        db.refresh(rec)
    return FinishOut(
        id=rec.id, status=rec.status, segment_count=len(rec.segments), gaps=_gaps(rec)
    )


@router.post("/recordings/{recording_id}/rerun", response_model=FinishOut)
def rerun_recording(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> FinishOut:
    enforce(open_id, "finish")
    rec = _owned(db, recording_id, open_id)
    if not rec.segments:
        raise HTTPException(status_code=400, detail="没有音频分段")
    if rec.status in ("queued", "transcribing", "summarizing"):
        raise HTTPException(status_code=409, detail=f"正在处理中：{rec.status}")
    rec.attempt_count = 0
    rec.cancel_requested = False
    rec.next_attempt_at = None
    rec.lease_owner = ""
    rec.lease_expires_at = None
    rec.heartbeat_at = None
    rec.status = STATUS_QUEUED
    rec.error = ""
    db.commit()
    # worker 会在 2 秒内取走；sync 模式直接跑
    if get_settings().sync_pipeline:
        process_recording(rec.id)
    return FinishOut(
        id=rec.id, status=rec.status, segment_count=len(rec.segments), gaps=_gaps(rec)
    )


@router.post("/recordings/{recording_id}/cancel", response_model=FinishOut)
def cancel_recording(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> FinishOut:
    """取消任务：排队/未开始直接取消；处理中置取消标志，流水线在阶段边界停下。"""
    enforce(open_id, "finish")
    rec = _owned(db, recording_id, open_id)
    if rec.status in ("done", "failed", STATUS_CANCELED):
        raise HTTPException(status_code=409, detail=f"当前状态不可取消：{rec.status}")
    rec.cancel_requested = True
    if rec.status in ("created", "recording", "queued"):
        rec.status = STATUS_CANCELED
        rec.error = "已取消"
        rec.lease_owner = ""
        rec.lease_expires_at = None
        rec.heartbeat_at = None
    db.commit()
    return FinishOut(
        id=rec.id, status=rec.status, segment_count=len(rec.segments), gaps=_gaps(rec)
    )


@router.post("/recordings/{recording_id}/retry", response_model=FinishOut)
def retry_recording(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> FinishOut:
    """人工重试：失败/取消的任务重置重试计数后重新排队。"""
    enforce(open_id, "finish")
    rec = _owned(db, recording_id, open_id)
    if not rec.segments:
        raise HTTPException(status_code=400, detail="没有音频分段")
    if rec.status in ("queued", "transcribing", "summarizing"):
        raise HTTPException(status_code=409, detail=f"正在处理中：{rec.status}")
    if rec.status == "done":
        raise HTTPException(status_code=409, detail="已完成，如需重新生成请使用重新生成")
    rec.attempt_count = 0
    rec.cancel_requested = False
    rec.next_attempt_at = None
    rec.lease_owner = ""
    rec.lease_expires_at = None
    rec.heartbeat_at = None
    rec.error = ""
    rec.status = STATUS_QUEUED
    db.commit()
    if get_settings().sync_pipeline:
        process_recording(rec.id)
        db.refresh(rec)
    return FinishOut(
        id=rec.id, status=rec.status, segment_count=len(rec.segments), gaps=_gaps(rec)
    )


@router.put("/recordings/{recording_id}/summary", response_model=RecordingOut)
def edit_summary(
    recording_id: str,
    body: SummaryEditIn,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> RecordingOut:
    """人工编辑纪要：保存为新版本，不覆盖历史。"""
    from ..llm.summarize import _normalize
    from ..pipeline import _save_summary

    enforce(open_id, "summary")
    rec = _owned(db, recording_id, open_id)
    if rec.status != "done":
        raise HTTPException(status_code=409, detail="纪要尚未生成完成")
    normalized = _normalize(body.summary or {})
    _save_summary(db, rec, normalized, "user", open_id)
    db.commit()
    db.refresh(rec)
    return to_out(rec, include_detail=True)


@router.post("/recordings/{recording_id}/summary/regenerate", response_model=RecordingOut)
def regenerate_summary_section(
    recording_id: str,
    body: SummaryRegenerateIn,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> RecordingOut:
    """局部重新生成：只替换指定小节，保存为新版本。"""
    from ..llm.summarize import summarize_with_meta
    from ..pipeline import _save_summary, numbered_transcript

    enforce(open_id, "summary")
    rec = _owned(db, recording_id, open_id)
    if rec.status != "done":
        raise HTTPException(status_code=409, detail="纪要尚未生成完成")
    current = json.loads(rec.summary_json) if rec.summary_json else {}
    glossary = [
        f"{g.term}={g.note}" if g.note else g.term
        for g in db.query(GlossaryTerm)
        .filter(GlossaryTerm.owner_open_id == open_id)
        .all()
    ]
    try:
        result, meta = summarize_with_meta(
            numbered_transcript(db, rec),
            rec.title,
            rec.scene,
            glossary=glossary,
            only_section=body.section,
            instruction=body.instruction,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"重新生成失败: {str(exc)[:200]}") from exc
    current[body.section] = result.get(body.section)
    rec.summary_seconds = round(rec.summary_seconds or 0, 3)
    rec.prompt_tokens = (rec.prompt_tokens or 0) + int(meta.get("prompt_tokens") or 0)
    rec.completion_tokens = (rec.completion_tokens or 0) + int(meta.get("completion_tokens") or 0)
    _save_summary(db, rec, current, f"partial:{body.section}", open_id)
    db.commit()
    db.refresh(rec)
    return to_out(rec, include_detail=True)


@router.get("/recordings/{recording_id}/summary/revisions")
def list_summary_revisions(
    recording_id: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> list[dict]:
    """纪要版本历史（最新在前）。"""
    rec = _owned(db, recording_id, open_id)
    rows = (
        db.query(SummaryRevision)
        .filter(SummaryRevision.recording_id == rec.id)
        .order_by(SummaryRevision.version.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "version": r.version,
            "source": r.source,
            "created_at": iso_utc(r.created_at),
            "summary": json.loads(r.summary_json) if r.summary_json else {},
        }
        for r in rows
    ]


@router.get("/glossary")
def list_glossary(
    open_id: str = Depends(current_open_id), db: Session = Depends(get_db)
) -> list[dict]:
    rows = (
        db.query(GlossaryTerm)
        .filter(GlossaryTerm.owner_open_id == open_id)
        .order_by(GlossaryTerm.term)
        .all()
    )
    return [{"term": r.term, "note": r.note} for r in rows]


@router.put("/glossary")
def upsert_glossary(
    body: GlossaryIn,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> dict:
    """新增/更新术语（同名覆盖），最多 200 条。"""
    enforce(open_id, "glossary")
    term = body.term.strip()
    note = (body.note or "").strip()
    if not term:
        raise HTTPException(status_code=400, detail="术语不能为空")
    row = (
        db.query(GlossaryTerm)
        .filter(GlossaryTerm.owner_open_id == open_id, GlossaryTerm.term == term)
        .first()
    )
    if row is None:
        count = db.query(GlossaryTerm).filter(GlossaryTerm.owner_open_id == open_id).count()
        if count >= 200:
            raise HTTPException(status_code=400, detail="术语表最多 200 条")
        db.add(GlossaryTerm(owner_open_id=open_id, term=term, note=note))
    else:
        row.note = note
    db.commit()
    return {"term": term, "note": note}


@router.delete("/glossary/{term}")
def delete_glossary(
    term: str,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> dict:
    enforce(open_id, "glossary")
    row = (
        db.query(GlossaryTerm)
        .filter(GlossaryTerm.owner_open_id == open_id, GlossaryTerm.term == term)
        .first()
    )
    if row is not None:
        db.delete(row)
        db.commit()
    return {"deleted": True}
