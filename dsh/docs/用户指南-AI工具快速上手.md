# 服务器 AI 工具用户指南（快速上手）

适用：trivm131 / 132 / 133 / 134 桌面 VM  
更新时间：2026-12-25

---

## 一、先选使用方式

服务器上的 AI 工具分两种认证方式：

| 方式 | 适合工具 | 是否需要自己申请 Key |
|---|---|---|
| **订阅账号** | Codex（ChatGPT 订阅）、Antigravity IDE/CLI（Google/Gemini 订阅） | 不需要 API Key，登录自己的订阅账号 |
| **API Key** | Codex、Claude Code（通过网关 `api.tri.local`）；dsh 由管理员共享配置 | Codex/Claude 需要自己生成网关 Key；dsh 不需要 |
| **开箱即用** | dsh | 不需要任何配置 |
| **控制台** | T3 Code（`t3`） | 不直接申请新 Key，复用 Codex/Claude Code/Antigravity 的认证 |

> 建议：
> - 只想和模型对话/写代码、不想折腾订阅：用 **dsh**；
> - 已有 ChatGPT 订阅：用 **Codex（订阅模式）**；
> - 已有 Gemini/Google 订阅：用 **Antigravity**；
> - 想统一用内网网关的 DeepSeek 模型：生成一个 `api.tri.local` Key，用 **Codex（API 模式）** 或 **Claude Code**；
> - 想把多个 coding agent 放在一个 Web 控制台里：用 **T3 Code**（先配置好对应 provider），详见 [`docs/t3code-使用说明.md`](t3code-使用说明.md)。

---

## 二、API 模式：生成自己的网关 Key

Codex（API 模式）、Claude Code 和 dsh 都需要先申请自己的 Key（dsh 也支持自备 Key）。

1. 浏览器打开 `https://api.tri.local`，点「统一身份」登录；
2. 左侧「令牌」→「添加令牌」；
3. 建议填写：
   - 名称：`codex-<你的用户名>` 或 `claude-<你的用户名>`；
   - 模型：勾选 `deepseek-flash`、`deepseek-search`、`deepseek-fetch`（需要 V4-Pro 再勾 `deepseek-v4-pro`）；
   - IP 白名单：`172.16.0.0/12`（每行一条）；
   - 额度：选「无限额度」；
4. 保存后复制 `sk-...`（只显示一次，丢了就重新建一个）。

安全要求：

- Key 只保存在自己的 home（600），不要发群、不要提交 git；
- 不要共用别人的 Key；网关后台可按令牌审计用量。

---

## 三、dsh

dsh 支持两种用法：
- 临时/开箱即用：使用管理员共享配置；
- **推荐**：用自己的 `api.tri.local` Key（下周起统一切换），并启用网页搜索。

### 配置个人 Key（含网页搜索）

先按第二节生成自己的 Key（记得勾选 `deepseek-search`、`deepseek-fetch`），然后在服务器终端执行：

```bash
dsh-set-key
# 按提示粘贴 Key（输入不显示），脚本会校验并保存到 ~/.config/dsh/env
```

脚本会自动：
- 校验 Key 是否有效；
- 保存 `DEEPSEEK_BASE_URL` 和 `DEEPSEEK_API_KEY` 到 `~/.config/dsh/env`（600）；
- 检查网页搜索配置是否生效。

完成后关闭旧 dsh 窗口/进程，重新运行 `dsh`。

### 启动

```bash
dsh
```

会启动 Web UI 并自动打开浏览器；如果浏览器没弹出，复制终端里的 URL 手动打开。

### 常用命令

```bash
dsh                                  # Web UI（默认）
dsh --profile headless "只回复：ok"  # 无界面单轮
dsh --version                        # 版本
dsh web --port 0                     # 指定以 Web 方式启动
```

### 网页搜索

配置个人 Key 后，直接在会话里让 dsh 搜索即可（例如“搜索今天的北京天气”），它会调用 `web_search` / `web_fetch` 工具；搜索使用你个人 Key，不需要额外配置。

### 模型

在 dsh 的模型选择器里切换：

- `DeepSeek-V4.1-Flash`（默认，速度快）
- `DeepSeek-V4-Pro`（更强，稍慢）
- Qwen 系列：`Qwen-Max`、`Qwen-Plus`、`Qwen3.8-Flash`、`Qwen3.8-Max`

---

## 四、Codex

Codex 有两种模式，按需选一种。

### 4.1 订阅模式（ChatGPT 账号）

适合有 ChatGPT Plus / Pro / Team 等订阅的用户。

```bash
codex-openai login --device-auth
```

终端会提示：

1. 浏览器打开 `https://auth.openai.com/codex/device`
2. 输入终端显示的一次性 code
3. 用你的 ChatGPT 账号登录

登录后：

```bash
codex-openai                     # 交互式
codex-openai exec "只回复：ok"   # 非交互
```

### 4.2 API 模式（`api.tri.local` Key）

适合想用内网网关 DeepSeek 模型的用户。先按第二节生成自己的 Key。

```bash
codex-ds
# 首次会提示输入 Key，输入不显示，自动保存到 ~/.codex-newapi/api-key
```

常用命令：

```bash
codex-ds exec --skip-git-repo-check "只回复：ok"
codex-ds exec --skip-git-repo-check -m deepseek-v4-pro "..."
codex-ds exec --sandbox workspace-write "..."
```

- 在 git 仓库里可以不加 `--skip-git-repo-check`；
- 默认模型 `deepseek-flash`，用 `-m` 切换；
- 如果自己的 `~/.local/bin/codex` 存在，PATH 会优先个人版本；请明确用 `codex-ds`。

---

## 五、Claude Code（API 模式）

先按第二节生成自己的 Key。

```bash
claude-ds
# 首次提示输入 Key，自动保存到 ~/.claude-newapi/api-key
```

常用命令：

```bash
claude-ds -p "只回复：ok" --dangerously-skip-permissions
claude-ds --model deepseek-v4-pro -p "..." --dangerously-skip-permissions
claude-ds                    # 交互式
```

- 默认模型 `deepseek-flash`，用 `--model deepseek-v4-pro` 切换；
- `-p/--print` 是非交互输出；`--dangerously-skip-permissions` 跳过权限确认（只在受控目录使用）；
- 如果自己装过 Claude Code（`~/.local/bin/claude`），请用 `/usr/local/bin/claude-ds`，不要直接输入 `claude`；
- 提示 `Claude Code doesn't recognize the model "deepseek-*"` 是上下文窗口提示，不影响使用；
- 目前服务器上的 Claude Code 是 **API 模式**；Claude 订阅登录（Claude Pro/Max）暂未在本环境开通。

---

## 六、Antigravity（Gemini）

### 6.1 Antigravity IDE（图形界面）

在 131–134 的图形桌面终端里：

```bash
antigravity
```

首次启动用 **Google 账号 / Gemini 订阅** 登录；关闭窗口即退出。

### 6.2 Antigravity CLI（命令行）

```bash
agy
```

首次运行会提示选择登录方式：

```
1. Google OAuth
2. Use a Google Cloud project
```

选 `1. Google OAuth`，用你的 Google 账号（Gemini 订阅）登录。

常用命令：

```bash
agy -p "只回复：ok"                 # 单轮非交互
agy --model <模型> -p "..."         # 指定模型
agy --effort high -p "..."          # 推理强度 none/low/medium/high/xhigh/max
agy --sandbox -p "..."              # 沙箱运行
agy                                  # 交互式
agy models                           # 查看可用模型
agy usage                            # 查看账号额度
```

---

## 七、参数速查

| 工具 | 参数 | 含义 |
|---|---|---|
| dsh | `--profile headless "..."` | 无界面执行一次任务 |
| dsh | `web --port 0` | 以 Web 方式启动（自动随机端口） |
| dsh | `--no-open` | 不自动打开浏览器 |
| Codex | `codex-ds exec "..."` | 非交互执行 |
| Codex | `-m / --model` | 指定模型 |
| Codex | `--skip-git-repo-check` | 允许在非 git 目录运行 |
| Codex | `--sandbox workspace-write` | 允许修改工作区 |
| Codex | `--dangerously-bypass-approvals-and-sandbox` | 跳过确认与沙箱（仅受控环境） |
| Codex | `codex-openai login --device-auth` | ChatGPT 订阅设备码登录 |
| Claude Code | `-p / --print` | 非交互输出 |
| Claude Code | `--model` | 指定模型 |
| Claude Code | `--dangerously-skip-permissions` | 跳过权限确认（仅受控目录） |
| Claude Code | `--add-dir <目录>` | 额外允许访问的目录 |
| Antigravity CLI | `-p / --print` | 单轮非交互 |
| Antigravity CLI | `--model` | 指定模型 |
| Antigravity CLI | `--effort` | 推理强度：none/low/medium/high/xhigh/max |
| Antigravity CLI | `--sandbox` | 沙箱运行 |
| Antigravity CLI | `--dangerously-skip-permissions` | 自动批准工具权限（仅受控环境） |
| Antigravity CLI | `-c / --continue` | 继续最近一次会话 |

---

## 八、常见问题

**Q：启动后没有窗口？**  
dsh 如果浏览器没自动弹出，复制终端里的 URL 手动打开；Antigravity IDE 需要在图形桌面运行。

**Q：提示 `Model metadata ... not found`？**  
Codex/Claude Code 不认识 DeepSeek 模型名，只是上下文窗口提示，不影响使用。

**Q：输入 `codex` 或 `claude` 没走共享配置？**  
说明你的 `~/.local/bin` 里有个人安装，PATH 优先个人版本；请用 `/usr/local/bin/codex-ds`、`/usr/local/bin/claude-ds`。

**Q：Key 提示无效 / 403？**  
检查令牌模型白名单是否包含 `deepseek-flash`/`deepseek-v4-pro`，IP 白名单是否为 `172.16.0.0/12`，以及 Key 是否复制完整。

**Q：Antigravity 更新检查报错？**  
共享安装目录只读且更新域名被代理拦截，不影响使用；需要升级找管理员。

**Q：订阅登录浏览器打不开？**  
在能访问 Google/ChatGPT 的机器上打开终端给出的链接，完成授权即可；服务器端通过企业代理访问。

---

## 九、支持

- dsh 问题：参考 `docs/服务器使用dsh操作指南.md` 或联系管理员；
- Codex / Claude Code / Antigravity：参考对应使用说明，或把报错信息发给管理员。
