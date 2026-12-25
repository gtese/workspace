"""「AI录音」目录自愈：缓存 token 失效（员工删了目录）时自动重建。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import pipeline  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import DeliveryLog, DriveFolder, Recording  # noqa: E402


class FakeDocClient:
    def __init__(self, alive: set[str] | None = None, folder_ok: bool = True) -> None:
        self.alive = alive or set()
        self.created: list[str] = []
        self.folder_ok = folder_ok
        self.moved_to: list[str] = []

    def folder_alive(self, token: str) -> bool:
        return token in self.alive

    def create_user_folder(self, open_id: str, name: str = "AI录音") -> str:
        self.created.append(open_id)
        token = f"new-{len(self.created)}"
        self.alive.add(token)
        return token

    def create_minutes_doc(self, title, summary, share_url, open_id, folder_token="", owner_mode="personal", warning=""):  # noqa: ANN001, E501
        self.moved_to.append(folder_token)
        return {
            "document_id": "doc_fake",
            "url": "https://example.com/docx/doc_fake",
            "folder_ok": self.folder_ok,
        }


def test_resolve_folder_rebuilds_deleted_token() -> None:
    db = SessionLocal()
    try:
        db.merge(DriveFolder(open_id="u_heal_dead", folder_token="deleted-token"))
        db.commit()
        client = FakeDocClient(alive=set())
        token = pipeline._resolve_drive_folder(db, "u_heal_dead", client)
        assert token == "new-1"
        assert client.created == ["u_heal_dead"]
        row = db.get(DriveFolder, "u_heal_dead")
        assert row is not None and row.folder_token == "new-1"
    finally:
        db.close()


def test_resolve_folder_reuses_live_token() -> None:
    db = SessionLocal()
    try:
        db.merge(DriveFolder(open_id="u_heal_live", folder_token="alive-token"))
        db.commit()
        client = FakeDocClient(alive={"alive-token"})
        token = pipeline._resolve_drive_folder(db, "u_heal_live", client)
        assert token == "alive-token"
        assert client.created == []
    finally:
        db.close()


def test_resolve_folder_creates_when_missing() -> None:
    db = SessionLocal()
    try:
        client = FakeDocClient()
        token = pipeline._resolve_drive_folder(db, "u_heal_new", client)
        assert token == "new-1"
        row = db.get(DriveFolder, "u_heal_new")
        assert row is not None and row.folder_token == "new-1"
    finally:
        db.close()


def test_folder_miss_is_recorded(monkeypatch) -> None:
    """文档没进「AI录音」时要留痕，供看门狗告警。"""
    settings = get_settings().model_copy(update={"feishu_mode": "real"})
    monkeypatch.setattr(pipeline, "get_settings", lambda: settings)

    client = FakeDocClient(alive=set(), folder_ok=False)
    monkeypatch.setattr(pipeline, "FeishuDocClient", lambda: client)

    class FakeFeishu:
        def send_card(self, open_id, card):  # noqa: ANN001
            return {"message_id": "om_test"}

    monkeypatch.setattr(pipeline, "FeishuClient", FakeFeishu)

    db = SessionLocal()
    try:
        rec = Recording(owner_open_id="u_heal_miss", title="目录缺失", scene="meeting", status="summarizing")
        db.add(rec)
        db.commit()
        db.refresh(rec)
        rid = rec.id
        pipeline._distribute(db, rec, {"summary": "测试纪要"}, settings)
    finally:
        db.close()

    db = SessionLocal()
    try:
        rows = (
            db.query(DeliveryLog)
            .filter(DeliveryLog.recording_id == rid, DeliveryLog.channel == "feishu_doc_folder")
            .all()
        )
        assert len(rows) == 1
        assert rows[0].status == "failed"
        # 清场：避免这条 summarizing 记录被后续 requeue 用例捡回队列
        for row in db.query(DeliveryLog).filter(DeliveryLog.recording_id == rid).all():
            db.delete(row)
        rec = db.get(Recording, rid)
        if rec is not None:
            db.delete(rec)
        db.commit()
    finally:
        db.close()
