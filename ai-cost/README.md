# AI API 成本核算

把 DSH 会话里的 token 用量换算成钱，用于财务视角的用量审视：花在哪、花多少、哪些杠杆能省钱。

## 数据链路

```
~/.dsh/sessions/**/session.v4.jsonl.zstd
        │  extract.py（只读 usage 字段，不读对话内容）
        ▼
   data/usage.json  ──┐
   pricing.json  ─────┴─► report.py ─► reports/ai-api-cost-<日期>.xlsx
                                                  └─ .md
```

- **用量**：每条 `assistant/message` 事件的 `usage`（input / output / cacheRead / cacheWrite）+ 时间戳 + 模型 + agent 预设；
- **价格**：`pricing.json`，取自 DeepSeek 官方价目表 <https://api-docs.deepseek.com/quick_start/pricing>，区分峰谷与缓存命中，汇率可调；
- **去重**：按 (会话, 时间, usage) 去重，避免同一会话被多路径引用时重复计数。

## 复算

```bash
cd ~/deepseek/workspace/ai-cost

# 1) 提取（需要 Python 3.14+ 的标准库 compression.zstd；本机系统 python3 满足）
python3 extract.py

# 2) 出报表（需要 openpyxl，用 DSH 内置运行时）
"$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3" report.py
```

输出：`reports/ai-api-cost-<最后一天>.xlsx`（8 个 sheet + 2 张图）与同名 `.md` 摘要。

## 核算口径

| 项 | 口径 |
| --- | --- |
| 峰时 | UTC 周一至周五 01:00–04:00、06:00–10:00（即北京时间 09–12、14–18 工作日），其余为谷时；**未扣除中国法定节假日** |
| 计价 | 缓存命中输入 / 未命中输入 / 输出 三档分别计价，峰谷各一套费率 |
| 币种 | 美元计价，按 `pricing.json` 的 `fx_cny`（默认 7.2）折算人民币 |
| 未登记模型 | 按 `deepseek-flash` 计价（保守偏低） |
| 不含 | Search / Fetch API（2026-11-18 12:00 起并入模型 token 计费）、文件解析、语音 |

这是**按价目表复算的估算**，不是账单。对账以 DeepSeek 平台账单为准。

## 关键结论（2026-10-16 ~ 2026-12-01 首次核算）

| 指标 | 数值 |
| --- | --- |
| 总成本 | $122.97（≈¥885），78 会话 / 24,274 次模型调用 |
| 日均 | $2.62/天；近 7 天水位 $1.61/天（≈¥347/月） |
| 缓存命中率 | 97.4% —— 缓存读占 token 量 97%，只占成本 35% |
| 成本主因 | 未命中输入 token 仅占 token 量 2.6%，却占成本 46% |
| 峰时占比 | 87% |
| 集中度 | Top1 会话占 31%，Top10 占 69% |

优化杠杆（详见报表「情景测算」）：全部挪到谷时省 $53.30（-43%）；上下文压缩 30% 省 $36.89；两者叠加省 $74.20。缓存若失效，成本会从 $123 涨到 $2,190（**18 倍**）——缓存是当前最重要且已在生效的风控手段。

## 与云账单的关系

UCloud 账号（`../ucloud/`）2026-11 账单共 ¥8.61，全部是 uhost / eip / rssd，**没有模型服务类消费**；本报告的成本实际发生在 DeepSeek 官方平台（供 DSH 调用），两条账不要混算。

## 局限与后续

1. 节假日峰谷、重试、截断重发会造成与账单的偏差，建议每月拿平台账单校准一次。
2. 会话若被 DSH 分叉，同一 usage 可能落在两个文件，已去重；但**同一请求被重试两次**会被计两次（与账单一致）。
3. 想按「项目 / 任务」分摊成本，需要给会话打标签——目前只能按会话 ID 归集。
