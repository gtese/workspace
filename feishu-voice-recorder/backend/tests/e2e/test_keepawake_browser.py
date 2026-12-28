"""浏览器验证：录音时调用飞书 tt.setKeepScreenOn(true)，结束时置 false。"""

from __future__ import annotations

import os
import sys

from playwright.sync_api import sync_playwright

BASE = os.environ.get("FM_E2E_BASE", "http://127.0.0.1:8777")
MIC = os.environ.get("FM_E2E_MIC", "/tmp/mic_10s.wav")


def main() -> int:
    args = [
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-audio-capture={MIC}",
        "--autoplay-policy=no-user-gesture-required",
    ]
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", args=args)
        except Exception:
            browser = p.chromium.launch(args=args)
        ctx = browser.new_context(permissions=["microphone"], viewport={"width": 420, "height": 900})
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.goto(BASE, wait_until="domcontentloaded")
        page.wait_for_selector("#btnStart", timeout=10000)
        page.wait_for_timeout(900)  # 等 h5-js-sdk 脚本加载后再注入替身
        page.evaluate(
            """() => {
                window.__keepCalls = [];
                window.tt = window.tt || {};
                window.tt.setKeepScreenOn = (opts) => {
                    window.__keepCalls.push(opts.keepScreenOn);
                    if (opts.success) opts.success({});
                };
                window.h5sdk = { ready: (cb) => cb(), error: () => {} };
            }"""
        )
        page.fill("#title", "屏幕常亮 e2e")
        page.click("#btnStart")
        page.wait_for_timeout(4200)
        on_calls = page.evaluate("window.__keepCalls.slice()")
        page.click("#btnStop")
        page.wait_for_selector("#result", state="visible", timeout=60000)
        off_calls = page.evaluate("window.__keepCalls.slice()")
        browser.close()

    ok = True in on_calls and False in off_calls and not errors
    print("keep calls during:", on_calls, "after stop:", off_calls, "errors:", errors[:2])
    print("KEEP-SCREEN-ON E2E:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
