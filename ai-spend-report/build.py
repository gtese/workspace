#!/usr/bin/env python3
"""三家大模型消费合并报表：阿里云百炼 / UCloud ModelVerse / DeepSeek 官方。

数据来源（均为已核对的一手数据）：
  阿里云    ../aliyun-bill/data/instance_bill.json      QueryInstanceBill（sfm）
  UCloud    ../modelverse-bill/data/orders.json         ListPaidOrders
  DeepSeek  data/amount-*.csv + data/cost-*.csv         平台用量导出（仅 12-01~12-07）
            余额快照 data/balance 见 ../ai-cost/data/balance.jsonl

用法：<bundled python3> build.py
"""
import collections
import csv
import datetime
import glob
import json
import os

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


# ---------- 1. 阿里云：11 月 ----------
def seg(instance_id, idx):
    p = str(instance_id or "").split(";")
    return p[idx] if len(p) > idx else ""


ali_inst = load_json(os.path.join(WS, "aliyun-bill", "data", "instance_bill.json"))
ali_nov_rows = [r for r in ali_inst.get("2026-11", []) if float(r.get("PretaxAmount") or 0) != 0]
ALI_NOV = sum(float(r["PretaxAmount"]) for r in ali_nov_rows)
ali_models = collections.Counter()
ali_dims = collections.Counter()
for r in ali_nov_rows:
    ali_models[seg(r.get("InstanceID"), 2)] += float(r["PretaxAmount"])
    ali_dims[seg(r.get("InstanceID"), 3)] += float(r["PretaxAmount"])

# ---------- 2. UCloud ModelVerse ----------
mv_orders = load_json(os.path.join(WS, "modelverse-bill", "data", "orders.json"))
mv_nov = [o for o in mv_orders
          if datetime.datetime.fromtimestamp(o["StartTime"]).strftime("%Y-%m") == "2026-11"]
mv_dec = [o for o in mv_orders
          if datetime.datetime.fromtimestamp(o["StartTime"]).strftime("%Y-%m") == "2026-12"]
MV_NOV = sum(float(o["OrderTotalPrice"]) for o in mv_nov)
MV_DEC = sum(float(o["OrderTotalPrice"]) for o in mv_dec)
mv_models = collections.Counter()
for o in mv_nov:
    mv_models[o["ModelName"]] += float(o["OrderTotalPrice"])

# ---------- 3. DeepSeek 官方导出（12-01~12-07） ----------
cost_rows = list(csv.DictReader(open(glob.glob(os.path.join(BASE, "data", "cost-*.csv"))[0], encoding="utf-8-sig")))
amount_rows = list(csv.DictReader(open(glob.glob(os.path.join(BASE, "data", "amount-*.csv"))[0], encoding="utf-8-sig")))

ds_daily = collections.Counter()
ds_models = collections.Counter()
for r in cost_rows:
    day = r["start_time_iso"][:10]
    ds_daily[day] += float(r["cost"])
    ds_models[r["model"]] += float(r["cost"])
DS_DEC7 = sum(ds_daily.values())

tok = collections.Counter()
tok_amt = collections.Counter()
for r in amount_rows:
    if r["type"] == "request_count":
        tok["requests"] += int(float(r["amount"]))
        continue
    tok[r["type"]] += int(float(r["amount"]))
    tok_amt[r["type"]] += int(float(r["amount"])) * float(r["price"])

# 余额口径（全账号、全部 key）
snaps = []
bf = os.path.join(WS, "ai-cost", "data", "balance.jsonl")
if os.path.exists(bf):
    snaps = [json.loads(l) for l in open(bf, encoding="utf-8") if l.strip()]
snaps.sort(key=lambda r: r["ts"])
BAL_DEC7 = (snaps[0]["total"] - snaps[-1]["total"]) if len(snaps) >= 2 else None

# 本地 DSH 估算（只有 DSH 一个客户端）
import sys
sys.path.insert(0, os.path.join(WS, "ai-cost"))
from balance import estimate_cost  # noqa: E402

DSH_NOV, DSH_NOV_N = estimate_cost(datetime.date(2026, 11, 1), datetime.date(2026, 11, 30))
DSH_NOV *= FXX
DSH_DEC7, DSH_DEC7_N = estimate_cost(datetime.date(2026, 12, 1), datetime.date(2026, 12, 7))
DSH_DEC7 *= FXX

NOV_CONFIRMED = ALI_NOV + MV_NOV
DEC7_CONFIRMED = 63.06 + MV_DEC + (BAL_DEC7 or 0)   # 阿里云 12 月至今 ¥63.06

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
rows = [
    ["UCloud", "模型服务平台（ModelVerse）", round(MV_NOV, 2), MV_NOV / NOV_CONFIRMED, "实账（853 笔订单）"],
    ["阿里云", "百炼（大模型服务平台）", round(ALI_NOV, 2), ALI_NOV / NOV_CONFIRMED, "实账（151 条计费项）"],
    ["DeepSeek", "官方 API 平台", None, None, "待补：平台无历史用量 API，CSV 仅覆盖 12-01 起"],
    ["合计（不含 DeepSeek）", "", round(NOV_CONFIRMED, 2), 1.0, ""],
]
for r in rows:
    ws.append(r)
for r in range(ws.max_row - 3, ws.max_row + 1):
    ws.cell(r, 3).number_format = "¥#,##0.00"
    ws.cell(r, 4).number_format = "0.0%"
ws.cell(ws.max_row, 1).font = Font(bold=True)
ws.cell(ws.max_row - 1, 3).value = f"（本地 DSH 估算 ¥{DSH_NOV:,.0f}）"
ws.column_dimensions["A"].width = 22
ws.column_dimensions["B"].width = 32
ws.column_dimensions["C"].width = 16
ws.column_dimensions["D"].width = 10
ws.column_dimensions["E"].width = 52

bar = BarChart(); bar.title = "11 月消费对比（元）"; bar.height, bar.width = 8, 14
bar.add_data(Reference(ws, min_col=3, min_row=4, max_row=6), titles_from_data=False)
bar.set_categories(Reference(ws, min_col=1, min_row=4, max_row=6))
ws.add_chart(bar, "G3")

combined = []
for m, v in mv_models.items():
    combined.append(["UCloud ModelVerse", m, round(v, 2)])
for m, v in ali_models.items():
    combined.append(["阿里云百炼", m, round(v, 2)])
combined.sort(key=lambda x: -x[2])
sheet("11月按模型", ["厂商", "模型", "金额"],
      [[a, b, c] for a, b, c in combined if c >= 0.01],
      [22, 34, 14], {3: "¥#,##0.00"})

sheet("11月计费维度", ["阿里云百炼 · 计费维度", "金额", "占比"],
      [[k, round(v, 2), v / ALI_NOV] for k, v in sorted(ali_dims.items(), key=lambda kv: -kv[1])[:10]],
      [36, 14, 10], {2: "¥#,##0.00", 3: "0.0%"})

sheet("12月1-7实测", ["厂商", "金额", "口径", "说明"],
      [["DeepSeek 官方", round(BAL_DEC7, 2) if BAL_DEC7 else None, "余额扣减", "账号全部 API Key；2026-12-01 17:23 → 12-07 14:01"],
       ["UCloud ModelVerse", round(MV_DEC, 2), "订单实账", "12-02~12-07 共 101 笔订单"],
       ["阿里云百炼", 63.06, "账单实账", "12 月至今（含 11-30 尾差）"],
       ["合计", round(DEC7_CONFIRMED, 2), "", "三家同窗口可比"]],
      [22, 14, 12, 56], {2: "¥#,##0.00"})

sheet("DeepSeek口径对照", ["口径", "金额", "覆盖范围", "说明"],
      [["平台导出（单 key）", round(DS_DEC7, 2), "API Key“Servers”", "cost CSV 逐日相加，12-07 为部分日"],
       ["账户余额扣减", round(BAL_DEC7, 2) if BAL_DEC7 else None, "账号全部 key", "含 Servers + DSH + 其它 key"],
       ["本地 DSH 估算", round(DSH_DEC7, 2), "仅 DSH 客户端", f"{DSH_DEC7_N:,} 次计费步骤，按真实单价复算"],
       ["差额（其它 key）", round((BAL_DEC7 or 0) - DS_DEC7 - DSH_DEC7, 2), "", "余额 - Servers 导出 - DSH 估算"]],
      [22, 14, 20, 52], {2: "¥#,##0.00"})

sheet("DeepSeek日明细", ["日期", "金额(元)", "请求数"],
      [[d, round(v, 4), sum(int(float(r["amount"])) for r in amount_rows
                          if r["type"] == "request_count" and r["start_time_iso"][:10] == d)]
       for d, v in sorted(ds_daily.items())],
      [14, 14, 10], {2: "¥#,##0.0000"})

sheet("DeepSeek token结构", ["token 类型", "数量", "折算金额", "占比"],
      [[k, v, round(tok_amt[k], 4), tok_amt[k] / DS_DEC7]
       for k, v in tok.items() if k != "requests"],
      [26, 18, 14, 10], {3: "¥#,##0.00", 4: "0.0%"})

out_xlsx = os.path.join(BASE, "reports", "ai-3cloud-nov2026.xlsx")
os.makedirs(os.path.dirname(out_xlsx), exist_ok=True)
wb.save(out_xlsx)

# ---------- Markdown ----------
md = f"""# 三家大模型消费汇总（2026 年 11 月）

## 一、11 月总览

| 厂商 | 平台/产品 | 11 月消费 | 占比 | 数据性质 |
| --- | --- | --- | --- | --- |
| UCloud | 模型服务平台 ModelVerse | **¥{MV_NOV:,.2f}** | {MV_NOV / NOV_CONFIRMED:.1%} | 实账，853 笔订单 |
| 阿里云 | 百炼（大模型服务平台） | **¥{ALI_NOV:,.2f}** | {ALI_NOV / NOV_CONFIRMED:.1%} | 实账，151 条计费项 |
| DeepSeek | 官方 API | 待补（本地估算 ¥{DSH_NOV:,.0f}） | — | 平台无历史用量 API |
| **合计** | | **¥{NOV_CONFIRMED:,.2f}** | 100% | 不含 DeepSeek 官方 |

**11 月可确认的大模型支出 ¥{NOV_CONFIRMED:,.2f}，其中 UCloud 占 {MV_NOV / NOV_CONFIRMED:.0%}。**

## 二、11 月按模型（两家实账）

| 厂商 | 模型 | 金额 |
| --- | --- | --- |
""" + "\n".join(f"| {a} | {b} | ¥{c:,.2f} |" for a, b, c in combined[:12] if c >= 0.01) + f"""

- **UCloud 侧**：claude-opus-5-5 独占 ¥{mv_models['claude-opus-5-5']:,.2f}（{mv_models['claude-opus-5-5'] / MV_NOV:.0%}），成本大头是 5m 缓存写入。
- **阿里云侧**：kimi-k3.1-pro ¥{ali_models['kimi-k3.1-pro']:,.2f}（{ali_models['kimi-k3.1-pro'] / ALI_NOV:.0%}）+ deepseek-v4.1-flash-1017 ¥{ali_models['deepseek-v4.1-flash-1017']:,.2f}（{ali_models['deepseek-v4.1-flash-1017'] / ALI_NOV:.0%}），合计近八成。
- 两家模型几乎不重叠：UCloud 跑 Claude 系，阿里云跑国产模型系，属于能力分工而非重复采购。

## 三、12 月 1-7 日实测对比（三家同窗口）

| 厂商 | 金额 | 口径 |
| --- | --- | --- |
| DeepSeek 官方 | ¥{BAL_DEC7:,.2f} | 余额扣减（全部 key） |
| UCloud ModelVerse | ¥{MV_DEC:,.2f} | 订单实账 |
| 阿里云百炼 | ¥63.06 | 账单实账 |
| **合计** | **¥{DEC7_CONFIRMED:,.2f}** | |

三个值得注意的变化：

1. **整体降温**：12 月 1-7 日三家合计 ¥{DEC7_CONFIRMED:,.2f}，日均 ¥{DEC7_CONFIRMED / 7:,.0f}，折合月化约 ¥{DEC7_CONFIRMED / 7 * 30:,.0f}——只有 11 月（日均 ¥{NOV_CONFIRMED / 30:,.0f}）的 {DEC7_CONFIRMED / 7 / (NOV_CONFIRMED / 30):.0%}。
2. **阿里云急刹车**：11 月日均 ¥181，12 月 1-7 日合计仅 ¥63（日均 ¥9），降幅 95%；ModelVerse 也从 11 月活跃日 ¥{MV_NOV / 22:,.0f} 降到 ¥{MV_DEC / 5:,.0f}。
3. **DeepSeek 官方顶上来**：7 天 ¥{BAL_DEC7:,.2f}，占该窗口 35%，成为第二大支出；且比本地 DSH 估算（¥{DSH_DEC7:,.2f}）高一个量级——主力负载在别的客户端（API Key「Servers」）。

## 四、DeepSeek 口径对照（为什么 11 月补不上）

| 口径 | 金额 | 覆盖范围 |
| --- | --- | --- |
| 平台导出（单 key） | ¥{DS_DEC7:,.2f} | 仅 API Key「Servers」 |
| 账户余额扣减 | ¥{BAL_DEC7:,.2f} | 账号全部 key |
| 本地 DSH 估算 | ¥{DSH_DEC7:,.2f} | 仅 DSH 客户端 |
| 差额（其它 key） | ¥{(BAL_DEC7 or 0) - DS_DEC7 - DSH_DEC7:,.2f} | 余额 − Servers − DSH |

DeepSeek 平台的用量导出最细只到「按天 × 模型 × key」，**但没有历史查询 API**，只能人工在控制台选日期范围下载。11 月的数字需要你在同一页面把区间选成 `2026-11-01 ~ 2026-11-30` 再导一份，我就能把表格补齐。

## 五、口径说明

1. 阿里云 = `QueryInstanceBill(ProductCode=sfm)` 的 `PretaxAmount` 合计，只含百炼推理，不含 ECS/OSS（11 月非 AI 部分 ¥640.63）。
2. UCloud = `ListPaidOrders` 的 `OrderTotalPrice` 合计，后付费按小时结算。
3. DeepSeek 导出 = `price × amount` 与 `cost` CSV 完全一致，单价为峰谷两档（命中 ¥0.02/0.04、未命中 ¥1/2、输出 ¥4/8 每百万 token）。
4. 三家都只计模型推理费用，不含存储、带宽、微调、搜索工具等。
"""

out_md = os.path.join(BASE, "reports", "ai-3cloud-nov2026.md")
open(out_md, "w", encoding="utf-8").write(md)
print(f"Excel: {out_xlsx}")
print(f"Markdown: {out_md}")
print(f"11 月：UCloud ¥{MV_NOV:,.2f} + 阿里云 ¥{ALI_NOV:,.2f} = ¥{NOV_CONFIRMED:,.2f}（DeepSeek 待补，DSH 估算 ¥{DSH_NOV:,.0f}）")
print(f"12 月 1-7：DeepSeek ¥{BAL_DEC7:,.2f} + ModelVerse ¥{MV_DEC:,.2f} + 阿里云 ¥63.06 = ¥{DEC7_CONFIRMED:,.2f}")
