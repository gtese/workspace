# AstraFlow（UCloud ModelVerse）模型价格快照

数据来源：<https://astraflow.ucloud.cn/modelverse/prices>（接口 `GetUFSquareModelPrices`）。
单位：人民币列表价（元 / 百万 Token 等，见 `单位` 列）。

## 快照

| 快照 | 模型数 | 行数 | 原始 JSON | CSV |
| --- | --- | --- | --- | --- |
| 2026-11-19 | 289 | 1786 | `raw_prices_2026-11-19.json` | `astraflow_model_prices_2026-11-19.csv` |
| **2026-12-03** | **297** | **1961** | `raw_prices_2026-12-03.json` | `astraflow_model_prices_2026-12-03.csv` |

派生文件：`astraflow_gpt_claude_prices_2026-12-03.csv`（GPT/Claude 专题，见 `gpt-claude-prices.md`）。

## 抓取方式（2026-12-03 起改用签名接口，无需登录）

```bash
# 用 ~/.mm/ucloud 里的 UCLOUD_PUBLIC_KEY / UCLOUD_PRIVATE_KEY 签名调用
python3 fetch_prices_signed.py --list-projects          # 查 ProjectId
python3 fetch_prices_signed.py --project org-xxxx --out raw_prices_2026-12-03.json
python3 build_csv.py raw_prices_2026-12-03.json astraflow_model_prices_2026-12-03.csv
```

签名算法：参数按 key 排序拼成 `k1v1k2v2...` 后接 PrivateKey，取 SHA1 十六进制作为 `Signature`，连同 `PublicKey` 一起 POST 到 `https://api.ucloud.cn/`（x-www-form-urlencoded）。凭据只从 `~/.mm/ucloud` 读取，不进仓库。

备选：`fetch_prices.mjs` 走浏览器登录态（需要 CSRF 头），见文末。

## 2026-11-19 → 2026-12-03 变更

- **同款同档价格 0 变动**（1421 个共同 SKU 逐一比对，价格、档位条件均无变化）。
- **新增 17 个模型**：`gemini-4-carbon`、`gemini-4-neon`、`gemini-3.8-flash-tts`、`gemini-3.8-flash-lite-tts`、`glm-5.4`、`qwen3.8-flash`、`qwen3.8-max-batch`、`deepseek-v4.1-flash-sg`、`doubao-seed-2-1-pro-260915`、`doubao-seed3d-2-0-260328`、`eleven-realtime-v1-max/mini`、`moss-transcribe-diarize-pro`、`moss-tts-1.5-flash`、`qwen-audio-3.1-asr-flash`、`kling-v4-flash`、`amazon.ergo-1.0`。
- **下线 9 个模型**：`kimi-k2.6`、`kimi-k2.7-code`、`o3-2025-04-16`、`whisper-1`、`IndexTeam/IndexTTS-2`、`doubao-seed-2-0-code-preview-260215`、`doubao-seed-2-0-pro-260215`、`doubao-seedream-4.5`、`doubao-seedream-5-0-260128`。
- **新增计费 SKU**：GPT/Claude 多了 12h 缓存写入档，多个模型新增 `*-tools-web-search`（联网搜索按次计费）。
- `gemini-4-argon` 的 5 折活动（2026-10-14 08:00 ~ 2026-12-01 08:00）已过期，现按标准价 28.8 / 144 元计。

## CSV 列

`模型ID, 模型ID(Id字段), 厂商, 计费单元, 说明, 标价(元), 单位, 档位条件, 计费项, 币种, PricingSkuId, 说明(英文), 单位(英文)`

- 页面上的 5 列对应 `模型ID / 计费单元 / 说明 / 标价(元) / 单位`，其余为接口补充字段。
- `档位条件`：同一计费单元的阶梯/规格条件（峰谷时段、上下文分档、priority/fast/batch、促销期）。
- 价格为 0 的行（Embedding/Reranker/限免等）原样保留，未剔除。
- UTF-8 with BOM，Excel 双击不乱码。

## 备选：浏览器登录态抓取（`fetch_prices.mjs`）

价格接口匿名返回 `170 Missing signature`，带会话但缺 CSRF 返回 `296 Missing csrf token`。若没有 UAPI 密钥、只能用登录态：

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --no-sandbox --disable-gpu --remote-debugging-port=9333 \
  --user-data-dir=/tmp/mvlogin https://astraflow.ucloud.cn/modelverse/prices
# 在弹出的窗口登录后：
node fetch_prices.mjs --port 9333 --project org-xxxx --out raw_prices.json
```

（macOS 沙箱下必须加 `--no-sandbox`，否则 Chrome 沙箱初始化崩溃。）

## 注意

- 价格随时会变，快照仅代表抓取时刻的列表价；实际账单还受活动价、代金券、批量推理半价等影响。
- 凭据（UAPI 公/私钥）只存在 `~/.mm/ucloud`，权限 0600；不写进任何仓库文件。
