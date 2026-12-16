"""用户身份云盘自愈：必须请求 drive:drive，且把根目录历史纪要搬回「AI录音」。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
from app.feishu import folder_sync  # noqa: E402
from app.models import Document, DriveFolder, Recording  # noqa: E402


class _Resp:
    def __init__(self, data: dict) -> None:
        self._data = data

    def json(self) -> dict:
        return self._data


def test_frontend_requests_drive_scope() -> None:
    html = (Path(__file__).resolve().parents[2] / "web" / "recorder.html").read_text(encoding="utf-8")
    assert "const USER_SCOPES = ['drive:drive']" in html
    assert "scopeList: USER_SCOPES" in html
    assert "scopeList: []" not in html


def test_sync_moves_root_docs_with_user_token(monkeypatch) -> None:
    monkeypatch.setattr(folder_sync, "get_user_token", lambda open_id: "user-token")
    moves: list[tuple[str, str]] = []

    def fake_get(url, headers=None, params=None, timeout=None):
        assert headers and headers["Authorization"] == "Bearer user-token"
        folder = (params or {}).get("folder_token", "")
        if not folder:
            return _Resp({"code": 0, "data": {"files": [
                {"type": "folder", "name": "AI录音", "token": "folder_tok"},
                {"type": "docx", "name": "旧纪要", "token": "doc_root"},
                {"type": "docx", "name": "别的目录文档", "token": "doc_other"},
            ]}})
        return _Resp({"code": 0, "data": {"files": []}})

    def fake_post(url, headers=None, json=None, timeout=None):
        if "/move" in url:
            moves.append((url.rsplit("/", 2)[-2], (json or {}).get("folder_token", "")))
            return _Resp({"code": 0, "data": {}})
        return _Resp({"code": 0})

    monkeypatch.setattr(folder_sync.httpx, "get", fake_get)
    monkeypatch.setattr(folder_sync.httpx, "post", fake_post)
    monkeypatch.setattr(folder_sync.httpx, "delete", lambda *a, **k: _Resp({"code": 0}))

    db = SessionLocal()
    try:
        rec = Recording(owner_open_id="u_fs", title="自愈", scene="meeting", status="done")
        db.add(rec)
        db.commit()
        db.refresh(rec)
        db.add(Document(recording_id=rec.id, doc_id="doc_root", url="https://example.com/d"))
        db.add(Document(recording_id=rec.id, doc_id="doc_deleted", url="https://example.com/d2"))
        db.add(DriveFolder(open_id="u_fs", folder_token="folder_tok"))
        db.commit()
        rid = rec.id
    finally:
        db.close()

    assert folder_sync.sync_folder_from_user("u_fs") == "folder_tok"
    # 只移动在根目录里、且本系统记录过的 doc_root；不在根目录的 doc_other 不动
    assert ("doc_root", "folder_tok") in moves
    assert all(tok != "doc_other" for tok, _ in moves)

    db = SessionLocal()
    try:
        rec = db.get(Recording, rid)
        if rec is not None:
            db.delete(rec)
        row = db.get(DriveFolder, "u_fs")
        if row is not None:
            db.delete(row)
        db.commit()
    finally:
        db.close()
