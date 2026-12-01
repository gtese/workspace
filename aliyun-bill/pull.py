#!/usr/bin/env python3
"""拉取阿里云百炼（大模型服务平台，ProductCode=sfm）账单。

三个粒度：
  月度按产品   QueryAccountBill(IsGroupByProduct=true)
  月度按模型   QueryInstanceBill(ProductCode=sfm)，InstanceID 第 3 段是模型、第 4 段是计费维度
  每日明细     DescribeInstanceBill(BillingDate=..., Granularity=DAILY)

用法：
    python3 pull.py                       # 默认 2026-09 起，日粒度取最近 60 天
    python3 pull.py --months 2026-10,2026-11 --days 30
"""
import argparse
import collections
import datetime
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from bss import call, items_of  # noqa: E402

DATA = os.path.join(BASE, "data")
SFM = "sfm"


def pull_product_bill(cycles):
    out = {}
    for c in cycles:
        resp = call("QueryAccountBill", BillingCycle=c, PageNum=1, PageSize=100,
                    IsGroupByProduct="true")
        _, items = items_of(resp)
        out[c] = items
    return out


def pull_instance_bill(cycle):
    rows, page = [], 1
    while True:
        resp = call("QueryInstanceBill", BillingCycle=cycle, ProductCode=SFM,
                    PageNum=page, PageSize=100)
        data, items = items_of(resp)
        rows += items
        if not items or len(rows) >= (data.get("TotalCount") or 0):
            return rows
        page += 1


def pull_daily(day):
    rows, page = [], 1
    while True:
        resp = call("DescribeInstanceBill", BillingCycle=day[:7], BillingDate=day,
                    Granularity="DAILY", ProductCode=SFM, MaxResults=100)
        data, items = items_of(resp)
        rows += items
        if not items or len(rows) >= (data.get("TotalCount") or 0):
            return day, rows
        page += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", default="2026-09,2026-10,2026-11,2026-12")
    ap.add_argument("--days", type=int, default=60, help="日粒度的回溯天数")
    args = ap.parse_args()
    os.makedirs(DATA, exist_ok=True)
    cycles = [m.strip() for m in args.months.split(",")]

    print("拉月度产品账单…")
    prod = pull_product_bill(cycles)
    json.dump(prod, open(os.path.join(DATA, "product_bill.json"), "w"), ensure_ascii=False)
    for c, items in prod.items():
        sfm = sum(float(i.get("PretaxAmount") or 0) for i in items if i.get("ProductCode") == SFM)
        total = sum(float(i.get("PretaxAmount") or 0) for i in items)
        print(f"  {c}: 账户合计 ¥{total:,.2f}｜百炼 ¥{sfm:,.2f}｜{len(items)} 个产品")

    print("拉月度实例账单（sfm，按模型×计费维度）…")
    inst = {}
    for c in cycles:
        rows = pull_instance_bill(c)
        inst[c] = rows
        print(f"  {c}: {len(rows)} 条，¥{sum(float(r.get('PretaxAmount') or 0) for r in rows):,.2f}")
    json.dump(inst, open(os.path.join(DATA, "instance_bill.json"), "w"), ensure_ascii=False)

    print(f"拉最近 {args.days} 天日粒度账单…")
    today = datetime.date.today()
    days = [(today - datetime.timedelta(days=i)).isoformat() for i in range(args.days, -1, -1)]
    daily = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        for day, rows in ex.map(pull_daily, days):
            daily[day] = rows
    json.dump(daily, open(os.path.join(DATA, "daily_bill.json"), "w"), ensure_ascii=False)
    top = collections.Counter({d: sum(float(r.get("PretaxAmount") or 0) for r in v) for d, v in daily.items()})
    for d, v in top.most_common(5):
        print(f"  {d}: ¥{v:,.2f}")
    print(f"  {len(days)} 天合计 ¥{sum(top.values()):,.2f}")


if __name__ == "__main__":
    main()
