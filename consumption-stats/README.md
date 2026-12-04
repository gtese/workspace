# 三家 API/云消费统计（UCloud / 阿里云百炼 / DeepSeek）

统计时间：2026-12-04。金额单位：人民币元（优惠后应付，不含税）。

## 交付

- `consumption_report_2026-12-04.xlsx`：5 个 sheet（总览 / 月度消费 / 百炼-按模型 / UCloud-按资源 / 说明）
- `consumption_summary.csv`：月度汇总 + 模型明细的 CSV 版
- `raw/`：接口原始数据（UCloud 账单、阿里云按月×产品账单、百炼逐条账单、三家余额）
- 采集脚本：`collect_aliyun_detail.py`、`collect_balance.py`、`build_report.py`

## 结论速览

| 平台 | 累计消费 | 本月(12 月至今) | 余额 | 说明 |
| --- | --- | --- | --- | --- |
| 阿里云 | **12,000.71** | 453.85 | 4,499.31 | 其中百炼 **10,926.14**（91%）、ECS 1,046.55 |
| UCloud | 8.61 | 0 | 2,270.77 | 只有云主机/EIP/云盘，**没有模型 Token 账单** |
| DeepSeek 官方 | 无接口 | — | 1,541.47 | 只给余额，无用量明细 |

**DeepSeek 系模型的真实花费在阿里云百炼账单里**：`deepseek-*` 合计 **5,084.44 元**（占百炼 47%），其中 `deepseek-v4.1-flash-1017` 一个就 3,241.81 元。

## 月度趋势（元）

| 月份 | 阿里云合计 | 百炼 | ECS | 百炼用量(百万 tokens) | UCloud |
| --- | --- | --- | --- | --- | --- |
| 2026-07 | 17.94 | 17.94 | 0 | 1 | 0 |
| 2026-08 | 858.35 | 855.27 | 0 | 134 | 0 |
| 2026-09 | 1,421.12 | 1,410.42 | 0 | 534 | 0 |
| 2026-10 | 3,177.25 | 3,163.04 | 0 | 9,965 | 0 |
| 2026-11 | 6,072.20 | 5,431.57 | 640.60 | 17,638 | 8.61 |
| 2026-12(至今) | 453.85 | 47.90 | 405.95 | 305 | 0 |
| **合计** | **12,000.71** | **10,926.14** | **1,046.55** | **28,577** | **8.61** |

11 月是峰值（6,072 元），主要来自 Kimi K3.1 Pro（2,538 元）和 DeepSeek 系（2,169 元）。

## 百炼模型消费 TOP10（2026-07~12-04）

| 模型 | 消费(元) | 占比 | 用量(百万 tokens) | 均单价(元/百万) |
| --- | --- | --- | --- | --- |
| deepseek-v4.1-flash-1017 | 3,241.81 | 29.7% | 21,225 | 0.153 |
| kimi-k3.1-pro | 2,537.88 | 23.2% | 631 | 4.02 |
| deepseek-v4.1-flash | 1,410.33 | 12.9% | 4,501 | 0.31 |
| qwen3.8-max | 1,350.92 | 12.4% | 473 | 2.86 |
| glm-5.2 | 913.23 | 8.4% | 144 | 6.34 |
| glm-5.3 | 652.45 | 6.0% | 245 | 2.67 |
| deepseek-v4-flash-0731 | 355.72 | 3.3% | 711 | 0.50 |
| qwen3.8-flash | 245.84 | 2.2% | 390 | 0.63 |
| qwen3.7-text-embedding | 86.82 | 0.8% | 174 | 0.50 |
| deepseek-v4-pro-0813 | 67.56 | 0.6% | 67 | 1.01 |

特点：DeepSeek 系占了近一半花费，但均单价极低（0.15~0.31 元/百万），因为绝大部分是**缓存命中**的输入；Kimi K3.1 Pro 花 2,538 元只用了 6.3 亿 tokens，单价 4 元/百万，是性价比最差的一档。

## UCloud

- 账单接口只返回 2026-11（72 条，8.61 元）：云主机 5.85、EIP 2.28、云盘 0.48。
- 11 月有笔 374 元的新购订单当天全额退款，净额接近零。
- 账号于 11 月新建，2026-01~10、12 月无账单；**AstraFlow/ModelVerse 的 Token 消耗未体现在账单里**（目前应为免费额度内使用）。

### AstraFlow 有调用记录，但没有计费记录（2026-12-04 补查）

**先纠正上一条结论**：AstraFlow 有公开的日志查询 API，能拿到逐请求用量，只是**没有计费**。

数据来源：AstraFlow API 参考里的 `log-management` 三个接口（`ListUMInferRequestLogs` / `GetUMInferRequestLogDetail` / `DownloadUMInferRequestLog`），用 UAPI 公钥签名调用：

```bash
python3 collect_af_logs.py     # 拉 raw/af_logs_2026-11_12.json
```

- 查询范围：`Region=cn-wlcb`、`Zone=cn-wlcb-01`（其余 4 个地域 + 7 个可用区均为 0 条），2026-11-01 ~ 2026-12-04，时间窗上限 60 天、`Limit` 只能取 10/20/50/100。
- 结果：**6,772 次推理请求**（另有 20 条内部 `_count` 汇总行已剔除），**22.3 亿输入 tokens + 590 万输出 tokens**，缓存命中 19.4 亿 tokens。
- 按 `../astraflow-prices` 的目录价估算：**约 13,733 元**（11 月 13,321 + 12 月 412）。

| 模型 | 请求数 | 输入(百万) | 缓存命中(百万) | 估算费用(元) | 占比 |
| --- | --- | --- | --- | --- | --- |
| claude-opus-5-5 | 4,774 | 1,769.2 | 1,556.9 | 10,486.51 | 76.4% |
| claude-fable-5-2 | 542 | 153.5 | 132.9 | 2,003.55 | 14.6% |
| claude-sonnet-5-5 | 943 | 200.9 | 157.1 | 903.15 | 6.6% |
| qwen3.8-max | 431 | 101.1 | 87.6 | 337.71 | 2.5% |
| 其他 24 个模型 | 82 | 2.1 | 0.9 | 2.12 | 0.0% |

**关键反差**：按目录价估算花了 1.37 万元，但 UCloud 账单里对模型调用计费为 **0**——说明这些调用都在免费额度/内部额度内，或者账单要等结算日才出（11 月账单已出，仍无该计费项，更可能是免费额度）。claude-opus-5-5 的估算费用里 72% 是**缓存写入**（2.1 亿 tokens × 36 元/百万）。

### 附：早期排查（无公开用量接口的部分）



1. **账单侧**：`ListUBillDetail` 逐月拉取，2026-01~10、12 月均为 0 条，11 月 72 条里 ResourceType 只有 `uhost` / `eip` / `rssd`，没有任何模型 Token 计费项。
2. **接口侧**：试探了 22 个可能的用量接口（`GetUFSquareModelUsage`、`ListUFModelLog`、`GetUFModelStat`、`ListUFModelMetrics` 等），UCloud UAPI 全部返回 `RetCode 161 Action not found`；ModelVerse 的 OpenAI 兼容入口 `https://api.modelverse.cn/v1` 只有 `/models`，`/usage`、`/dashboard`、`/billing` 均 404。
3. **控制台侧**：模型调用明细在 AstraFlow 控制台的「模型日志 / 模型监控 / 导出记录」里（日志底层是 ULogService，导出任务在「导出记录」），这些页面走的是登录态会话接口，没有公开 API。
4. **结论**：该账号目前没有产生 AstraFlow 计费消费（应在免费额度内）；要看调用量/Token 明细，只能登录控制台看「模型日志」，或建导出任务后下载。

## 口径与限制

- 阿里云金额取 `QueryAccountBill` 的 `PretaxAmount`（优惠后应付，不含税）；逐条明细取 `DescribeInstanceBill`（`ProductCode=sfm`，`IsBillingItem=true`）。
- 百炼逐条明细合计 10,926.30 与产品口径 10,926.14 差 0.16 元（退款/舍入）。
- 模型名从账单 `InstanceID` 第 3 段解析；用量单位「千 tokens」，表中换算为百万 tokens。
- DeepSeek 官方无用量接口（只有 `/user/balance`），无法给出官方账户的消费明细。
- 2026-12 为当月未结算数据，仅含已出账部分。

## 刷新

```bash
python3 collect_aliyun_detail.py     # 抓百炼逐条账单
python3 collect_balance.py           # 三家余额
python3 build_report.py              # 生成 xlsx + csv
```

UCloud 账单（`raw/ucloud_bills_2026.json`）由 UAPI `ListUBillDetail` 签名拉取，见 `../astraflow-prices/fetch_prices_signed.py` 的签名实现。
