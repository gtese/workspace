# 配置说明

| 文件 | 用途 |
|---|---|
| `dsh.env.example` | 共享配置模板。真实文件部署在 `/eda/apps/deepseek/etc/dsh.env`（644），**不要提交真实 key** |
| `dsh.env.deployed.sanitized` | 线上共享配置脱敏样例（API Key 为占位符，不可直接使用） |
| `pki/tri-enterprise-root.pem` | 公司内部根证书（公开证书），用于 Node 访问 `*.tri.local` |

真实配置结构：

```sh
export DEEPSEEK_BASE_URL=https://api.tri.local
export DEEPSEEK_API_KEY=sk-<共享的 New API 网关令牌>
```

用户可在 `~/.config/dsh/env` 用同样格式覆盖（600 权限）。

> 2026-12-08 起默认走 New API 网关；回退到 OWUI 时把 `DEEPSEEK_BASE_URL` 改回 `https://chat.tri.local/api`，启动器会自动启用 shim。
