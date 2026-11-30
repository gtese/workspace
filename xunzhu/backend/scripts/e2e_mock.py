"""端到端冒烟（Mock 模式，不访问外部网络）。

    cd backend && ./.venv/bin/python scripts/e2e_mock.py

覆盖：开发登录 → 教材列表 → 教材问答 SSE → 作业上传 → OCR → 确认 → 分步讲解 SSE
→ 错题本 → 家长只读视图 → 管理端统计 → 文件签名 URL。
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TMP = tempfile.mkdtemp(prefix="xunzhu-e2e-")
os.environ.update(
    {
        "APP_ENV": "test",
        "AI_MOCK": "1",
        "DEV_AUTH": "1",
        "APP_SECRET_KEY": "e2e-secret-key-not-for-production",
        "DATABASE_URL": f"sqlite:///{TMP}/e2e.db",
        "STORAGE_LOCAL_DIR": f"{TMP}/files",
        "REDIS_URL": "",
    }
)

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed_demo import create_demo  # noqa: E402

PASS = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    if not cond:
        print(f"FAIL {name} {detail}")
        raise SystemExit(1)
    PASS += 1
    print(f"PASS {name}")


def sse_events(resp) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    name = "message"
    for raw in resp.iter_lines():
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        line = raw.strip()
        if line.startswith("event:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            try:
                payload = json.loads(line.split(":", 1)[1].strip())
            except json.JSONDecodeError:
                payload = {"raw": line}
            events.append((name, payload))
    return events


def login(client: TestClient, open_id: str) -> dict[str, str]:
    resp = client.post("/api/auth/dev", json={"open_id": open_id})
    check(f"login {open_id}", resp.status_code == 200, resp.text)
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def jpeg_bytes() -> bytes:
    img = Image.new("RGB", (900, 1200), "white")
    for y in range(80, 1000, 60):
        for x in range(80, 820, 12):
            img.putpixel((x, y), (20, 20, 20))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def main() -> None:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    create_demo()

    with TestClient(app) as client:
        student_headers = login(client, "dev-student")
        admin_headers = login(client, "dev-admin")
        parent_headers = login(client, "dev-parent")

        # 1. 教材
        books = client.get("/api/textbooks", headers=student_headers).json()
        check("教材列表", isinstance(books, list) and len(books) >= 1, str(books)[:200])
        book_id = books[0]["id"]

        # 2. 问答 SSE
        with client.stream(
            "POST",
            "/api/qa/stream",
            json={"question": "牛顿第二定律的公式是什么？存在摩擦力时怎么算加速度？"},
            headers=student_headers,
        ) as resp:
            check("问答 SSE 状态码", resp.status_code == 200)
            events = sse_events(resp)
        kinds = [e[0] for e in events]
        check("问答 SSE 事件", "meta" in kinds and "delta" in kinds and "done" in kinds, str(kinds))
        meta = next(p for k, p in events if k == "meta")
        check("问答带回引用", len(meta.get("citations", [])) >= 1, str(meta)[:200])
        done = next(p for k, p in events if k == "done")
        check("问答有正文", len(done.get("text", "")) > 10, str(done)[:200])

        # 3. 作业上传
        files = [("files", ("homework.jpg", jpeg_bytes(), "image/jpeg"))]
        resp = client.post("/api/exercises", files=files, headers=student_headers)
        check("作业上传", resp.status_code in (200, 201), resp.text[:300])
        exercise = resp.json()
        exercise_id = exercise["id"]
        check("上传返回图片", len(exercise.get("image_keys", [])) == 1)

        # 4. OCR
        resp = client.post(f"/api/exercises/{exercise_id}/ocr", headers=student_headers)
        check("OCR 识别", resp.status_code == 200, resp.text[:300])
        ocr = resp.json()
        check("OCR 切题", len(ocr.get("questions", [])) >= 1, str(ocr)[:300])

        # 5. 确认
        questions = ocr["questions"]
        resp = client.post(
            f"/api/exercises/{exercise_id}/confirm",
            json={"questions": questions},
            headers=student_headers,
        )
        check("确认识别", resp.status_code == 200, resp.text[:300])

        # 6. 分步讲解 SSE
        with client.stream(
            "POST", f"/api/exercises/{exercise_id}/analyze", headers=student_headers
        ) as resp:
            check("讲解 SSE 状态码", resp.status_code == 200)
            events = sse_events(resp)
        kinds = [e[0] for e in events]
        check("讲解 SSE 事件", "done" in kinds, str(kinds))
        done = next(p for k, p in events if k == "done")
        attempts = done.get("attempts", [])
        check("讲解生成 attempts", len(attempts) >= 1, str(done)[:300])
        first = attempts[0]
        check("讲解含步骤", isinstance(first.get("steps"), list) and len(first["steps"]) >= 2, str(first)[:300])
        check("讲解含引用", bool(first.get("citations")), str(first)[:300])
        attempt_id = first["id"]

        # 7. 错题本
        mistakes = client.get("/api/mistakes", headers=student_headers).json()
        check("错题本", isinstance(mistakes, list) and len(mistakes) >= 1, str(mistakes)[:300])

        # 8. 家长视图
        children = client.get("/api/parent/children", headers=parent_headers).json()
        check("家长孩子列表", len(children) == 1, str(children)[:200])
        sid = children[0]["id"]
        resp = client.get(f"/api/parent/children/{sid}/weekly-report", headers=parent_headers)
        check("家长周报", resp.status_code == 200, resp.text[:300])
        resp = client.get(f"/api/parent/children/{sid}/attempts/{attempt_id}", headers=parent_headers)
        check("家长回看讲解", resp.status_code == 200, resp.text[:300])

        # 9. 越权：学生访问他人（构造不存在学生）
        resp = client.get("/api/parent/children/99999/mistakes", headers=parent_headers)
        check("越权返回 404", resp.status_code == 404, resp.text[:200])

        # 10. 管理端
        resp = client.get("/api/admin/stats", headers=admin_headers)
        check("管理端统计", resp.status_code == 200, resp.text[:300])
        resp = client.get("/api/admin/stats", headers=student_headers)
        check("学生禁入管理端", resp.status_code == 403, resp.text[:200])

        # 11. 文件签名 URL
        detail = client.get(f"/api/exercises/{exercise_id}", headers=student_headers).json()
        urls = detail.get("image_urls") or []
        check("返回签名图片 URL", len(urls) == 1, str(detail)[:300])
        resp = client.get(urls[0])
        check("签名 URL 可下载", resp.status_code == 200 and resp.content, resp.text[:100])
        resp = client.get(urls[0].split("?")[0])
        check("无签名拒绝", resp.status_code in (401, 403, 422), resp.text[:100])

        # 12. 家长作业列表带 attempts
        exercises = client.get(f"/api/parent/children/{sid}/exercises", headers=parent_headers).json()
        check("家长作业列表含 attempts", bool(exercises) and "attempts" in exercises[0], str(exercises)[:200])

        # 13. 再讲一遍（done 状态允许重新生成，旧 attempt superseded）
        with client.stream(
            "POST", f"/api/exercises/{exercise_id}/analyze", headers=student_headers
        ) as resp:
            check("重新讲解 SSE", resp.status_code == 200)
            events = sse_events(resp)
        redo = next((p for k, p in events if k == "done"), {})
        check("重新讲解成功", bool(redo.get("attempts")), str(redo)[:200])

        # 14. SDK 免登 state 下发
        state_resp = client.get("/api/auth/feishu/state")
        check("SDK 登录 state", state_resp.status_code == 200 and len(state_resp.json().get("state", "")) > 8)

        print(f"\nE2E PASS: {PASS} checks")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:  # pragma: no cover
        print(f"E2E FAIL: {exc}")
        sys.exit(1)
