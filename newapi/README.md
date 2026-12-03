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
| 上游 | DeepSeek（已启用）｜阿里云百炼（已配置，**禁用中**：上游额度+定价待处理） |
| 备份 | 每日 02:30 → `/var/backups/tri-newapi`，保留 14 天 |
| 巡检 | 每 5 分钟 `/api/status` → `/var/log/tri-newapi-health.log` |

## 当前状态（2026-12-03）

| 能力 | 状态 |
|---|---|
| 站点 HTTPS / nginx / 证书 | ✅ 上线 |
| DeepSeek 渠道 + 渠道测试 | ✅ 通过（0.8s） |
| 令牌鉴权 / 模型白名单 / IP 白名单 / 流式 SSE | ✅ 通过 |
| 备份与恢复演练、开机自启、健康巡检 | ✅ 通过 |
| Keycloak OIDC 单点登录 | ✅ 已启用；2026-12-03 以域账号 `linyiyao` 完成登录链路实测，自动建号（普通用户/default） |
| 阿里云百炼渠道 | ⏳ **禁用**：工作区“仅免费额度”已用尽；且新模型价格未配置 |
| 海外模型（Claude/ChatGPT） | ⏳ 二期（122 出口不通） |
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

1. **百炼**：阿里云工作区“仅用免费额度”已耗尽，需充值或关闭该模式；同时为 qwen3.8-* 等新模型配置价格后再启用渠道。

## 后续计划（非阻塞）

- 二期：Claude/ChatGPT 渠道（需 253→ECS 出口 + 对应 Key）
- 三期：Open WebUI 切换到网关（建 `openwebui-prod` 令牌 → 改连接 → 移除内置 Key）

> OIDC client `newapi` 由 Keycloak Admin REST 创建于 2026-12-03（未走 101 的 `configure.py`）。
> 若后续有人执行 `deploy.sh provision`，该 client 不受影响；建议把它补进 `configure.py` 的 specs 以保持幂等。
