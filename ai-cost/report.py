#!/usr/bin/env python3
"""把 data/usage.json + pricing.json 算成钱，输出 Excel 报表与 Markdown 摘要。

用带 openpyxl 的 Python 运行（DSH 内置运行时即可）：
    <bundled>/python3 report.py
"""
import collections
import datetime
import json
import os

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BASE = os.path.dirname(os.path.abspath(__file__))
PRICING = json.load(open(os.path.join(BASE, "pricing.json"), encoding="utf-8"))
ROWS = json.load(open(os.path.join(BASE, "data", "usage.json"), encoding="utf-8"))
FX = PRICING["fx_cny"]
PEAK_HOURS = PRICING["peak_utc_hours"]


def is_peak(ts_ms):
    """UTC 周一至周五的峰时段；节假日未扣除（影响很小，另见 README 口径）。"""
    dt = datetime.datetime.fromtimestamp(ts_ms / 1000, datetime.timezone.utc)
    if dt.weekday() >= 5:
        return False
    return any(lo <= dt.hour < hi for lo, hi in PEAK_HOURS)


def price_for(model):
    return PRICING["models"].get(model) or PRICING["models"]["deepseek-flash"]


def cost_of(row, *, model=None, force_offpeak=False, no_cache=False, scale=1.0):
    p = price_for(model or row["model"])
    i = 0 if (force_offpeak or not row["peak"]) else 1
    hit = row["cache_read"] * scale
    miss = row["input"] * scale
    if no_cache:            # 假设没有缓存：命中部分按未命中计价
        miss += hit
        hit = 0
    return (hit / 1e6 * p["cache_hit"][i]
            + miss / 1e6 * p["cache_miss"][i]
            + row["output"] * scale / 1e6 * p["output"][i])


for r in ROWS:
    r["peak"] = is_peak(r["time"]) if r["time"] else False
    r["cost"] = cost_of(r)
    r["date"] = datetime.datetime.fromtimestamp(r["time"] / 1000).strftime("%Y-%m-%d")
    r["hour"] = datetime.datetime.fromtimestamp(r["time"] / 1000).hour

TOTAL = sum(r["cost"] for r in ROWS)
SESSIONS = len({r["session"] for r in ROWS})
DATES = sorted({r["date"] for r in ROWS})
SPAN = (datetime.date.fromisoformat(DATES[-1]) - datetime.date.fromisoformat(DATES[0])).days + 1
TOK = {k: sum(r[k] for r in ROWS) for k in ("input", "output", "cache_read", "cache_write")}
HIT_RATE = TOK["cache_read"] / (TOK["cache_read"] + TOK["input"])
PEAK_COST = sum(r["cost"] for r in ROWS if r["peak"])

by_day = collections.defaultdict(lambda: collections.Counter())
by_week = collections.defaultdict(float)
by_model = collections.defaultdict(lambda: collections.Counter())
by_session = collections.defaultdict(lambda: collections.Counter())
by_preset = collections.defaultdict(lambda: collections.Counter())
by_hour = collections.defaultdict(float)

for r in ROWS:
    d = by_day[r["date"]]
    d["cost"] += r["cost"]; d["steps"] += 1; d["peak"] += r["cost"] if r["peak"] else 0
    d["input"] += r["input"]; d["output"] += r["output"]; d["cache_read"] += r["cache_read"]
    dt = datetime.date.fromisoformat(r["date"])
    by_week[dt - datetime.timedelta(days=dt.weekday())] += r["cost"]
    m = by_model[r["model"] or "?"]
    m["cost"] += r["cost"]; m["steps"] += 1
    m["input"] += r["input"]; m["output"] += r["output"]; m["cache_read"] += r["cache_read"]
    s = by_session[r["session"]]
    s["cost"] += r["cost"]; s["steps"] += 1
    s["input"] += r["input"]; s["output"] += r["output"]; s["cache_read"] += r["cache_read"]
    s["date"] = r["date"]; s["model"] = r["model"]
    pr = by_preset[r["preset"] or "?"]
    pr["cost"] += r["cost"]; pr["steps"] += 1
    by_hour[r["hour"]] += r["cost"]

_last = datetime.date.fromisoformat(DATES[-1])
LAST7 = sum(c for d, c in ((d, by_day[d]["cost"]) for d in DATES)
            if (_last - datetime.date.fromisoformat(d)).days < 7)

scenarios = [
    ("A 全部调度到谷时（非工作时段跑批）", sum(cost_of(r, force_offpeak=True) for r in ROWS)),
    ("B 缓存完全失效（上下文反复重建）", sum(cost_of(r, no_cache=True) for r in ROWS)),
    ("C 上下文压缩 30%（更短的历史）", sum(cost_of(r, scale=0.7) for r in ROWS)),
    ("D v4-pro 全部降级为 flash", sum(cost_of(r, model="deepseek-flash") for r in ROWS)),
    ("E A+C 同时生效", sum(cost_of(r, force_offpeak=True, scale=0.7) for r in ROWS)),
]

# ---------- Excel ----------
wb = Workbook()
H = Font(bold=True, color="FFFFFF")
FILL = PatternFill("solid", fgColor="2F5597")
TITLE = Font(bold=True, size=14)


def sheet(title, headers, rows, widths=None, fmts=None):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for c in ws[1]:
        c.font = H; c.fill = FILL; c.alignment = Alignment(horizontal="center")
    for row in rows:
        ws.append(row)
    for idx, w in enumerate(widths or [], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
    for col, fmt in (fmts or {}).items():
        for r in range(2, ws.max_row + 1):
            ws.cell(row=r, column=col).number_format = fmt
    ws.freeze_panes = "A2"
    return ws


ws = wb.active
ws.title = "总览"
metrics = [
    ("统计区间", f"{DATES[0]} ~ {DATES[-1]}（{SPAN} 天，其中 {len(DATES)} 天有调用）"),
    ("会话数", f"{SESSIONS}"),
    ("计费步骤（模型调用）数", f"{len(ROWS):,}"),
    ("输入 token（缓存未命中）", f"{TOK['input']:,}"),
    ("缓存读 token（命中）", f"{TOK['cache_read']:,}"),
    ("输出 token", f"{TOK['output']:,}"),
    ("总 token", f"{sum(TOK.values()):,}"),
    ("缓存命中率", f"{HIT_RATE:.1%}"),
    ("总成本（USD）", f"${TOTAL:,.2f}"),
    ("总成本（CNY，汇率 %.1f）" % FX, f"¥{TOTAL * FX:,.0f}"),
    ("日均（按自然日）", f"${TOTAL / SPAN:,.2f}/天"),
    ("活跃日日均", f"${TOTAL / len(DATES):,.2f}/天（{len(DATES)} 个活跃日）"),
    ("月化 run-rate（自然日）", f"${TOTAL / SPAN * 30:,.2f}/月（≈¥{TOTAL / SPAN * 30 * FX:,.0f}）"),
    ("月化 run-rate（活跃日）", f"${TOTAL / len(DATES) * 30:,.2f}/月（≈¥{TOTAL / len(DATES) * 30 * FX:,.0f}）"),
    ("最近 7 天日均 / 月化", f"${LAST7 / 7:,.2f}/天 ｜ ${LAST7 / 7 * 30:,.2f}/月（≈¥{LAST7 / 7 * 30 * FX:,.0f}）"),
    ("每步均价", f"${TOTAL / len(ROWS):,.4f}"),
    ("每会话均价", f"${TOTAL / SESSIONS:,.2f}"),
    ("峰时成本占比", f"{PEAK_COST / TOTAL:.0%}（${PEAK_COST:,.2f}）"),
    ("成本 TOP1 会话占比", f"{max(s['cost'] for s in by_session.values()) / TOTAL:.0%}"),
]
ws.append([f"AI API 成本核算（{DATES[0]} ~ {DATES[-1]}）"]); ws["A1"].font = TITLE
ws.append([])
for k, v in metrics:
    ws.append([k, v])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
ws.column_dimensions["A"].width = 30
ws.column_dimensions["B"].width = 48

sheet("按日", ["日期", "调用步数", "成本 USD", "成本 CNY", "峰时成本", "输入(未命中)", "缓存读", "输出"],
      [[d, by_day[d]["steps"], round(by_day[d]["cost"], 4), round(by_day[d]["cost"] * FX, 2),
        round(by_day[d]["peak"], 4), by_day[d]["input"], by_day[d]["cache_read"], by_day[d]["output"]]
       for d in DATES],
      [12, 10, 12, 12, 12, 14, 14, 12], {3: "$#,##0.00", 4: "¥#,##0.00", 5: "$#,##0.00"})

sheet("按周", ["周起始", "成本 USD", "成本 CNY"],
      [[str(w), round(c, 4), round(c * FX, 2)] for w, c in sorted(by_week.items())],
      [14, 12, 12], {2: "$#,##0.00", 3: "¥#,##0.00"})

sheet("按模型", ["模型", "调用步数", "成本 USD", "占比", "每步均价", "输入(未命中)", "缓存读", "输出"],
      [[m, g["steps"], round(g["cost"], 4), g["cost"] / TOTAL, round(g["cost"] / g["steps"], 5),
        g["input"], g["cache_read"], g["output"]]
       for m, g in sorted(by_model.items(), key=lambda kv: -kv[1]["cost"])],
      [24, 10, 12, 10, 12, 14, 14, 12], {3: "$#,##0.00", 4: "0.0%", 5: "$#,##0.0000"})

sess_rows = [[s, g["date"], g["model"], g["steps"], round(g["cost"], 4), round(g["cost"] * FX, 2),
              g["input"], g["cache_read"], g["output"]]
             for s, g in sorted(by_session.items(), key=lambda kv: -kv[1]["cost"])[:50]]
sheet("按会话(TOP50)", ["会话 ID", "日期", "模型", "步数", "成本 USD", "成本 CNY", "输入(未命中)", "缓存读", "输出"],
      sess_rows, [38, 12, 24, 8, 12, 12, 14, 14, 12],
      {5: "$#,##0.00", 6: "¥#,##0.00"})

sheet("按预设", ["Agent 预设", "步数", "成本 USD", "占比", "每步均价"],
      [[k, g["steps"], round(g["cost"], 4), g["cost"] / TOTAL, round(g["cost"] / g["steps"], 5)]
       for k, g in sorted(by_preset.items(), key=lambda kv: -kv[1]["cost"])],
      [16, 10, 12, 10, 12], {3: "$#,##0.00", 4: "0.0%", 5: "$#,##0.0000"})

sheet("时段分布", ["北京时间小时", "成本 USD", "占比"],
      [[f"{h:02d}:00", round(by_hour[h], 4), by_hour[h] / TOTAL] for h in sorted(by_hour)],
      [14, 12, 10], {2: "$#,##0.00", 3: "0.0%"})

sheet("情景测算", ["情景", "成本 USD", "较当前变化", "说明"],
      [[name, round(v, 2), round(v - TOTAL, 2),
        ("节省" if v < TOTAL else "增加") + f" ${abs(v - TOTAL):,.2f}"]
       for name, v in scenarios],
      [40, 14, 14, 24], {2: "$#,##0.00", 3: "$#,##0.00"})

# ---------- 图表 ----------
from openpyxl.chart import LineChart, PieChart, Reference

ws_day = wb["按日"]
ch = LineChart()
ch.title = "每日成本（USD）"
ch.y_axis.title = "USD"
ch.height, ch.width = 8, 22
ch.add_data(Reference(ws_day, min_col=3, min_row=1, max_row=ws_day.max_row), titles_from_data=True)
ch.set_categories(Reference(ws_day, min_col=1, min_row=2, max_row=ws_day.max_row))
ws_day.add_chart(ch, "J2")

ws_model = wb["按模型"]
pie = PieChart()
pie.title = "模型成本结构"
pie.height, pie.width = 8, 14
pie.add_data(Reference(ws_model, min_col=3, min_row=1, max_row=ws_model.max_row), titles_from_data=True)
pie.set_categories(Reference(ws_model, min_col=1, min_row=2, max_row=ws_model.max_row))
ws_model.add_chart(pie, "J2")

out_xlsx = os.path.join(BASE, "reports", f"ai-api-cost-{DATES[-1]}.xlsx")
os.makedirs(os.path.dirname(out_xlsx), exist_ok=True)
wb.save(out_xlsx)

# ---------- Markdown ----------
top_sessions = sorted(by_session.items(), key=lambda kv: -kv[1]["cost"])
md = f"""# AI API 成本核算 {DATES[0]} ~ {DATES[-1]}

> 数据源：本机 DSH 会话记录中的 token usage（只取用量字段，不读对话内容）。
> 价格来自 DeepSeek 官方价目表，区分峰谷与缓存命中；汇率 1 USD = {FX:.1f} CNY。

## 一、总览

| 指标 | 数值 |
| --- | --- |
| 期间 | {DATES[0]} ~ {DATES[-1]}（{SPAN} 天，{len(DATES)} 天有调用） |
| 会话 / 计费步骤 | {SESSIONS} / {len(ROWS):,} |
| 总 token | {sum(TOK.values()):,}（输入 {TOK['input']/1e6:.1f}M ｜ 缓存读 {TOK['cache_read']/1e9:.2f}B ｜ 输出 {TOK['output']/1e6:.1f}M） |
| 缓存命中率 | {HIT_RATE:.1%} |
| 总成本 | **${TOTAL:,.2f}**（≈¥{TOTAL*FX:,.0f}） |
| 日均 / 月化（自然日） | ${TOTAL/SPAN:,.2f}/天 ｜ ${TOTAL/SPAN*30:,.2f}/月 |
| 近 7 天水位（月化） | ${LAST7/7:,.2f}/天 ｜ **${LAST7/7*30:,.2f}/月（≈¥{LAST7/7*30*FX:,.0f}）** |
| 每步 / 每会话 | ${TOTAL/len(ROWS):,.4f} ｜ ${TOTAL/SESSIONS:,.2f} |

## 二、成本结构

按模型：

| 模型 | 步数 | 成本 | 占比 |
| --- | --- | --- | --- |
""" + "\n".join(f"| {m} | {g['steps']:,} | ${g['cost']:,.2f} | {g['cost']/TOTAL:.0%} |"
                for m, g in sorted(by_model.items(), key=lambda kv: -kv[1]["cost"])) + f"""

按 token 类型：缓存读占 token 量的 {TOK['cache_read']/sum(TOK.values()):.0%}，但只占成本的
{sum(r['cache_read']/1e6*price_for(r['model'])['cache_hit'][1 if r['peak'] else 0] for r in ROWS)/TOTAL:.0%}；
**未命中的输入 token 只占 token 量 {TOK['input']/sum(TOK.values()):.1%}，却贡献了
{sum(r['input']/1e6*price_for(r['model'])['cache_miss'][1 if r['peak'] else 0] for r in ROWS)/TOTAL:.0%} 的成本**。

峰时（UTC 01-04、06-10，即北京时间 09-12、14-18 工作日）成本占 **{PEAK_COST/TOTAL:.0%}**。

## 三、集中度

- 最贵单会话：${top_sessions[0][1]['cost']:,.2f}（{top_sessions[0][1]['cost']/TOTAL:.0%}），共 {top_sessions[0][1]['steps']:,} 步
- 前 3 个会话：${sum(s['cost'] for _, s in top_sessions[:3]):,.2f}（{sum(s['cost'] for _, s in top_sessions[:3])/TOTAL:.0%}）
- 前 10 个会话：${sum(s['cost'] for _, s in top_sessions[:10]):,.2f}（{sum(s['cost'] for _, s in top_sessions[:10])/TOTAL:.0%}）

## 四、情景测算

| 情景 | 成本 | 变化 |
| --- | --- | --- |
""" + "\n".join(f"| {n} | ${v:,.2f} | {'省' if v < TOTAL else '增'} ${abs(v-TOTAL):,.2f} |" for n, v in scenarios) + f"""

## 五、周趋势

| 周起始 | 成本 |
| --- | --- |
""" + "\n".join(f"| {w} | ${c:,.2f} |" for w, c in sorted(by_week.items())) + """

## 六、口径与局限

1. 这是**按官方价目表复算的估算值**，不是账单；实际以 DeepSeek 平台账单为准（差额通常来自节假日峰谷、重试、搜索计费）。
2. 峰谷判定未扣除中国法定节假日，节假日按峰时计会略微高估。
3. 未计入 Search / Fetch API（2026-11-18 12:00 后已并入模型 token 计费）。
4. 会话若被 DSH 截断/分叉，token 可能重复出现在两个会话文件中，已按 (会话, 时间, usage) 去重。
"""

out_md = os.path.join(BASE, "reports", f"ai-api-cost-{DATES[-1]}.md")
open(out_md, "w", encoding="utf-8").write(md)
print(f"Excel: {out_xlsx}")
print(f"Markdown: {out_md}")
print(f"总成本 ${TOTAL:,.2f}（≈¥{TOTAL*FX:,.0f}）｜日均 ${TOTAL/SPAN:,.2f}｜月化 ${TOTAL/SPAN*30:,.2f}")
