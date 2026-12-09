# Claude Code 共享部署（用户自备 New API 令牌）

2026-12-09 新增。Claude Code 只做共享安装；**模型 API Key 由用户自己到 `https://api.tri.local` 生成**，不使用管理员共享 Key，也不需要 Open WebUI shim。

## 已部署内容

| 项 | 值 |
|---|---|
| 版本 | `2.1.332` |
| 共享安装目录 | `/eda/apps/claude-code`（NFS，只读使用） |
| 启动器 | `/eda/apps/claude-code/bin/claude-ds`（755 root） |
| 主机入口 | `/usr/local/bin/claude-ds`（131-134）；另建了 `/usr/local/bin/claude` |
| 网关 | `https://api.tri.local`（Anthropic `/v1/messages`，原生流式） |
| 用户配置 | `~/.claude-newapi`（首次运行自动创建） |
| 用户 Key | `~/.claude-newapi/api-key`（600）或环境变量 `ANTHROPIC_API_KEY` |

> 如果用户自己装有 Claude Code（`~/.local/bin/claude`），PATH 会优先个人版本；**请使用 `/usr/local/bin/claude-ds`** 走共享配置。

## 用户首次使用

1. 浏览器打开 `https://api.tri.local`，用统一身份登录；
2. 左侧「令牌」→「添加令牌」：
   - 名称：`claude-<用户名>`；
   - 模型：勾选 `deepseek-flash`、`deepseek-v4-pro`；
   - IP 白名单：`172.16.0.0/12`（每行一条）；
   - 额度：无限；
3. 复制 `sk-...`；
4. 执行 `claude-ds`，首次会提示输入 Key（输入不显示，自动保存到 `~/.claude-newapi/api-key`，600）。

也可手动保存：

```bash
mkdir -p ~/.claude-newapi
printf '%s\n' 'sk-你的Key' > ~/.claude-newapi/api-key
chmod 600 ~/.claude-newapi/api-key

# 或临时用环境变量
export ANTHROPIC_API_KEY='sk-你的Key'
```

## 使用

```bash
claude-ds --version
claude-ds -p "只回复：ok" --dangerously-skip-permissions
claude-ds --model deepseek-v4-pro -p "..." --dangerously-skip-permissions
claude-ds                 # 交互式
```

- 默认模型 `deepseek-flash`；可用 `--model deepseek-v4-pro`；
- 启动器会设置 `ANTHROPIC_BASE_URL=https://api.tri.local`、`ANTHROPIC_SMALL_FAST_MODEL` 等，并设置公司 CA、关闭非必要流量；
- 不需要 Open WebUI shim：New API 网关的 `/v1/messages` 流式正常；
- 出现 `Claude Code doesn't recognize the model "deepseek-*"` 只是上下文窗口提示，不影响使用。

## 说明

- 只有用户自己的 Key 会保存在 home（600），不要提交 git 或贴群聊；
- 共享二进制需要 CPU 支持 SSE4.2（131-134 均满足；107 不满足，因此不要在 107 上运行）；
- 升级时由管理员替换 `/eda/apps/claude-code` 下的安装包；用户数据/Key 不受影响。
