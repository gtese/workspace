# 架构说明

## 目标

- 用户在 Rocky Linux 8 桌面 VM 上直接输入 `dsh`，即可使用 DeepSeek Harness Web UI。
- 用户不需要配置模型地址、CA、API Key。
- 真实上游模型 Key 只保存在 New API 网关（`https://api.tri.local`）中；下发给用户/桌面端的是网关签发的共享令牌（2026-12-08 起）。

## 组件

| 组件 | 位置 | 说明 |
|---|---|---|
| Node.js 24.18.1 | `/eda/apps/deepseek/bin/node` | 与 dsh 官方打包运行时一致；官方 linux-x64 构建要求 glibc ≥ 2.28，Rocky 8 满足 |
| dsh CLI | `/eda/apps/deepseek/lib/node_modules/@deepseek-ai/dsh` | `@deepseek-ai/dsh@0.2.2-rc.1`，含 200 个依赖与已构建前端 |
| pnpm | `/eda/apps/deepseek/bin/pnpm` | 供 `dsh plugin` 管理插件 |
| 启动器 | `/eda/apps/deepseek/bin/dsh-desktop` | 读取共享配置、默认 `web --port 0`、无图形会话自动 `--no-open`、透传子命令；旧 OWUI 回退时才启动 shim |
| New API 网关 | `https://api.tri.local`（trivm122） | 统一鉴权、模型白名单、配额、用量与审计；上游 DeepSeek / 百炼 / UCloud AstraFlow，共 16 个模型 |
| 兼容代理（回退用） | `/eda/apps/deepseek/bin/dsh-owui-shim.mjs` | 仅当 `DEEPSEEK_BASE_URL` 指回 `chat.tri.local` 时使用；把 dsh 的 Anthropic 流式请求转成 OWUI 非流式调用，再合成 SSE |
| 共享配置 | `/eda/apps/deepseek/etc/dsh.env` | `DEEPSEEK_BASE_URL=https://api.tri.local` + 共享网关令牌，644 |
| 模型目录 | `/eda/apps/deepseek/etc/models.patch.yml` | 启动器自动 `--patch`，统一模型清单与默认模型 |
| 内部 CA | `/eda/apps/deepseek/certs/tri-enterprise-root.pem` | 供 Node 信任 `*.tri.local`（Node 不读系统信任库） |
| 每机软链 | `/usr/local/bin/dsh` | 指向共享启动器 |
| 用户数据 | `~/.dsh`、`~/.config/dsh/env` | 会话/凭据在用户 home；可选覆盖配置 |

## 数据流（当前：New API 网关）

1. 用户执行 `dsh`（`/usr/local/bin/dsh` 软链）。
2. 启动器加载 `/eda/apps/deepseek/etc/dsh.env`，必要时再加载 `~/.config/dsh/env` 覆盖。
3. 启动器以子进程运行 dsh（默认 `web --port 0`）；有 `DISPLAY`/`WAYLAND_DISPLAY` 时由 dsh 自动打开桌面浏览器，否则自动 `--no-open` 只打印带 token 的 URL。
4. dsh 通过 Anthropic Messages SDK 向 `https://api.tri.local/v1/messages` 发流式请求（`x-api-key` = 共享网关令牌）。
5. New API 网关校验令牌/模型/IP 白名单后，把 Anthropic 请求转成对应上游协议，调用 DeepSeek 等上游模型，并返回**原生 Anthropic SSE**（`message_start` / `content_block_*` / `message_delta` / `message_stop`）。
6. dsh 直接解析 SSE，驱动 Web UI 或 headless 输出；该链路不需要本地 shim。

## 回退链路（旧：Open WebUI + shim）

Open WebUI 0.12.4 的 Anthropic Messages 端点在流式模式下只返回 `message_start` / `message_delta` / `message_stop`，没有 `content_block`，dsh 会报 `EMPTY_RESPONSE`。因此旧链路加了本地 shim：

- 启动器检测到 `DEEPSEEK_BASE_URL` 指向 `chat.tri.local` 时，用随机端口启动 `dsh-owui-shim.mjs`（仅监听 `127.0.0.1`），把 base URL 改为本地 shim；
- shim 去掉 `stream` 字段，改用非流式调用 OWUI，再合成标准 Anthropic SSE；
- 该 shim 保留在共享目录中，作为 OWUI 回退/应急链路；当前默认配置不会启动它。

## 模型目录控制

- dsh 的可用模型列表由 profile 配置树里的 `llm-deepseek.models` 决定；
- 管理员通过 `/eda/apps/deepseek/etc/models.patch.yml` 下发统一模型目录，启动器在每次 boot 时自动加 `--patch`，优先级最高，用户无法绕过；
- 当前网关共 16 个模型，但 dsh 的 DeepSeek 适配器会发送 tools + `reasoning_effort`，实测只有 `deepseek-flash`、`deepseek-v4-pro` 兼容；Claude/GPT 模型会报 400/上游错误，因此 dsh 暴露 `deepseek-flash`、`deepseek-v4-pro` 与 `qwen-max` / `qwen-plus` / `qwen3.8-flash` / `qwen3.8-max`，默认 `deepseek-flash`；Qwen 模型需在模型配置里设置 `maxTokens`（当前 8192），否则 dsh 默认 256k 会超限。
- 其它模型可在 Cline、Claude Code 等客户端里直连 `https://api.tri.local` 使用；
- 模型可用性可用 `scripts/check-owui-models.sh`（旧 OWUI 巡检）或直接 `GET /v1/models` 核对。

## 信任与证书

- `api.tri.local` / `chat.tri.local` 均使用公司 `Enterprise Root CA` 签发的证书；
- Rocky 8 系统信任库默认没有该根证书，`curl` 会报 `self signed certificate in certificate chain`；
- Node.js 使用内置 Mozilla CA，不读系统信任库，因此必须设置 `NODE_EXTRA_CA_CERTS`；
- 启动器只对 dsh（以及回退时的 shim）进程设置 `NODE_EXTRA_CA_CERTS=/eda/apps/deepseek/certs/tri-enterprise-root.pem`，不影响系统其他程序。

## 隔离与权限模型

- 程序放在共享 NFS（`/eda/apps`），可写节点 107 为 `rw`，桌面节点 131/132/133 为 `ro`；运行只读安装目录，写入用户 home。
- 每个用户独立运行自己的 dsh 进程，使用自己的 `~/.dsh`（会话、工作区、凭据），互不可见。
- 不使用共享的 dsh Web 服务：dsh 的 Web 是单操作者模型（一个进程一个 token 对应一个操作者），共享实例无法做到用户隔离。
- 启动器/软链为 root 所有；普通用户只能读/执行共享程序。
- 共享网关令牌对所有用户可见（`/etc/dsh.env` 644），这是当前“统一令牌”方案的有意取舍，详见 `security.md`。

## 多主机布局

- 启动器、shim（回退用）、共享配置、CA 全部在 NFS 上，**只需在 107 更新**；桌面 VM 通过只读挂载自动使用新版本。
- `/usr/local/bin/dsh` 是每台机器本地软链，新 VM 需执行一次 `scripts/add-host-link.sh`。
- dsh 本体升级（`npm install -g --prefix /eda/apps/deepseek ...`）也在 107 上做，其余节点无需操作。
