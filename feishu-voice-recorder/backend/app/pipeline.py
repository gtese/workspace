"""处理流水线：合并音频 → 转写 → 纪要 → 分发。

可靠性约定：
- 任务租约与心跳：每个阶段刷新 lease/heartbeat，看门狗据此发现卡死；
- 取消：阶段边界检查 cancel_requested，取消后不再继续/分发；
- 重试：异常时按 attempt_count 自动重排，达到 max_attempts 落为 failed（死信）；
- 分发幂等：文档复用同一篇并做人工修改冲突检测；卡片/邮件/网站回调先查
  已成功记录，重试不会重复发送。
"""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from . import audio, storage
from .asr import get_asr_provider
from .asr.base import AudioChunk
from .config import get_settings
from .coverage import capture_gap
from .db import SessionLocal
from .email_send import EmailSender, build_minutes_email
from .feishu import FeishuClient, build_minutes_card
from .feishu.docs import FeishuDocClient, summary_doc_hash
from .llm.summarize import SCENE_LABELS, summarize_with_meta
from .models import (
    STATUS_CANCELED,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_QUEUED,
    STATUS_SUMMARIZING,
    STATUS_TRANSCRIBED,
    STATUS_TRANSCRIBING,
    DeliveryLog,
    Document,
    DriveFolder,
    Employee,
    GlossaryTerm,
    Recording,
    SpeakerName,
    SummaryRevision,
    UsageEvent,
)
from .security import detail_url, hmac_sha256_hex, signed_url

log = logging.getLogger(__name__)

ACTIVE = (STATUS_TRANSCRIBING, STATUS_SUMMARIZING)


class JobCanceled(Exception):
    """用户取消任务。"""


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _clear_lease(rec: Recording) -> None:
    rec.lease_owner = ""
    rec.lease_expires_at = None
    rec.heartbeat_at = None


def _heartbeat(db: Session, rec: Recording, settings) -> None:  # noqa: ANN001
    now = _now()
    rec.heartbeat_at = now
    rec.lease_expires_at = now + timedelta(seconds=settings.worker_lease_seconds)
    db.commit()


def _cancel_requested(db: Session, recording_id: str) -> bool:
    row = (
        db.query(Recording.cancel_requested)
        .filter(Recording.id == recording_id)
        .first()
    )
    return bool(row and row[0])


def _check_cancel(db: Session, rec: Recording) -> None:
    if _cancel_requested(db, rec.id):
        raise JobCanceled(rec.id)


def requeue_interrupted() -> int:
    """服务重启后恢复：卡在处理中的任务重新排队（取消的落为已取消）。"""
    db: Session = SessionLocal()
    try:
        rows = (
            db.query(Recording)
            .filter(Recording.status.in_(ACTIVE))
            .all()
        )
        count = 0
        for rec in rows:
            if rec.cancel_requested:
                rec.status = STATUS_CANCELED
                rec.error = "已取消"
            else:
                rec.status = STATUS_QUEUED
                rec.error = "服务重启，已重新排队"
            _clear_lease(rec)
            count += 1
        db.commit()
        return count
    finally:
        db.close()


def process_recording(recording_id: str, worker_id: str = "") -> None:
    settings = get_settings()
    db: Session = SessionLocal()
    try:
        rec = db.get(Recording, recording_id)
        if rec is None:
            return
        # 同步模式（测试/调试）没有经过 worker 认领，这里补一次
        if rec.status == STATUS_QUEUED:
            rec.attempt_count = (rec.attempt_count or 0) + 1
            rec.lease_owner = worker_id or "sync"
            rec.lease_expires_at = _now() + timedelta(seconds=settings.worker_lease_seconds)
            rec.heartbeat_at = _now()
            rec.status = STATUS_TRANSCRIBING
            db.commit()
        elif rec.status not in ACTIVE:
            return
        _run(db, rec, settings)
    except JobCanceled:
        db.rollback()
        rec = db.get(Recording, recording_id)
        if rec is not None:
            rec.status = STATUS_CANCELED
            rec.error = "已取消"
            _clear_lease(rec)
            db.commit()
        log.info("任务已取消 %s", recording_id)
    except Exception as exc:  # noqa: BLE001 - 流水线需要兜底
        log.exception("处理失败 %s", recording_id)
        db.rollback()
        rec = db.get(Recording, recording_id)
        if rec is None:
            return
        attempt = rec.attempt_count or 0
        max_attempts = rec.max_attempts or settings.worker_max_attempts
        if rec.cancel_requested:
            rec.status = STATUS_CANCELED
            rec.error = "已取消"
        elif attempt < max_attempts:
            delay = settings.retry_backoff_seconds * max(1, attempt)
            rec.status = STATUS_QUEUED
            rec.error = f"第 {attempt} 次处理失败，将自动重试：{str(exc)[:1500]}"
            rec.next_attempt_at = _now() + timedelta(seconds=delay)
        else:
            rec.status = STATUS_FAILED
            rec.error = f"处理失败（已重试 {attempt} 次）：{str(exc)[:1500]}"
        _clear_lease(rec)
        db.commit()
    finally:
        db.close()


def _compact_audio(rec: Recording, seg_files: list[Path], wav: Path) -> bool:
    """转写完成后：WAV 转 AAC/m4a，删除分段文件，只留压缩后的合并文件。"""
    m4a = storage.merged_m4a_path(rec.id)
    try:
        audio.convert_to_m4a(wav, m4a)
    except Exception:  # noqa: BLE001
        log.exception("音频压缩失败，保留 WAV")
        return False
    wav_mb = wav.stat().st_size / 1048576
    wav.unlink(missing_ok=True)
    for path in seg_files:
        path.unlink(missing_ok=True)
    log.info("音频压缩完成 %s: %.1fMB -> %.1fMB", rec.id, wav_mb, m4a.stat().st_size / 1048576)
    return True


def _save_summary(db: Session, rec: Recording, summary: dict, source: str, by: str = "") -> None:
    rec.summary_json = json.dumps(summary, ensure_ascii=False)
    last = (
        db.query(SummaryRevision.version)
        .filter(SummaryRevision.recording_id == rec.id)
        .order_by(SummaryRevision.version.desc())
        .first()
    )
    version = (last[0] if last else 0) + 1
    db.add(
        SummaryRevision(
            recording_id=rec.id,
            version=version,
            summary_json=rec.summary_json,
            source=source,
            created_by=by,
        )
    )


def numbered_transcript(db: Session, rec: Recording) -> str:
    """与生成纪要时一致的带行号转写文本（用于局部重新生成时保持引用编号一致）。"""
    data = json.loads(rec.transcript_json or "{}")
    segs = data.get("segments") or []
    names = {
        x.speaker: x.name
        for x in db.query(SpeakerName).filter(SpeakerName.recording_id == rec.id).all()
    }
    return "\n".join(
        f"[seg {i}] {names.get(s.get('speaker', ''), s.get('speaker', ''))}：{s.get('text', '')}"
        for i, s in enumerate(segs)
    )


def _run(db: Session, rec: Recording, settings) -> None:  # noqa: ANN001
    segments = sorted(rec.segments, key=lambda s: s.idx)
    rec.status = STATUS_TRANSCRIBING
    rec.error = ""
    db.commit()
    _heartbeat(db, rec, settings)
    _check_cancel(db, rec)

    merged_wav = storage.merged_path(rec.id)
    merged_m4a = storage.merged_m4a_path(rec.id)
    seg_files = [Path(seg.path) for seg in segments]
    has_all_segments = bool(seg_files) and all(p.exists() for p in seg_files)

    if has_all_segments:
        t_merge = time.time()
        info = audio.merge(seg_files, merged_wav)
        log.info(
            "合并 %s: %.1f 秒音频 / %d 段，耗时 %.2fs",
            rec.id, info["duration"], len(segments), time.time() - t_merge,
        )
        rec.duration_sec = int(round(info["duration"]))
        source = merged_wav
        db.commit()
    elif merged_wav.exists():
        source = merged_wav
        if not rec.duration_sec:
            rec.duration_sec = int(round(audio.inspect(merged_wav)["duration"]))
            db.commit()
        log.info("复用已有合并音频 %s", rec.id)
    elif merged_m4a.exists():
        if not rec.duration_sec:
            raise RuntimeError("音频已压缩且缺少时长，无法重新处理")
        source = merged_m4a
        log.info("复用已压缩音频 %s", rec.id)
    else:
        raise RuntimeError("音频文件已清理，无法重新处理")

    _heartbeat(db, rec, settings)
    _check_cancel(db, rec)

    # 腾讯/阿里 filetrans 需要公网 URL
    public_url = signed_url(storage.rel_media_path(source), ttl=6 * 3600)
    chunks: list[AudioChunk] = []
    offset = 0.0
    for seg in segments:
        seg_path = Path(seg.path)
        if not seg_path.exists():
            offset += float(seg.duration_sec or 0.0)
            continue
        try:
            seg_url = signed_url(storage.rel_media_path(seg_path), ttl=6 * 3600)
        except ValueError:
            seg_url = ""
        chunks.append(
            AudioChunk(
                path=seg_path,
                public_url=seg_url,
                offset=offset,
                duration=float(seg.duration_sec or 0.0),
            )
        )
        offset += float(seg.duration_sec or 0.0)

    t_asr = time.time()
    transcript = get_asr_provider().transcribe(
        source, float(rec.duration_sec or 0.0), public_url, chunks=chunks
    )
    rec.asr_seconds = round(time.time() - t_asr, 3)
    log.info("转写 %s: %d 段文本，耗时 %.2fs", rec.id, len(transcript.segments), rec.asr_seconds)
    rec.transcript_json = json.dumps(transcript.to_dict(), ensure_ascii=False)
    rec.status = STATUS_TRANSCRIBED
    db.commit()
    _record_asr_usage(db, rec, transcript)
    _heartbeat(db, rec, settings)
    _check_cancel(db, rec)

    if source == merged_wav and merged_wav.exists():
        _compact_audio(rec, seg_files, merged_wav)

    rec.status = STATUS_SUMMARIZING
    db.commit()
    _heartbeat(db, rec, settings)
    names = {
        x.speaker: x.name
        for x in db.query(SpeakerName).filter(SpeakerName.recording_id == rec.id).all()
    }
    llm_text = "\n".join(
        f"[seg {i}] {names.get(s.speaker, s.speaker)}：{s.text}"
        for i, s in enumerate(transcript.segments)
    )
    glossary = [
        f"{g.term}={g.note}" if g.note else g.term
        for g in db.query(GlossaryTerm)
        .filter(GlossaryTerm.owner_open_id == rec.owner_open_id)
        .all()
    ]
    t_sum = time.time()
    summary, meta = summarize_with_meta(llm_text, rec.title, rec.scene, glossary=glossary)
    rec.summary_seconds = round(time.time() - t_sum, 3)
    rec.prompt_tokens = int(meta.get("prompt_tokens") or 0)
    rec.completion_tokens = int(meta.get("completion_tokens") or 0)
    rec.cost_yuan = meta.get("cost_yuan")
    rec.cost_source = str(meta.get("cost_source") or "unavailable")
    _save_summary(db, rec, summary, "ai")
    db.commit()
    _record_llm_usage(db, rec, meta)
    _heartbeat(db, rec, settings)
    _check_cancel(db, rec)

    _distribute(db, rec, summary, settings)
    _check_cancel(db, rec)
    rec.status = STATUS_DONE
    rec.error = ""
    _clear_lease(rec)
    db.commit()


def _summary_hash(summary: dict, detail: str, warning: str = "") -> str:
    return summary_doc_hash(summary, detail, warning)


def _record_asr_usage(db: Session, rec: Recording, transcript) -> None:  # noqa: ANN001
    raw = transcript.raw or {}
    usage = raw.get("usage") if isinstance(raw, dict) else None
    audio_seconds = float(rec.duration_sec or 0.0)
    db.add(
        UsageEvent(
            recording_id=rec.id,
            owner_open_id=rec.owner_open_id,
            kind="asr",
            provider=getattr(transcript, "provider", "") or "",
            model=str(raw.get("model") or "") if isinstance(raw, dict) else "",
            audio_seconds=audio_seconds,
            input_tokens=0,
            output_tokens=0,
            cost_yuan=None,
            cost_source="unavailable" if not usage else "provider",
        )
    )
    db.commit()


def _record_llm_usage(db: Session, rec: Recording, meta: dict) -> None:
    db.add(
        UsageEvent(
            recording_id=rec.id,
            owner_open_id=rec.owner_open_id,
            kind="llm",
            provider=str(meta.get("provider") or ""),
            model=str(meta.get("model") or ""),
            audio_seconds=0.0,
            input_tokens=int(meta.get("prompt_tokens") or 0),
            output_tokens=int(meta.get("completion_tokens") or 0),
            cost_yuan=meta.get("cost_yuan"),
            cost_source=str(meta.get("cost_source") or "unavailable"),
        )
    )
    db.commit()


def _resolve_drive_folder(db: Session, open_id: str, client: FeishuDocClient) -> str:
    """返回可用的「AI录音」目录 token；缓存失效时用应用身份重建。"""
    folder_token = ""

    try:
        from .feishu.folder_sync import sync_folder_from_user

        synced = sync_folder_from_user(open_id)
        if synced:
            folder_token = synced
    except Exception:  # noqa: BLE001
        log.exception("对齐 AI录音 目录失败（继续用缓存 token）")

    row = db.get(DriveFolder, open_id)
    if not folder_token and row and row.folder_token:
        folder_token = row.folder_token

    if folder_token and not client.folder_alive(folder_token):
        log.warning("「AI录音」目录已不可用，重建: %s", folder_token)
        folder_token = ""

    if not folder_token:
        folder_token = client.create_user_folder(open_id)

    if folder_token:
        if row is None:
            db.add(DriveFolder(open_id=open_id, folder_token=folder_token))
        elif row.folder_token != folder_token:
            row.folder_token = folder_token
        db.commit()
    return folder_token


def _has_sent(db: Session, recording_id: str, channel: str, target: str) -> bool:
    return (
        db.query(DeliveryLog.id)
        .filter(
            DeliveryLog.recording_id == recording_id,
            DeliveryLog.channel == channel,
            DeliveryLog.target == target,
            DeliveryLog.status == "sent",
        )
        .first()
        is not None
    )


def _record_delivery(
    db: Session, rec: Recording, channel: str, target: str, status: str, detail: str
) -> DeliveryLog:
    """同一 (录音, 渠道, 目标) 的失败重试复用同一行并累加 attempts，避免日志膨胀。"""
    row = (
        db.query(DeliveryLog)
        .filter(
            DeliveryLog.recording_id == rec.id,
            DeliveryLog.channel == channel,
            DeliveryLog.target == target,
            DeliveryLog.status != "sent",
        )
        .order_by(DeliveryLog.created_at.desc())
        .first()
    )
    if row is None:
        row = DeliveryLog(
            recording_id=rec.id, channel=channel, target=target,
            status=status, detail=detail[:2000], attempts=1,
        )
        db.add(row)
    else:
        row.status = status
        row.detail = detail[:2000]
        row.attempts = (row.attempts or 0) + 1
    db.commit()
    return row


def _distribute(db: Session, rec: Recording, summary: dict, settings) -> None:  # noqa: ANN001
    detail = detail_url(rec.id)
    _span, _gap, capture_warning = capture_gap(rec)

    # 1) 同步为飞书云文档（失败不阻塞卡片）
    doc_url = ""
    doc_hint = ""
    if settings.feishu_mode == "real" and settings.feishu_doc_enabled:
        try:
            client = FeishuDocClient()
            new_hash = _summary_hash(summary, detail, capture_warning)
            existing = (
                db.query(Document)
                .filter(Document.recording_id == rec.id)
                .order_by(Document.created_at.desc())
                .first()
            )
            if existing is not None and existing.doc_id:
                doc_url = existing.url
                if existing.content_hash == new_hash:
                    log.info("飞书文档内容未变化，跳过更新 %s", existing.doc_id)
                else:
                    remote_hash = None
                    try:
                        remote_hash = client.doc_text_hash(existing.doc_id)
                    except Exception:  # noqa: BLE001
                        log.exception("读取飞书文档当前内容失败")
                    if (
                        remote_hash is None
                        or not existing.content_hash
                        or remote_hash != existing.content_hash
                    ):
                        doc_hint = "⚠️ 飞书文档已被人工修改，本次未自动覆盖；新内容请以本页为准"
                        _record_delivery(
                            db, rec, "feishu_doc_conflict", existing.doc_id,
                            "failed", "飞书文档已被人工修改，禁止静默覆盖，已跳过更新",
                        )
                        log.warning("飞书文档 %s 存在人工修改冲突，跳过覆盖", existing.doc_id)
                    else:
                        try:
                            updated = client.replace_minutes_doc(
                                existing.doc_id, rec.title, summary, detail, capture_warning
                            )
                            if updated:
                                existing.content_hash = new_hash
                                existing.synced_at = _now()
                                if updated.get("url"):
                                    existing.url = updated["url"]
                                    doc_url = existing.url
                                db.commit()
                                _record_delivery(
                                    db, rec, "feishu_doc", existing.doc_id, "sent",
                                    "已更新同一篇飞书文档",
                                )
                        except Exception as exc:  # noqa: BLE001
                            log.exception("更新飞书文档失败")
                            _record_delivery(
                                db, rec, "feishu_doc", existing.doc_id, "failed",
                                str(exc)[:500],
                            )
                        doc_hint = "📁 已更新飞书云文档（同一篇，不重复创建）"
            else:
                folder_token = ""
                try:
                    folder_token = _resolve_drive_folder(db, rec.owner_open_id, client)
                except Exception:  # noqa: BLE001
                    log.exception("创建 AI录音 目录失败，文档将放在云盘根目录")
                    folder_token = ""
                owner_mode = settings.feishu_doc_owner_mode
                info = client.create_minutes_doc(
                    rec.title, summary, detail, rec.owner_open_id, folder_token,
                    owner_mode=owner_mode, warning=capture_warning,
                )
                doc_url = info["url"]
                if info.get("folder_ok"):
                    doc_hint = "📁 已保存到飞书云盘「AI录音」目录"
                else:
                    doc_hint = "📁 已保存到你的飞书云盘"
                    _record_delivery(
                        db, rec, "feishu_doc_folder", rec.owner_open_id, "failed",
                        "纪要文档未能放入「AI录音」目录，已放到云盘根目录",
                    )
                db.add(
                    Document(
                        recording_id=rec.id, doc_id=info["document_id"], url=doc_url,
                        content_hash=new_hash, synced_at=_now(), owner_mode=owner_mode,
                    )
                )
                db.commit()
                _record_delivery(db, rec, "feishu_doc", info["document_id"], "sent", doc_url)
                log.info("已同步飞书文档: %s", doc_url)
        except Exception as exc:  # noqa: BLE001
            log.exception("同步飞书文档失败")
            _record_delivery(
                db, rec, "feishu_doc", rec.owner_open_id, "failed", str(exc)[:500]
            )

    if _cancel_requested(db, rec.id):
        return

    # 2) 飞书卡片（幂等：已成功发送过则跳过）
    if capture_warning:
        doc_hint = f"⚠️ {capture_warning} {doc_hint}".strip()
    card = build_minutes_card(
        rec.title, SCENE_LABELS.get(rec.scene, "会议"), summary, detail, doc_url, doc_hint
    )
    if not _has_sent(db, rec.id, "feishu", rec.owner_open_id):
        try:
            result = FeishuClient().send_card(rec.owner_open_id, card)
            _record_delivery(
                db, rec, "feishu", rec.owner_open_id, "sent",
                json.dumps(result, ensure_ascii=False),
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("飞书推送失败")
            _record_delivery(
                db, rec, "feishu", rec.owner_open_id, "failed", str(exc)[:500]
            )

    if _cancel_requested(db, rec.id):
        return

    # 3) 公司网站回调（带幂等键；已成功过则跳过）
    if settings.website_callback_url and settings.website_callback_secret:
        if not _has_sent(db, rec.id, "website", settings.website_callback_url):
            payload = json.dumps(
                {
                    "event": "minutes.ready",
                    "recording": {
                        "id": rec.id,
                        "title": rec.title,
                        "scene": rec.scene,
                        "duration_sec": rec.duration_sec,
                        "owner_open_id": rec.owner_open_id,
                        "created_at": rec.created_at.isoformat(),
                    },
                    "summary": summary,
                    "session_span_seconds": rec.session_span_seconds,
                    "capture_warning": capture_warning,
                    "detail_url": detail,
                },
                ensure_ascii=False,
            ).encode()
            sig = hmac_sha256_hex(settings.website_callback_secret, payload)
            idem_key = f"minutes.ready:{rec.id}:{_summary_hash(summary, detail, capture_warning)}"
            status, detail_msg = "failed", ""
            for attempt in range(3):
                try:
                    resp = httpx.post(
                        settings.website_callback_url,
                        content=payload,
                        headers={
                            "Content-Type": "application/json",
                            "X-FM-Signature": sig,
                            "X-FM-Idempotency-Key": idem_key,
                        },
                        timeout=10,
                    )
                    if resp.status_code < 300:
                        status, detail_msg = "sent", f"HTTP {resp.status_code}"
                        break
                    detail_msg = f"HTTP {resp.status_code}"
                except httpx.HTTPError as exc:
                    detail_msg = str(exc)[:300]
                time.sleep(1 + attempt)
            _record_delivery(
                db, rec, "website", settings.website_callback_url, status, detail_msg
            )

    if _cancel_requested(db, rec.id):
        return

    # 4) 邮件（发给录音本人；已成功过则跳过）
    emp = db.get(Employee, rec.owner_open_id)
    if emp is not None and emp.email:
        if not _has_sent(db, rec.id, "email", emp.email):
            subject, html = build_minutes_email(rec.title, summary, detail, capture_warning)
            try:
                result = EmailSender().send(emp.email, subject, html)
                _record_delivery(
                    db, rec, "email", emp.email, "sent",
                    json.dumps(result, ensure_ascii=False),
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("邮件发送失败")
                _record_delivery(
                    db, rec, "email", emp.email, "failed", str(exc)[:500]
                )
