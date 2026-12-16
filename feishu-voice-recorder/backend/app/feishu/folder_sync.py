"""用员工 user_access_token 自动对齐「AI录音」目录。

场景：员工可能手动重命名/移动过云盘目录，导致本地缓存 token 失效。
员工下次登录时（或生成纪要前）自动：
1. 在个人云盘根目录找到名为「AI录音」的文件夹
2. 若里面还有嵌套的旧「AI录音」子目录，把内容上移并删除空目录
3. 把 token 写回 drive_folders，后续纪要直接放这里
"""

from __future__ import annotations

import logging

import httpx

from ..db import SessionLocal
from ..models import Document, DriveFolder, Recording
from ..user_tokens import get as get_user_token

log = logging.getLogger(__name__)
BASE = "https://open.feishu.cn/open-apis"
FOLDER_NAME = "AI录音"


def _list(h: dict, folder: str = "") -> list[dict]:
    params = {"page_size": 200}
    if folder:
        params["folder_token"] = folder
    r = httpx.get(f"{BASE}/drive/v1/files", headers=h, params=params, timeout=20)
    data = r.json()
    if data.get("code") != 0:
        raise RuntimeError(f"列目录失败: {data.get('code')} {data.get('msg')}")
    return data.get("data", {}).get("files", [])


def _move(h: dict, token: str, ftype: str, folder: str) -> bool:
    r = httpx.post(
        f"{BASE}/drive/v1/files/{token}/move",
        headers=h,
        json={"type": ftype, "folder_token": folder},
        timeout=20,
    )
    return r.json().get("code") == 0


def _delete_folder(h: dict, token: str) -> bool:
    r = httpx.delete(f"{BASE}/drive/v1/files/{token}", headers=h, params={"type": "folder"}, timeout=20)
    return r.json().get("code") == 0


def _move_root_docs(h: dict, open_id: str, folder_token: str, root: list[dict]) -> int:
    """把该员工历史上掉在云盘根目录的纪要（DB 有记录且确实在根目录）搬回「AI录音」。

    仅使用用户令牌（应用身份对员工个人云盘根目录没有权限），且只移动本系统记录过的文档，
    其他目录里用户手动整理过的文件不动。
    """
    root_tokens = {f.get("token") for f in root if f.get("token")}
    if not root_tokens:
        return 0
    db = SessionLocal()
    try:
        docs = (
            db.query(Document)
            .join(Recording, Recording.id == Document.recording_id)
            .filter(Recording.owner_open_id == open_id)
            .all()
        )
        loose = [d for d in docs if d.doc_id and d.doc_id in root_tokens]
    finally:
        db.close()
    moved = 0
    for d in loose:
        ok = _move(h, d.doc_id, "docx", folder_token)
        if ok:
            moved += 1
            log.info("已把云盘根目录的历史纪要搬回 AI录音: %s", d.doc_id)
        else:
            log.warning("搬回云盘根目录历史纪要失败: %s", d.doc_id)
    return moved


def sync_folder_from_user(open_id: str) -> str | None:
    token = get_user_token(open_id)
    if not token:
        return None
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        root = _list(h)
        outer = next(
            (f for f in root if f.get("type") == "folder" and f.get("name") == FOLDER_NAME), None
        )
        if not outer:
            return None
        # 合并嵌套的旧 AI录音 子目录
        children = _list(h, outer["token"])
        inner = next(
            (f for f in children if f.get("type") == "folder" and f.get("name") == FOLDER_NAME), None
        )
        if inner:
            for item in _list(h, inner["token"]):
                _move(h, item["token"], item.get("type", "docx"), outer["token"])
            _delete_folder(h, inner["token"])
            log.info("合并嵌套目录完成: %s", inner["token"])

        moved = _move_root_docs(h, open_id, outer["token"], root)
        if moved:
            log.info("根目录历史纪要搬回 %d 篇: %s", moved, open_id)

        db = SessionLocal()
        try:
            row = db.get(DriveFolder, open_id)
            if row is None:
                db.add(DriveFolder(open_id=open_id, folder_token=outer["token"]))
            else:
                row.folder_token = outer["token"]
            db.commit()
        finally:
            db.close()
        return outer["token"]
    except Exception:  # noqa: BLE001
        log.exception("自动对齐 AI录音 目录失败")
        return None
