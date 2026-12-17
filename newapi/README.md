# New API 内部 AI 网关（api.tri.local）

自部署的 AI 网关：上游模型 Key 只存在网关一处，员工与应用使用网关签发的令牌访问，
统一做鉴权、模型白名单、配额、用量与审计。

| 项 | 值 |
|---|---|
| 访问地址 | **https://api.tri.local**（仅内网） |
| 部署主机 | `trivm122.tri.local`（172.16.50.122） |
| 技术栈 | New API `v1.0.0-rc.52`（AGPLv3）+ PostgreSQL 16，root podman-compose |
| 反代 | 宿主机 nginx，`*.tri.local` 通配证书 |
| 目录 | `/opt/tri-newapi`（`.env` 600） |
| 数据 | 卷 `tri-newapi-data`、`tri-newapi-pgdata` |
| 登录 | root 口令（应急）；Keycloak OIDC ✅ 已启用（`sso.tri.local`） |
| 上游 | DeepSeek（deepseek-flash / deepseek-v4-pro）｜阿里云百炼（qwen3.8-flash/max、qwen-plus、qwen-max）｜ChatGPT Codex 订阅（渠道 6，12 个 gpt-6.x/5.x，**仅 `test` 组，测试用**）｜NeoRouter（GPT 2 / Claude 2，vip/svip/more，待充值） |
| 备份 | 每日 02:30 → `/var/backups/tri-newapi`，保留 14 天 |
| 巡检 | 每 5 分钟 `/api/status` → `/var/log/tri-newapi-health.log` |
| 代码镜像 | https://git.tri.local/it/apigateway.git（`workspace/sync-apigateway.sh` 单向同步） |
| 门户入口 | 已加入 `portal.tri.local`「AI 助手」分类，卡片名「AI 网关（API Key 管理）」 |
| AD 用户/群组 | `deploy/scripts/ad-users.py` 检索 AD 用户/组；`ad-sync-group.py` 按 AD 组同步网关分组（systemd timer 每 15 分钟）；`vip` 组当前 = linyiyao、wangxinyao |
| 客户端证书 | 三端脚本：`https://api.tri.local/install-ca-{macos.sh,linux.sh,windows.ps1}`；CA：`https://api.tri.local/tri-ca.crt` |

## 当前状态（2026-12-03）

| 能力 | 状态 |
|---|---|
| 站点 HTTPS / nginx / 证书 | ✅ 上线 |
| DeepSeek 渠道 + 渠道测试 | ✅ V4 模型 deepseek-flash / deepseek-v4-pro，测试 0.385s |
| 令牌鉴权 / 模型白名单 / IP 白名单 / 流式 SSE | ✅ 通过 |
| 备份与恢复演练、开机自启、健康巡检 | ✅ 通过 |
| 用户自助建令牌（Open WebUI 式） | ✅ 域账号登录后自建令牌并调通 deepseek/qwen（测试令牌已删） |
| 分组访问控制 | ✅ `default` 4 个；`vip`/`svip` 12 个（6 国内 + 2 搜索 + 2 NeoRouter GPT + 2 Claude）；`more` 4 个（2 NeoRouter GPT + 2 Claude）；`test` 12 个 Codex（仅测试，用户组无权访问） |
| 聊天 / 游乐场 | ✅ 已关闭（侧边栏隐藏；`/chat`、`/chat2link`、`/playground` 直接访问返回 404） |
| 首页跳转 | ✅ `/` 不再展示营销页：未登录 302 → `/sign-in`，已登录 302 → `/dashboard/overview` |
| 登录页 | ✅ 只保留「统一身份」登录，隐藏注册与账号密码表单；管理员入口 `/sign-in?admin=1` |
| 内部不限额 | ✅ `QuotaForNewUser` 与现有用户额度=9×10¹²（≈$1800 万），用量照常记账 |
| Keycloak OIDC 单点登录 | ✅ 已启用；2026-12-03 以域账号 `linyiyao` 完成登录链路实测，自动建号（普通用户/default） |
| 阿里云百炼渠道 | ✅ 渠道测试 0.797s；qwen3.8-flash/max、qwen-plus、qwen-max 已定价并跑通（按量付费已生效） |
| 供应商管理 | ✅ 4 家：DeepSeek（2）、阿里云百炼（4）、ChatGPT（12）、Claude（2）；模型库共 22 条（含 DeepSeek 搜索 2 条） |
| Codex 订阅渠道 | ⏸ 渠道 6 `ChatGPT Subscription (Codex)`：经 `172.16.10.253:3128` 出海，12 个 Codex 模型；**2026-12-17 起只挂 `test` 组（测试用），不给普通用户**；已开启请求体透传 |
| NeoRouter 渠道 | ✅ 渠道 9 GPT（`gpt-6.2-sol` / `gpt-6.2-astra`）、渠道 10 Claude（`claude-opus-5-5` / `claude-sonnet-5-5`），直连 254（Key 绑定出口 61.152.165.166），仅 `vip`/`svip`；**账户余额不足，需充值后可用** |
| 海外模型（Claude/ChatGPT/Gemini） | ✅ Codex 订阅（12 个 GPT）+ NeoRouter（GPT 2 / Claude 2）恢复提供；Gemini 暂无 |
| dsh 共享部署切网关 | ✅ 2026-12-08 共享 dsh 切到 `api.tri.local`，默认 `deepseek-flash`；可选 DeepSeek + Qwen 共 6 个模型；headless/工具/Web 验证通过 |
| dsh 网页搜索 | ✅ 2026-12-17 增配 `deepseek-search`/`deepseek-fetch` 模型与 dsh Search/Fetch API 配置；个人 Key 可同时用于对话与搜索 |
| Open WebUI 切换网关 | ⏳ 三期 |

## 目录

```
newapi/
├── docs/
│   ├── 01-架构与部署.md
│   ├── 02-运维手册.md
│   ├── 03-用户与令牌管理.md
│   ├── 04-接入指南.md
│   └── 05-验收清单.md
├── deploy/
│   ├── compose.yaml
│   ├── env.example
│   ├── Dockerfile                  # 官方镜像 + 企业根 CA
│   ├── nginx-api.tri.local.conf
│   ├── deploy.sh
│   └── scripts/{ensure_oidc_client.py, enable_oidc.py, verify.sh}
└── certs/tri.local_ca.crt          # 仅公开根证书
```

## 快速运维

```bash
# 在 172.16.50.122 上（root）
cd /opt/tri-newapi
bash deploy/deploy.sh status       # 容器 + 本机接口 + 站点
bash deploy/deploy.sh logs         # 实时日志
bash deploy/deploy.sh backup       # 立即备份
bash deploy/deploy.sh restore <dump>   # 恢复演练（不影响线上）
systemctl restart tri-newapi       # 重启
```

## 安全约定

- 上游 Key、数据库口令、`SESSION_SECRET` 只在 `/opt/tri-newapi/deploy/.env`（600）与网关数据库内；
  root 应急口令在 `~/.mm/newapi`（600）。仓库与文档不含任何明文凭据。
- 关闭密码注册；OIDC 登录自动建号；管理员手工授权。
- 令牌必须设置模型白名单、IP 白名单、额度、有效期（见 `docs/03`）。
- 不把站点暴露到公网，不开放非域用户注册，不做在线支付。

## 已知阻塞项（需用户处理）

- 百炼已按量付费：qwen-plus/qwen-max 的「免费额度用完即停」已关闭；如要再接 qwen3.7/qwen3.6 等，先同样关闭对应模型的开关再追加。

## 后续计划（非阻塞）

- 三期：Open WebUI 切换到网关（建 `openwebui-prod` 令牌 → 改连接 → 移除内置 Key）
- 海外模型已随 UCloud 供应移除下线；如后续需要，需重新评估供应商与出口方式

> OIDC client `newapi` 由 Keycloak Admin REST 创建于 2026-12-03（未走 101 的 `configure.py`）。
> 若后续有人执行 `deploy.sh provision`，该 client 不受影响；建议把它补进 `configure.py` 的 specs 以保持幂等。
