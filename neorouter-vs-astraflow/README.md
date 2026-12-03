# NeoRouter.AI vs UCloud AstraFlow 价格对比（GPT / Google Gemini / Claude）

对比日期：2026-12-03。两家数据均为 2026-12-03 抓取（UCloud 经 UAPI 签名接口，297 个模型）。
统一口径：元 / 百万 Token；汇率按 **1 USD = 7.2 CNY**（AstraFlow 人民币定价即官方美元价 ×7.2，逐模型核对一致）。

## 数据来源

| 来源 | 方式 | 说明 |
| --- | --- | --- |
| NeoRouter.AI | 页面 <https://neorouter.ai/#/models> 调用的公开接口 `web.neorouter.ai/api/v1/org/models-info/v1?page=1&pageSize=1000` | `originalPrice` = 官方原价（美元/百万 Token），`modePrice` = 默认模式折后价，当前 `modeDiscount = 0.8`（8 折）。共 38 个模型 |
| UCloud AstraFlow | `../astraflow-prices/`（2026-12-03 经 UAPI 签名抓 `GetUFSquareModelPrices`） | 列表价（元/百万 Token），含 priority/fast/batch/长上下文档位 |

## 交付

- `neorouter_vs_astraflow.xlsx`：4 个 sheet（对比总表 / 说明 / 结论 / 成本示例），价差列绿=NeoRouter 更便宜、红=UCloud 更便宜
- `neorouter_vs_astraflow.csv`：对比总表的 CSV 版
- `neorouter_models_raw_2026-12-03.json`：NeoRouter 接口原始返回
- `build_comparison.py`：可重跑

## 结论

1. **同一款模型，NeoRouter 折后价一律比 UCloud 低 20%。**
   原因很直接：两家的“原价”都是官方美元价，UCloud 按 ×7.2 转成人民币列表价，NeoRouter 则在原价上打 8 折。27 个可比模型中位价差 **−20.0%**。

2. **两个明显例外（UCloud 更贵或更便宜得更多）**
   - `gpt-5.6-sol`：UCloud 5/30 美元，NeoRouter 原价 4/20、折后 3.2/16 → 便宜 **36% / 47%**。
   - `gemini-4-argon`：UCloud 标准价 4/20 美元，NeoRouter 标注原价 2/10、折后 1.6/8 → 便宜 **60%**。UCloud 这型号另有 2026-10-14 起的限时 5 折（14.4/72 元 = 2/10 美元），打完折正好等于 NeoRouter 的原价，但 NeoRouter 折后仍再低 20%。

3. **少量 −19.1% 的行**（gpt-5.5、gemini-3-flash-preview、gemini-3.1-pro-preview、gemini-3.5-flash、claude-opus-4-6/4-7/4-8）不是价格差异，而是 UCloud 对这几个模型按 7.12 而非 7.2 折算人民币。

4. **覆盖率对比**
   - NeoRouter：38 个模型（GPT 10 / Gemini 8 / Claude 10 / GLM、Kimi、Qwen、DeepSeek、Meta 共 10）。
   - UCloud：289 个模型，但三个家族里缺 `gemini-2.5-pro`；反过来 UCloud 有大量 NeoRouter 没有的型号（gpt-4.x、gemini-3.7-flash、gemini-3.5-flash-lite、claude-haiku-4-5 等）。

5. **计费结构差异**
   - NeoRouter 只有一个“默认模式”，不区分长上下文加价、priority/fast/batch，也没有峰谷价。
   - UCloud 有完整分档：GPT-6.x 超 272K 输入翻倍、Gemini 按 200K 分档、另有 priority（×1.5~2）、batch（约半价）、缓存写入 5m/1h 单独计价。
   - 缓存读取两边都按官方固定比例（GPT-6.x / Claude 主流 5%，fable-5-2 为 2.5%），NeoRouter 折后同样低 20%。

6. **采购建议**
   - 单纯按单价算：**NeoRouter 便宜 20%**（且页面注明“价格为示例，实际以商务 support@neorouter.ai 报价为准”，实际可能有更优折扣）。
   - 需要合同/发票/专属支持、或者要用到 batch/priority/长上下文分档与 289 个模型的广度，UCloud 更完整。
   - 如果用量集中在 GPT-5.6-sol 或 gemini-4-argon，价差能到 36%~60%，值得单独谈。

## 注意

- UCloud 快照是 2026-11-19，距今两周，价格可能已变动（尤其 gemini-4-argon 的限时活动标注截止 2026-12 月）。要最新数据需重新登录 astraflow 抓一次。
- 对比取的是标准档最低上下文档位、不含促销/priority/fast/batch；UCloud 长上下文场景实际单价会高于表中数值。

## 成本示例（每月 1 亿输入 + 2000 万输出 tokens）

| 场景 | 模型 | UCloud | NeoRouter 折后 | 差额 |
| --- | --- | --- | --- | --- |
| 高缓存 Agent（80% 命中） | gpt-6.2-astra | 7,142 元 | 5,714 元 | −1,429 元 |
| 高缓存 Agent（80% 命中） | claude-opus-5-5 | 3,571 元 | 2,857 元 | −714 元 |
| 无缓存批量生成 | gpt-6.2-astra | 11,520 元 | 9,216 元 | −2,304 元 |
| 无缓存批量生成 | claude-sonnet-5-5 | 2,880 元 | 2,304 元 | −576 元 |

完整 12 行见工作簿 `成本示例` sheet。
