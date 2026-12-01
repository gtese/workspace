#!/usr/bin/env python3
"""阿里云百炼账单 → Excel + Markdown 财务报告，并与 UCloud ModelVerse 做双云对比。

    "$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3" report.py
"""
import collections
import datetime
import json
import os

from openpyxl import Workbook
from openpyxl.chart import LineChart, PieChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BASE = os.path.dirname(os.path.abspath(__file__))
PROD = json.load(open(os.path.join(BASE, "data", "product_bill.json"), encoding="utf-8"))
INST = json.load(open(os.path.join(BASE, "data", "instance_bill.json"), encoding="utf-8"))
DAILY = json.load(open(os.path.join(BASE, "data", "daily_bill.json"), encoding="utf-8"))

MV_ORDERS = os.path.join(os.path.dirname(BASE), "modelverse-bill", "data", "orders.json")
FILL = PatternFill("solid", fgColor="2F5597")
HFONT = Font(bold=True, color="FFFFFF")


def amt(x):
    return float(x.get("PretaxAmount") or 0)


def seg(instance_id, idx):
    parts = str(instance_id or "").split(";")
    return parts[idx] if len(parts) > idx else ""


def type_of(dim):
    d = dim.lower()
    if "cache_creation" in d:
        return "缓存写入"
    if "cache_read" in d or ("cache" in d and "read" in d):
        return "缓存读取"
    if "cache" in d:
        return "缓存命中"
    if "output" in d:
        return "输出"
    if "input" in d:
        return "输入（未命中）"
    if "embedding" in d:
        return "向量化"
    if "omni" in d:
        return "全模态音频"
    if "web" in d:
        return "联网搜索"
    if "duration" in d or "qima" in d:
        return "其它"
    return dim or "其它"


def peak_of(dim):
    d = dim.lower()
    if d.endswith("_peak"):
        return "峰时"
    if d.endswith("_offpeak"):
        return "谷时"
    return "不分峰谷"


rows = []
for _c, _items in INST.items():
    for _r in _items:
        _r["_cycle"] = _c
        if amt(_r) != 0:
            rows.append(_r)
SFM_TOTAL = sum(amt(r) for r in rows)
ACCOUNT = {c: sum(amt(i) for i in items) for c, items in PROD.items()}
ACCOUNT_SFM = {c: sum(amt(i) for i in items if i.get("ProductCode") == "sfm") for c, items in PROD.items()}
NON_AI = {c: ACCOUNT[c] - ACCOUNT_SFM[c] for c in ACCOUNT}
CYCLES = sorted(ACCOUNT)
MONTHS_TOTAL = sum(ACCOUNT_SFM.values())

by_model = collections.defaultdict(lambda: collections.Counter())
by_type = collections.defaultdict(lambda: collections.Counter())
by_peak = collections.defaultdict(float)
by_cycle = collections.defaultdict(lambda: collections.Counter())
for r in rows:
    m = seg(r.get("InstanceID"), 2) or "?"
    t = type_of(seg(r.get("InstanceID"), 3))
    v = amt(r)
    by_model[m]["amount"] += v; by_model[m]["orders"] += 1
    by_model[m][t] += v
    by_type[t]["amount"] += v; by_type[t]["orders"] += 1
    by_peak[peak_of(seg(r.get("InstanceID"), 3))] += v
    c = r["_cycle"]
    by_cycle[c]["amount"] += v; by_cycle[c]["orders"] += 1

DAYS = sorted(DAILY)
day_amt = {d: sum(amt(r) for r in v) for d, v in DAILY.items()}
day_models = {d: collections.Counter({seg(r.get("InstanceID"), 2): amt(r) for r in v}) for d, v in DAILY.items()}
RECENT_TOTAL = sum(day_amt.values())
PEAK_AMT = by_peak.get("峰时", 0)
OFF_AMT = by_peak.get("谷时", 0)

# UCloud ModelVerse 对比
MV = {}
if os.path.exists(MV_ORDERS):
    orders = json.load(open(MV_ORDERS, encoding="utf-8"))
    mv_by_model = collections.Counter()
    mv_by_month = collections.Counter()
    for o in orders:
        mv_by_model[o["ModelName"]] += float(o["OrderTotalPrice"])
        month = datetime.datetime.fromtimestamp(o["StartTime"]).strftime("%Y-%m")
        mv_by_month[month] += float(o["OrderTotalPrice"])
    MV = {"by_model": mv_by_model, "by_month": mv_by_month,
          "total": sum(mv_by_model.values())}

# ---------------- Excel ----------------
wb = Workbook()


def sheet(title, headers, data, widths=None, fmts=None):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for c in ws[1]:
        c.font = HFONT; c.fill = FILL; c.alignment = Alignment(horizontal="center")
    for r in data:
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
ws["A1"] = "阿里云百炼（大模型服务平台）账单核算"
ws["A1"].font = Font(bold=True, size=14)
ws.append([])
overview = [
    ("统计区间", f"{CYCLES[0]} ~ {CYCLES[-1]}"),
    ("百炼累计消费", f"¥{MONTHS_TOTAL:,.2f}"),
    ("同口径账户累计", f"¥{sum(ACCOUNT.values()):,.2f}（非 AI 部分 ¥{sum(NON_AI.values()):,.2f}）"),
    ("11 月百炼", f"¥{ACCOUNT_SFM.get('2026-11', 0):,.2f}"),
    ("12 月至今", f"¥{ACCOUNT_SFM.get('2026-12', 0):,.2f}"),
    ("月度环比", f"9→10 {(ACCOUNT_SFM.get('2026-10', 0) / ACCOUNT_SFM.get('2026-09', 1) - 1):+.0%}，"
                 f"10→11 {(ACCOUNT_SFM.get('2026-11', 0) / ACCOUNT_SFM.get('2026-10', 1) - 1):+.0%}"),
    ("近 60 天日粒度合计", f"¥{RECENT_TOTAL:,.2f}（日均 ¥{RECENT_TOTAL / max(len(DAYS), 1):,.2f}）"),
    ("月化 run-rate（按 11 月）", f"¥{ACCOUNT_SFM.get('2026-11', 0):,.0f}/月"),
    ("计费维度数", f"{len(by_type)} 类，{len(by_model)} 个模型"),
    ("峰时 / 谷时 / 不分时段", f"{PEAK_AMT / SFM_TOTAL:.0%} / {OFF_AMT / SFM_TOTAL:.0%} / "
                            f"{(SFM_TOTAL - PEAK_AMT - OFF_AMT) / SFM_TOTAL:.0%}"),
    ("最大单项", f"{max(by_type.items(), key=lambda kv: kv[1]['amount'])[0]}"),
    ("11 月双云 AI 合计", (f"¥{MV['by_month'].get('2026-11', 0) + ACCOUNT_SFM.get('2026-11', 0):,.2f}"
                        f"（ModelVerse ¥{MV['by_month'].get('2026-11', 0):,.2f} + 百炼 ¥{ACCOUNT_SFM.get('2026-11', 0):,.2f}）")
                        if MV else "-"),
]
for k, v in overview:
    ws.append([k, v])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
ws.column_dimensions["A"].width = 26
ws.column_dimensions["B"].width = 52

sheet("月度", ["账期", "百炼", "账户合计", "非 AI 部分", "百炼占比"],
      [[c, round(ACCOUNT_SFM[c], 2), round(ACCOUNT[c], 2), round(NON_AI[c], 2),
        ACCOUNT_SFM[c] / ACCOUNT[c] if ACCOUNT[c] else 0] for c in CYCLES],
      [12, 14, 14, 14, 12], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00", 5: "0.0%"})

sheet("按模型", ["模型", "金额", "占比", "计费条目数"],
      [[m, round(v["amount"], 2), v["amount"] / SFM_TOTAL, v["orders"]]
       for m, v in sorted(by_model.items(), key=lambda kv: -kv[1]["amount"])],
      [34, 14, 10, 12], {2: "¥#,##0.00", 3: "0.0%"})

sheet("计费维度", ["维度类型", "金额", "占比", "条目数"],
      [[t, round(v["amount"], 2), v["amount"] / SFM_TOTAL, v["orders"]]
       for t, v in sorted(by_type.items(), key=lambda kv: -kv[1]["amount"])],
      [18, 14, 10, 12], {2: "¥#,##0.00", 3: "0.0%"})

ws_day = sheet("按日", ["日期", "金额", "图表标签"],
               [[d, round(day_amt[d], 2), d[5:]] for d in DAYS],
               [12, 12, 12], {2: "¥#,##0.00"})

if MV:
    cmp_rows = []
    for m in sorted(set(MV["by_model"]) | set(by_model), key=lambda x: -(MV["by_model"].get(x, 0) + by_model.get(x, collections.Counter())["amount"]))[:15]:
        ali = by_model.get(m, collections.Counter())["amount"]
        ucl = MV["by_model"].get(m, 0)
        cmp_rows.append([m, round(ali, 2), round(ucl, 2), round(ali + ucl, 2)])
    sheet("双云对比", ["模型", "阿里云百炼", "UCloud ModelVerse", "合计"],
          cmp_rows, [34, 16, 20, 14], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00"})

sheet("明细(TOP100)", ["账期", "模型", "计费维度", "金额"],
      [[r["_cycle"], seg(r.get("InstanceID"), 2), seg(r.get("InstanceID"), 3), round(amt(r), 4)]
       for r in sorted(rows, key=lambda x: -amt(x))[:100]],
      [12, 32, 34, 12], {4: "¥#,##0.0000"})

ch = LineChart(); ch.title = "每日百炼消费（元）"; ch.y_axis.title = "元"
ch.height, ch.width = 8, 22
ch.add_data(Reference(ws_day, min_col=2, min_row=1, max_row=ws_day.max_row), titles_from_data=True)
ch.set_categories(Reference(ws_day, min_col=3, min_row=2, max_row=ws_day.max_row))
ws_day.add_chart(ch, "E2")

ws_model = wb["按模型"]
pie = PieChart(); pie.title = "模型成本结构"; pie.height, pie.width = 8, 14
top_n = min(ws_model.max_row, 8)
pie.add_data(Reference(ws_model, min_col=2, min_row=1, max_row=top_n), titles_from_data=True)
pie.set_categories(Reference(ws_model, min_col=1, min_row=2, max_row=top_n))
ws_model.add_chart(pie, "F2")

out_xlsx = os.path.join(BASE, "reports", f"aliyun-bailian-bill-{CYCLES[-1]}.xlsx")
os.makedirs(os.path.dirname(out_xlsx), exist_ok=True)
wb.save(out_xlsx)

# ---------------- Markdown ----------------
top_models = sorted(by_model.items(), key=lambda kv: -kv[1]["amount"])[:10]
md = f"""# 阿里云百炼（大模型服务平台）账单核算 {CYCLES[0]} ~ {CYCLES[-1]}

> 数据源：BSS OpenAPI — `QueryAccountBill`（按产品）、`QueryInstanceBill` / `DescribeInstanceBill`（按模型 × 计费维度，ProductCode=`sfm`）。
> 阿里云账单**只给金额，不给 token 数**（`Usage` 字段为空），token 量需去百炼控制台「用量统计」看；这与 UCloud ModelVerse 的账单口径不同。

## 一、总览

| 指标 | 数值 |
| --- | --- |
| 百炼累计 | **¥{MONTHS_TOTAL:,.2f}** |
| 11 月 | ¥{ACCOUNT_SFM.get('2026-11', 0):,.2f} |
| 12 月至今 | ¥{ACCOUNT_SFM.get('2026-12', 0):,.2f} |
| 月度环比 | 9→10 {(ACCOUNT_SFM.get('2026-10', 0) / ACCOUNT_SFM.get('2026-09', 1) - 1):+.0%}，10→11 {(ACCOUNT_SFM.get('2026-11', 0) / ACCOUNT_SFM.get('2026-10', 1) - 1):+.0%} |
| 近 60 天（日粒度） | ¥{RECENT_TOTAL:,.2f}，日均 ¥{RECENT_TOTAL / max(len(DAYS), 1):,.2f} |
| 峰时 / 谷时 / 不分时段 | {PEAK_AMT / SFM_TOTAL:.0%} / {OFF_AMT / SFM_TOTAL:.0%} / {(SFM_TOTAL - PEAK_AMT - OFF_AMT) / SFM_TOTAL:.0%} |
| 账户余额 | ¥4,943.85 |
| 非 AI 支出 | ¥{sum(NON_AI.values()):,.2f}（主要是 ECS） |

## 二、月度

| 账期 | 百炼 | 账户合计 | 非 AI |
| --- | --- | --- | --- |
""" + "\n".join(f"| {c} | ¥{ACCOUNT_SFM[c]:,.2f} | ¥{ACCOUNT[c]:,.2f} | ¥{NON_AI[c]:,.2f} |" for c in CYCLES) + f"""

## 三、模型结构（Top 10）

| 模型 | 金额 | 占比 |
| --- | --- | --- |
""" + "\n".join(f"| {m} | ¥{v['amount']:,.2f} | {v['amount'] / SFM_TOTAL:.0%} |" for m, v in top_models) + f"""

## 四、计费维度

| 维度 | 金额 | 占比 |
| --- | --- | --- |
""" + "\n".join(f"| {t} | ¥{v['amount']:,.2f} | {v['amount'] / SFM_TOTAL:.0%} |"
                for t, v in sorted(by_type.items(), key=lambda kv: -kv[1]["amount"])) + f"""

## 五、与 UCloud ModelVerse 对比（同一批模型，两家云）

""" + (f"""| 模型 | 阿里云百炼 | UCloud ModelVerse |
| --- | --- | --- |
""" + "\n".join(f"| {m} | ¥{by_model.get(m, collections.Counter())['amount']:,.2f} | ¥{MV['by_model'].get(m, 0):,.2f} |"
                for m in sorted(set(MV["by_model"]) | set(by_model),
                                key=lambda x: -(MV["by_model"].get(x, 0) + by_model.get(x, collections.Counter())["amount"]))[:10])
   + f"""

- **模型分工不同**：阿里云上主要跑 deepseek / kimi / qwen（国内模型），UCloud 上几乎全是 claude 系列——两边不是替代关系，而是按模型能力分工。
- UCloud ModelVerse 累计（11-03~11-27）：¥{MV['total']:,.2f}
- 阿里云百炼累计（9~12 月）：¥{MONTHS_TOTAL:,.2f}
- **11 月 AI API 合计：¥{MV['by_month'].get('2026-11', 0):,.2f}（ModelVerse）+ ¥{ACCOUNT_SFM.get('2026-11', 0):,.2f}（百炼）= ¥{MV['by_month'].get('2026-11', 0) + ACCOUNT_SFM.get('2026-11', 0):,.2f}**
""" if MV else "（本地缺少 modelverse-bill 数据，跳过对比）") + """

## 六、口径与局限

1. 阿里云账单只有金额与计费维度（输入/输出/缓存 × 峰谷），**没有 token 数**；要算单价需另接百炼用量接口或控制台导出。
2. `PretaxAmount` 为优惠后应付金额；`WipeZero`（抹零）条目可能出现负值，已计入合计。
3. 日粒度通过 `DescribeInstanceBill(Granularity=DAILY, BillingDate=...)` 逐日拉取，跨月边界已按各账期归属。
4. 百炼 2026 年起对部分 Qwen/DeepSeek 模型实行**峰谷分时计价**（_peak / _offpeak 后缀），峰时占比见总览。
"""

out_md = os.path.join(BASE, "reports", f"aliyun-bailian-bill-{CYCLES[-1]}.md")
open(out_md, "w", encoding="utf-8").write(md)
print(f"Excel: {out_xlsx}")
print(f"Markdown: {out_md}")
print(f"百炼累计 ¥{MONTHS_TOTAL:,.2f}｜11月 ¥{ACCOUNT_SFM.get('2026-11', 0):,.2f}｜近60天 ¥{RECENT_TOTAL:,.2f}")
if MV:
    print(f"双云 11 月合计 ¥{MV['by_month'].get('2026-11', 0) + ACCOUNT_SFM.get('2026-11', 0):,.2f}")
