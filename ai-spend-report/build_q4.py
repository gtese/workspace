#!/usr/bin/env python3
"""2026 年 10-12 月三家大模型 API 消费汇总（阿里云百炼 / UCloud ModelVerse / DeepSeek 官方）。

数据来源：
  阿里云     ../aliyun-bill/data/{product_bill,instance_bill,daily_q4}.json
  DeepSeek   data/ds-2026Q4/{cost,amount}-2026-1{0,1,2}-*.csv  （平台用量导出压缩包）
  UCloud     ../modelverse-bill/data/orders.json + unpaid_orders.json

用法：
    "$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3" build_q4.py
"""
import collections
import csv
import datetime
import json
import os

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BASE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(BASE)
FILL = PatternFill("solid", fgColor="2F5597")
HFONT = Font(bold=True, color="FFFFFF")
MONTHS = ["2026-10", "2026-11", "2026-12"]
MLABEL = {"2026-10": "10月", "2026-11": "11月", "2026-12": "12月"}


def load(path):
    return json.load(open(path, encoding="utf-8"))


def seg(instance_id, idx):
    p = str(instance_id or "").split(";")
    return p[idx] if len(p) > idx else ""


# ---------------- 阿里云百炼 ----------------
ali_prod = load(os.path.join(WS, "aliyun-bill", "data", "product_bill.json"))
ali_inst = load(os.path.join(WS, "aliyun-bill", "data", "instance_bill.json"))
ali_daily = load(os.path.join(WS, "aliyun-bill", "data", "daily_q4.json"))
ali_bal = load(os.path.join(WS, "aliyun-bill", "data", "balance_2026-12-30.json"))["data"]

ALI = {}
for m in MONTHS:
    items = ali_prod.get(m, [])
    ALI[m] = sum(float(i.get("PretaxAmount") or 0) for i in items if i.get("ProductCode") == "sfm")
ALI["Q4"] = sum(ALI[m] for m in MONTHS)
ali_account_total = {m: sum(float(i.get("PretaxAmount") or 0) for i in ali_prod.get(m, [])) for m in MONTHS}

ali_model = collections.defaultdict(collections.Counter)
ali_dim = collections.defaultdict(collections.Counter)
for m in MONTHS:
    for r in ali_inst.get(m, []):
        v = float(r.get("PretaxAmount") or 0)
        ali_model[seg(r.get("InstanceID"), 2) or "?"][m] += v
        ali_dim[seg(r.get("InstanceID"), 3) or "?"][m] += v
ali_model_total = collections.Counter({k: sum(v.values()) for k, v in ali_model.items()})
ali_dim_total = collections.Counter({k: sum(v.values()) for k, v in ali_dim.items()})
ali_daily_sum = sum(ali_daily.values())

# ---------------- DeepSeek 官方 ----------------
DS_FILES = {
    "2026-10": "cost-2026-10-01_2026-10-31.csv",
    "2026-11": "cost-2026-11-01_2026-11-30.csv",
    "2026-12": "cost-2026-12-01_2026-12-30.csv",
}
DS = {}
ds_model = collections.defaultdict(collections.Counter)
ds_key = collections.defaultdict(collections.Counter)
ds_tok = collections.defaultdict(collections.Counter)
ds_daily = collections.Counter()
for m, name in DS_FILES.items():
    path = os.path.join(BASE, "data", "ds-2026Q4", name)
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    DS[m] = sum(float(r["cost"]) for r in rows)
    for r in rows:
        ds_model[r["model"] or "(工具调用)"][m] += float(r["cost"])
        ds_daily[r["start_time_iso"][:10]] += float(r["cost"])
    apath = path.replace("cost-", "amount-")
    arows = list(csv.DictReader(open(apath, encoding="utf-8-sig")))
    for r in arows:
        if r["price"]:
            ds_key[r["api_key_name"]][m] += int(float(r["amount"])) * float(r["price"])
        if r["type"] == "request_count":
            ds_tok[m]["request_count"] += int(float(r["amount"]))
        else:
            ds_tok[m][r["type"]] += int(float(r["amount"]))
DS["Q4"] = sum(DS[m] for m in MONTHS)
ds_model_total = collections.Counter({k: sum(v.values()) for k, v in ds_model.items()})
ds_key_total = collections.Counter({k: sum(v.values()) for k, v in ds_key.items()})

# ---------------- UCloud ModelVerse ----------------
mv_orders = load(os.path.join(WS, "modelverse-bill", "data", "orders.json"))
mv_unpaid = load(os.path.join(WS, "modelverse-bill", "data", "unpaid_orders.json")).get("unpaid", [])
mv_acc = load(os.path.join(WS, "modelverse-bill", "data", "account_2026-12-30.json"))

MV = {}
mv_model = collections.defaultdict(collections.Counter)
mv_key = collections.defaultdict(collections.Counter)
mv_daily = collections.Counter()
for o in mv_orders:
    d = datetime.datetime.fromtimestamp(o["StartTime"])
    m = d.strftime("%Y-%m")
    if m not in MONTHS:
        continue
    v = float(o["OrderTotalPrice"])
    mv_model[o["ModelName"]][m] += v
    mv_key[o.get("ResourceName") or "?"][m] += v
    mv_daily[d.strftime("%Y-%m-%d")] += v
for o in mv_unpaid:
    d = datetime.datetime.fromtimestamp(o["StartTime"])
    m = d.strftime("%Y-%m")
    if m not in MONTHS:
        continue
    v = float(o["OrderTotalPrice"])
    mv_model[o["ModelName"]][m] += v
    mv_key[o.get("ResourceName") or "?"][m] += v
    mv_daily[d.strftime("%Y-%m-%d")] += v
for m in MONTHS:
    MV[m] = sum(v[m] for v in mv_model.values())
MV["Q4"] = sum(MV[m] for m in MONTHS)
mv_model_total = collections.Counter({k: sum(v.values()) for k, v in mv_model.items()})
mv_key_total = collections.Counter({k: sum(v.values()) for k, v in mv_key.items()})

# ---------------- 合并 ----------------
PLATFORMS = [("阿里云百炼", ALI), ("DeepSeek 官方", DS), ("UCloud ModelVerse", MV)]
TOT = {m: ALI[m] + DS[m] + MV[m] for m in MONTHS}
try:
    _snaps = [json.loads(l) for l in open(os.path.join(WS, "ai-cost", "data", "balance.jsonl")) if l.strip()]
    _ds_balance = f"{max(_snaps, key=lambda x: x['ts'])['total']:,.2f}"
except Exception:
    _ds_balance = "?"
TOT["Q4"] = sum(TOT[m] for m in MONTHS)

# 模型合并（跨平台同名合并）
all_model = collections.defaultdict(lambda: collections.Counter())
model_platform = collections.defaultdict(set)
for m, v in ali_model.items():
    all_model[m].update(v); model_platform[m].add("阿里云")
for m, v in ds_model.items():
    all_model[m].update(v); model_platform[m].add("DeepSeek")
for m, v in mv_model.items():
    all_model[m].update(v); model_platform[m].add("UCloud")
all_model_total = collections.Counter({k: sum(v.values()) for k, v in all_model.items()})
model_platform.clear()
model_platform = collections.defaultdict(set)
for m, key in ((m, "阿里云") for m in ali_model):
    if all_model_total[m] and sum(ali_model[m].values()) / all_model_total[m] >= 0.01:
        model_platform[m].add(key)
for m, key in ((m, "DeepSeek") for m in ds_model):
    if all_model_total[m] and sum(ds_model[m].values()) / all_model_total[m] >= 0.01:
        model_platform[m].add(key)
for m, key in ((m, "UCloud") for m in mv_model):
    if all_model_total[m] and sum(mv_model[m].values()) / all_model_total[m] >= 0.01:
        model_platform[m].add(key)

# ---------------- Excel ----------------
wb = Workbook()


def sheet(title, headers, rows, widths=None, fmts=None, freeze="A2"):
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
    ws.freeze_panes = freeze
    return ws


ws = wb.active
ws.title = "总览"
ws["A1"] = "2026 年 10-12 月 三家大模型 API 消费汇总"
ws["A1"].font = Font(bold=True, size=14)
ws.append([])
ws.append(["平台"] + [MLABEL[m] for m in MONTHS] + ["Q4 合计", "占比"])
for c in ws[ws.max_row]:
    c.font = HFONT; c.fill = FILL; c.alignment = Alignment(horizontal="center")
for name, d in PLATFORMS:
    ws.append([name] + [round(d[m], 2) for m in MONTHS] + [round(d["Q4"], 2), d["Q4"] / TOT["Q4"]])
ws.append(["合计"] + [round(TOT[m], 2) for m in MONTHS] + [round(TOT["Q4"], 2), 1.0])
for r in range(ws.max_row - 3, ws.max_row + 1):
    for c in (2, 3, 4, 5):
        ws.cell(r, c).number_format = "¥#,##0.00"
    ws.cell(r, 6).number_format = "0.0%"
    ws.cell(r, 1).font = Font(bold=True)
ws.append([])
summary = [
    ("统计区间", "2026-10-01 ~ 2026-12-30（UCloud 仅到 12-11）"),
    ("Q4 合计", f"¥{TOT['Q4']:,.2f}"),
    ("单月峰值", f"11 月 ¥{TOT['2026-11']:,.2f}"),
    ("环比", f"10→11 {(TOT['2026-11'] / TOT['2026-10'] - 1):+.0%}，11→12 {(TOT['2026-12'] / TOT['2026-11'] - 1):+.0%}（12 月未满）"),
    ("阿里云账户余额", f"¥{ali_bal.get('AvailableAmount')}（百炼 12 月仍在用，ECS 占 12 月账户支出 60%）"),
    ("DeepSeek 余额", "¥%s" % _ds_balance),
    ("UCloud 余额 / 欠单", f"¥{mv_acc['balance']['AccountInfo']['Amount']} / 待付 ¥{mv_acc['order_amount']['UnpaidAmount']}（12-11 后无新订单）"),
    ("DeepSeek 期初", "10 月仅 10-30、10-31 有消费记录（此前未用或未开通）"),
    ("口径提醒", "三家均只计模型推理；阿里云剔除 ECS/OSS；DeepSeek 为全 Key 导出；UCloud 含 42.59 未付单"),
]
for k, v in summary:
    ws.append([k, v])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
ws.merge_cells(start_row=ws.max_row, start_column=2, end_row=ws.max_row, end_column=6)
ws.column_dimensions["A"].width = 20
ws.column_dimensions["B"].width = 20
ws.column_dimensions["C"].width = 20
ws.column_dimensions["D"].width = 20
ws.column_dimensions["E"].width = 16
ws.column_dimensions["F"].width = 10

# 月度柱状图
bar = BarChart(); bar.title = "月度消费（元）"; bar.height, bar.width = 8, 16
bar.add_data(Reference(ws, min_col=1, min_row=4, max_col=4, max_row=6), titles_from_data=True, from_rows=True)
bar.set_categories(Reference(ws, min_col=2, min_row=3, max_col=4, max_row=3))
bar.y_axis.title = "元"
ws.add_chart(bar, "H3")

# 月度明细
ws2 = sheet("月度", ["月份", "阿里云百炼", "DeepSeek", "UCloud ModelVerse", "合计", "较上月"],
            [[MLABEL[m], round(ALI[m], 2), round(DS[m], 2), round(MV[m], 2), round(TOT[m], 2),
              (TOT[m] / TOT[MONTHS[i - 1]] - 1) if i else None] for i, m in enumerate(MONTHS)],
            [10, 16, 14, 20, 14, 12], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00", 5: "¥#,##0.00", 6: "0.0%"})

# 合并模型 TOP
top_models = all_model_total.most_common(25)
ws3 = sheet("按模型", ["模型", "厂商"] + [MLABEL[m] for m in MONTHS] + ["Q4 合计", "占比"],
            [[m, "/".join(sorted(model_platform[m]))] + [round(all_model[m][mm], 2) for mm in MONTHS]
             + [round(v, 2), v / TOT["Q4"]] for m, v in top_models],
            [30, 20, 12, 12, 12, 14, 10],
            {3: "¥#,##0.00", 4: "¥#,##0.00", 5: "¥#,##0.00", 6: "¥#,##0.00", 7: "0.0%"})

# 阿里云
sheet("阿里云百炼", ["模型"] + [MLABEL[m] for m in MONTHS] + ["Q4 合计"],
      [[m] + [round(ali_model[m][mm], 2) for mm in MONTHS] + [round(v, 2)]
       for m, v in ali_model_total.most_common()],
      [32, 12, 12, 12, 14], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00", 5: "¥#,##0.00"})

sheet("阿里云-计费维度", ["计费维度"] + [MLABEL[m] for m in MONTHS] + ["Q4 合计"],
      [[d] + [round(ali_dim[d][mm], 2) for mm in MONTHS] + [round(v, 2)]
       for d, v in ali_dim_total.most_common()],
      [34, 12, 12, 12, 14], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00", 5: "¥#,##0.00"})

# DeepSeek
sheet("DeepSeek-按模型", ["模型"] + [MLABEL[m] for m in MONTHS] + ["Q4 合计"],
      [[m] + [round(ds_model[m][mm], 2) for mm in MONTHS] + [round(v, 2)]
       for m, v in ds_model_total.most_common()],
      [26, 14, 14, 14, 14], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00", 5: "¥#,##0.00"})

sheet("DeepSeek-按Key", ["API Key"] + [MLABEL[m] for m in MONTHS] + ["Q4 合计", "占比"],
      [[k] + [round(ds_key[k][mm], 2) for mm in MONTHS] + [round(v, 2), v / DS["Q4"]]
       for k, v in ds_key_total.most_common()],
      [16, 14, 14, 14, 14, 10], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00", 5: "¥#,##0.00", 6: "0.0%"})

TOKEN_LABEL = {"request_count": "请求数", "input_cache_hit_tokens": "输入-缓存命中",
               "input_cache_miss_tokens": "输入-未命中", "output_tokens": "输出",
               "function_call": "工具调用"}
sheet("DeepSeek-token", ["token 类型"] + [MLABEL[m] for m in MONTHS] + ["Q4 合计"],
      [[TOKEN_LABEL[k]] + [ds_tok[m][k] for m in MONTHS] + [sum(ds_tok[m][k] for m in MONTHS)]
       for k in ["request_count", "input_cache_hit_tokens", "input_cache_miss_tokens",
                 "output_tokens", "function_call"]],
      [26, 18, 18, 18, 20], {2: "#,##0", 3: "#,##0", 4: "#,##0", 5: "#,##0"})

# UCloud
sheet("UCloud-按模型", ["模型"] + [MLABEL[m] for m in MONTHS] + ["Q4 合计", "占比"],
      [[m] + [round(mv_model[m][mm], 2) for mm in MONTHS] + [round(v, 2), v / MV["Q4"]]
       for m, v in mv_model_total.most_common()],
      [30, 14, 14, 14, 14, 10], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00", 5: "¥#,##0.00", 6: "0.0%"})

sheet("UCloud-按Key", ["API Key"] + [MLABEL[m] for m in MONTHS] + ["Q4 合计"],
      [[k] + [round(mv_key[k][mm], 2) for mm in MONTHS] + [round(v, 2)]
       for k, v in mv_key_total.most_common()],
      [16, 14, 14, 14, 14], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00", 5: "¥#,##0.00"})

# 按日
all_days = sorted(set(ali_daily) | set(ds_daily) | set(mv_daily))
ws_day = sheet("按日", ["日期", "阿里云百炼", "DeepSeek", "UCloud", "合计"],
               [[d, round(ali_daily.get(d, 0), 2), round(ds_daily.get(d, 0), 2),
                 round(mv_daily.get(d, 0), 2),
                 round(ali_daily.get(d, 0) + ds_daily.get(d, 0) + mv_daily.get(d, 0), 2)]
                for d in all_days],
               [12, 14, 14, 14, 14], {2: "¥#,##0.00", 3: "¥#,##0.00", 4: "¥#,##0.00", 5: "¥#,##0.00"})

line = LineChart(); line.title = "每日消费（元）"; line.y_axis.title = "元"
line.height, line.width = 9, 24
line.add_data(Reference(ws_day, min_col=5, min_row=1, max_row=ws_day.max_row), titles_from_data=True)
line.set_categories(Reference(ws_day, min_col=1, min_row=2, max_row=ws_day.max_row))
ws_day.add_chart(line, "G2")

# 口径
sheet("口径与发现", ["项", "说明"],
      [["区间", "2026-10-01 ~ 2026-12-30"],
       ["阿里云", "QueryAccountBill(ProductCode=sfm) 月度账单；12 月比 DescribeInstanceBill 明细多 ¥5.80（账单已含未落实例的调整，以月度账单为准）"],
       ["DeepSeek", "平台导出的 cost CSV 逐日汇总；amount CSV 的 price×amount 与之完全一致；全 Key（9~12 个）"],
       ["UCloud", "ListPaidOrders 已付订单 + ListUnpaidOrders 未付 1 笔 ¥42.59；11-03 起才有订单，12-11 后无订单"],
       ["模型合并", "同名模型跨平台合并（如 qwen3.8-max 同时出现在阿里云与 UCloud），厂商列标注来源"],
       ["未计入", "ECS/OSS 等非模型费用；UCloud 云主机/EIP；阿里云账户中 11 月 ECS ¥640.60、12 月 ECS ¥1,856.98"],
       ["重要变化", "11 月 UCloud 占 62%；12 月阿里云百炼环比 -77%、UCloud 仅记录到 12-11（余额不足导致停用），DeepSeek 12 月环比 +54% 成第一"]],
      [16, 110])

out_xlsx = os.path.join(BASE, "reports", "ai-3cloud-2026Q4.xlsx")
os.makedirs(os.path.dirname(out_xlsx), exist_ok=True)
wb.save(out_xlsx)

# ---------------- Markdown ----------------
md = f"""# 三家大模型 API 消费汇总（2026 年 10-12 月）

> 数据来源：阿里云 BSS 账单（QueryAccountBill，ProductCode=sfm）｜DeepSeek 平台用量导出（10/11/12 月三个压缩包，全 Key）｜UCloud ModelVerse 订单接口（已付 + 未付）。
> 金额单位：人民币元。

## 一、季度总览

| 平台 | 10 月 | 11 月 | 12 月 | Q4 合计 | 占比 |
| --- | --- | --- | --- | --- | --- |
| 阿里云百炼 | ¥{ALI['2026-10']:,.2f} | ¥{ALI['2026-11']:,.2f} | ¥{ALI['2026-12']:,.2f} | **¥{ALI['Q4']:,.2f}** | {ALI['Q4'] / TOT['Q4']:.1%} |
| DeepSeek 官方 | ¥{DS['2026-10']:,.2f} | ¥{DS['2026-11']:,.2f} | ¥{DS['2026-12']:,.2f} | **¥{DS['Q4']:,.2f}** | {DS['Q4'] / TOT['Q4']:.1%} |
| UCloud ModelVerse | ¥{MV['2026-10']:,.2f} | ¥{MV['2026-11']:,.2f} | ¥{MV['2026-12']:,.2f} | **¥{MV['Q4']:,.2f}** | {MV['Q4'] / TOT['Q4']:.1%} |
| **合计** | **¥{TOT['2026-10']:,.2f}** | **¥{TOT['2026-11']:,.2f}** | **¥{TOT['2026-12']:,.2f}** | **¥{TOT['Q4']:,.2f}** | 100% |

- **10→11 月 +563%**，11 月是绝对峰值（¥{TOT['2026-11']:,.2f}，占全季 {TOT['2026-11'] / TOT['Q4']:.0%}）；
- **11→12 月 -62%**，但 12 月数字不完整：阿里云/DeepSeek 到 12-30，**UCloud 只到 12-11**（账户余额 ¥37.60、有一笔 ¥42.59 待付单未支付，之后无任何订单）；
- DeepSeek 10 月只有 10-30、10-31 两天记录（¥83.24），不是完整月份。

## 二、月度趋势

| 月份 | 阿里云百炼 | DeepSeek | UCloud | 合计 |
| --- | --- | --- | --- | --- |
""" + "\n".join(f"| {MLABEL[m]} | ¥{ALI[m]:,.2f} | ¥{DS[m]:,.2f} | ¥{MV[m]:,.2f} | ¥{TOT[m]:,.2f} |" for m in MONTHS) + f"""

## 三、模型消耗 TOP 10（三家合并）

| 模型 | 厂商 | Q4 合计 | 占比 |
| --- | --- | --- | --- |
""" + "\n".join(f"| {m} | {'/'.join(sorted(model_platform[m]))} | ¥{v:,.2f} | {v / TOT['Q4']:.1%} |" for m, v in top_models[:10]) + f"""

- **claude-opus-5-5 一家占 {all_model_total['claude-opus-5-5'] / TOT['Q4']:.0%}**（¥{all_model_total['claude-opus-5-5']:,.2f}），是最大的单一成本；
- 阿里云侧 Q4 三甲：deepseek-v4.1-flash-1017 ¥{ali_model_total['deepseek-v4.1-flash-1017']:,.2f}、kimi-k3.1-pro ¥{ali_model_total['kimi-k3.1-pro']:,.2f}、deepseek-v4.1-flash ¥{ali_model_total['deepseek-v4.1-flash']:,.2f}；
- DeepSeek 官方只用 flash / v4-pro 两个模型，Q4 合计 ¥{ds_model_total['deepseek-flash']:,.2f} + ¥{ds_model_total['deepseek-v4-pro']:,.2f}。

## 四、DeepSeek 明细（按 Key）

| API Key | 10 月 | 11 月 | 12 月 | Q4 合计 |
| --- | --- | --- | --- | --- |
""" + "\n".join(f"| {k} | " + " | ".join(f"¥{ds_key[k][m]:,.2f}" for m in MONTHS) + f" | ¥{v:,.2f} |"
                for k, v in ds_key_total.most_common()) + f"""

- **12 月 APIServer 一个 Key 花 ¥{ds_key['APIServer']['2026-12']:,.2f}**（占 12 月 DeepSeek 的 {ds_key['APIServer']['2026-12'] / DS['2026-12']:.0%}），11 月它还是 0；
- 11 月最大的是王心遥（¥{ds_key['王心遥']['2026-11']:,.2f}）和兰存清（¥{ds_key['兰存清']['2026-11']:,.2f}）；
- DeepSeek 缓存命中率极高：Q4 命中率 {sum(ds_tok[m]['input_cache_hit_tokens'] for m in MONTHS) / (sum(ds_tok[m]['input_cache_hit_tokens'] for m in MONTHS) + sum(ds_tok[m]['input_cache_miss_tokens'] for m in MONTHS)):.1%}，Q4 请求 {sum(ds_tok[m]['request_count'] for m in MONTHS):,} 次。

## 五、UCloud ModelVerse 明细

| 模型 | 11 月 | 12 月 | Q4 合计 |
| --- | --- | --- | --- |
""" + "\n".join(f"| {m} | ¥{mv_model[m]['2026-11']:,.2f} | ¥{mv_model[m]['2026-12']:,.2f} | ¥{v:,.2f} |"
                for m, v in mv_model_total.most_common(8)) + f"""

- 11 月 claude-opus-5-5 一支独大（¥{mv_model['claude-opus-5-5']['2026-11']:,.2f}，占当月 {mv_model['claude-opus-5-5']['2026-11'] / MV['2026-11']:.0%}）；
- 12 月结构转为 fable 为主（¥{mv_model['claude-fable-5-2']['2026-12']:,.2f}），opus-5-5 降到 ¥{mv_model['claude-opus-5-5']['2026-12']:,.2f}；
- 主要使用人：11 月刘森 ¥{mv_key['刘森']['2026-11']:,.2f}（99.99%），12 月刘森 ¥{mv_key['刘森']['2026-12']:,.2f} + John ¥{mv_key['John']['2026-12']:,.2f}；
- **12-11 之后无订单**：余额 ¥{mv_acc['balance']['AccountInfo']['Amount']}，1 笔 ¥{mv_acc['order_amount']['UnpaidAmount']} 待支付。需要的话现在就要处理，否则该平台一直是停止状态。

## 六、口径说明

1. **阿里云**：采用 `QueryAccountBill` 的月度账单；它比 `DescribeInstanceBill` 的实例明细多 ¥5.80（12 月），属账单已含、实例明细尚未落账的调整。
2. **DeepSeek**：三个压缩包是全 Key 导出（11 月 9 个 Key、12 月 10 个 Key）。**此前只看到 Servers 单 Key，11 月曾报 ¥396.67，此处已修正为 ¥{DS['2026-11']:,.2f}。**
3. **UCloud**：`ListPaidOrders` 已付订单 + 1 笔未付 ¥42.59（计入 12 月）；订单按 UTC+8 小时结算归入月份。
4. 三家都只统计模型推理；不含 ECS/OSS、UCloud 云主机/EIP、以及 DeepSeek 平台外的调用。
5. 12 月未满月（截至 12-30），且 UCloud 在 12-11 后停用，所以 12 月环比下降不代表真实需求下降。
"""

out_md = os.path.join(BASE, "reports", "ai-3cloud-2026Q4.md")
open(out_md, "w", encoding="utf-8").write(md)
print("Excel:", out_xlsx)
print("Markdown:", out_md)
for m in MONTHS:
    print(f"{m}: 阿里云 ¥{ALI[m]:,.2f}  DeepSeek ¥{DS[m]:,.2f}  UCloud ¥{MV[m]:,.2f}  合计 ¥{TOT[m]:,.2f}")
print(f"Q4 合计 ¥{TOT['Q4']:,.2f}")
