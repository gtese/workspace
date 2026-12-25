# Codex CLI 共享部署（用户自备 New API 令牌）

2026-12-09 新增。Codex CLI 只做共享安装；**模型 API Key 由用户自己到 `https://api.tri.local` 生成**，管理员不代配。

## 已部署内容

| 项 | 值 |
|---|---|
| Codex CLI | `0.175.0`（共享安装，只读） |
| 安装目录 | `/eda/apps/codex`（NFS，107 可写） |
| 启动器 | `/eda/apps/codex/bin/codex-ds`（755 root） |
| 主机入口 | `/usr/local/bin/codex`、`/usr/local/bin/codex-ds`（131-134 已建立） |
| 网关 | `https://api.tri.local/v1`（`/v1/responses`） |
| 用户令牌 | 用户到网关控制台自助生成，不共享、不由管理员下发 |
| 用户配置 | `~/.codex-newapi/config.toml`（首次运行自动生成，600） |
| 用户 Key | `~/.codex-newapi/api-key`（600）或环境变量 `NEWAPI_API_KEY` |

## 用户首次使用

1. 浏览器打开 `https://api.tri.local`，用统一身份登录；
2. 左侧「令牌」→「添加令牌」：
   - 名称：`codex-<用户名>`；
   - 模型：勾选 `deepseek-flash`、`deepseek-v4-pro`；
   - IP 白名单：`172.16.0.0/12`（每行一条）；
   - 额度：无限；
3. 保存后复制 `sk-...`（只显示一次）；
4. 执行 `codex`，首次会提示输入 Key（输入不显示，自动保存到 `~/.codex-newapi/api-key`，600）。

也可以手动写入：

```bash
mkdir -p ~/.codex-newapi
printf '%s\n' 'sk-你的Key' > ~/.codex-newapi/api-key
chmod 600 ~/.codex-newapi/api-key

# 或临时用环境变量
export NEWAPI_API_KEY='sk-你的Key'
```

## 使用

```bash
codex --version
codex exec --skip-git-repo-check "只回复：ok"
codex exec --skip-git-repo-check -m deepseek-v4-pro "..."
codex                 # 交互式 TUI
```

- 在非 git 目录运行需加 `--skip-git-repo-check`；
- 执行命令时按 Codex 沙箱参数：`--sandbox workspace-write`；测试可用 `--dangerously-bypass-approvals-and-sandbox`（仅限受控环境）；
- 默认模型 `deepseek-flash`，可在 `~/.codex-newapi/config.toml` 改 `model`，或命令行 `-m` 指定；
- 会出现 `Model metadata for deepseek-* not found` 警告，属于 Codex 未内置 DeepSeek 元数据，不影响使用。

## 新增主机

```bash
sudo ln -sfn /eda/apps/codex/bin/codex-ds /usr/local/bin/codex-ds
sudo ln -sfn /eda/apps/codex/bin/codex-ds /usr/local/bin/codex
```

## 注意

- 管理员不向用户发放网关 Key；每个用户用自己的令牌，网关侧可按人审计/吊销；
- 用户 Key 只保存在自己的 home（600）；不要提交到 git、不要贴群聊；
- 用户自己装有 `~/.local/bin/codex` 时优先于系统入口，需改用 `/usr/local/bin/codex` 或检查 PATH。

## 使用 ChatGPT 订阅账号登录（可选，不动 API Key 模式）

Codex CLI 支持用 ChatGPT 订阅账号（Plus / Pro / Team 等）登录，不消耗 API Key。服务器通过企业代理可访问 OpenAI 认证端点，已实测能进入设备码登录流程。

```bash
# 无浏览器/远程服务器：设备码登录
codex-openai login --device-auth
```

终端会显示：

- 浏览器打开 `https://auth.openai.com/codex/device`；
- 输入终端显示的一次性 code；
- 用你的 ChatGPT 账号登录完成授权。

登录成功后直接用：

```bash
codex-openai                 # 交互式
codex-openai exec "..."      # 非交互
```

说明：

- `codex-openai` 使用独立的 `~/.codex-openai`，**不影响** `codex`/`codex-ds` 的 API Key 模式；
- 订阅模式走企业代理直连 OpenAI，不经过 `api.tri.local`，用的是订阅额度；
- 登录凭据保存在 `~/.codex-openai/auth.json`（600），不要复制/外传；
- 需要用户自己有可用的 ChatGPT 订阅账号；具体额度/合规以订阅条款为准。


## 模型目录（T3 Code 使用）

`codex-ds` 会在 `~/.codex-newapi/models.json` 写入 DeepSeek 模型目录，并在 `config.toml` 中设置 `model_catalog_json`。这样 T3 Code 通过 Codex provider 也能看到 `deepseek-flash` / `deepseek-v4-pro`；如果 T3 Code 只显示 GPT 模型，重新运行一次 `codex-ds` 让它补写配置。
