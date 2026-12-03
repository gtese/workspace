#!/usr/bin/env python3
"""NeoRouter.AI vs AstraFlow(UCloud ModelVerse) 价格对比：GPT / Google(Gemini) / Claude 三个家族。

数据：
  neorouter_models_raw_2026-12-03.json   https://web.neorouter.ai/api/v1/org/models-info/v1?page=1&pageSize=1000
                                         originalPrice = 官方原价（美元/百万 Token），modePrice = 默认模式折后价（当前 0.8）
  ../astraflow-prices/astraflow_model_prices_2026-11-19.csv  AstraFlow 价格快照（元/百万 Token）

口径：
  - 统一比「输入 / 输出 / 缓存读取」三项，取标准档、最短上下文档位、非促销、非 priority/fast/batch。
  - 汇率按 1 USD = 7.2 CNY（AstraFlow 的定价即为官方美元价 ×7.2，实测逐模型吻合）。
  - AstraFlow 抓取日为 2026-11-19，NeoRouter 为 2026-12-03。
"""
import csv
import json

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

RATE = 7.2
AF_CSV = '../astraflow-prices/astraflow_model_prices_2026-12-03.csv'
NEO_JSON = 'neorouter_models_raw_2026-12-03.json'
FAMILIES = ['OpenAI', 'Gemini', 'Anthropic']
FAMILY_ZH = {'OpenAI': 'GPT（OpenAI）', 'Gemini': 'Google（Gemini）', 'Anthropic': 'Claude（Anthropic）'}


def load_neo():
    data = json.load(open(NEO_JSON, encoding='utf-8'))['data']
    out = {}
    for m in data['list']:
        if m['originName'] not in FAMILIES:
            continue
        op = m['originalPrice']['default']
        mode = m['supportedModes'][0]
        mp = mode['modePrice']['default']
        out[m['modelName']] = {
            'vendor': m['originName'],
            'alias': m.get('modelAlias') or '',
            'ctx': m.get('contextLength'),
            'discount': mode.get('modeDiscount'),
            'orig': {'in': float(op['input_price']), 'out': float(op['output_price']),
                     'cache': float(op.get('cache_read') or 0)},
            'mode': {'in': float(mp['input_price']), 'out': float(mp['output_price']),
                     'cache': float(mp.get('cache_read') or 0)},
            'cw5': op.get('cache_write_five_minute'),
            'cw1h': op.get('cache_write_one_hour'),
        }
    return out


BANNED = ('折扣', 'priority', 'fast', 'batch', '存储', '图像输出', '音频输入', '音频输出', '视频输出',
          '请求次数', '页', '秒', '次')


def load_astraflow():
    """{模型: {'in':价, 'out':价, 'cache':价, 'note':促销说明}}，取标准档最低价档位。"""
    rows = list(csv.DictReader(open(AF_CSV, encoding='utf-8-sig')))
    out = {}
    for r in rows:
        model, desc, unit = r['模型ID'], (r['说明'] or '').strip(), (r['单位'] or '')
        price = r['标价(元)']
        if not price or unit != '百万 Token':
            continue
        cond = r['档位条件'] or ''
        if any(b in cond for b in BANNED):
            continue
        if any(b in desc for b in ('存储', '图像', '音频', '视频', '请求')):
            continue
        key = {'输入': 'in', '文本输入': 'in', '文本输出': 'out', '输出': 'out', '缓存': 'cache',
               '缓存读取': 'cache'}.get(desc)
        if not key:
            continue
        rec = out.setdefault(model, {'note': ''})
        v = float(price)
        # 同一项多档位（如 Gemini 按 200K 分档）取最小
        if key not in rec or v < rec[key]:
            rec[key] = v
    return out


def main():
    neo = load_neo()
    af = load_astraflow()

    rows = []
    for name, n in neo.items():
        a = af.get(name)
        row = {
            '厂商': FAMILY_ZH[n['vendor']],
            '模型': name,
            'NeoRouter 原价输入($)': n['orig']['in'],
            'NeoRouter 原价输出($)': n['orig']['out'],
            'NeoRouter 折后输入($)': n['mode']['in'],
            'NeoRouter 折后输出($)': n['mode']['out'],
            'NeoRouter 折后输入(元)': round(n['mode']['in'] * RATE, 4),
            'NeoRouter 折后输出(元)': round(n['mode']['out'] * RATE, 4),
            'UCloud 输入(元)': a.get('in') if a else None,
            'UCloud 输出(元)': a.get('out') if a else None,
            'UCloud 缓存读(元)': a.get('cache') if a else None,
            'NeoRouter 缓存读($)': n['mode']['cache'],
            '输入价差(NeoRouter-UCloud)': None,
            '输出价差(NeoRouter-UCloud)': None,
            '折扣': n['discount'],
        }
        if a and a.get('in'):
            row['输入价差(NeoRouter-UCloud)'] = round(n['mode']['in'] * RATE / a['in'] - 1, 4)
        if a and a.get('out'):
            row['输出价差(NeoRouter-UCloud)'] = round(n['mode']['out'] * RATE / a['out'] - 1, 4)
        rows.append(row)

    rows.sort(key=lambda r: (FAMILIES.index(neo[r['模型']]['vendor']), r['模型']))

    cols = ['厂商', '模型', 'NeoRouter 原价输入($)', 'NeoRouter 原价输出($)',
            'NeoRouter 折后输入($)', 'NeoRouter 折后输出($)',
            'NeoRouter 折后输入(元)', 'NeoRouter 折后输出(元)',
            'UCloud 输入(元)', 'UCloud 输出(元)', 'UCloud 缓存读(元)',
            'NeoRouter 缓存读($)', '输入价差(NeoRouter-UCloud)', '输出价差(NeoRouter-UCloud)', '折扣']
    with open('neorouter_vs_astraflow.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)

    matched = [r for r in rows if r['UCloud 输入(元)']]
    missing = [r['模型'] for r in rows if not r['UCloud 输入(元)']]
    import statistics
    diffs = [r['输入价差(NeoRouter-UCloud)'] for r in matched if r['输入价差(NeoRouter-UCloud)'] is not None]

    # ---- xlsx ----
    HDR = PatternFill('solid', fgColor='1E3A5F')
    HF = Font(color='FFFFFF', bold=True)
    THIN = Side(style='thin', color='BFC9D4')
    BD = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
    WIN = PatternFill('solid', fgColor='D6F5D6')
    LOSE = PatternFill('solid', fgColor='FDE2E2')

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = '对比总表'
    ws.append(cols)
    for c in range(1, len(cols) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill, cell.font, cell.border = HDR, HF, BD
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    for r in rows:
        ws.append([r.get(c) for c in cols])
    widths = [16, 24, 15, 15, 14, 14, 15, 15, 12, 12, 13, 13, 15, 15, 8]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(cols)):
        for cell in row:
            cell.border = BD
            if cell.column in (3, 4, 5, 6, 7, 8, 9, 10, 11, 12):
                cell.number_format = '#,##0.000#'
            elif cell.column in (13, 14):
                cell.number_format = '0.0%'
                v = cell.value
                if isinstance(v, (int, float)):
                    cell.fill = WIN if v < 0 else LOSE
    ws.freeze_panes = 'C2'
    ws.auto_filter.ref = ws.dimensions

    ws2 = wb.create_sheet('说明')
    notes = [
        ['项目', '说明'],
        ['NeoRouter 数据', 'https://neorouter.ai/#/models 页面调用的公开接口 web.neorouter.ai/api/v1/org/models-info/v1，抓取于 2026-12-03。原价 originalPrice 为官方标价，modePrice 为默认模式折后价，当前 modeDiscount=0.8（8 折）。'],
        ['UCloud 数据', 'AstraFlow（UCloud ModelVerse）价格，2026-12-03 经 UCloud UAPI 签名接口抓取（297 个模型）；取标准档、最低上下文档位、不含促销/priority/fast/batch。'],
        ['汇率', '1 USD = 7.2 CNY。AstraFlow 的人民币定价即官方美元价 ×7.2（逐模型核对一致，个别 Gemini 模型用 7.12，误差 <1.2%）。'],
        ['价差列', '负数=NeoRouter 折后更便宜，正数=UCloud 更便宜。计算方式：NeoRouter 折后美元 ×7.2 ÷ UCloud 人民币 − 1。'],
        ['注意事项 1', 'NeoRouter 页面注明「价格为示例，实际价格请咨询商务」，即折后价可能随商务协议变化；UCloud 价格为页面列表价。'],
        ['注意事项 2', 'UCloud 与 NeoRouter 均为 2026-12-03 抓取；2026-11-19 → 12-03 对比显示同款同档价格无一变动，仅新增 17 个模型、下线 9 个模型。'],
        ['注意事项 3', '两家模型覆盖不同：NeoRouter 共 38 个模型（GPT 10 / Gemini 8 / Claude 10 / 其他 10）；UCloud 有 289 个模型但不含 gemini-2.5-pro 等部分型号。'],
        ['上下文/档位', 'NeoRouter 未区分长上下文加价与 priority/fast/batch 档；UCloud 的 GPT-6.x 超过 272K 输入价格翻倍，Gemini 按 200K 分档（对比表取最小档）。'],
    ]
    for r in notes:
        ws2.append(r)
    ws2.cell(row=1, column=1).fill = HDR
    ws2.cell(row=1, column=2).fill = HDR
    ws2.cell(row=1, column=1).font = HF
    ws2.cell(row=1, column=2).font = HF
    ws2.column_dimensions['A'].width = 16
    ws2.column_dimensions['B'].width = 110
    for row in ws2.iter_rows(min_row=2, max_row=ws2.max_row):
        for cell in row:
            cell.alignment = Alignment(vertical='top', wrap_text=True)

    ws3 = wb.create_sheet('结论')
    conclude = [
        ['结论', '说明'],
        ['总体', 'NeoRouter 默认模式折后价 = 官方原价 ×0.8，而 UCloud(AstraFlow) 列表价 = 官方原价，因此同款模型 NeoRouter 一律便宜 20%。'],
        ['覆盖', f'NeoRouter 三个家族共 {len(rows)} 个模型，UCloud 有对应型号 {len(matched)} 个（缺 gemini-2.5-pro）。'],
        ['价差中位数', f"{statistics.median(diffs):.1%}（输入），区间 {min(diffs):.1%} ~ {max(diffs):.1%}"],
        ['较大的例外', 'gpt-5.6-sol：UCloud 5/30 美元，NeoRouter 原价 4/20、折后 3.2/16，便宜 36%/47%；gemini-4-argon：UCloud 标准价 4/20 美元，NeoRouter 原价 2/10、折后 1.6/8，便宜 60%。'],
        ['汇率小差', 'gpt-5.5、gemini-3-flash-preview、gemini-3.1-pro-preview、gemini-3.5-flash、claude-opus-4-6/4-7/4-8 的价差是 -19.1% 而非 -20%，因为 UCloud 这些模型按 7.12 而非 7.2 折算人民币。'],
        ['促销', 'UCloud gemini-4-argon 曾有 2026-10-14 08:00 至 2026-12-01 08:00 的限时 5 折（14.4/72 元 = 2/10 美元），12-03 快照里该活动已过期，现按标准价 28.8/144 元 = 4/20 美元计。'],
        ['缓存', '缓存读取价两边同为官方价的固定比例（如 5%），NeoRouter 折后同样比 UCloud 低 20%。'],
        ['选型提示', 'NeoRouter 未区分长上下文加价、priority/fast/batch 档，且页面注明“价格为示例，实际以商务报价为准”；UCloud 有完整分档与企业采购流程，适合需要合同/发票/专属支持的场景。'],
    ]
    for r in conclude:
        ws3.append(r)
    for c in (1, 2):
        ws3.cell(row=1, column=c).fill = HDR
        ws3.cell(row=1, column=c).font = HF
    ws3.column_dimensions['A'].width = 16
    ws3.column_dimensions['B'].width = 110
    for row in ws3.iter_rows(min_row=2, max_row=ws3.max_row):
        for cell in row:
            cell.alignment = Alignment(vertical='top', wrap_text=True)

    # ---- 成本示例 ----
    SCEN = [('高缓存 Agent（80% 缓存命中）', 0.8), ('无缓存批量生成', 0.0)]
    IN_M, OUT_M = 100.0, 20.0  # 每月：输入 1 亿 tokens、输出 2000 万 tokens
    pick = ['gpt-6.2-astra', 'gpt-6.2-sol', 'claude-opus-5-5', 'claude-sonnet-5-5',
            'gemini-3.8-flash', 'gemini-3.1-pro-preview']
    by_model = {r['模型']: r for r in rows}
    ws4 = wb.create_sheet('成本示例')
    h6 = ['场景', '模型', 'UCloud 月成本(元)', 'NeoRouter 月成本(元)', '差额(元)', 'NeoRouter 节省']
    ws4.append(h6)
    for c in range(1, len(h6) + 1):
        cell = ws4.cell(row=1, column=c)
        cell.fill, cell.font, cell.border = HDR, HF, BD
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    for scen, cache_ratio in SCEN:
        for m in pick:
            r = by_model.get(m)
            if not r or r['UCloud 输入(元)'] is None:
                continue
            uc_in, uc_out = float(r['UCloud 输入(元)']), float(r['UCloud 输出(元)'])
            uc_cache = float(r['UCloud 缓存读(元)'] or 0)
            nr_in = float(r['NeoRouter 折后输入($)']) * RATE
            nr_out = float(r['NeoRouter 折后输出($)']) * RATE
            nr_cache = float(r['NeoRouter 缓存读($)']) * RATE
            # IN_M / OUT_M 单位即「百万 token」
            uc_cost = IN_M * ((1 - cache_ratio) * uc_in + cache_ratio * uc_cache) + OUT_M * uc_out
            nr_cost = IN_M * ((1 - cache_ratio) * nr_in + cache_ratio * nr_cache) + OUT_M * nr_out
            ws4.append([scen, m, round(uc_cost, 1), round(nr_cost, 1),
                        round(nr_cost - uc_cost, 1), round(nr_cost / uc_cost - 1, 4)])
    for i, w in enumerate([30, 24, 18, 20, 14, 16], 1):
        ws4.column_dimensions[get_column_letter(i)].width = w
    for row in ws4.iter_rows(min_row=2, max_row=ws4.max_row, max_col=len(h6)):
        for cell in row:
            cell.border = BD
            if cell.column in (3, 4, 5):
                cell.number_format = '#,##0'
            elif cell.column == 6:
                cell.number_format = '0.0%'
                if isinstance(cell.value, (int, float)):
                    cell.fill = WIN
    ws4.freeze_panes = 'A2'

    wb.save('neorouter_vs_astraflow.xlsx')

    print(f'NeoRouter 三家族模型 {len(rows)} 个，UCloud 有对应 {len(matched)} 个，缺 {missing}')
    print(f'输入价差中位数 {statistics.median(diffs):.1%}，区间 {min(diffs):.1%} ~ {max(diffs):.1%}')


if __name__ == '__main__':
    main()
