# ai-model-access — 131-133 三模型接入评估

2026-12-07 评估：服务器上使用 GPT / Gemini / Claude 的两种现状方案（服务器 10808 出口代理、Mac 登录 + 免密 SSH）安全性对比，以及服务器直连三家模型的可行性。

## 结论

| 方案 | 定位 | 结论 |
|---|---|---|
| A. 服务器 10808 反向代理 | 132 上 root 容器 gost，127.0.0.1:10808，无鉴权 | **停用/替换**：共享主机匿名出境通道，无审计、出口为个人境外 VPS |
| B. Mac 登录 + 免密 SSH | AI 助手在 Mac，SSH 到 131-133 / root@150 | **临时可用，必须加固**：免口令 key、明文 root 口令、AI 可读全量凭据 |
| C. 内网网关 `api.tri.local` | 服务器 → New API → AstraFlow → 模型 | **推荐**：令牌 + 模型/IP 白名单 + 配额 + 审计；Claude Code/DSH 已验收 |

服务器“直连官方 API”不可行（131/133 仅放行国内 AI 域名；132 仅 Anthropic 可达且 403），也不建议为此开洞；但“直接使用三模型”可行——AstraFlow 已实测 GPT-6.2 / Gemini-4 / Claude-5.5。

## 目录

```
docs/2026-12-07-131-133-三模型访问安全性对比与直连可行性.md   主报告（结论/实测/对比/风险/实施方案）
scripts/check-access.sh                                      只读复核脚本（从 Mac 执行）
deploy/gateway-env.example.sh                                网关客户端环境变量模板（不含令牌）
deploy/dsh-models.patch.yml.example                          DSH 三模型 provider 配置示例
```

## 快速复核

```bash
bash scripts/check-access.sh
```

## 关键待办（需管理员）

1. 重置 New API root 应急口令，或直接在控制台为 131/132/133 各签发一把 `svip` 令牌（模型/IP 白名单）。
2. 迁移 132 上 Codex/Antigravity 使用者后，下线 10808 容器。
3. 轮换 150 root 口令、删除明文 askpass 脚本、给 Mac 私钥加口令并收回 root 直登。
4. 恢复 132 firewalld。

> 仓库内不含任何口令、令牌或私钥；所有敏感信息按规范存放在 `~/.mm`（0600）。
