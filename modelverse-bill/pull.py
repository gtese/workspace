#!/usr/bin/env python3
"""拉取 UCloud 模型服务平台（ModelVerse / AstraFlow）的订单与推理日志。

订单 = 真金白银的账单（每 key × 模型 × SKU × 小时 一笔，后付费）；
日志 = 请求级 token 用量（含 cache 命中/写入），用于交叉核对与性能分析。

用法：
    python3 pull.py                      # 默认拉最近 90 天日志 + 全量订单
    python3 pull.py --since 2026-11-01
"""
import argparse
import datetime
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(BASE), "ucloud"))
from uapi import call  # noqa: E402

DATA = os.path.join(BASE, "data")


def now_ms():
    return int(datetime.datetime.now().timestamp() * 1000)


def pull_orders():
    orders, page = [], 1
    while True:
        r = call("ListPaidOrders", {"Page": page, "PageSize": 100})
        if r.get("RetCode") != 0:
            sys.exit(f"ListPaidOrders 失败: {r.get('Message')}")
        items = r.get("Orders") or []
        orders += items
        print(f"  订单 page {page}: +{len(items)}，累计 {len(orders)}/{r.get('Total')}")
        if not items or len(orders) >= (r.get("Total") or 0):
            return orders
        page += 1


def pull_logs(since, until=None):
    regions = call("ListUMInferRegions").get("Data") or []
    start = int(datetime.datetime.strptime(since, "%Y-%m-%d").timestamp() * 1000)
    end = until or now_ms()
    out = []
    for reg in regions:
        region = reg["Region"]
        zone = f"{region}-01"
        off, total = 0, None
        while True:
            r = call("ListUMInferRequestLogs", {
                "Region": region, "Zone": zone, "StartTime": start,
                "EndTime": end, "Limit": 100, "Offset": off})
            if r.get("RetCode") != 0:
                print(f"  {region}: 跳过（{r.get('Message')}）")
                break
            data = r.get("Data") or {}
            if not isinstance(data, dict):
                print(f"  {region}: 跳过（{data}）")
                break
            items = data.get("Items") or []
            total = (data.get("Summary") or {}).get("TotalRequests", 0)
            out += items
            off += len(items)
            if not items or off >= total:
                print(f"  {region}: {total} 条请求")
                break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default=(datetime.date.today() - datetime.timedelta(days=90)).isoformat())
    args = ap.parse_args()
    os.makedirs(DATA, exist_ok=True)

    print("拉取订单…")
    orders = pull_orders()
    json.dump(orders, open(os.path.join(DATA, "orders.json"), "w"), ensure_ascii=False)

    print(f"拉取 {args.since} 起的推理日志…")
    logs = pull_logs(args.since)
    json.dump(logs, open(os.path.join(DATA, "logs.json"), "w"), ensure_ascii=False)

    amount = call("GetOrderAmount")
    keys = call("ListUMInferAPIKeyV2", {"Page": 1, "PageSize": 50}).get("Data") or []
    json.dump({"amount": amount, "keys": keys},
              open(os.path.join(DATA, "account.json"), "w"), ensure_ascii=False)

    total = sum(float(o["OrderTotalPrice"]) for o in orders)
    print(f"\n订单 {len(orders)} 笔，合计 ¥{total:,.2f}")
    print(f"日志 {len(logs)} 条请求")
    print(f"GetOrderAmount 汇总: 总额 ¥{amount.get('TotalOrderAmount')}，"
          f"已付 ¥{amount.get('PaidAmount')}，未付 ¥{amount.get('UnpaidAmount')}")
    print(f"API Key {len(keys)} 个")


if __name__ == "__main__":
    main()
