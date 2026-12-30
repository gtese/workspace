# 三家大模型消费合并报表

> **最新：2026 年 10-12 月季度报表 `reports/ai-3cloud-2026Q4.xlsx` / `.md`（由 `build_q4.py` 生成）**
> 11 月报表 `ai-3cloud-nov2026.*` 使用的 DeepSeek 导出当时只含「Servers」单 Key（¥396.67），
> 已被 Q4 报表取代；DeepSeek 11 月全 Key 实为 **¥2,793.20**。请以 Q4 报表为准。

把阿里云百炼、UCloud ModelVerse、DeepSeek 官方三家的消费合成一张表，用于月度对账与趋势判断。

## 数据来源

| 厂商 | 源数据 | 取数方式 |
| --- | --- | --- |
| 阿里云百炼 | `../aliyun-bill/data/instance_bill.json` | `QueryInstanceBill(ProductCode=sfm)` |
| UCloud ModelVerse | `../modelverse-bill/data/orders.json` | `ListPaidOrders` |
| DeepSeek 官方 | `data/ds-2026Q4/{cost,amount}-*.csv` | 平台「用量信息」页面人工导出（平台无历史 API），全 Key |
| DeepSeek 余额 | `../ai-cost/data/balance.jsonl` | `GET /user/balance` 快照 |

## 复算

```bash
cd ~/deepseek/workspace/ai-spend-report
# 先把最新数据补齐
(cd ../aliyun-bill && python3 pull.py --months 2026-11,2026-12)
(cd ../modelverse-bill && python3 pull.py)
# 再合成报表（需要 openpyxl，用 DSH 内置运行时）
"$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/.../bin/python3" build_q4.py   # 10-12 月
"$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/.../bin/python3" build.py      # 旧 11 月版
```

产物：
- Q4：`reports/ai-3cloud-2026Q4.xlsx`（12 个 sheet + 月度柱状图 + 每日折线图）与同名 `.md`
- 旧 11 月：`reports/ai-3cloud-nov2026.xlsx`（已被 Q4 取代，DeepSeek 数字偏小）

## 2026 年 10-12 月结论

| 平台 | 10 月 | 11 月 | 12 月 | Q4 合计 | 占比 |
| --- | --- | --- | --- | --- | --- |
| 阿里云百炼 | ¥3,163.04 | ¥5,431.57 | ¥1,233.62 | ¥9,828.23 | 29.8% |
| DeepSeek 官方 | ¥83.24 | ¥2,793.20 | ¥4,311.54 | ¥7,187.98 | 21.8% |
| UCloud ModelVerse | ¥0.00 | ¥13,308.69 | ¥2,687.69 | ¥15,996.38 | 48.5% |
| **合计** | ¥3,246.28 | ¥21,533.46 | ¥8,232.85 | **¥33,012.59** | 100% |

- **11 月是峰值**（¥21,533.46，占全季 65%）；12 月截至 12-30 已录得 ¥8,232.85，但 **UCloud 只记录到 12-11**（余额 ¥37.60，1 笔 ¥42.59 待付单，此后无订单）。
- 模型集中：claude-opus-5-5 一家占 Q4 的 34%（¥11,192.42）。
- DeepSeek 12 月 APIServer 单 Key ¥2,783.10（占其 12 月 65%）；11 月主要由王心遥、兰存清使用。
- DeepSeek Q4 缓存命中率 99.0%，请求 394,709 次。
- 待办：UCloud 余额不足导致停用，需充值并支付 ¥42.59 未付单才能恢复。

## 坑与限制

1. **DeepSeek 没有历史用量 API**：`/user/balance` 只有余额，`/user/usage` 404。补历史只能去平台「用量信息」页选日期范围导出 CSV。
2. DeepSeek 的 `amount` CSV 里同一 `type` 会出现**两条不同 price**（`_peak`/谷时），必须按 `price × amount` 累加，直接按 type 汇总会算错。
3. 导出可能只覆盖部分 Key：2026-10/11/12 三份压缩包是全 Key；此前 11 月的旧导出只有 Servers 单 Key，导致 11 月 DeepSeek 被低估。
4. 阿里云 `PretaxAmount` 已含优惠；`WipeZero` 抹零条目为负值，需计入才能对上账。

## 待办

- [x] 补 DeepSeek 10/11/12 月全 Key 用量导出（已入库 `data/ds-2026Q4/`）
- [x] 生成 10-12 月季度合并报表 `reports/ai-3cloud-2026Q4.*`
- [ ] UCloud ModelVerse 欠费 ¥42.59 / 余额 ¥37.60，恢复服务需充值
- [ ] 12 月满月后重跑 `build_q4.py`
