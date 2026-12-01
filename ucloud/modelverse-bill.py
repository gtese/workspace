#!/usr/bin/env python3
"""UCloud 模型服务平台（UAI-ModelVerse）账单核查。

做三件事：
  1. 按月拉取账单明细（DescribeBillDetail，自动翻页），按产品/天汇总；
  2. 单独识别模型服务平台相关行（ResourceType / 产品名命中 uai|infer|modelverse|umv|token）；
  3. 拉欠费订单（ListUnpaidOrders）与账户余额（GetBalance）做交叉验证。

用法：
  ./modelverse-bill.py                          # 最近 3 个自然月
  ./modelverse-bill.py --months 2026-10,2026-11
  ./modelverse-bill.py --months 2026-11 --csv reports/mv.csv
"""
import argparse
import collections
import csv
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from uapi import call, fetch  # noqa: E402

MV_KEYWORDS = ("uai", "infer", "modelverse", "umv", "model", "token", "aigc")
REPORT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports")


def month_start_ts(ym):
    return int(datetime.datetime.strptime(ym + "-01", "%Y-%m-%d").timestamp())


def last_months(n):
    today = datetime.date.today().replace(day=1)
    out = []
    for _ in range(n):
        out.append(today.strftime("%Y-%m"))
        today = (today - datetime.timedelta(days=1)).replace(day=1)
    return list(reversed(out))


def pull_bill(ym):
    """拉取某账期全部账单明细。注意 BillPeriod 是账期首日 00:00 的秒级时间戳。"""
    period = month_start_ts(ym)
    rows, offset = [], 0
    while True:
        res = call("DescribeBillDetail", {"BillPeriod": period, "Limit": 100, "Offset": offset})
        if res.get("RetCode") != 0:
            return rows, f"RetCode={res.get('RetCode')} {res.get('Message')}"
        items = res.get("BillInfos") or []
        for it in items:
            it["_period"] = ym
        rows += items
        offset += len(items)
        if not items or offset >= (res.get("TotalCount") or 0):
            return rows, None


def is_modelverse(row):
    hay = " ".join([
        str(row.get("ResourceType") or ""),
        str(row.get("ResourceId") or ""),
        " ".join(str(d.get("ProductName") or "") for d in (row.get("ItemDetails") or [])),
    ]).lower()
    return any(k in hay for k in MV_KEYWORDS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", help="逗号分隔的账期，如 2026-10,2026-11")
    ap.add_argument("--csv", help="把明细写成 CSV 的路径")
    args = ap.parse_args()

    months = [m.strip() for m in args.months.split(",")] if args.months else last_months(3)

    all_rows, errors = [], {}
    for ym in months:
        rows, err = pull_bill(ym)
        all_rows += rows
        if err:
            errors[ym] = err
        amt = sum(float(r.get("Amount") or 0) for r in rows)
        print(f"{ym}: {len(rows):>3} 条明细  ¥{amt:>8.2f}" + (f"  ⚠ {err}" if err else ""))

    mv_rows = [r for r in all_rows if is_modelverse(r)]
    mv_total = sum(float(r.get("Amount") or 0) for r in mv_rows)

    print("\n== 按产品（ResourceType）==")
    by_prod = collections.defaultdict(lambda: [0, 0.0])
    for r in all_rows:
        k = r.get("ResourceType") or "?"
        by_prod[k][0] += 1
        by_prod[k][1] += float(r.get("Amount") or 0)
    for k, (n, amt) in sorted(by_prod.items(), key=lambda kv: -kv[1][1]):
        flag = "  ← 疑似模型服务" if is_modelverse({"ResourceType": k}) else ""
        print(f"  {k:<16} {n:>4} 条  ¥{amt:>8.2f}{flag}")

    print(f"\n== 模型服务平台专项 ==")
    if mv_rows:
        print(f"  命中 {len(mv_rows)} 条，合计 ¥{mv_total:.2f}")
        for r in mv_rows[:20]:
            print(f"    {r['_period']} {r.get('ResourceType')} {r.get('ResourceId')} ¥{r.get('Amount')}")
    else:
        print("  0 条：该账期内没有模型服务平台（UAI-ModelVerse）计费记录")

    now_ts = int(datetime.datetime.now().timestamp())
    unpaid = call("ListUnpaidOrders", {"Page": 1, "PageSize": 50,
                                       "StartTime": now_ts - 180 * 86400, "EndTime": now_ts})
    bal = call("GetBalance")
    info = bal.get("AccountInfo", {})
    print(f"\n欠费订单: Total={unpaid.get('Total')}  （RetCode={unpaid.get('RetCode')}）")
    print(f"账户余额: 可用 ¥{info.get('AmountAvailable')}  余额 ¥{info.get('Amount')}")

    if args.csv:
        os.makedirs(os.path.dirname(os.path.abspath(args.csv)), exist_ok=True)
        with open(args.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["账期", "资源类型", "资源ID", "订单号", "计费方式", "金额", "应收", "开始时间", "结束时间", "模型服务"])
            for r in all_rows:
                st = r.get("StartTime")
                w.writerow([r["_period"], r.get("ResourceType"), r.get("ResourceId"), r.get("OrderNo"),
                            r.get("ChargeType"), r.get("Amount"), r.get("AmountReal"),
                            datetime.datetime.fromtimestamp(st).strftime("%Y-%m-%d %H:%M") if st else "",
                            datetime.datetime.fromtimestamp(r["EndTime"]).strftime("%Y-%m-%d %H:%M") if r.get("EndTime") else "",
                            "是" if is_modelverse(r) else ""])
        print(f"明细已写出: {args.csv}")

    if errors:
        print("\n⚠ 以下账期拉取失败:", errors, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
