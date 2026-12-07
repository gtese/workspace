#!/usr/bin/env python3
"""三家大模型消费合并报表：阿里云百炼 / UCloud ModelVerse / DeepSeek 官方。

数据来源：
  阿里云    ../aliyun-bill/data/instance_bill.json      QueryInstanceBill（sfm）
  UCloud    ../modelverse-bill/data/orders.json         ListPaidOrders
  DeepSeek  data/{amount,cost}-YYYY-MM-*.csv            平台用量导出（11 月、12-01~12-07）
            余额快照见 ../ai-cost/data/balance.jsonl

用法：<bundled python3> build.py
"""
import collections
import csv
import datetime
import glob
import json
import os
import sys

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BASE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(BASE)
FILL = PatternFill("solid", fgColor="2F5597")
HFONT = Font(bold=True, color="FFFFFF")
FXX = 7.2


def load_json(path):
    return json.load(open(path, encoding="utf-8"))


def seg(instance_id, idx):
    p = str(instance_id or "").split(";")
    return p[idx] if len(p) > idx else ""


# ---------- 阿里云 ----------
ali_inst = load_json(os.path.join(WS, "aliyun-bill", "data", "instance_bill.json"))
ali_nov_rows = [r for r in ali_inst.get("2026-11", []) if float(r.get("PretaxAmount") or 0) != 0]
ALI_NOV = sum(float(r["PretaxAmount"]) for r in ali_nov_rows)
ali_models, ali_dims = collections.Counter(), collections.Counter()
for r in ali_nov_rows:
    ali_models[seg(r.get("InstanceID"), 2)] += float(r["PretaxAmount"])
    ali_dims[seg(r.get("InstanceID"), 3)] += float(r["PretaxAmount"])
ALI_DEC = sum(float(r.get("PretaxAmount") or 0) for r in ali_inst.get("2026-12", []))

# ---------- UCloud ModelVerse ----------
mv_orders = load_json(os.path.join(WS, "modelverse-bill", "data", "orders.json"))
mv_nov = [o for o in mv_orders if datetime.datetime.fromtimestamp(o["StartTime"]).strftime("%Y-%m") == "2026-11"]
mv_dec = [o for o in mv_orders if datetime.datetime.fromtimestamp(o["StartTime"]).strftime("%Y-%m") == "2026-12"]
MV_NOV = sum(float(o["OrderTotalPrice"]) for o in mv_nov)
MV_DEC = sum(float(o["OrderTotalPrice"]) for o in mv_dec)
mv_models = collections.Counter()
for o in mv_nov:
    mv_models[o["ModelName"]] += float(o["OrderTotalPrice"])

# ---------- DeepSeek 官方导出 ----------
def load_ds(prefix):
    cost = list(csv.DictReader(open(glob.glob(os.path.join(BASE, "data", f"cost-{prefix}*.csv"))[0], encoding="utf-8-sig")))
    amount = list(csv.DictReader(open(glob.glob(os.path.join(BASE, "data", f"amount-{prefix}*.csv"))[0], encoding="utf-8-sig")))
    by_day = collections.Counter()
    by_model = collections.Counter()
    by_day_model = collections.defaultdict(collections.Counter)
    for r in cost:
        d = r["start_time_iso"][:10]
        by_day[d] += float(r["cost"])
        by_model[r["model"]] += float(r["cost"])
        by_day_model[d][r["model"]] += float(r["cost"])
    tok, tok_money = collections.Counter(), collections.Counter()
    for r in amount:
        if r["type"] == "request_count":
            tok["requests"] += int(float(r["amount"]))
            continue
        tok[r["type"]] += int(float(r["amount"]))
        tok_money[r["type"]] += int(float(r["amount"])) * float(r["price"])
    return {"total": sum(by_day.values()), "by_day": by_day, "by_model": by_model,
            "by_day_model": by_day_model,
            "tokens": tok, "token_money": tok_money,
            "keys": {r["api_key_name"] for r in amount}}


DS_NOV = load_ds("2026-11")
DS_DEC = load_ds("2026-12")

# 余额口径（全账号）
snaps = []
bf = os.path.join(WS, "ai-cost", "data", "balance.jsonl")
if os.path.exists(bf):
    snaps = sorted((json.loads(l) for l in open(bf, encoding="utf-8") if l.strip()), key=lambda r: r["ts"])
BAL_DEC7 = (snaps[0]["total"] - snaps[-1]["total"]) if len(snaps) >= 2 else None

# 本地 DSH 估算（另一个 key，未出现在平台导出中）
sys.path.insert(0, os.path.join(WS, "ai-cost"))
from balance import estimate_cost  # noqa: E402

DSH_NOV, DSH_NOV_N = estimate_cost(datetime.date(2026, 11, 1), datetime.date(2026, 11, 30))
DSH_NOV *= FXX
DSH_DEC7, DSH_DEC7_N = estimate_cost(datetime.date(2026, 12, 1), datetime.date(2026, 12, 7))
DSH_DEC7 *= FXX

NOV_TOTAL = ALI_NOV + MV_NOV + DS_NOV["total"]
DEC7_TOTAL = ALI_DEC + MV_DEC + (BAL_DEC7 or 0)

# ---------- Excel ----------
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
ws.title = "11月汇总"
ws["A1"] = "2026 年 11 月 三家大模型消费汇总"
ws["A1"].font = Font(bold=True, size=14)
ws.append([])
ws.append(["厂商", "平台/产品", "11 月消费", "占比", "数据性质"])
for c in ws[ws.max_row]:
    c.font = HFONT; c.fill = FILL
for name, plat, amt, note in [
    ("UCloud", "模型服务平台 ModelVerse", MV_NOV, "实账，853 笔订单"),
    ("阿里云", "百炼（大模型服务平台）", ALI_NOV, "实账，151 条计费项"),
    ("DeepSeek", "官方 API（Key「Servers」）", DS_NOV["total"], f"实账，{len(DS_NOV['by_day'])} 天有消费"),
    ("合计", "", NOV_TOTAL, "三家可核对金额"),
]:
    ws.append([name, plat, round(amt, 2), amt / NOV_TOTAL, note])
for r in range(4, ws.max_row + 1):
    ws.cell(r, 3).number_format = "¥#,##0.00"
    ws.cell(r, 4).number_format = "0.0%"
ws.cell(ws.max_row, 1).font = Font(bold=True)
ws.append([])
ws.append(["注", f"DeepSeek 平台导出只含 Key「Servers」；DSH 等其它 Key 未在其中，"
                f"本地估算 DSH 11 月 ¥{DSH_NOV:,.2f}（{DSH_NOV_N:,} 次调用），如需并入账号总额需平台侧确认。"])
ws.column_dimensions["A"].width = 12
ws.column_dimensions["B"].width = 34
ws.column_dimensions["C"].width = 16
ws.column_dimensions["D"].width = 10
ws.column_dimensions["E"].width = 56

bar = BarChart(); bar.title = "11 月消费对比（元）"; bar.height, bar.width = 8, 14
bar.add_data(Reference(ws, min_col=3, min_row=4, max_row=7), titles_from_data=False)
bar.set_categories(Reference(ws, min_col=1, min_row=4, max_row=7))
ws.add_chart(bar, "G4")

combined = ([("UCloud ModelVerse", m, v) for m, v in mv_models.items()]
            + [("阿里云百炼", m, v) for m, v in ali_models.items()]
            + [("DeepSeek 官方", m, v) for m, v in DS_NOV["by_model"].items()])
combined.sort(key=lambda x: -x[2])
sheet("11月按模型", ["厂商", "模型", "金额"],
      [[a, b, round(c, 2)] for a, b, c in combined if c >= 0.01],
      [22, 34, 14], {3: "¥#,##0.00"})

sheet("11月计费维度", ["阿里云百炼 · 计费维度", "金额", "占比"],
      [[k, round(v, 2), v / ALI_NOV] for k, v in sorted(ali_dims.items(), key=lambda kv: -kv[1])[:10]],
      [36, 14, 10], {2: "¥#,##0.00", 3: "0.0%"})

ds_nov_models = sorted(DS_NOV["by_model"].items(), key=lambda kv: -kv[1])
sheet("DeepSeek 11月", ["日期", "deepseek-flash", "deepseek-v4-pro", "合计"],
      [[d, round(DS_NOV["by_day_model"][d].get("deepseek-flash", 0), 4),
        round(DS_NOV["by_day_model"][d].get("deepseek-v4-pro", 0), 4),
        round(DS_NOV["by_day"][d], 4)]
       for d in sorted(DS_NOV["by_day"])],
      [14, 16, 16, 14], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00"})

sheet("DeepSeek 11月token", ["token 类型", "数量", "折算金额", "占比"],
      [[k, v, round(DS_NOV["token_money"][k], 4), DS_NOV["token_money"][k] / DS_NOV["total"]]
       for k, v in DS_NOV["tokens"].items() if k != "requests"],
      [26, 18, 14, 10], {3: "¥#,##0.00", 4: "0.0%"})

sheet("12月1-7实测", ["厂商", "金额", "口径", "说明"],
      [["DeepSeek 官方", round(BAL_DEC7, 2) if BAL_DEC7 else None, "余额扣减", "账号全部 Key；12-01 17:23 → 12-07 14:01"],
       ["UCloud ModelVerse", round(MV_DEC, 2), "订单实账", "12-02~12-07 共 101 笔订单"],
       ["阿里云百炼", round(ALI_DEC, 2), "账单实账", "12 月至今"],
       ["合计", round(DEC7_TOTAL, 2), "", "三家同窗口"]],
      [22, 14, 12, 52], {2: "¥#,##0.00"})

sheet("DeepSeek口径对照", ["口径", "11 月", "12-01~07", "覆盖范围"],
      [["平台导出（Key「Servers」）", round(DS_NOV["total"], 2), round(DS_DEC["total"], 2), "单个 API Key"],
       ["本地 DSH 估算（另一个 Key）", round(DSH_NOV, 2), round(DSH_DEC7, 2), "仅 DSH 客户端"],
       ["账户余额扣减", None, round(BAL_DEC7, 2) if BAL_DEC7 else None, "账号全部 Key；11 月无快照"]],
      [30, 14, 14, 30], {2: "¥#,##0.00", 3: "¥#,##0.00"})

out_xlsx = os.path.join(BASE, "reports", "ai-3cloud-nov2026.xlsx")
os.makedirs(os.path.dirname(out_xlsx), exist_ok=True)
wb.save(out_xlsx)

# ---------- Markdown ----------
md = f"""# 三家大模型消费汇总（2026 年 11 月）

## 一、11 月总览

| 厂商 | 平台/产品 | 11 月消费 | 占比 | 数据性质 |
| --- | --- | --- | --- | --- |
| UCloud | 模型服务平台 ModelVerse | **¥{MV_NOV:,.2f}** | {MV_NOV / NOV_TOTAL:.1%} | 实账，853 笔订单 |
| 阿里云 | 百炼（大模型服务平台） | **¥{ALI_NOV:,.2f}** | {ALI_NOV / NOV_TOTAL:.1%} | 实账，151 条计费项 |
| DeepSeek | 官方 API（Key「Servers」） | **¥{DS_NOV['total']:,.2f}** | {DS_NOV['total'] / NOV_TOTAL:.1%} | 实账，{len(DS_NOV['by_day'])} 天有消费 |
| **合计** | | **¥{NOV_TOTAL:,.2f}** | 100% | 三家可核对金额 |

> DeepSeek 平台导出只覆盖 API Key「Servers」。DSH 用的是另一个 Key，未包含在内——
> 本地按 token 复算 DSH 11 月约 ¥{DSH_NOV:,.2f}（{DSH_NOV_N:,} 次调用），若并入则 11 月合计约 ¥{NOV_TOTAL + DSH_NOV:,.0f}。

## 二、11 月按模型

| 厂商 | 模型 | 金额 |
| --- | --- | --- |
""" + "\n".join(f"| {a} | {b} | ¥{c:,.2f} |" for a, b, c in combined[:12] if c >= 0.01) + f"""

- **UCloud**：claude-opus-5-5 ¥{mv_models['claude-opus-5-5']:,.2f}（{mv_models['claude-opus-5-5'] / MV_NOV:.0%}），成本大头是 5m 缓存写入。
- **阿里云**：kimi-k3.1-pro ¥{ali_models['kimi-k3.1-pro']:,.2f} + deepseek-v4.1-flash-1017 ¥{ali_models['deepseek-v4.1-flash-1017']:,.2f}，合计近八成。
- **DeepSeek**：deepseek-flash ¥{DS_NOV['by_model']['deepseek-flash']:,.2f}（{DS_NOV['by_model']['deepseek-flash'] / DS_NOV['total']:.0%}），v4-pro 仅 ¥{DS_NOV['by_model'].get('deepseek-v4-pro', 0):,.2f}。
- 三家模型几乎不重叠：Claude 系只走 UCloud，国产模型只走阿里云，DeepSeek 官方走 flash。

## 三、DeepSeek 11 月结构

| 指标 | 数值 |
| --- | --- |
| 消费 | ¥{DS_NOV['total']:,.2f} |
| 请求数 | {DS_NOV['tokens']['requests']:,} |
| 缓存命中 token | {DS_NOV['tokens']['input_cache_hit_tokens']:,} |
| 未命中输入 token | {DS_NOV['tokens']['input_cache_miss_tokens']:,} |
| 输出 token | {DS_NOV['tokens']['output_tokens']:,} |
| 缓存命中率 | {DS_NOV['tokens']['input_cache_hit_tokens'] / (DS_NOV['tokens']['input_cache_hit_tokens'] + DS_NOV['tokens']['input_cache_miss_tokens']):.1%} |
| 单请求成本 | ¥{DS_NOV['total'] / DS_NOV['tokens']['requests']:.4f} |

成本结构：缓存命中 ¥{DS_NOV['token_money']['input_cache_hit_tokens']:,.2f}（{DS_NOV['token_money']['input_cache_hit_tokens'] / DS_NOV['total']:.0%}）、
未命中输入 ¥{DS_NOV['token_money']['input_cache_miss_tokens']:,.2f}（{DS_NOV['token_money']['input_cache_miss_tokens'] / DS_NOV['total']:.0%}）、
输出 ¥{DS_NOV['token_money']['output_tokens']:,.2f}（{DS_NOV['token_money']['output_tokens'] / DS_NOV['total']:.0%}）。

11 月最后几天陡增：11-26 ¥{DS_NOV['by_day']['2026-11-26']:,.0f} → 11-27 ¥{DS_NOV['by_day']['2026-11-27']:,.0f} → 11-30 ¥{DS_NOV['by_day']['2026-11-30']:,.0f}，
说明该 Key 承载的服务是在月末才上量。

## 四、12 月 1-7 日实测（三家同窗口）

| 厂商 | 金额 | 口径 |
| --- | --- | --- |
| DeepSeek 官方 | ¥{BAL_DEC7:,.2f} | 余额扣减（全部 Key） |
| UCloud ModelVerse | ¥{MV_DEC:,.2f} | 订单实账 |
| 阿里云百炼 | ¥{ALI_DEC:,.2f} | 账单实账 |
| **合计** | **¥{DEC7_TOTAL:,.2f}** | 月化约 ¥{DEC7_TOTAL / 7 * 30:,.0f} |

对比 11 月日均 ¥{NOV_TOTAL / 30:,.0f}，12 月前 7 天日均 ¥{DEC7_TOTAL / 7:,.0f}，整体节奏降到 {DEC7_TOTAL / 7 / (NOV_TOTAL / 30):.0%}：
阿里云基本停用（11 月日均 ¥{ALI_NOV / 30:,.0f} → 12 月日均 ¥{ALI_DEC / 7:,.0f}），
ModelVerse 从活跃日 ¥{MV_NOV / 22:,.0f} 降到 ¥{MV_DEC / 5:,.0f}，
DeepSeek 反而成为主要支出（7 天 ¥{BAL_DEC7:,.2f}）。

## 五、口径说明

1. 阿里云 = `QueryInstanceBill(ProductCode=sfm)` 的 `PretaxAmount`，只含百炼推理。
2. UCloud = `ListPaidOrders` 的 `OrderTotalPrice`，后付费按小时结算。
3. DeepSeek = 平台「用量信息」导出的 `cost` CSV 逐日累加；`price × amount` 与 `cost` 完全自洽（峰谷两档：命中 ¥0.02/0.04、未命中 ¥1/2、输出 ¥4/8 每百万 token）。
4. DeepSeek 导出按 API Key 维度，与账号总额存在差额；账号级只能用余额快照差分。
5. 三家均只计模型推理，不含存储、带宽、微调、搜索工具。
"""

out_md = os.path.join(BASE, "reports", "ai-3cloud-nov2026.md")
open(out_md, "w", encoding="utf-8").write(md)
print(f"Excel: {out_xlsx}")
print(f"Markdown: {out_md}")
print(f"11 月：ModelVerse ¥{MV_NOV:,.2f} + 百炼 ¥{ALI_NOV:,.2f} + DeepSeek ¥{DS_NOV['total']:,.2f} = ¥{NOV_TOTAL:,.2f}")
print(f"12 月 1-7：¥{DEC7_TOTAL:,.2f}（月化 ¥{DEC7_TOTAL / 7 * 30:,.0f}）")
