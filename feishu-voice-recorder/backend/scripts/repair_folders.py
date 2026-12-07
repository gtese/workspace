"""检查 / 修复飞书云盘「AI录音」目录。

1. 缓存 token 失效（员工把目录删了）→ 用应用身份重建并写回 drive_folders
2. 掉到云盘根目录的历史纪要 → 搬回「AI录音」

用法：
  python scripts/repair_folders.py             # 只检查，打印计划
  python scripts/repair_folders.py --execute   # 实际执行
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
from app.feishu.docs import FeishuDocClient  # noqa: E402
from app.models import Document, DriveFolder, Recording  # noqa: E402


def main() -> int:
    execute = "--execute" in sys.argv
    client = FeishuDocClient()
    db = SessionLocal()
    try:
        owners = [r[0] for r in db.query(Recording.owner_open_id).distinct()]
        owners += [r[0] for r in db.query(DriveFolder.open_id).distinct()]
        for open_id in dict.fromkeys(owners):
            if not open_id or not open_id.startswith("ou_"):
                print(f"[跳过] {open_id!r}: 不是飞书 open_id（历史测试数据）")
                continue
            row = db.get(DriveFolder, open_id)
            token = row.folder_token if row else ""
            children = client.folder_children(token) if token else None
            docs = (
                db.query(Document)
                .join(Recording, Recording.id == Document.recording_id)
                .filter(Recording.owner_open_id == open_id)
                .all()
            )
            if children is None:
                print(f"[重建] {open_id}: 目录不可用（token={token or '无'}），待处理纪要 {len(docs)} 篇")
                if not execute:
                    continue
                try:
                    token = client.create_user_folder(open_id)
                except Exception as exc:  # noqa: BLE001
                    print(f"       重建失败: {exc}")
                    continue
                if row is None:
                    db.add(DriveFolder(open_id=open_id, folder_token=token))
                else:
                    row.folder_token = token
                db.commit()
                children = client.folder_children(token) or []
                print(f"       已重建 token={token}")
            inside = {f.get("token") for f in children}
            loose = [d for d in docs if d.doc_id not in inside]
            if loose:
                print(f"[移动] {open_id}: {len(loose)} 篇纪要在目录外")
                if execute:
                    for d in loose:
                        ok = client.move_doc(d.doc_id, token)
                        print(f"       {d.doc_id} -> {'ok' if ok else 'failed'}")
            else:
                print(f"[正常] {open_id}: 目录内 {len(children)} 个文件，纪要 {len(docs)} 篇")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
