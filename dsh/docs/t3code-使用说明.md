# T3 Code 使用说明

**版本：0.1.17**（2026-12-25 安装）  
**入口：** `/usr/local/bin/t3` → `/eda/apps/t3code/bin/t3` → `/eda/apps/t3code/0.1.17/t3`  
**每个用户的数据目录：** `~/.t3`（首次启动时自动创建，请勿共用）

T3 Code 是 coding agents 的控制台（control plane），本身不直接保存模型 Key，而是调用服务器上已经安装的 Codex、Claude Code、Antigravity 等 provider。因此用户使用的仍是各 provider 自己的认证：Codex/Claude Code 用个人 `api.tri.local` Key，Antigravity 用 Google/Gemini 订阅。

## 启动

在 131–134 桌面终端直接运行：

```bash
t3
```

启动器会自动启动 T3 Code，并把**带配对令牌的地址**直接交给浏览器打开；**不需要复制 Pairing URL，也不需要手动输入 token**。首次会进入 T3 Code 的 Welcome 页面（会显示 Codex Ready），点 **Start** 即可开始使用。

无界面/SSH 场景才需要手动方式：`t3 serve --no-browser`（会打印 Pairing URL 供远程浏览器使用）。

**端口：** 共享启动器默认按用户 UID 分配 `40000–41999` 范围内的端口，避免多人共用一台 VM 时都占用默认的 3773 端口。需要指定端口时：

```bash
T3CODE_PORT=41234 t3
# 或
t3 --port 41234
```

> 每个用户单独运行自己的 T3 Code 实例，不要把 T3 Code 当共享服务。默认只监听 `127.0.0.1`；不要随意加 `--lan` 暴露到局域网。不要在群聊/文档里传播 Pairing token。

## 配置 Provider

先按对应工具的使用说明配置好认证，再在 T3 Code 的 **Settings → Providers**（或首次进入的 Welcome 页面）启用/添加 provider。

### Codex（API 模式）— 推荐接 DeepSeek 网关

1. 先运行一次 `codex-ds` 配置个人 `api.tri.local` Key（详见 `docs/codex-使用说明.md`；Key 放在 `~/.codex-newapi/api-key`）。
2. 打开 T3 Code，Codex 应显示已安装/可用；模型列表应包含：
   - `deepseek-flash`
   - `deepseek-v4-pro`
3. 如果 T3 Code 没有自动识别到现有 Codex，在 **Settings → Providers → Add provider → Codex → Configure manually** 中填写：
   - **Binary path**：`/usr/local/bin/codex-ds`
   - **CODEX_HOME**：`/home/<你的用户名>/.codex-newapi`
4. 在新建线程的模型选择器里选 `deepseek-flash`（或 `deepseek-v4-pro`）。

说明：T3 Code 的 Codex 卡片可能显示认证状态 `unknown`，只要模型列表有 `deepseek-*`，直接新建线程即可；**不要**把 Codex 的 “Set up / OpenAI 登录”当成必须步骤。共享 `codex` 启动器会读取个人 Key，无需把 Key 再填进 T3 Code。

2026-12-25 已验证：T3 Code 通过 Codex provider + `deepseek-flash` 新建线程，返回 `t3-codex-ok`。

### Claude Code（API 模式）

1. 先运行一次 `claude-ds` 配置个人 Key（`~/.claude-newapi/api-key`）。
2. **Settings → Providers → Claude** 中添加实例，手动配置：
   - **Binary path**：`/usr/local/bin/claude-ds`
   - **CLAUDE_CONFIG_DIR**：`/home/<你的用户名>/.claude-newapi`
   - 若模型列表没有 DeepSeek，在 Claude 实例设置里使用 **Add custom model** 添加 `deepseek-flash`（需要 V4-Pro 再添加 `deepseek-v4-pro`）。
3. 如果 Claude 卡片提示账号检查失败，不影响 `claude-ds` 命令行；也可优先使用上面的 Codex provider 接 DeepSeek。

### Antigravity（Google/Gemini 订阅）

1. 在 **Settings → Providers** 启用 **Antigravity**；
2. T3 Code 会优先使用 PATH 上的 `/usr/local/bin/agy`（服务器已装 1.5.27）；如果没识别，在 provider 设置里把 Binary path 指向它；
3. 在 T3 Code 里点 Sign in，完成 Google/Gemini 登录，模型来自订阅账号。

### Codex（ChatGPT 订阅）

T3 Code 也可以用自己的 **Connect a ChatGPT account** 连接；或者新增一个 Codex 实例，CODEX_HOME 指向个人订阅配置。按需选择，不影响 API 模式的 Codex。

## 创建项目/线程

1. 添加一个项目目录（Workspace）；
2. 新建线程，选择 provider 和模型；
3. 在输入框描述任务；T3 Code 会启动对应 CLI 执行，并把变更/对话显示在界面。
4. 项目目录需要可写；使用 Git worktree 等功能需要系统 `git`（134 已于 2026-12-25 补装 git 2.43.7，其余桌面已有）。

## 常用命令

```bash
t3 --version
t3 status          # 查看本地服务和访问设置
t3 doctor          # 检查/修复 T3 Code 数据目录
t3 project add /path/to/project
t3 thread list /path/to/project
```

## 数据与排错

- 用户数据：`~/.t3/`（数据库、日志、缓存）；重要线程可自行备份；
- 服务日志：`~/.t3/userdata/logs/server.trace.ndjson`；
- 端口被占用：用 `T3CODE_PORT=<端口> t3` 换一个端口；
- 启动器固定使用共享 `/eda/apps/t3code` 安装；`t3 update` 不用于共享安装，升级找管理员。
- 只有 `t3 --no-browser` / `t3 serve --no-browser` 才会显示 Pairing URL；普通 `t3` 会自动完成配对。
- 不要把个人 Key 写进项目仓库或发群；Key 泄露立即到 `api.tri.local` 删除重建。
