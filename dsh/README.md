# DeepSeek Harness 内网桌面部署（dsh）

在 Rocky Linux 8 桌面环境中，用户输入 `dsh` 即可打开 DeepSeek Harness Web UI，并通过公司内网 **New API 网关**（`https://api.tri.local`）调用 DeepSeek 模型。真实上游模型 Key 只保存在网关后台，用户只能接触到一个内网受限的网关共享令牌。

> 当前服务器版本：**dsh 0.2.2-rc.1**（2026-11-11 从 0.2.0-rc.2 升级，`verify.sh --tool --web` 全部通过）。
>
> 状态：已在 `opsnas.tri.local`（172.16.50.107，安装/可写节点）和 `trivm131/132/133/134.tri.local`（172.16.50.131-134，桌面节点）验证通过（2026-11-06），验证记录见 [`data/verification-2026-11-06.txt`](data/verification-2026-11-06.txt)。
>
> **2026-12-08 起**：共享配置从 Open WebUI（`chat.tri.local`）切换到 **New API 网关**（`https://api.tri.local`），dsh 直连网关的 Anthropic `/v1/messages`，不再需要 shim；默认模型为 `deepseek-flash`；`deepseek-v4-pro` 保留，另支持 Qwen 系列（`qwen-max` / `qwen-plus` / `qwen3.8-flash` / `qwen3.8-max`），用户可在模型选择器中切换。验证记录见 [`data/verification-2026-12-08.txt`](data/verification-2026-12-08.txt)。

## 用户怎么用

```bash
dsh                          # 启动 Web UI，桌面会自动打开浏览器
dsh --profile headless "..." # 一次性任务，直接输出结果
dsh --version
```

无需设置任何环境变量，也无需输入 API Key（共享配置已预置）。

## 架构

```
桌面 VM 里的 dsh
  /usr/local/bin/dsh -> /eda/apps/deepseek/bin/dsh-desktop   (启动器)
        │ 读取 /eda/apps/deepseek/etc/dsh.env（BASE_URL + 共享网关令牌）
        ▼
  dsh (Node) ── Anthropic Messages 流式请求 ──► New API 网关 (api.tri.local:443)
        ▲                                            │ 校验令牌/模型/IP 白名单
        │ 原生 Anthropic SSE                          ▼
        └──────────────────────────────────  上游模型（DeepSeek V4 等）
                                                     │ 真实上游 Key（只存网关）
                                                     ▼
                                              DeepSeek / 百炼 / UCloud AstraFlow
```

详见 [`docs/architecture.md`](docs/architecture.md)。

## 组件与路径

| 路径 | 作用 | 权限 |
|---|---|---|
| `/eda/apps/deepseek` | 共享安装目录（NFS），Node 24 + dsh + pnpm | 755 root |
| `/eda/apps/deepseek/bin/dsh-desktop` | 桌面启动器（默认 `web --port 0`、自动开浏览器；旧 OWUI 回退时才启动 shim） | 755 root |
| `/eda/apps/deepseek/bin/dsh-owui-shim.mjs` | Open WebUI 流式兼容代理（**仅回退链路使用**，当前默认不启动） | 755 root |
| `/eda/apps/deepseek/etc/dsh.env` | 共享配置：New API 网关地址 + 共享网关令牌 | 644 root |
| `/eda/apps/deepseek/etc/models.patch.yml` | 统一模型目录（默认 `deepseek-flash`；含 `deepseek-v4-pro` 与 Qwen 系列） | 644 root |
| `/eda/apps/deepseek/certs/tri-enterprise-root.pem` | 公司内部根证书（供 Node 访问 `*.tri.local`） | 644 root |
| `/usr/local/bin/dsh` | 软链到启动器（每台 VM 各自建立） | root |
| `~/.dsh` | 每用户运行数据（会话、配置、凭据） | 用户 |
| `~/.config/dsh/env` | 可选的每用户覆盖配置 | 用户 600 |

## 运维入口

在**可写节点**（opsnas 107）上执行：

```bash
# 首次安装 Node + dsh（需要临时放行 nodejs.org / registry.npmjs.org）
sudo ./scripts/install-online.sh

# 部署/更新启动器、共享配置、CA（shim 仅保留用于旧 OWUI 回退），并建立本机软链
sudo DSH_API_KEY='sk-...' ./scripts/deploy-desktop.sh
```

在**每台桌面 VM** 上执行一次：

```bash
sudo ./scripts/add-host-link.sh
```

验证（普通用户，无需 sudo）：

```bash
./scripts/verify.sh --tool --web
```

## 文档

- [`docs/architecture.md`](docs/architecture.md)：组件、数据流、New API 网关接入、回退链路、隔离与权限模型
- [`docs/deployment.md`](docs/deployment.md)：安装、升级、回滚、新增 VM 的完整步骤
- [`docs/verification.md`](docs/verification.md)：验证项与结果
- [`docs/inventory.md`](docs/inventory.md)：主机/版本/路径/哈希/证书清单
- [`docs/troubleshooting.md`](docs/troubleshooting.md)：常见故障排查
- [`docs/security.md`](docs/security.md)：共享令牌的安全模型、轮换与后续演进
- [`docs/faq.md`](docs/faq.md)：会话历史持久化、root 权限、Key 可见性等常见问题

> 模型可用性巡检：`scripts/check-owui-models.sh`（逐模型探测 OWUI Messages API，输出 OK/WARN/FAIL）。

> Codex CLI：已共享部署在 `/eda/apps/codex`，入口 `codex` / `codex-ds`（用户自备 New API 令牌）和 `codex-openai`（ChatGPT 订阅登录，设备码流程），见 [`docs/codex-使用说明.md`](docs/codex-使用说明.md)。

> Google Antigravity：IDE 已共享部署，入口 `antigravity`（图形桌面）；CLI `1.5.27` 入口 `agy`/`antigravity-cli`（Google 账号登录），见 [`docs/antigravity-使用说明.md`](docs/antigravity-使用说明.md)。

> Claude Code：已共享部署在 `/eda/apps/claude-code`，入口 `claude-ds`；模型 API Key 由用户自己到 `https://api.tri.local` 生成（管理员不代配），见 [`docs/claude-code-使用说明.md`](docs/claude-code-使用说明.md)。

> dsh 个人 Key 与网页搜索：用户运行 `dsh-set-key`（或参考 [`docs/用户指南-AI工具快速上手.md`](docs/用户指南-AI工具快速上手.md)）；网页搜索走网关 DeepSeek Search/Fetch API，令牌需含 `deepseek-search` / `deepseek-fetch`。

> 用户快速上手：见 [`docs/用户指南-AI工具快速上手.md`](docs/用户指南-AI工具快速上手.md)
>
> 新增 T3 Code（`t3`，0.1.17）：见 [`docs/t3code-使用说明.md`](docs/t3code-使用说明.md)；每个用户单独启动，复用现有 Codex/Claude Code/Antigravity provider。（dsh / Codex / Claude Code / Antigravity，订阅账号与 API Key 两种方式）。
- [`docs/用户手册.md`](docs/用户手册.md)：给普通用户的使用说明（启动、历史、注意事项）
- [`docs/服务器使用dsh操作指南.md`](docs/服务器使用dsh操作指南.md)：服务器上使用 dsh 的完整操作指南（用户使用 + 管理员运维 + 排错）
- [`docs/用户指南-VSCode-Cline-OWUI.md`](docs/用户指南-VSCode-Cline-OWUI.md)：获取 OWUI API Key，在 VSCode + Cline 中使用 DeepSeek-V4.1-Flash

## 注意

- 真实 DeepSeek Key **不在**本仓库、也不在用户机器上；仓库里只有 `config/dsh.env.example` 模板。
- `config/dsh.env` 属于部署密钥，已在 `.gitignore` 中忽略；线上实际文件在 `/eda/apps/deepseek/etc/dsh.env`。
- 2026-12-08 起默认走 New API 网关（`https://api.tri.local`），**不再需要 shim**；`dsh-owui-shim.mjs` 与 OWUI 配置仅作为回退保留。
- 共享网关令牌在 `/eda/apps/deepseek/etc/dsh.env`（644）中，所有用户可见（与旧 OWUI Key 方案相同的取舍）；轮换时更新该文件即可。
