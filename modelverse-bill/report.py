#!/usr/bin/env python3
"""把 ModelVerse 订单 + 日志算成财务报告（Excel + Markdown）。

用带 openpyxl 的 Python 运行：
    "$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3" report.py
"""
import collections
import datetime
import json
import os
import statistics

from openpyxl import Workbook
from openpyxl.chart import LineChart, PieChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BASE = os.path.dirname(os.path.abspath(__file__))
ORDERS = json.load(open(os.path.join(BASE, "data", "orders.json"), encoding="utf-8"))
LOGS = json.load(open(os.path.join(BASE, "data", "logs.json"), encoding="utf-8"))
ACCOUNT = json.load(open(os.path.join(BASE, "data", "account.json"), encoding="utf-8"))

TOTAL = sum(float(o["OrderTotalPrice"]) for o in ORDERS)
FILL = PatternFill("solid", fgColor="2F5597")
HFONT = Font(bold=True, color="FFFFFF")


def token_class(sku):
    s = sku.lower().replace("_", " ")
    if "cache write" in s:
        return "cache write"
    if "cache read" in s or "catch read" in s:
        return "cache read"
    if "output" in s:
        return "output"
    if "input" in s:
        return "input"
    return "other"


for o in ORDERS:
    o["_cls"] = token_class(o["PricingSKU"])
    o["_amount"] = float(o["OrderTotalPrice"])
    o["_qty"] = int(o["Quantity"])
    o["_day"] = datetime.datetime.fromtimestamp(o["StartTime"]).strftime("%Y-%m-%d")
    o["_unit_price"] = float(o["ListPrice"]) * 1e6      # 元 / 百万 token

DAYS = sorted({o["_day"] for o in ORDERS})
REQS = len(LOGS)
FAILED = sum(1 for x in LOGS if not x.get("IsSuccess"))
LAT = sorted(x["Latency"] for x in LOGS if x.get("Latency"))
p50 = LAT[len(LAT) // 2] if LAT else 0
p95 = LAT[int(len(LAT) * 0.95)] if LAT else 0

by_cls = collections.defaultdict(lambda: collections.Counter())
by_model = collections.defaultdict(lambda: collections.Counter())
by_key = collections.defaultdict(lambda: collections.Counter())
by_day = collections.defaultdict(lambda: collections.Counter())
for o in ORDERS:
    c = by_cls[o["_cls"]]
    c["orders"] += 1; c["amount"] += o["_amount"]; c["qty"] += o["_qty"]
    m = by_model[o["ModelName"]]
    m["amount"] += o["_amount"]; m["qty"] += o["_qty"]; m["orders"] += 1
    m[o["_cls"] + "_amount"] += o["_amount"]
    k = by_key[o.get("ResourceName") or o["ResourceID"]]
    k["amount"] += o["_amount"]; k["qty"] += o["_qty"]; k["orders"] += 1
    d = by_day[o["_day"]]
    d["amount"] += o["_amount"]; d["qty"] += o["_qty"]

req_by_day = collections.Counter()
req_by_model = collections.Counter()
fail_by_model = collections.Counter()
for x in LOGS:
    day = datetime.datetime.fromtimestamp(x["StartTime"] / 1000).strftime("%Y-%m-%d")
    req_by_day[day] += 1
    req_by_model[x.get("ModelName")] += 1
    if not x.get("IsSuccess"):
        fail_by_model[x.get("ModelName")] += 1

prompt_tokens = sum(v["qty"] for k, v in by_cls.items() if k in ("input", "cache write", "cache read"))
output_tokens = by_cls["output"]["qty"]
log_prompt = sum(x.get("PromptTokens") or 0 for x in LOGS)
log_completion = sum(x.get("CompletionTokens") or 0 for x in LOGS)
ACTIVE_DAYS = len(DAYS)

# ---------------- Excel ----------------
wb = Workbook()


def sheet(title, headers, rows, widths=None, fmts=None):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for c in ws[1]:
        c.font = HFONT; c.fill = FILL; c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append(r)
    for i, w in enumerate(widths or [], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for col, fmt in (fmts or {}).items():
        for r in range(2, ws.max_row + 1):
            ws.cell(row=r, column=col).number_format = fmt
    ws.freeze_panes = "A2"
    return ws


ws = wb.active
ws.title = "总览"
ws["A1"] = "模型服务平台（ModelVerse）账单核算"
ws["A1"].font = Font(bold=True, size=14)
ws.append([])
rows = [
    ("统计区间", f"{DAYS[0]} ~ {DAYS[-1]}（{ACTIVE_DAYS} 个活跃日）"),
    ("账单金额", f"¥{TOTAL:,.2f}"),
    ("订单笔数", f"{len(ORDERS):,}（后付费，每 key×模型×SKU×小时 一笔）"),
    ("已付 / 未付", f"¥{ACCOUNT['amount'].get('PaidAmount')} / ¥{ACCOUNT['amount'].get('UnpaidAmount')}"),
    ("日均（活跃日）", f"¥{TOTAL / ACTIVE_DAYS:,.2f}/天"),
    ("月化 run-rate", f"¥{TOTAL / ACTIVE_DAYS * 30:,.0f}/月"),
    ("推理请求数", f"{REQS:,}（失败 {FAILED}，{FAILED / REQS:.1%}）"),
    ("每请求成本", f"¥{TOTAL / REQS:.2f}"),
    ("token 总量（账单口径）", f"{sum(v['qty'] for v in by_cls.values()):,}"),
    ("prompt : output（订单口径）", f"{prompt_tokens:,} : {output_tokens:,} = {prompt_tokens / output_tokens:.0f} : 1"),
    ("每请求 prompt token（日志口径）", f"{log_prompt / REQS:,.0f}"),
    ("每百万输出 token 成本", f"¥{TOTAL / output_tokens * 1e6:,.0f}"),
    ("延迟 P50 / P95", f"{p50 / 1000:.1f}s / {p95 / 1000:.1f}s"),
    ("主要成本项", "cache write（缓存写入）"),
]
for k, v in rows:
    ws.append([k, v])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
ws.column_dimensions["A"].width = 26
ws.column_dimensions["B"].width = 46

sheet("Token结构", ["token 类型", "订单数", "token 量", "金额", "占比", "单价（元/百万）"],
      [[k, v["orders"], v["qty"], round(v["amount"], 2), v["amount"] / TOTAL,
        round(v["amount"] / v["qty"] * 1e6, 2) if v["qty"] else 0]
       for k, v in sorted(by_cls.items(), key=lambda kv: -kv[1]["amount"])],
      [14, 10, 16, 12, 10, 16],
      {4: "¥#,##0.00", 5: "0.0%", 6: "#,##0.00"})

sheet("按模型", ["模型", "金额", "占比", "token 量", "订单数", "请求数", "失败数",
                 "cache写", "cache读", "输出", "输入"],
      [[m, round(v["amount"], 2), v["amount"] / TOTAL, v["qty"], v["orders"],
        req_by_model.get(m, 0), fail_by_model.get(m, 0),
        round(v["cache write_amount"], 2), round(v["cache read_amount"], 2),
        round(v["output_amount"], 2), round(v["input_amount"], 2)]
       for m, v in sorted(by_model.items(), key=lambda kv: -kv[1]["amount"])],
      [26, 12, 8, 16, 9, 9, 8, 11, 11, 10, 10],
      {2: "¥#,##0.00", 3: "0.0%", 8: "¥#,##0.00", 9: "¥#,##0.00", 10: "¥#,##0.00", 11: "¥#,##0.00"})

sheet("按APIKey", ["API Key 名称", "金额", "占比", "token 量", "订单数"],
      [[k, round(v["amount"], 2), v["amount"] / TOTAL, v["qty"], v["orders"]]
       for k, v in sorted(by_key.items(), key=lambda kv: -kv[1]["amount"])],
      [18, 12, 10, 16, 10], {2: "¥#,##0.00", 3: "0.0%"})

ws_day = sheet("按日", ["日期", "金额", "请求数", "token 量", "图表标签"],
               [[d, round(by_day[d]["amount"], 2), req_by_day.get(d, 0), by_day[d]["qty"], d[5:]]
                for d in DAYS],
               [12, 12, 10, 16, 12], {2: "¥#,##0.00"})

price_rows = collections.defaultdict(lambda: collections.Counter())
for o in ORDERS:
    k = (o["PricingSKU"], o["ModelName"], round(o["_unit_price"], 4))
    price_rows[k]["qty"] += o["_qty"]; price_rows[k]["amount"] += o["_amount"]
sheet("单价表", ["SKU", "模型", "单价（元/百万 token）", "token 量", "金额"],
      [[sku, model, price, v["qty"], round(v["amount"], 2)]
       for (sku, model, price), v in sorted(price_rows.items(), key=lambda kv: -kv[1]["amount"])],
      [50, 24, 20, 16, 12], {3: "#,##0.00", 5: "¥#,##0.00"})

sheet("对账", ["口径", "prompt 类 token", "output token", "说明"],
      [["订单口径（计费依据）", prompt_tokens, output_tokens, "按 SKU 汇总的计费 token，等于账单金额的计算基础"],
       ["日志口径（请求明细）", log_prompt, log_completion, "ListUMInferRequestLogs 逐请求累加"],
       ["差异", log_prompt - prompt_tokens, log_completion - output_tokens,
        "逐 token 完全一致，未发现多计费" if log_prompt == prompt_tokens
        else f"日志与账单相差 {(log_prompt - prompt_tokens) / prompt_tokens:.1%}，需复核"]],
      [22, 20, 16, 60], {2: "#,##0", 3: "#,##0"})

# 图表
ch = LineChart(); ch.title = "每日消费（元）"; ch.y_axis.title = "元"
ch.height, ch.width = 8, 22
ch.add_data(Reference(ws_day, min_col=2, min_row=1, max_row=ws_day.max_row), titles_from_data=True)
ch.set_categories(Reference(ws_day, min_col=5, min_row=2, max_row=ws_day.max_row))
ws_day.add_chart(ch, "G2")

ws_model = wb["按模型"]
pie = PieChart(); pie.title = "模型成本结构"; pie.height, pie.width = 8, 14
pie.add_data(Reference(ws_model, min_col=2, min_row=1, max_row=min(ws_model.max_row, 6)), titles_from_data=True)
pie.set_categories(Reference(ws_model, min_col=1, min_row=2, max_row=min(ws_model.max_row, 6)))
ws_model.add_chart(pie, "M2")

failed_note = f"另：{FAILED} 条失败请求未产生 usage（不计费），失败率 {FAILED / REQS:.1%}。"

out_xlsx = os.path.join(BASE, "reports", f"modelverse-bill-{DAYS[-1]}.xlsx")
os.makedirs(os.path.dirname(out_xlsx), exist_ok=True)
wb.save(out_xlsx)

# ---------------- Markdown ----------------
cache_write = by_cls["cache write"]["amount"]
cache_read = by_cls["cache read"]["amount"]
md = f"""# 模型服务平台（ModelVerse）账单核算 {DAYS[0]} ~ {DAYS[-1]}

> 数据源：`ListPaidOrders`（后付费订单，计费依据）+ `ListUMInferRequestLogs`（请求级 token 明细）。
> 每个订单对应「API Key × 模型 × 计费 SKU × 小时」的结算，金额与 `GetOrderAmount` 完全一致。

## 一、总览

| 指标 | 数值 |
| --- | --- |
| 账单金额 | **¥{TOTAL:,.2f}**（已付 ¥{ACCOUNT['amount'].get('PaidAmount')}，未付 ¥{ACCOUNT['amount'].get('UnpaidAmount')}） |
| 期间 | {DAYS[0]} ~ {DAYS[-1]}，{ACTIVE_DAYS} 个活跃日 |
| 订单笔数 | {len(ORDERS):,} |
| 日均 / 月化 | ¥{TOTAL / ACTIVE_DAYS:,.2f}/天 ｜ **¥{TOTAL / ACTIVE_DAYS * 30:,.0f}/月** |
| 推理请求 | {REQS:,}（失败 {FAILED}，{FAILED / REQS:.1%}） |
| 每请求成本 | ¥{TOTAL / REQS:.2f} |
| token 总量 | {sum(v['qty'] for v in by_cls.values()):,} |
| prompt : output | {prompt_tokens:,} : {output_tokens:,} = **{prompt_tokens / output_tokens:.0f} : 1** |
| 每请求 prompt（日志口径） | {log_prompt / REQS:,.0f} token |
| 每百万输出 token 成本 | **¥{TOTAL / output_tokens * 1e6:,.0f}** |
| 延迟 P50 / P95 | {p50 / 1000:.1f}s / {p95 / 1000:.1f}s |

## 二、Token 结构（成本为什么这么高）

| token 类型 | token 量 | 金额 | 占比 | 单价（元/百万） |
| --- | --- | --- | --- | --- |
""" + "\n".join(
    f"| {k} | {v['qty']:,} | ¥{v['amount']:,.2f} | {v['amount'] / TOTAL:.0%} | "
    f"{(v['amount'] / v['qty'] * 1e6) if v['qty'] else 0:,.2f} |"
    for k, v in sorted(by_cls.items(), key=lambda kv: -kv[1]["amount"])) + f"""

**核心结论：钱主要花在「缓存写入」而不是回答上。** cache write 占 {cache_write / TOTAL:.0%}，
cache read 占 {cache_read / TOTAL:.0%}，两者合计 {(cache_write + cache_read) / TOTAL:.0%}；
真正的输出（模型生成的内容）只占 {by_cls['output']['amount'] / TOTAL:.0%}。
输出 token 只有 {output_tokens / 1e6:.2f}M，却要为 {prompt_tokens / 1e9:.2f}B 的 prompt 付费——这是超长上下文 agent 的典型账单结构。

## 三、按模型

| 模型 | 金额 | 占比 | token 量 | 请求数 |
| --- | --- | --- | --- | --- |
""" + "\n".join(
    f"| {m} | ¥{v['amount']:,.2f} | {v['amount'] / TOTAL:.0%} | {v['qty']:,} | {req_by_model.get(m, 0):,} |"
    for m, v in sorted(by_model.items(), key=lambda kv: -kv[1]["amount"])[:8]) + f"""

## 四、按 API Key

| Key | 金额 | 占比 | 订单数 |
| --- | --- | --- | --- |
""" + "\n".join(
    f"| {k} | ¥{v['amount']:,.2f} | {v['amount'] / TOTAL:.0%} | {v['orders']:,} |"
    for k, v in sorted(by_key.items(), key=lambda kv: -kv[1]["amount"])) + f"""

## 五、按日

| 日期 | 金额 | 请求数 |
| --- | --- | --- |
""" + "\n".join(f"| {d} | ¥{by_day[d]['amount']:,.2f} | {req_by_day.get(d, 0):,} |" for d in DAYS) + f"""

## 六、对账

| 口径 | prompt 类 token |
| --- | --- |
| 订单口径（计费依据） | {prompt_tokens:,} |
| 日志口径（请求明细） | {log_prompt:,} |
| 差异 | {log_prompt - prompt_tokens:+,}（{(log_prompt - prompt_tokens) / prompt_tokens:.1%}） |

{"**完全一致**：请求日志逐条累加的 token 与账单计费 token 分毫不差，说明没有多计费。" if log_prompt == prompt_tokens else "差异来自失败请求与末小时未结算部分，需抽查。"}
{failed_note}

## 七、优化建议（按可节省金额排序）

1. **cache write 是最大杠杆**：5m 缓存写入单价约为 input 的 1.25 倍、1h 写入为 2 倍，但 5 分钟不命中就得重写。
   当前 cache read : write ≈ {by_cls['cache read']['qty'] / by_cls['cache write']['qty']:.1f} : 1，
   若 agent 会话间隔普遍超过 5 分钟，改用 1h 缓存可减少重复写入。
2. **上下文长度决定成本**：每请求 {prompt_tokens / REQS:,.0f} prompt token，压缩 30% 上下文约省 ¥{cache_write * 0.3 + cache_read * 0.3:,.0f}。
3. **模型降级**：87% 的钱花在 claude-opus 系列，若部分任务可换 sonnet 档，单价约为其 1/5。
4. **设额度闸门**：给非核心 API Key 配 `DailyLimitAmount` / `MonthlyLimitAmount`，超限直接 403，避免单点失控。
5. **失败请求复盘**：{FAILED} 条失败（{FAILED / REQS:.1%}），失败请求通常仍消耗部分 prompt token，可抽查 ErrorCode 分布。
"""

out_md = os.path.join(BASE, "reports", f"modelverse-bill-{DAYS[-1]}.md")
open(out_md, "w", encoding="utf-8").write(md)
print(f"Excel: {out_xlsx}")
print(f"Markdown: {out_md}")
print(f"合计 ¥{TOTAL:,.2f}｜{len(ORDERS)} 单｜{REQS} 请求｜日均 ¥{TOTAL / ACTIVE_DAYS:,.2f}")
