# Codex CLI 共享部署（走 New API 网关 / DeepSeek 模型）

2026-12-09 新增，与 dsh 共用同一个内网 New API 网关和共享令牌。

## 已部署内容

| 项 | 值 |
|---|---|
| Codex CLI | `0.175.0`（共享安装，只读） |
| 安装目录 | `/eda/apps/codex`（NFS，107 可写） |
| 启动器 | `/eda/apps/codex/bin/codex-ds`（755 root） |
| 主机入口 | `/usr/local/bin/codex`、`/usr/local/bin/codex-ds`（131-134 已建立） |
| 网关 | `https://api.tri.local/v1`（`/v1/responses`） |
| 令牌 | 复用 `/eda/apps/deepseek/etc/dsh.env` 中的 `DEEPSEEK_API_KEY`（共享网关令牌） |
| 用户配置 | `~/.codex-newapi/config.toml`（首次运行自动生成，600） |

## 使用

```bash
# 版本
codex --version

# 非交互
codex exec --skip-git-repo-check "只回复：ok"

# 指定模型（默认 deepseek-flash）
codex exec --skip-git-repo-check -m deepseek-v4-pro "..."

# 交互式（TUI）
codex
```

- dsh 用户不需要另配 Key：`codex` 启动器会读取共享的 `dsh.env`，通过 `NEWAPI_API_KEY` 环境变量传给 Codex；
- 用户首次运行后生成 `~/.codex-newapi/config.toml`，之后可自行改默认模型（`model = "deepseek-v4-pro"`）或推理强度；
- 在非 git 目录运行需加 `--skip-git-repo-check`；
- 需要执行命令时按 Codex 的沙箱策略：`--sandbox workspace-write`，测试可用 `--dangerously-bypass-approvals-and-sandbox`（仅限受控环境）；
- 目前会出现 `Model metadata for deepseek-* not found` 警告，属于 Codex 未内置 DeepSeek 模型元数据，不影响使用。

## 新增主机

```bash
sudo ln -sfn /eda/apps/codex/bin/codex-ds /usr/local/bin/codex-ds
sudo ln -sfn /eda/apps/codex/bin/codex-ds /usr/local/bin/codex
```

## 注意

- 共享网关令牌与 dsh 相同，所有用户可见（`/eda/apps/deepseek/etc/dsh.env` 644）；
- 如用户自己装了 Codex（`~/.local/bin/codex`），会优先于系统入口，不会自动使用本启动器；
- Codex 走 `responses` 协议，网关侧已实测 `/v1/responses` 流式/工具调用正常；
- 不要提交 `/eda/apps/deepseek/etc/dsh.env` 到 git。
