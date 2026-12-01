# 阿里云百炼（大模型服务平台）账单核算

阿里云的 AI API 账单 = **百炼 / 大模型服务平台**，在 BSS 账单里的 `ProductCode` 是 **`sfm`**。
本目录通过 BSS OpenAPI 拉三种粒度，并和 UCloud ModelVerse 做对照。

## 接口与粒度

| 粒度 | 接口 | 关键参数 |
| --- | --- | --- |
| 按产品（月度） | `QueryAccountBill` | `BillingCycle=2026-11`、`IsGroupByProduct=true` |
| 按模型（月度） | `QueryInstanceBill` | `ProductCode=sfm`、`PageNum/PageSize` |
| 按天（明细） | `DescribeInstanceBill` | `BillingCycle` + **`BillingDate`** + `Granularity=DAILY` |

端点：`https://business.aliyuncs.com`，`Version=2017-12-14`，RPC 风格 v1 签名（HMAC-SHA1）。

**怎么从一行账单里读出「哪个模型、哪个计费维度」**：`InstanceID` 是分号分隔的

```
<账号ID>;<工作空间>;<模型名>;<计费维度>;<0|1>;<0>
例：8973578;ws-zk61tbe8vqs7ykg1;qwen-audio-3.0-asr-flash;duration;0
```

第 3 段 = 模型，第 4 段 = 计费维度（`input_token` / `output_token` / `input_token_cache` /
`input_token_cache_read` / `input_token_cache_creation_5m` / `embedding_token` …），
带 `_peak` / `_offpeak` 后缀的表示**峰谷分时计价**。

## 复算

```bash
cd ~/deepseek/workspace/aliyun-bill
python3 pull.py --months 2026-09,2026-10,2026-11,2026-12 --days 60
"$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/.../bin/python3" report.py
```

产物：`reports/aliyun-bailian-bill-<月>.xlsx`（7 sheet：总览/月度/按模型/计费维度/按日/双云对比/明细）+ `.md`。

## 实测坑

1. `Items` 结构不统一：`QueryAccountBill` 返回 `{"Item": [...]}`，`QueryInstanceBill` 返回 `[...]`，要兼容。
2. `DescribeInstanceBill` 用 `Granularity=DAILY` 时**必须**同时传 `BillingDate`，否则报 `The specified parameter BillingDate should not be empty`。
3. 金额字段用 `PretaxAmount`（优惠后应付）；`PretaxGrossAmount` 是原价。`Item=WipeZero`（抹零）会出现**负值**，要计入合计才能对上账。
4. **账单不给 token 数**：`Usage` / `UsageUnit` / `ListPrice` 全为空，只能拿到金额与计费维度。要看 token 量得去百炼控制台「用量统计」或自行埋点。
5. 百炼 2026 年起对部分模型实行峰谷分时价（`_peak` / `_offpeak`），同一模型同一天可能出现在多个维度行。
6. 别用错服务：`sfm` 是百炼推理；`agent`（智能体服务平台）是另一个 ProductCode，当前 ¥0。

## 首次核算结论（2026-09 ~ 2026-12）

- 百炼累计 **¥10,014.33**；月度 1,410 → 3,163 → 5,432（环比 +124% / +72%）
- 模型集中：deepseek-v4.1-flash-1017 32%、kimi-k3.1-pro 25%、qwen3.8-max 13%
- 计费维度：缓存命中 45%、未命中输入 22%、输出 20%、缓存写入 8%
- **11 月双云 AI 合计 ¥18,740.26**（百炼 ¥5,431.57 + ModelVerse ¥13,308.69）
- 两边模型分工不同：阿里云跑 deepseek/kimi/qwen，UCloud 跑 claude 系列
