#!/usr/bin/env python3
"""三家消费统计报表：UCloud / 阿里云（百炼为主） / DeepSeek。

输入 raw/ 下的数据：
  ucloud_bills_2026.json           UCloud ListUBillDetail（按订单）
  aliyun_monthly_product_2026.json 阿里云 QueryAccountBill（按月×产品）
  aliyun_sfm_all.json              阿里云百炼 DescribeInstanceBill（按月×模型×计费项）
  balances.json                    三家余额
输出：
  consumption_report_2026-12-04.xlsx
  consumption_summary.csv
"""
import json
from collections import defaultdict

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

MONTHS = ['2026-07', '2026-08', '2026-09', '2026-10', '2026-11', '2026-12']

HDR = PatternFill('solid', fgColor='1E3A5F')
HF = Font(color='FFFFFF', bold=True)
THIN = Side(style='thin', color='BFC9D4')
BD = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HL = PatternFill('solid', fgColor='FFF3CD')


def num(x):
    try:
        return float(x)
    except Exception:
        return 0.0


def is_peak(ts):
    import datetime
    dt = datetime.datetime.fromtimestamp(ts / 1000)
    if dt.weekday() >= 5:
        return False
    h = dt.hour + dt.minute / 60
    return (9 <= h < 12) or (14 <= h < 18)


def load_af():
    """读 AstraFlow 推理日志，返回逐模型用量与按目录价估算的费用。"""
    items = json.load(open('raw/af_logs_2026-11_12.json', encoding='utf-8'))
    import csv as _csv
    price = {}
    for r in _csv.DictReader(open('../astraflow-prices/astraflow_model_prices_2026-12-03.csv', encoding='utf-8-sig')):
        m, item, cond = r['模型ID'], (r['说明'] or '').strip(), r['档位条件'] or ''
        if r['单位'] != '百万 Token' or not r['标价(元)']:
            continue
        if item in ('输入', '文本输入'):
            key = 'in'
        elif item in ('文本输出', '输出'):
            key = 'out'
        elif item in ('缓存', '缓存读取'):
            key = 'cache'
        elif item.startswith('缓存写入'):
            key = 'cw1h' if '1h' in item else 'cw5'
        else:
            continue
        peak = 'peak' if '峰时' in cond else ('normal' if ('谷时' in cond or 'normal' in cond) else 'none')
        tier = 'big' if ('>272K' in cond or '>200K' in cond or '＞200' in cond) else (
            'small' if ('≤272' in cond or '≤200' in cond or '0, 200K' in cond) else 'any')
        price.setdefault(m, {})[(key, peak, tier)] = float(r['标价(元)'])

    def px(m, key, p_tokens, peak):
        d = price.get(m)
        if not d:
            return None
        tier = 'big' if p_tokens > 272000 else 'small'
        order = ([(key, 'peak', tier), (key, 'peak', 'any'), (key, 'none', 'any'), (key, 'none', tier), (key, 'normal', 'any')]
                 if peak else
                 [(key, 'normal', tier), (key, 'normal', 'any'), (key, 'none', 'any'), (key, 'none', tier), (key, 'peak', 'any')])
        for k in order:
            if k in d:
                return d[k]
        cands = [v for (kk, _, _), v in d.items() if kk == key]
        return min(cands) if cands else None

    per_model = {}
    daily = {}
    total_cost = 0.0
    for it in items:
        m = it.get('ModelName') or '?'
        if m.endswith('_count'):
            continue
        p = it.get('PromptTokens') or 0
        c = it.get('CompletionTokens') or 0
        ch = it.get('CacheHitTokens') or 0
        c5 = it.get('CacheCreation5mTokens') or 0
        c1 = it.get('CacheCreation1hTokens') or 0
        bill_in = max(p - ch - c5 - c1, 0)
        peak = is_peak(it.get('StartTime') or 0)
        cost = 0.0
        for key, tok in (('in', bill_in), ('cache', ch), ('out', c), ('cw5', c5), ('cw1h', c1)):
            if tok <= 0:
                continue
            pr = px(m, key, p, peak)
            if pr is not None:
                cost += tok / 1e6 * pr
        rec = per_model.setdefault(m, {'req': 0, 'p': 0, 'c': 0, 'h': 0, 'c5': 0, 'c1': 0, 'bill_in': 0, 'cost': 0.0, 'fail': 0})
        rec['req'] += 1
        rec['p'] += p
        rec['c'] += c
        rec['h'] += ch
        rec['c5'] += c5
        rec['c1'] += c1
        rec['bill_in'] += bill_in
        rec['cost'] += cost
        rec['fail'] += 0 if it.get('IsSuccess') else 1
        day = (it.get('StartTimeReadable') or '')[:10]
        d = daily.setdefault(day, {'req': 0, 'p': 0, 'c': 0, 'h': 0, 'cost': 0.0})
        d['req'] += 1
        d['p'] += p
        d['c'] += c
        d['h'] += ch
        d['cost'] += cost
        total_cost += cost
    return per_model, daily, total_cost


def load():
    aliyun_prod = json.load(open('raw/aliyun_monthly_product_2026.json', encoding='utf-8'))
    sfm = json.load(open('raw/aliyun_sfm_all.json', encoding='utf-8'))
    ucloud = json.load(open('raw/ucloud_bills_2026.json', encoding='utf-8'))
    bal = json.load(open('raw/balances.json', encoding='utf-8'))
    return aliyun_prod, sfm, ucloud, bal


def main():
    aliyun_prod, sfm, ucloud, bal = load()
    af_model, af_daily, af_total = load_af()
    af_req = sum(x['req'] for x in af_model.values())
    af_tokens = sum(x['p'] + x['c'] for x in af_model.values())

    # 阿里云按产品×月
    aliyun_month = defaultdict(float)
    aliyun_product = defaultdict(float)
    aliyun_month_product = defaultdict(lambda: defaultdict(float))
    for mth, items in aliyun_prod.items():
        for it in items:
            p = it.get('ProductName') or it.get('PipCode') or '其他'
            amt = num(it.get('PretaxAmount'))
            aliyun_month[mth] += amt
            aliyun_product[p] += amt
            aliyun_month_product[mth][p] += amt

    # 百炼按模型×月
    model_month = defaultdict(lambda: defaultdict(float))
    model_total = defaultdict(float)
    model_usage = defaultdict(lambda: defaultdict(float))
    ds_total = 0.0
    model_tokens = defaultdict(float)      # 百万 tokens
    month_tokens = defaultdict(float)
    for r in sfm:
        m, cyc, v = r['model'], r['cycle'], r['net']
        model_month[m][cyc] += v
        model_total[m] += v
        if r.get('unit') == '千tokens' and r.get('usage'):
            tok_m = num(r['usage']) / 1000.0
            model_tokens[m] += tok_m
            month_tokens[cyc] += tok_m
        if m.startswith('deepseek'):
            ds_total += v
    sfm_total = sum(model_total.values())

    # UCloud
    ucloud_month = defaultdict(float)
    ucloud_type = defaultdict(float)
    ucloud_count = defaultdict(int)
    for it in ucloud:
        amt = num(it.get('AmountReal') or it.get('Amount'))
        ucloud_month[it.get('_cycle')] += amt
        t = it.get('ResourceType') or '其他'
        ucloud_type[t] += amt
        ucloud_count[t] += 1

    wb = openpyxl.Workbook()

    def style(ws, ncol, widths, money_cols=()):
        for c in range(1, ncol + 1):
            cell = ws.cell(row=1, column=c)
            cell.fill, cell.font, cell.border = HDR, HF, BD
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=ncol):
            for cell in row:
                cell.border = BD
                if cell.column in money_cols and isinstance(cell.value, (int, float)):
                    cell.number_format = '#,##0.00'
        ws.freeze_panes = 'A2'

    # 1 总览
    ws = wb.active
    ws.title = '总览'
    ws.append(['平台', '账号/口径', '累计消费(元)', '本月消费(元)', '余额(元)', '说明'])
    ws.append(['阿里云', '1948785207867206', round(sum(aliyun_month.values()), 2), round(aliyun_month['2026-12'], 2),
               bal['aliyun']['balance_cny'], '百炼为主，含 ECS/云市场；累计为 2026-07~12-04'])
    ws.append(['UCloud', 'it@traceic.com', round(sum(ucloud_month.values()), 2), round(ucloud_month['2026-12'], 2),
               bal['ucloud']['balance_cny'], '仅云主机/EIP/云盘，未见模型 Token 消费；账单仅 2026-11 有数据'])
    ws.append(['AstraFlow(用量)', 'ModelVerse 推理日志', None, None, None,
               f'接口查到 {af_req:,} 次推理请求、{af_tokens/1e9:.2f}B tokens（2026-11-01~12-04），按目录价估算 {af_total:,.0f} 元；但 UCloud 账单里计费为 0（免费额度/未结算）'])
    ws.append(['DeepSeek', '官方 API 账户', None, None, bal['deepseek']['balance_cny'],
               '官方接口只返回余额，无用量明细；DeepSeek 模型的调用大多记在阿里云百炼账单里（见下）'])
    ws.append(['DeepSeek(经百炼)', '百炼账单中 deepseek-* 模型', round(ds_total, 2), None, None,
               f'占百炼消费 {ds_total / sfm_total:.0%}（2026-07~12-04）'])
    style(ws, 6, [16, 30, 16, 14, 12, 56], money_cols=(3, 4, 5))

    # 2 月度消费
    ws2 = wb.create_sheet('月度消费')
    ws2.append(['月份', '阿里云合计', '其中百炼', '其中 ECS', '其中其他', '百炼用量(百万tokens)', 'UCloud', 'AstraFlow 估算', 'DeepSeek 官方'])
    for mth in MONTHS:
        a = aliyun_month[mth]
        sfm_v = aliyun_month_product[mth]['大模型服务平台百炼']
        ecs_v = aliyun_month_product[mth]['云服务器 ECS']
        af_m = sum(v['cost'] for d, v in af_daily.items() if d.startswith(mth))
        ws2.append([mth, round(a, 2), round(sfm_v, 2), round(ecs_v, 2), round(a - sfm_v - ecs_v, 2),
                    round(month_tokens[mth], 1), round(ucloud_month.get(mth, 0), 2), round(af_m, 2), '—'])
    month_tokens_total = round(sum(month_tokens.values()), 1)
    ws2.append(['合计', round(sum(aliyun_month.values()), 2),
                round(sum(aliyun_month_product[m]['大模型服务平台百炼'] for m in MONTHS), 2),
                round(sum(aliyun_month_product[m]['云服务器 ECS'] for m in MONTHS), 2),
                round(sum(aliyun_month.values()) - sum(aliyun_month_product[m]['大模型服务平台百炼'] for m in MONTHS)
                      - sum(aliyun_month_product[m]['云服务器 ECS'] for m in MONTHS), 2),
                round(month_tokens_total, 1), round(sum(ucloud_month.values()), 2), round(af_total, 2), '—'])
    style(ws2, 9, [12, 14, 13, 13, 13, 20, 12, 16, 15], money_cols=(2, 3, 4, 5, 7, 8))

    # 3 百炼按模型
    ws3 = wb.create_sheet('百炼-按模型')
    ws3.append(['模型', *MONTHS, '合计', '占比', '用量(百万tokens)', '均单价(元/百万)'])
    for m, total in sorted(model_total.items(), key=lambda x: -x[1]):
        tok = model_tokens.get(m, 0)
        ws3.append([m, *[round(model_month[m][c], 2) for c in MONTHS], round(total, 2),
                    round(total / sfm_total, 4) if sfm_total else 0,
                    round(tok, 1), round(total / tok, 3) if tok else None])
    ws3.append(['合计', *[round(sum(model_month[m][c] for m in model_total), 2) for c in MONTHS],
                round(sfm_total, 2), 1.0, round(sum(model_tokens.values()), 1),
                round(sfm_total / sum(model_tokens.values()), 3)])
    style(ws3, len(MONTHS) + 5, [30, 11, 11, 11, 11, 11, 11, 12, 9, 18, 16], money_cols=tuple(range(2, 9)))
    for row in ws3.iter_rows(min_row=2, max_row=ws3.max_row):
        row[8].number_format = '0.0%'
        row[-2].number_format = '#,##0'
        row[-1].number_format = '0.000'
        if str(row[0].value).startswith('deepseek'):
            for cell in row:
                cell.fill = HL

    # 4 UCloud 资源
    ws4 = wb.create_sheet('UCloud-按资源')
    ws4.append(['资源类型', '条目数', '金额(元)', '占比'])
    total_u = sum(ucloud_type.values()) or 1
    for t, v in sorted(ucloud_type.items(), key=lambda x: -x[1]):
        ws4.append([t, ucloud_count[t], round(v, 2), round(v / total_u, 4)])
    ws4.append(['合计', sum(ucloud_count.values()), round(sum(ucloud_type.values()), 2), 1.0])
    style(ws4, 4, [18, 10, 14, 10], money_cols=(3,))
    for row in ws4.iter_rows(min_row=2, max_row=ws4.max_row):
        row[-1].number_format = '0.0%'

    # 5 说明
    ws5 = wb.create_sheet('说明')
    notes = [
        ['项目', '说明'],
        ['阿里云数据', 'BSS OpenAPI：QueryAccountBill（按月×产品）+ DescribeInstanceBill（百炼逐条，ProductCode=sfm）。金额取 PretaxAmount（优惠后应付，不含税）。'],
        ['UCloud 数据', 'UAPI ListUBillDetail（BillingCycle 逐月拉取）。金额取 AmountReal。2026-01~10 与 12 月接口返回 0 条，仅 11 月有 72 条。'],
        ['DeepSeek 数据', 'GET https://api.deepseek.com/user/balance 仅返回余额；官方无用量查询接口，故无消费明细。'],
        ['DeepSeek 实际花费', '百炼账单里 deepseek-* 模型合计即 DeepSeek 系模型调用花费（括号内为百炼口径）。'],
        ['百炼模型名', '从账单 InstanceID 第 3 段解析（如 8973578;ws-xxx;qwen3.8-max;input_token;0 → qwen3.8-max）。'],
        ['口径差异', '百炼逐条明细合计与 QueryAccountBill 的百炼产品金额有 0.1~2% 差异（退款/舍入），以 QueryAccountBill 为准做月度合计。'],
        ['AstraFlow 数据', 'ListUMInferRequestLogs（UAPI 签名调用，Region=cn-wlcb/Zone=cn-wlcb-01，时间窗上限 60 天，Limit 只能取 10/20/50/100）。日志不含计费金额，表中费用为按 ../astraflow-prices 目录价估算：缓存写按 5m 档、输入超 272K 按高档、DeepSeek 峰谷按请求开始时间（工作日 9-12、14-18 为峰时）。'],
        ['时间', '数据抓取于 2026-12-04；2026-12 为当月未结算部分。'],
    ]
    for r in notes:
        ws5.append(r)
    for c in (1, 2):
        ws5.cell(row=1, column=c).fill = HDR
        ws5.cell(row=1, column=c).font = HF
    ws5.column_dimensions['A'].width = 16
    ws5.column_dimensions['B'].width = 110
    for row in ws5.iter_rows(min_row=2, max_row=ws5.max_row):
        for cell in row:
            cell.alignment = Alignment(vertical='top', wrap_text=True)


    # 6 AstraFlow 用量
    ws6 = wb.create_sheet('AstraFlow-用量')
    ws6.append(['模型', '请求数', '失败', '输入(百万tokens)', '缓存命中(百万)', '缓存写5m(百万)',
                '输出(百万)', '估算费用(元)', '占总估算'])
    for m, a in sorted(af_model.items(), key=lambda x: -x[1]['cost']):
        if a['req'] == 0:
            continue
        ws6.append([m, a['req'], a['fail'], round(a['p'] / 1e6, 1), round(a['h'] / 1e6, 1),
                    round(a['c5'] / 1e6, 2), round(a['c'] / 1e6, 2), round(a['cost'], 2),
                    round(a['cost'] / af_total, 4) if af_total else 0])
    ws6.append(['合计', af_req, sum(a['fail'] for a in af_model.values()),
                round(sum(a['p'] for a in af_model.values()) / 1e6, 1),
                round(sum(a['h'] for a in af_model.values()) / 1e6, 1),
                round(sum(a['c5'] for a in af_model.values()) / 1e6, 2),
                round(sum(a['c'] for a in af_model.values()) / 1e6, 2),
                round(af_total, 2), 1.0])
    style(ws6, 9, [26, 8, 6, 17, 16, 15, 11, 13, 10],
          money_cols=(8,))
    for row in ws6.iter_rows(min_row=2, max_row=ws6.max_row):
        row[8].number_format = '0.0%'
        row[3].number_format = '#,##0.0'
        row[4].number_format = '#,##0.0'

    # 7 AstraFlow 每日
    ws7 = wb.create_sheet('AstraFlow-每日')
    ws7.append(['日期', '请求数', '输入(百万)', '输出(百万)', '缓存命中(百万)', '估算费用(元)'])
    for day in sorted(af_daily):
        d = af_daily[day]
        ws7.append([day, d['req'], round(d['p'] / 1e6, 1), round(d['c'] / 1e6, 2),
                    round(d['h'] / 1e6, 1), round(d['cost'], 2)])
    style(ws7, 6, [12, 8, 12, 11, 15, 13], money_cols=(6,))

    wb.save('consumption_report_2026-12-04.xlsx')

    # CSV 汇总
    with open('consumption_summary.csv', 'w', newline='', encoding='utf-8-sig') as f:
        import csv as _csv
        w = _csv.writer(f)
        w.writerow(['月份', '阿里云合计', '百炼', 'ECS', '其他', 'UCloud', 'DeepSeek官方'])
        for mth in MONTHS:
            w.writerow([mth, round(aliyun_month[mth], 2),
                        round(aliyun_month_product[mth]['大模型服务平台百炼'], 2),
                        round(aliyun_month_product[mth]['云服务器 ECS'], 2),
                        round(aliyun_month[mth] - aliyun_month_product[mth]['大模型服务平台百炼']
                              - aliyun_month_product[mth]['云服务器 ECS'], 2),
                        round(ucloud_month.get(mth, 0), 2), ''])
        w.writerow(['合计', round(sum(aliyun_month.values()), 2),
                    round(sum(aliyun_month_product[m]['大模型服务平台百炼'] for m in MONTHS), 2),
                    round(sum(aliyun_month_product[m]['云服务器 ECS'] for m in MONTHS), 2),
                    round(sum(aliyun_month.values()) - sum(aliyun_month_product[m]['大模型服务平台百炼'] for m in MONTHS)
                          - sum(aliyun_month_product[m]['云服务器 ECS'] for m in MONTHS), 2),
                    round(sum(ucloud_month.values()), 2), ''])
        w.writerow([])
        w.writerow(['模型', *MONTHS, '合计'])
        for m, t in sorted(model_total.items(), key=lambda x: -x[1]):
            w.writerow([m, *[round(model_month[m][c], 2) for c in MONTHS], round(t, 2)])

    print('阿里云月度:', {k: round(v, 2) for k, v in sorted(aliyun_month.items())})
    print('阿里云产品:', {k: round(v, 2) for k, v in sorted(aliyun_product.items(), key=lambda x: -x[1])})
    print('百炼合计:', round(sfm_total, 2), '| DeepSeek 系:', round(ds_total, 2), f'({ds_total/sfm_total:.0%})')
    print('UCloud 月度:', {k: round(v, 2) for k, v in ucloud_month.items()}, '总额', round(sum(ucloud_type.values()), 2))
    print('余额:', bal)
    print('模型 TOP8:', [(k, round(v, 2)) for k, v in sorted(model_total.items(), key=lambda x: -x[1])[:8]])


if __name__ == '__main__':
    main()
