# 三家大模型消费合并报表

把阿里云百炼、UCloud ModelVerse、DeepSeek 官方三家的消费合成一张表，用于月度对账与趋势判断。

## 数据来源

| 厂商 | 源数据 | 取数方式 |
| --- | --- | --- |
| 阿里云百炼 | `../aliyun-bill/data/instance_bill.json` | `QueryInstanceBill(ProductCode=sfm)` |
| UCloud ModelVerse | `../modelverse-bill/data/orders.json` | `ListPaidOrders` |
| DeepSeek 官方 | `data/cost-*.csv`、`data/amount-*.csv` | 平台「用量信息」页面人工导出（平台无历史 API） |
| DeepSeek 余额 | `../ai-cost/data/balance.jsonl` | `GET /user/balance` 快照 |

## 复算

```bash
cd ~/deepseek/workspace/ai-spend-report
# 先把最新数据补齐
(cd ../aliyun-bill && python3 pull.py --months 2026-11,2026-12)
(cd ../modelverse-bill && python3 pull.py)
# 再合成报表（需要 openpyxl，用 DSH 内置运行时）
"$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/.../bin/python3" build.py
```

产物：`reports/ai-3cloud-nov2026.xlsx`（7 个 sheet + 柱状图）与同名 `.md`。

## 2026 年 11 月结论

| 厂商 | 11 月消费 | 占比 |
| --- | --- | --- |
| UCloud ModelVerse | ¥13,308.69 | 69.5% |
| 阿里云百炼 | ¥5,431.57 | 28.4% |
| DeepSeek 官方（Key「Servers」） | ¥396.67 | 2.1% |
| **合计** | **¥19,136.93** | 100% |

DeepSeek 导出只含 Key「Servers」；DSH 用另一个 Key，本地估算 11 月 ¥461.63，并入后合计约 ¥19,599（待平台侧确认）。

- 模型分工清晰：UCloud 跑 Claude 系（opus 占 76%），阿里云跑国产模型系（kimi + deepseek 占 80%），不是重复采购。
- 12 月 1-7 日三家共 ¥1,950.78，月化约 ¥8,360，**只有 11 月节奏的 45%**，其中阿里云降幅 95%，DeepSeek 反而成第二支柱。
- DeepSeek 该 Key 在 11 月末突然上量：11-26 ¥39 → 11-27 ¥78 → 11-30 ¥102（前 25 天日均不足 ¥3）。

## 坑与限制

1. **DeepSeek 没有历史用量 API**：`/user/balance` 只有余额，`/user/usage` 404。补历史只能去平台「用量信息」页选日期范围导出 CSV。
2. DeepSeek 的 `amount` CSV 里同一 `type` 会出现**两条不同 price**（`_peak`/谷时），必须按 `price × amount` 累加，直接按 type 汇总会算错。
3. 导出只覆盖单个 API Key，账号总花费要用余额快照差分（`../ai-cost/balance.py`）。
4. 阿里云 `PretaxAmount` 已含优惠；`WipeZero` 抹零条目为负值，需计入才能对上账。

## 待办

- [x] 补 DeepSeek `2026-11-01 ~ 2026-11-30` 用量导出（已入库 `data/`，11 月总表已补齐）
- [ ] 12 月满月后重跑，替换"月化外推"
- [ ] DeepSeek 账号级 11 月总额：需平台侧提供全 Key 导出或历史余额
