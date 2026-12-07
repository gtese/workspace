#!/usr/bin/env python3
"""DeepSeek 官方 API 消费追踪（余额快照 + 与本地 token 估算对账）。

背景：DeepSeek 官方只开放了 `GET /user/balance`，**没有用量/账单查询 API**
（`/user/usage`、`/dashboard/billing/usage` 均 404）。所以自动化的办法是：
定时抓余额快照 → 相邻快照的余额下降 = 该区间真实扣费 → 与本地 token 估算对账。

用法：
    ./balance.py snap                 # 抓一次余额写进 data/balance.jsonl
    ./balance.py show                 # 看余额历史与区间扣费
    ./balance.py reconcile --since 2026-11-01 --until 2026-12-01
                                      # 余额口径 vs 本地 token 估算口径对账

建议 cron：每天 09:00 抓一次 —— 0 9 * * * /path/to/balance.py snap
"""
import argparse
import datetime
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
SNAP_FILE = os.path.join(DATA, "balance.jsonl")
API = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")


def load_key():
    key = os.environ.get("DEEPSEEK_API_KEY")
    if key:
        return key
    for path in ("~/.mm/deepseek", "~/.dsh/.credentials.yaml"):
        p = os.path.expanduser(path)
        if not os.path.exists(p):
            continue
        text = open(p, encoding="utf-8").read()
        if path.endswith(".yaml"):
            import re
            found = re.findall(r"sk-[A-Za-z0-9_\-]{20,}", text)
            if found:
                return found[0]
            continue
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("DEEPSEEK_API_KEY="):
                return line.split("=", 1)[1].strip()
    sys.exit("未找到 DeepSeek API Key：设 DEEPSEEK_API_KEY 或写入 ~/.mm/deepseek")


def fetch_balance():
    req = urllib.request.Request(f"{API}/user/balance",
                                 headers={"Authorization": f"Bearer {load_key()}",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        sys.exit(f"余额查询失败 HTTP {e.code}: {e.read().decode()[:200]}")


def read_snaps():
    if not os.path.exists(SNAP_FILE):
        return []
    rows = []
    for line in open(SNAP_FILE, encoding="utf-8"):
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return sorted(rows, key=lambda r: r["ts"])


def cmd_snap(_args):
    data = fetch_balance()
    info = (data.get("balance_infos") or [{}])[0]
    now = datetime.datetime.now()
    rec = {
        "ts": int(now.timestamp()),
        "time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "currency": info.get("currency"),
        "total": float(info.get("total_balance") or 0),
        "granted": float(info.get("granted_balance") or 0),
        "topped_up": float(info.get("topped_up_balance") or 0),
        "is_available": data.get("is_available"),
    }
    os.makedirs(DATA, exist_ok=True)
    with open(SNAP_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"[{rec['time']}] 余额 ¥{rec['total']:,.2f}（充值余额 ¥{rec['topped_up']:,.2f}，"
          f"赠送 ¥{rec['granted']:,.2f}，可用={rec['is_available']}）")
    print(f"快照已追加到 {SNAP_FILE}")


def cmd_show(_args):
    rows = read_snaps()
    if not rows:
        print("还没有快照，先跑 ./balance.py snap")
        return
    print(f"{'时间':<20}{'余额':>12}{'较上次':>12}")
    prev = None
    for r in rows:
        delta = "" if prev is None else f"{r['total'] - prev:+.2f}"
        print(f"{r['time']:<20}¥{r['total']:>11,.2f}{delta:>12}")
        prev = r["total"]
    if len(rows) > 1:
        span = (rows[-1]["ts"] - rows[0]["ts"]) / 86400
        spent = rows[0]["total"] - rows[-1]["total"]
        print(f"\n跨度 {span:.1f} 天，余额净变化 {spent:+.2f}")
        if span > 0 and spent > 0:
            print(f"折合月化 ¥{spent / span * 30:,.2f}/月")


def estimate_cost(since, until):
    """复用 ai-cost 的 token 数据与价目表，估算区间成本。"""
    usage_path = os.path.join(DATA, "usage.json")
    if not os.path.exists(usage_path):
        sys.exit("缺少 data/usage.json，先跑 python3 extract.py")
    pricing = json.load(open(os.path.join(BASE, "pricing.json"), encoding="utf-8"))
    rows = json.load(open(usage_path, encoding="utf-8"))
    peak_hours = pricing["peak_utc_hours"]

    def peak(ms):
        dt = datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc)
        if dt.weekday() >= 5:
            return False
        return any(lo <= dt.hour < hi for lo, hi in peak_hours)

    total, counted = 0.0, 0
    for r in rows:
        if not r.get("time"):
            continue
        day = datetime.datetime.fromtimestamp(r["time"] / 1000).date()
        if day < since or day > until:
            continue
        p = pricing["models"].get(r["model"], pricing["models"]["deepseek-flash"])
        i = 1 if peak(r["time"]) else 0
        total += (r["cache_read"] / 1e6 * p["cache_hit"][i]
                  + r["input"] / 1e6 * p["cache_miss"][i]
                  + r["output"] / 1e6 * p["output"][i])
        counted += 1
    return total, counted


def cmd_reconcile(args):
    since = datetime.date.fromisoformat(args.since)
    until = datetime.date.fromisoformat(args.until)
    snaps = [r for r in read_snaps()
             if since <= datetime.datetime.fromtimestamp(r["ts"]).date() <= until]
    # 有首尾快照时，估算区间收紧到快照覆盖的日期，避免拿两段不同区间对比
    est_since, est_until = since, until
    if len(snaps) >= 2:
        est_since = datetime.datetime.fromtimestamp(snaps[0]["ts"]).date()
        est_until = datetime.datetime.fromtimestamp(snaps[-1]["ts"]).date()
    est, n = estimate_cost(est_since, est_until)
    fx = json.load(open(os.path.join(BASE, "pricing.json"), encoding="utf-8")).get("fx_cny", 7.2)
    print(f"余额区间 {est_since} ~ {est_until}｜本地计费步骤 {n:,}")
    print(f"  本地 token 估算：${est:,.2f}（≈¥{est * fx:,.2f}）")
    if len(snaps) < 2:
        print(f"  余额口径：区间内快照 {len(snaps)} 个，不足以计算差值（至少需要首尾各一个）")
        return
    spent = snaps[0]["total"] - snaps[-1]["total"]
    print(f"  余额口径：¥{spent:,.2f}（{snaps[0]['time']} ¥{snaps[0]['total']:,.2f} → "
          f"{snaps[-1]['time']} ¥{snaps[-1]['total']:,.2f}）")
    diff = spent - est * fx
    print(f"  差异：¥{diff:+,.2f}（{(diff / spent * 100) if spent else 0:+.1f}%）"
          if spent else "  差异：区间内余额未下降（可能无消费或有充值）")
    print("  提示：余额口径含充值影响，若有充值需手工剔除；估算口径按价格表复算，不含重试与节假日峰谷调整。")


def main():
    ap = argparse.ArgumentParser(description="DeepSeek 消费追踪")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("snap", help="抓一次余额快照").set_defaults(func=cmd_snap)
    sub.add_parser("show", help="查看余额历史与区间扣费").set_defaults(func=cmd_show)
    p = sub.add_parser("reconcile", help="余额口径与本地估算对账")
    p.add_argument("--since", required=True)
    p.add_argument("--until", required=True)
    p.set_defaults(func=cmd_reconcile)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
