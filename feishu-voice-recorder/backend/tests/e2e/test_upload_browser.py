"""浏览器验证：系统录音文件上传兜底（长时间会议/锁屏场景）。"""

from __future__ import annotations

import os
import sys

import httpx
from playwright.sync_api import sync_playwright

BASE = os.environ.get("FM_E2E_BASE", "http://127.0.0.1:8777")
UID = "e2e-upload"
HEADERS = {"X-Employee-Open-Id": UID}
AUDIO = os.environ.get("FM_E2E_AUDIO", "/tmp/fm_seg0.wav")


def main() -> int:
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome")
        except Exception:
            browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 420, "height": 900})
        ctx.add_init_script(f"localStorage.setItem('fm_uid', '{UID}')")
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE, wait_until="domcontentloaded")
        page.wait_for_selector("#audioFile", timeout=10000)
        page.fill("#title", "上传兜底 e2e")
        page.set_input_files("#audioFile", AUDIO)
        page.click("#btnUploadAudio")
        page.wait_for_selector("#result", state="visible", timeout=60000)
        text = page.inner_text("#result")
        browser.close()

    with httpx.Client(base_url=BASE, timeout=30, headers=HEADERS) as client:
        recs = client.get("/api/v1/recordings").json()
        rec = recs[0] if recs else None
        print("server:", rec and (rec.get("status"), rec.get("segment_count"), rec.get("duration_sec")))
    ok = rec is not None and rec["status"] == "done" and rec["segment_count"] == 1 and "打开纪要页" in text and not errors
    print("UPLOAD E2E:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
