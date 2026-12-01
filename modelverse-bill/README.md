# 模型服务平台（ModelVerse / AstraFlow）账单核算

**这个项目解决一个坑**：ModelVerse 的消费**不出现在** UCloud 云账单里（`DescribeBillDetail` 查不到），
它有一套独立的订单体系，必须走 ModelVerse 专用 API 才能拿到。反过来，能从两个维度读到 token 消费：

| 维度 | 接口 | 能拿到什么 |
| --- | --- | --- |
| **钱**（计费依据） | `ListPaidOrders` / `ListUnpaidOrders` / `GetOrderAmount` | 每 key × 模型 × SKU × 小时 一笔订单：金额、单价、token 数量、模型、API Key 名称、地区 |
| **token 用量**（请求明细） | `ListUMInferRequestLogs` / `GetUMInferRequestLogDetail` | 每条请求的 `PromptTokens` / `CompletionTokens` / `CacheHitTokens` / `CacheCreation5m/1hTokens`、延迟、成功与否 |

两者逐 token 对得上（见报告「对账」页），所以既能出财务报表，也能做用量分析。

## 文档与接口清单

- 文档：<https://astraflow.ucloud.cn/reference/modelverse>（页面加 `.md` 后缀可直接拿 Markdown）
- 账号面：`ListUMInferRegions`（cn-wlcb / cn-sh2 / us-ca / sg / ge-fra）、`ListUMInferAPIKeyV2`
- 订单面：`ListPaidOrders`、`ListUnpaidOrders`、`GetOrderAmount`、`ListPaidOrderSummary`、`ListUnpaidOrderSummary`、`DownloadOrderSummary`、`DownloadListPaidOrders`、`GetFilterOptions`、`StartPayUnpaidOrders`
- 日志面：`ListUMInferRequestLogs`、`GetUMInferRequestLogDetail`、`DownloadUMInferRequestLog`
- Key 管理：`CreateUMInferAPIKey`、`BatchCreateUMInferAPIKey`、`UpdateUMInferAPIKey`（含日/月额度与 IP 白名单）、`DeleteUMInferAPIKey`

调用方式与 UCloud 普通 OpenAPI 完全一致（同一域名 `api.ucloud.cn`、同一套 SHA1 签名），所以复用 `../ucloud/uapi.py` 的签名实现。

## 复算

```bash
cd ~/deepseek/workspace/modelverse-bill
python3 pull.py                          # 拉订单+日志（日志默认回溯 90 天）
python3 pull.py --since 2026-11-01       # 指定日志起点

# 出 Excel + Markdown（需要 openpyxl，用 DSH 内置运行时）
"$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/.../bin/python3" report.py
```

产物：`reports/modelverse-bill-<最后日期>.xlsx`（7 个 sheet + 每日消费折线图 + 模型饼图）与同名 `.md`。

## 实测参数坑

1. `ListUMInferRequestLogs` 的 `Limit` **只能是 10/20/50/100**，传 5 会报 `230 Params not available`。
2. 该接口 `Region` + `Zone` + `StartTime` + `EndTime` 全必填，时间单位是**毫秒**；`Zone` 用 `<region>-01`。
3. `ListPaidOrders` 用 `Page`/`PageSize`，`PageSize` 最少 10；`ListUnpaidOrders` 的 `PageSize` 同理。
4. `PromptTokens` 是**含缓存的完整 prompt**（= input + cache write + cache read），不是仅未命中部分。
5. 订单里的 `ResourceName` 是 API Key 的备注名（人名），`ResourceID` 是 `uminferapikey-xxx`——按人分摊成本就看这个字段。
6. `GetOrderAmount` 只汇总「已发生」的订单金额，可以当作账户级校验位。

## 首次核算结论（2026-11-03 ~ 11-27）

- 账单 **¥13,308.69**，865 笔订单，6,677 次请求，日均 ¥605，**月化约 ¥1.8 万**
- 成本 93% 花在缓存（cache write 73% + cache read 20%），输出只占 6%
- prompt : output = **381 : 1**，每请求约 32.7 万 prompt token —— 典型超长上下文 agent 账单
- 87% 金额来自 claude-opus 系列，100% 由单个 API Key（`刘森`）产生
- 订单与日志 token **完全对账一致**，未发现多计费

## 数据不上库

`data/*.json`（订单与日志原始数据）已在 `.gitignore` 中排除，只提交脚本与报表。
