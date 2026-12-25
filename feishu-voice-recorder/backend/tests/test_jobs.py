"""任务可靠性：租约恢复、自动重试/死信、取消、分发幂等与文档冲突保护。"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import pipeline  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.feishu.docs import summary_doc_hash  # noqa: E402
from app.models import (  # noqa: E402
    STATUS_CANCELED,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_QUEUED,
    DeliveryLog,
    Document,
    Employee,
    Recording,
    Segment,
)
from app.worker import Worker  # noqa: E402

from tests.test_audio import make_wav  # noqa: E402


def _rec_with_segment(db, owner: str, tmp_path: Path, **kw) -> str:
    rec = Recording(owner_open_id=owner, title="任务测试", scene="meeting", **kw)
    db.add(rec)
    db.commit()
    db.refresh(rec)
    p = make_wav(tmp_path / f"{rec.id}.wav", 1.0)
    db.add(Segment(recording_id=rec.id, idx=0, path=str(p), size=p.stat().st_size))
    db.commit()
    return rec.id


def _cleanup(rid: str) -> None:
    db = SessionLocal()
    try:
        rec = db.get(Recording, rid)
        if rec is not None:
            db.delete(rec)
            db.commit()
    finally:
        db.close()


def test_expired_lease_is_recovered(monkeypatch, tmp_path: Path) -> None:
    old = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=2)
    db = SessionLocal()
    try:
        rid = _rec_with_segment(
            db, "u_lease", tmp_path,
            status="transcribing", attempt_count=1, max_attempts=3,
            lease_owner="dead-worker", lease_expires_at=old, heartbeat_at=old,
        )
    finally:
        db.close()

    assert Worker().process_one() is True

    db = SessionLocal()
    try:
        rec = db.get(Recording, rid)
        assert rec.status == STATUS_DONE
        assert rec.attempt_count == 2
        assert rec.lease_owner == ""
    finally:
        db.close()
    _cleanup(rid)


def test_failure_retries_then_dead_letters(monkeypatch, tmp_path: Path) -> None:
    def boom(**kwargs):  # noqa: ANN003, ARG001
        raise RuntimeError("模拟转写失败")

    monkeypatch.setattr(pipeline, "get_asr_provider", lambda: type("P", (), {"transcribe": boom})())
    settings = get_settings().model_copy(update={"retry_backoff_seconds": 1})
    monkeypatch.setattr(pipeline, "get_settings", lambda: settings)

    db = SessionLocal()
    try:
        rid = _rec_with_segment(db, "u_retry", tmp_path, status=STATUS_QUEUED, max_attempts=2)
    finally:
        db.close()

    pipeline.process_recording(rid)
    db = SessionLocal()
    try:
        rec = db.get(Recording, rid)
        assert rec.status == STATUS_QUEUED
        assert rec.attempt_count == 1
        assert "自动重试" in rec.error
        assert rec.next_attempt_at is not None
    finally:
        db.close()

    pipeline.process_recording(rid)
    db = SessionLocal()
    try:
        rec = db.get(Recording, rid)
        assert rec.status == STATUS_FAILED
        assert rec.attempt_count == 2
        assert "已重试 2 次" in rec.error
    finally:
        db.close()
    _cleanup(rid)


def test_cancel_flag_stops_processing(tmp_path: Path) -> None:
    db = SessionLocal()
    try:
        rid = _rec_with_segment(
            db, "u_cancel", tmp_path, status=STATUS_QUEUED, cancel_requested=True
        )
    finally:
        db.close()

    pipeline.process_recording(rid)
    db = SessionLocal()
    try:
        rec = db.get(Recording, rid)
        assert rec.status == STATUS_CANCELED
    finally:
        db.close()
    _cleanup(rid)


def test_worker_skips_canceled_duplicate_click(tmp_path: Path) -> None:
    """重复点击取消/重试不应产生第二个任务：状态机只认终态。"""
    from app.main import app
    from fastapi.testclient import TestClient

    headers = {"X-Employee-Open-Id": "u_cancel_api"}
    with TestClient(app) as client:
        rid = client.post(
            "/api/v1/recordings", json={"title": "取消", "scene": "meeting"}, headers=headers
        ).json()["id"]
        wav = make_wav(tmp_path / "c.wav", 1.0)
        with wav.open("rb") as fh:
            client.post(
                f"/api/v1/recordings/{rid}/segments?idx=0",
                files={"file": ("c.wav", fh, "audio/wav")},
                headers=headers,
            )
        # finish 在同步模式下会直接跑完；先用 queued 状态模拟处理中
        db = SessionLocal()
        try:
            rec = db.get(Recording, rid)
            rec.status = STATUS_QUEUED
            db.commit()
        finally:
            db.close()
        r = client.post(f"/api/v1/recordings/{rid}/cancel", headers=headers)
        assert r.status_code == 200 and r.json()["status"] == STATUS_CANCELED
        r = client.post(f"/api/v1/recordings/{rid}/cancel", headers=headers)
        assert r.status_code == 409
        r = client.post(f"/api/v1/recordings/{rid}/retry", headers=headers)
        assert r.status_code == 200
        assert r.json()["status"] in (STATUS_QUEUED, STATUS_DONE)

    db = SessionLocal()
    try:
        db.delete(db.get(Recording, rid))
        db.commit()
    finally:
        db.close()


class FakeDocClient:
    def __init__(self, remote_hash: str | None = None) -> None:
        self.created: list[dict] = []
        self.updated: list[str] = []
        self.remote_hash = remote_hash
        self.doc_id = "doc_fake_1"

    def folder_alive(self, token: str) -> bool:
        return True

    def create_user_folder(self, open_id: str, name: str = "AI录音") -> str:
        return "folder_1"

    def create_minutes_doc(self, title, summary, share_url, open_id, folder_token="", owner_mode="personal", warning=""):  # noqa: ANN001, E501
        self.created.append({"folder": folder_token, "owner_mode": owner_mode})
        return {"document_id": self.doc_id, "url": "https://example.com/docx/doc_fake_1", "folder_ok": True}

    def doc_text_hash(self, doc_id: str) -> str | None:
        return self.remote_hash

    def replace_minutes_doc(self, doc_id, title, summary, share_url, warning=""):  # noqa: ANN001
        self.updated.append(doc_id)
        return {"updated": True}


class FakeFeishu:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def send_card(self, receive_id, card, receive_id_type="open_id"):  # noqa: ANN001
        self.sent.append(receive_id)
        return {"message_id": "om_1"}


def _dist_ctx(monkeypatch, tmp_path: Path, doc: FakeDocClient) -> tuple[FakeFeishu, dict]:
    settings = get_settings().model_copy(
        update={
            "feishu_mode": "real",
            "feishu_doc_enabled": True,
            "website_callback_url": "https://example.com/hook",
            "website_callback_secret": "s",
        }
    )
    monkeypatch.setattr(pipeline, "get_settings", lambda: settings)
    monkeypatch.setattr(pipeline, "FeishuDocClient", lambda: doc)
    feishu = FakeFeishu()
    monkeypatch.setattr(pipeline, "FeishuClient", lambda: feishu)
    calls = {"web": 0}

    class Resp:
        status_code = 200

    def fake_post(*args, **kwargs):  # noqa: ANN002, ANN003
        calls["web"] += 1
        return Resp()

    monkeypatch.setattr(pipeline.httpx, "post", fake_post)
    monkeypatch.setattr(pipeline.time, "sleep", lambda *_: None)
    return feishu, calls


def test_distribute_is_idempotent(monkeypatch, tmp_path: Path) -> None:
    doc = FakeDocClient()
    feishu, calls = _dist_ctx(monkeypatch, tmp_path, doc)
    settings = get_settings().model_copy(
        update={
            "feishu_mode": "real",
            "feishu_doc_enabled": True,
            "website_callback_url": "https://example.com/hook",
            "website_callback_secret": "s",
        }
    )
    summary = {"summary": "纪要内容", "key_points": ["要点一"], "todos": [], "decisions": [], "risks": []}
    db = SessionLocal()
    try:
        emp = db.get(Employee, "u_idem") or Employee(open_id="u_idem", name="张三", email="zs@example.com")
        db.add(emp)
        rid = _rec_with_segment(db, "u_idem", tmp_path, status="done")
        rec = db.get(Recording, rid)
        pipeline._distribute(db, rec, summary, settings)
        pipeline._distribute(db, rec, summary, settings)
        assert len(doc.created) == 1
        assert len(feishu.sent) == 1
        assert calls["web"] == 1
        assert db.query(Document).filter(Document.recording_id == rid).count() == 1
        sent_feishu = (
            db.query(DeliveryLog)
            .filter(
                DeliveryLog.recording_id == rid,
                DeliveryLog.channel == "feishu",
                DeliveryLog.status == "sent",
            )
            .count()
        )
        assert sent_feishu == 1
        sent_email = (
            db.query(DeliveryLog)
            .filter(
                DeliveryLog.recording_id == rid,
                DeliveryLog.channel == "email",
                DeliveryLog.status == "sent",
            )
            .count()
        )
        assert sent_email == 1
    finally:
        db.close()
    _cleanup(rid)


def test_doc_conflict_blocks_overwrite(monkeypatch, tmp_path: Path) -> None:
    doc = FakeDocClient(remote_hash="changed-by-human")
    feishu, calls = _dist_ctx(monkeypatch, tmp_path, doc)
    settings = get_settings().model_copy(
        update={
            "feishu_mode": "real",
            "feishu_doc_enabled": True,
            "website_callback_url": "",
            "website_callback_secret": "",
        }
    )
    summary = {"summary": "新内容", "key_points": [], "todos": [], "decisions": [], "risks": []}
    db = SessionLocal()
    try:
        rid = _rec_with_segment(db, "u_conflict", tmp_path, status="done")
        rec = db.get(Recording, rid)
        old_summary = {"summary": "旧内容", "key_points": [], "todos": [], "decisions": [], "risks": []}
        db.add(
            Document(
                recording_id=rid,
                doc_id="doc_fake_1",
                url="https://example.com/docx/doc_fake_1",
                content_hash=summary_doc_hash(old_summary, "http://127.0.0.1:8000/d/" + rid),
            )
        )
        db.commit()
        pipeline._distribute(db, rec, summary, settings)
        assert doc.updated == [], "检测到人工修改后不得覆盖"
        conflicts = (
            db.query(DeliveryLog)
            .filter(
                DeliveryLog.recording_id == rid,
                DeliveryLog.channel == "feishu_doc_conflict",
            )
            .all()
        )
        assert conflicts and conflicts[0].status == "failed"
    finally:
        db.close()
    _cleanup(rid)


def test_doc_update_when_remote_unchanged(monkeypatch, tmp_path: Path) -> None:
    settings = get_settings().model_copy(
        update={"feishu_mode": "real", "feishu_doc_enabled": True,
                "website_callback_url": "", "website_callback_secret": ""}
    )
    old_summary = {"summary": "旧内容", "key_points": [], "todos": [], "decisions": [], "risks": []}
    detail = "http://127.0.0.1:8000/d/placeholder"
    db = SessionLocal()
    try:
        rid = _rec_with_segment(db, "u_updatedoc", tmp_path, status="done")
        rec = db.get(Recording, rid)
        detail = "http://127.0.0.1:8000/d/" + rid
        old_hash = summary_doc_hash(old_summary, detail)
        doc = FakeDocClient(remote_hash=old_hash)
        monkeypatch.setattr(pipeline, "get_settings", lambda: settings)
        monkeypatch.setattr(pipeline, "FeishuDocClient", lambda: doc)
        monkeypatch.setattr(pipeline, "FeishuClient", lambda: FakeFeishu())
        db.add(
            Document(
                recording_id=rid, doc_id="doc_fake_1",
                url="https://example.com/docx/doc_fake_1", content_hash=old_hash,
            )
        )
        db.commit()
        new_summary = {"summary": "新内容", "key_points": [], "todos": [], "decisions": [], "risks": []}
        pipeline._distribute(db, rec, new_summary, settings)
        assert doc.updated == ["doc_fake_1"]
        assert doc.created == []
        row = db.query(Document).filter(Document.recording_id == rid).one()
        assert row.content_hash == summary_doc_hash(new_summary, detail)
    finally:
        db.close()
    _cleanup(rid)


def test_watermark_json_serializable() -> None:
    # 防止误改 detail_url 导致摘要哈希变化（文档更新幂等的锚点）
    s = {"summary": "s", "key_points": ["a"]}
    h = summary_doc_hash(s, "https://x/d/rec_1")
    assert isinstance(h, str) and len(h) == 32
    assert json.dumps({"h": h})
