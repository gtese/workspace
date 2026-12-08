# 故障排查

## 1. `/usr/local/bin/dsh: 权限不够` / `Permission denied`

**原因**：`/usr/local/bin/dsh` 或其指向的启动器没有执行位（常见于用 `sudo tee` 创建文件，默认 0644）。

**处理**：
```bash
ls -l /usr/local/bin/dsh /eda/apps/deepseek/bin/dsh-desktop
sudo ./scripts/add-host-link.sh        # 重建软链
# 如共享启动器本身缺执行位，在 107 上：
sudo chmod 755 /eda/apps/deepseek/bin/dsh-desktop
```

## 2. `EMPTY_RESPONSE: DeepSeek Messages returned no content`

**原因**：dsh 直连了 Open WebUI 的 Anthropic 流式接口，而 OWUI 0.12.4 流式返回空内容（只有 `message_start/delta/stop`）。

**处理**：
- 确认 `DEEPSEEK_BASE_URL` 仍是 `https://chat.tri.local/api`（启动器会自动起 shim）；
- 确认 `shim` 文件存在且可执行：
  ```bash
  ls -l /eda/apps/deepseek/bin/dsh-owui-shim.mjs
  ```
- 手动排障（前台运行 shim，看请求/响应）：
  ```bash
  PORT_FILE=$(mktemp)
  DSH_SHIM_DEBUG=1 /eda/apps/deepseek/bin/node \
    /eda/apps/deepseek/bin/dsh-owui-shim.mjs "$PORT_FILE" &
  PORT=$(cat "$PORT_FILE")
  DEEPSEEK_BASE_URL="http://127.0.0.1:$PORT" dsh --profile headless "回复 ok"
  ```
- 如果 OWUI 升级后已修复流式，可把 `DEEPSEEK_BASE_URL` 指回 OWUI 并移除 shim。

## 3. `self signed certificate in certificate chain` / `fetch failed`

**原因**：`chat.tri.local` 使用公司内部 CA，而 Node 不读系统信任库。

**处理**：
- 确认启动器已设置 `NODE_EXTRA_CA_CERTS`：
  ```bash
  grep -n NODE_EXTRA_CA_CERTS /eda/apps/deepseek/bin/dsh-desktop
  ls -l /eda/apps/deepseek/certs/tri-enterprise-root.pem
  ```
- 用 Node 验证 TLS：
  ```bash
  NODE_EXTRA_CA_CERTS=/eda/apps/deepseek/certs/tri-enterprise-root.pem \
    /eda/apps/deepseek/bin/node -e 'fetch("https://chat.tri.local/api/models").then(r=>console.log(r.status)).catch(e=>console.log(e.message))'
  # 期望 401（TLS 通过，只是没带 key）
  ```
- 若证书更新，替换 `certs/tri-enterprise-root.pem` 后重跑 `deploy-desktop.sh`。

## 4. `401` / `MISSING_CREDENTIAL` / 模型调用认证失败

**原因**：共享 OWUI Key 失效、被删、或该用户被禁用。

**处理**：
```bash
# 用 key 直接测 OWUI
curl -s -o /dev/null -w '%{http_code}\n' https://chat.tri.local/api/models \
  -H "Authorization: Bearer <key>"    # 期望 200

# 更新共享 key
sudo DSH_API_KEY='sk-新key' ./scripts/deploy-desktop.sh
```

## 5. 模型不存在 / 404 / 404 model not found

**原因**：dsh 默认发 `deepseek-flash`，但 Open WebUI 里没有这个 id。

**处理**：确认 OWUI 的模型 id：
```bash
curl -s https://chat.tri.local/api/models -H "Authorization: Bearer <key>" | \
  python3 -c 'import sys,json;print([m["id"] for m in json.load(sys.stdin)["data"]])'
```
期望包含 `deepseek-flash`、`deepseek-v4-pro`。若不同，在 OWUI 里创建同名模型，或在 dsh 的 profile patch 里改默认模型。

## 6. Web UI 能打开但对话报错

按顺序检查：

1. `dsh --profile headless "回复 ok"` 是否能通（不经过浏览器，直接验证模型链路）；
2. 若 headless 正常、Web 不正常：看启动器是否被 `--no-open`/端口问题影响，重启 `dsh`；
3. 若 headless 也失败：按第 2、3、4 条排查 shim / CA / key。

## 7. 浏览器没有自动打开

- 确认是在桌面终端里运行（有 `DISPLAY` 或 `WAYLAND_DISPLAY`）；
- 手工打开终端里打印的带 token URL；
- 或显式启动：`dsh web --port 18080` 后手动打开 `http://127.0.0.1:18080/?token=...`。

## 8. `dsh plugin` 报 `pnpm was not found`

- 确认通过 `/usr/local/bin/dsh`（启动器）调用，启动器会把 `/eda/apps/deepseek/bin` 放入 PATH；
- 插件安装仍需访问 npm/内网镜像；离线环境请用本地 tgz：
  ```bash
  dsh plugin --profile web add /path/plugin.tgz
  ```

## 9. 只读文件系统 / 无法写入 `/eda/apps`

部分节点 `/eda/apps` 是 `ro` 挂载。安装、升级、改配置、改 key 都在 **opsnas 107** 上做；桌面节点只读运行。

## 10. 残留进程

启动器在退出时会清理 dsh 子进程和 shim。若有残留：
```bash
pkill -f 'dsh-owui-shim.mjs'
pkill -f '@deepseek-ai/dsh/lib/bin.js'
```

## 11. 其它

- `--host 0.0.0.0` 被 dsh 主动拒绝，属安全设计；不要绕过。
- 端口默认 `--port 0`（系统分配），多人多机不会冲突；需要固定端口时用 `dsh web --port <端口>`。
- 用户数据在 `~/.dsh`，重置用户的 dsh 状态可 `mv ~/.dsh ~/.dsh.bak` 后重新运行。

## 12. 裸 `dsh` 报 `error: --profile <name> is required`

**原因**：用户的 PATH 里先命中了**自己的旧版 dsh**（如 `~/.local/bin/dsh`），它是标准 CLI，而不是共享启动器；标准 CLI 裸跑要求 `--profile`。共享启动器 `/usr/local/bin/dsh` 才会默认 `web --port 0`。

**排查**：
```bash
command -v dsh
type -a dsh
cat ~/.local/bin/dsh      # 看是否指向 ~/.local/share/deepseek-harness
/usr/local/bin/dsh --version   # 共享版本应为 0.2.2-rc.1
```

**处理**（二选一）：
- 把 `~/.local/bin/dsh` 备份改名，让 PATH 落到 `/usr/local/bin/dsh`；
- 或把 `~/.local/bin/dsh` 改成转发共享启动器：
  ```bash
  mv ~/.local/bin/dsh ~/.local/bin/dsh.personal
  printf '#!/bin/sh\nexec /usr/local/bin/dsh "$@"\n' > ~/.local/bin/dsh
  chmod 755 ~/.local/bin/dsh
  ```
  切换前建议备份 `~/.dsh`（旧版本 profile 会在首次启动时迁移）。

## 13. `dsh web` 报 `EADDRINUSE: address already in use 127.0.0.1:3080`

**原因**：同一台桌面 VM 是多人共用，默认端口 3080 已被**其他用户**的 dsh web 占用；个人安装的 `dsh web` 默认用 3080。

**排查**：
```bash
ss -ltnp | grep ':3080'
ps -eo user,pid,lstart,cmd | grep -E 'dsh.*web' | grep -v grep
```

**处理**：
- 用共享启动器 `dsh`（默认 `--port 0` 随机端口，不会冲突）；
- 或自己的 dsh 显式指定端口：`dsh web --port 0` / `dsh web --port <唯一端口>`；
- 不要 kill 别人的 dsh 进程，也不要让多个人共用默认端口。

## 14. 启动失败日志在哪

dsh 启动失败时会在用户 home 写诊断日志：

```
~/.dsh/logs/startup-<时间戳>-<uuid>.log
```

其中包含 `dshVersion`、`nodeVersion`、`profile`、失败插件、错误堆栈（如 `EADDRINUSE`）。个人 npm 安装的安装日志在 `~/.local/share/deepseek-harness/logs/npm-install.log`。

## 15. Web UI 显示“本轮运行失败”，错误 `400` / `INVALID_REQUEST`

**典型表现**：
- dsh 界面：`本轮运行失败`，detail 里是 `error 400`
- 命令行：`dsh: INVALID_REQUEST: DeepSeek Messages request failed (400)`
- Open WebUI 实际返回：`{"detail":"Model not found"}`

**原因**：会话里选中的模型 id 在 Open WebUI 上已下架或不可用。典型例子是 `deepseek-v4-pro`：OWUI 的 `/api/models` 列表里曾存在但调用返回 400，后来被移除；而 dsh 的默认模型目录仍包含它，用户选中就会每轮 400。

**排查**：
```bash
set -a; . /eda/apps/deepseek/etc/dsh.env; set +a
curl -s https://chat.tri.local/api/models -H "Authorization: Bearer $DEEPSEEK_API_KEY" \
  | python3 -c 'import sys,json;print([m["id"] for m in json.load(sys.stdin)["data"]])'

# 逐个模型探测真实可用性（OK / WARN / FAIL）
/eda/apps/deepseek/bin/node --version >/dev/null 2>&1 || true
bash scripts/check-owui-models.sh   # 在仓库目录执行；或 scp 到任意一台机器跑
```

**处理**：
- 用户侧：新建会话，或在模型选择器里切换回 `deepseek-flash`（不要继续用已下架的 id）。
- 管理员侧：
  1. 要么在 Open WebUI 恢复该模型的上游连接/模型 id；
  2. 要么更新共享模型目录 `/eda/apps/deepseek/etc/models.patch.yml`，把不可用模型去掉（启动器会随 `dsh` 自动 `--patch`，所有用户生效）；
  3. 改完用 `scripts/check-owui-models.sh` + `scripts/verify.sh --tool --web` 验证。

> 2026-11-25 已按此方案处理：`deepseek-v4-pro` 从共享模型目录移除，当前统一只暴露 `deepseek-flash`；以后 OWUI 恢复该模型时，把它加回 `models.patch.yml` 即可。

## 16. 2026-12-08 切换到 New API 网关后的排错

**当前架构**：共享配置指向 `https://api.tri.local`，dsh 直连网关的 Anthropic `/v1/messages`，默认模型 `deepseek-flash`；可选 `deepseek-v4-pro`、`qwen-max`、`qwen-plus`、`qwen3.8-flash`、`qwen3.8-max`，不再启动 OWUI shim。

**常见问题**：

- `401` / `403 IP address is not on this token's allowlist`：网关令牌无效或来源 IP 不在白名单。检查 `~/.mm/newapi-dsh`（管理员本机）与网关控制台；令牌 IP 白名单当前为 `172.16.0.0/12`。
- 给 dsh 模型目录加了 Claude/GPT 后报 400：
  - `Function tools with reasoning_effort are not supported for gpt-6.2-sol...`
  - 或 `operation error ... Runtime: InvokeModelWithResponseStream ...`
  - dsh 会发 tools + `reasoning_effort`，网关里只有 DeepSeek 系列兼容；不要把这些模型加进 `/eda/apps/deepseek/etc/models.patch.yml`。
- 想用 Claude 5.5 / GPT-6.2 / Gemini 4：用 Cline、Claude Code 等客户端直连 `https://api.tri.local`（参考 apigateway 项目 `docs/04-接入指南.md`），不要经 dsh。
- 模型目录验证：
  ```bash
  dsh --profile web --dump-config 2>/dev/null | sed -n '/- id: llm-deepseek$/,/- id: llm-deepseek-account/p'
  ```
- 回退到 OWUI + shim：
  ```bash
  sudo cp -a /eda/apps/deepseek/etc/dsh.env.bak-20261208-owui /eda/apps/deepseek/etc/dsh.env
  sudo cp -a /eda/apps/deepseek/etc/models.patch.yml.bak-20261208-flash-only /eda/apps/deepseek/etc/models.patch.yml
  # 下次 dsh 启动自动识别 chat.tri.local 并启用 shim
  ```

## 17. dsh 已启动但桌面没有出现窗口

**现象**：终端里执行 `dsh` 后等待很久没有浏览器窗口；但进程实际已启动：

```bash
ps -ef | grep 'bin.js.*--profile web'
ss -ltnp | grep node        # 可看到 127.0.0.1:<随机端口> LISTEN
```

终端通常已打印 `dsh web: http://127.0.0.1:<port>/?token=...`。

**原因**：dsh Web 服务已就绪，只是“自动打开默认浏览器”没有成功或很慢。常见于新 VM / XRDP 会话中 Firefox 首次启动需要初始化 profile，`xdg-open` 可能卡住或静默失败。

**处理**：

1. 复制终端里打印的完整 URL（含 `?token=`）到 Firefox 地址栏打开；
2. 或先 `dsh --no-open`，再手动打开打印出的 URL；
3. 确认图形会话环境变量存在（在桌面终端里执行）：
   ```bash
   echo "$DISPLAY / $XAUTHORITY / $DBUS_SESSION_BUS_ADDRESS"
   ```
4. 首次可先手动启动一次 Firefox，确认 `xdg-open https://example.com` 能开窗；初始化完成后再启动 dsh；
5. 避免重复执行 `dsh`：先确认没有残留进程和端口，必要时结束旧进程再启动。
