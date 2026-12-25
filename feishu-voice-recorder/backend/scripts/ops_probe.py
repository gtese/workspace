"""外部探活/业务指标探针：从服务外部检查公网可达与业务成功指标。

建议由外部 cron/systemd timer 每 1-5 分钟执行，失败非 0 退出交给告警系统。
只使用 /health（公开最小状态）与 /api/v1/ops/health（需 X-Ops-Token）。

用法：
  FM_OPS_TOKEN=... python scripts/ops_probe.py --base-url https://voice.example.com:5266
  python scripts/ops_probe.py --json --max-backup-age-hours 36
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.request


def _get(url: str, headers: dict[str, str], insecure: bool) -> dict:
    ctx = ssl._create_unverified_context() if insecure else ssl.create_default_context()
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
        return json.loads(resp.read().decode() or "{}")


def evaluate(
    health: dict,
    ops: dict | None,
    *,
    min_disk_gb: float = 10.0,
    max_failed_rate: float = 0.2,
    max_failed_min: int = 3,
    max_backup_age_hours: float = 36.0,
    check_backup: bool = True,
) -> list[str]:
    problems: list[str] = []
    if health.get("status") != "ok" or not health.get("db_ok", True):
        problems.append(f"/health 异常: {health}")
    if ops is not None:
        if not ops.get("db_ok", True):
            problems.append("数据库不可用")
        if ops.get("stuck_jobs", 0) > 0:
            problems.append(f"{ops['stuck_jobs']} 个任务滞留")
        if (ops.get("failed_24h", 0) >= max_failed_min) and (
            (ops.get("failed_rate_24h") or 0) > max_failed_rate
        ):
            problems.append(f"24h 失败率过高: {ops.get('failed_rate_24h')}")
        if ops.get("folder_miss_24h", 0) > 0:
            problems.append(f"{ops['folder_miss_24h']} 条文档未落位")
        if ops.get("doc_conflict_24h", 0) > 0:
            problems.append(f"{ops['doc_conflict_24h']} 篇文档存在人工修改冲突")
        if ops.get("incomplete_capture_24h", 0) > 0:
            problems.append(f"{ops['incomplete_capture_24h']} 条录音疑似不完整（锁屏/切后台导致音频缺失）")
        if ops.get("disk_free_gb") is not None and ops["disk_free_gb"] < min_disk_gb:
            problems.append(f"磁盘剩余 {ops['disk_free_gb']} GB")
        if ops.get("feishu_mode") == "real" and not ops.get("creds_ok", True):
            problems.append("凭据不可读")
        if ops.get("worker_alive") is False:
            problems.append("worker 未运行")
        if check_backup:
            age = ops.get("backup_age_hours")
            if ops.get("last_backup_ok") is False:
                problems.append(f"最近备份失败: {ops.get('backup_error')}")
            elif age is None:
                problems.append("尚未发现成功备份")
            elif age > max_backup_age_hours:
                problems.append(f"备份已过期 {age} 小时")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description="Trace Voice 外部探针")
    ap.add_argument(
        "--base-url",
        default=os.environ.get("FM_PUBLIC_BASE_URL", "http://127.0.0.1:5266"),
    )
    ap.add_argument("--ops-token", default=os.environ.get("FM_OPS_TOKEN", ""))
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--insecure", action="store_true", help="忽略自签证书问题")
    ap.add_argument("--public-only", action="store_true", help="只探 /health，不查 ops 指标")
    ap.add_argument("--no-backup-check", action="store_true")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")
    problems: list[str] = []
    health: dict = {}
    ops: dict | None = None
    try:
        health = _get(f"{base}/health", {}, args.insecure)
        if not args.public_only and args.ops_token:
            ops = _get(f"{base}/api/v1/ops/health", {"X-Ops-Token": args.ops_token}, args.insecure)
        problems = evaluate(
            health,
            ops,
            check_backup=not args.no_backup_check,
        )
    except urllib.error.HTTPError as exc:
        problems.append(f"HTTP {exc.code}: {exc.reason}")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"请求失败: {exc}")
    if args.as_json:
        print(json.dumps({"ok": not problems, "problems": problems, "health": health,
                          "ops": ops}, ensure_ascii=False, indent=2))
    else:
        print("状态:", "正常" if not problems else "异常")
        for p in problems:
            print(" -", p)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
