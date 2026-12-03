# 10 · 部署与运维手册（xunzhu / edu-tutor）

> 适用版本：v1（2026-11-30），对应 `deploy/docker-compose.yml` 六服务编排。
> 目标机：`172.16.50.166`（Ubuntu 24.04，Docker 29 + Compose v5.8）。
> 生产根目录：`/opt/edu-tutor`；对外唯一端口：`52066`。
> 本文所有凭据均为占位符，真实值只存在于目标机 `.env`（600）与 `.backup_pass`（600）。

## 1. 拓扑与资源

```
飞书客户端 / 浏览器
   │ HTTPS  https://edu.v2txt.cn:52066（严格 TLS）
   ▼
edu-nginx（nginx:1.27-alpine，0.0.0.0:52066）
   ├─ /            → edu-web:80（Vite dist，hash 路由 + try_files 回退）
   ├─ /api/        → edu-api:8000（FastAPI，2 workers，SSE）
   └─ /healthz     → nginx 自身 200
edu-net（独立 bridge 172.19.0.0/16，与现有 v2txt 栈零共享）
   ├─ edu-postgres  pgvector/pgvector:pg16   127.0.0.1:5433
   ├─ edu-redis     redis:7-alpine           127.0.0.1:6380
   ├─ edu-api       edu-tutor-api:local      127.0.0.1:8001
   ├─ edu-parse-worker（同一镜像，RQ parse 队列，并发 1，无端口）
   └─ edu-web       nginx:1.27-alpine        仅内网 80
```

| 服务 | 容器名 | 内存上限 | 持久化/挂载 | 说明 |
|---|---|---|---|---|
| PostgreSQL | `edu-postgres` | 1536m | `./data/pg` | `shared_buffers=384MB`、`work_mem=16MB`、`maintenance_work_mem=256MB`、`shm_size 256mb` |
| Redis | `edu-redis` | 256m | `./data/redis` | `maxmemory 192mb` + `noeviction`（队列键绝不淘汰）+ AOF |
| nginx | `edu-nginx` | 128m | `./nginx/conf.d`、`./certs`、`./logs/nginx`、`./data/certbot` | TLS 终结、限流、SSE 反代 |
| web | `edu-web` | 128m | 无 | 静态 dist，内网 80 |
| api | `edu-api` | 1024m | `./data/files`、`./scripts` | FastAPI，2 workers |
| 解析 worker | `edu-parse-worker` | 3072m | `./data/files` | `python -m app.workers.worker parse`，并发 1 |
| （可选）realtime worker | — | — | — | 暂不启用；`/api/exercises/{id}/analyze` 当前由 API 内联 SSE |

日志统一 `json-file`，`max-size=20m`、`max-file=3`；所有服务 `restart: unless-stopped`。
Redis 使用 `noeviction` 的原因：RQ 的队列与 job 数据都在 Redis，淘汰键会静默丢任务；内存打满时应报错并告警，而不是丢数据。

## 2. 目录与文件

```text
/opt/edu-tutor/
├── docker-compose.yml          # 来自 deploy/docker-compose.yml
├── .env                        # 600，真实配置，不入库
├── .backup_pass                # 600，备份加密口令，不入库
├── backend/                    # 源码 + backend/Dockerfile
├── web/                        # 源码 + web/Dockerfile（node_modules 不需上传）
├── scripts/                    # deploy/backup/restore/smoke/preflight/retention/validate/notify
├── nginx/conf.d/edu.conf       # 来自 deploy/nginx-edu.conf
├── certs/                      # fullchain.pem / privkey.pem（600 私钥）
├── data/
│   ├── pg/                     # PostgreSQL 数据
│   ├── redis/                  # AOF/RDB
│   ├── files/                  # 教材/作业图片/音频，属主 10001:10001
│   └── certbot/                # ACME 预留
├── logs/nginx/
└── backups/YYYYMMDD/           # 加密备份，默认保留 14 天
```

### 2.1 代码同步（在仓库根执行）

```bash
DEPLOY_USER='<DEPLOY_USER>'          # 具备 /opt/edu-tutor 写权限的账号
HOST=172.16.50.166

ssh "$DEPLOY_USER@$HOST" 'mkdir -p /opt/edu-tutor/{backend,web,scripts,nginx/conf.d,certs,data/{pg,redis,files,certbot},logs/nginx,backups}'
rsync -a --delete --exclude '.venv' --exclude '__pycache__' --exclude 'data' --exclude '.env' \
  backend/ "$DEPLOY_USER@$HOST:/opt/edu-tutor/backend/"
rsync -a --delete --exclude 'node_modules' --exclude 'dist' \
  web/ "$DEPLOY_USER@$HOST:/opt/edu-tutor/web/"
rsync -a --delete scripts/ "$DEPLOY_USER@$HOST:/opt/edu-tutor/scripts/"
scp deploy/docker-compose.yml "$DEPLOY_USER@$HOST:/opt/edu-tutor/docker-compose.yml"
scp deploy/nginx-edu.conf "$DEPLOY_USER@$HOST:/opt/edu-tutor/nginx/conf.d/edu.conf"
scp deploy/.env.example "$DEPLOY_USER@$HOST:/opt/edu-tutor/.env.example"
```

`docker-compose.yml` 中的 `build: ./backend`、`./web` 以**项目根**（`/opt/edu-tutor`）为基准；
在仓库内做静态检查时用 `--project-directory .`，不要直接 `docker compose -f deploy/... up`。

## 3. 首次部署

### 3.1 生成 `.env` 与备份口令

```bash
cd /opt/edu-tutor
install -m 600 .env.example .env
vi .env                                        # 替换全部 __CHANGE_ME__
chmod 600 .env

( umask 077; openssl rand -base64 32 > .backup_pass )
chmod 600 .backup_pass
```

要点：

- 数据库/Redis 密码建议 `openssl rand -hex 24`，同时同步到 `*_PASSWORD` 与 `*_URL` 两处；
- `APP_SECRET_KEY` 是唯一主密钥，JWT/邀请码/文件签名三把子密钥由 HMAC-SHA256 派生，**不要**再设 `JWT_SECRET` 等变量；
- 生产必须 `AI_MOCK=0`、`DEV_AUTH=0`；
- `.backup_pass` 不要与备份放在同一块磁盘上；建议同时存入密码管理器/离线保管，丢失后加密备份无法恢复。

### 3.2 证书

证书由 certbot DNS-01 签发，deploy hook 会拷贝到 `/opt/edu-tutor/certs/`。首次确认：

```bash
ls -l /opt/edu-tutor/certs/fullchain.pem /opt/edu-tutor/certs/privkey.pem
openssl x509 -in /opt/edu-tutor/certs/fullchain.pem -noout -subject -enddate
```

若 `certs/` 为空，先按 `docs/05-deployment-log-2026-11-27.md` §3 执行 certbot，再继续。

### 3.3 上线

先做一次不依赖 Docker 的静态校验（compose 结构/端口/凭据、nginx 指令、Dockerfile、.env 占位）：

```bash
bash scripts/validate_static.sh
```

然后：

```bash
cd /opt/edu-tutor
scripts/preflight.sh          # 首次部署时容器/备份的 WARN 可接受
scripts/deploy.sh             # 拉镜像（docker.1ms.run 中转+tag）→ build → up → 等 healthy → 本机 HTTPS 自检
scripts/smoke.sh              # PASS/FAIL
```

`deploy.sh` 做这些事：

1. 校验 `.env` 存在、600、无 `__CHANGE_ME__`，且 `AI_MOCK=0`、`DEV_AUTH=0`；
2. `docker compose config --quiet`；
3. 经 `docker.1ms.run` 拉 `python:3.12-slim`、`node:22-alpine`、`nginx:1.27-alpine`、`redis:7-alpine`、`pgvector/pgvector:pg16` 并打标准短名；
4. 保留上一版应用镜像为 `edu-tutor-api:previous` / `edu-tutor-web:previous`；
5. `docker compose build edu-api edu-web` + `up -d --remove-orphans`；
6. 等待 postgres/redis/api/web/nginx healthy，worker running；
7. 本机 `curl --resolve ... /healthz` 与 `/api/health`（要求 `status=ok`）。

### 3.4 首次部署后人工步骤

- 飞书开放平台创建**企业自建应用**，回填 `FEISHU_APP_ID` / `FEISHU_APP_SECRET`，重定向 URL 配 `https://edu.v2txt.cn:52066/api/auth/feishu/callback`；
- 开放平台权限：`contact:user.base:readonly`、`contact:user.employee_id:readonly`，需要通知再加 `im:message:send_as_bot`；
- 首个管理员（三选一）：
  - 已知 open_id：`docker exec edu-api python -m app.seed --admin <open_id>`；
  - 不知道 open_id：先在飞书中打开应用完成一次登录，再执行
    `docker exec edu-api python -m app.seed --promote-latest`（把最近登录账号提升为管理员）；
  - 查看账号：`docker exec edu-api python -m app.seed --list-users`（open_id 已脱敏）；
  - 本地管理员账号（用户名+密码，前端「管理员账号登录」）：
    `printf '%s\n' "<PASSWORD>" | docker exec -i edu-api python -m app.seed --create-admin admin`
    （密码从 stdin 读，不进 argv/日志；重置用 `--reset-password admin`）。
- 华为防火墙放行 `WAN → <PUBLIC_IP>:52066`，用 4G 网络实测（内网访问公网 IP 可能 NAT 回环不通）；
- 确认 ICP 备案覆盖 `edu.v2txt.cn`；
- 确认现有 `v2txt` 栈（8080）未受影响。

## 4. 升级

```bash
cd /opt/edu-tutor
scripts/preflight.sh
scripts/backup.sh             # 升级前必须有一次成功备份
# 同步新代码 + compose/nginx 配置（见 §2.1）
scripts/deploy.sh
scripts/smoke.sh
```

升级后抽查：登录、教材列表、上传 1 页 PDF、SSE 问答、作业图片上传/分析。`deploy.sh` 已保留上一版镜像，异常时按 §5 回滚。
数据库结构由应用启动时的 `init_db()` 幂等创建（`create_all` + pgvector 扩展/HNSW 索引）；涉及破坏性变更时必须先备份并走人工评审。

## 5. 回滚

### 5.1 应用回滚（镜像级）

```bash
cd /opt/edu-tutor
docker tag edu-tutor-api:previous edu-tutor-api:local
docker tag edu-tutor-web:previous edu-tutor-web:local
docker compose up -d --no-build --force-recreate edu-api edu-parse-worker edu-web
scripts/smoke.sh
```

### 5.2 配置回滚

```bash
# 从仓库重新 scp 上一版 compose / nginx 配置
docker compose config --quiet
docker exec edu-nginx nginx -t && docker exec edu-nginx nginx -s reload
```

### 5.3 数据回滚

只有数据库/文件被破坏且应用回滚无法恢复时执行；需二次确认，详见 §6.3。
**注意**：数据回滚会覆盖当前数据，执行前先把当前 `data/files` 与数据库再备份一次。

## 6. 备份与恢复

### 6.1 备份内容

`scripts/backup.sh` 每日生成：

- `db-<ts>.sql.gz.enc`：`pg_dump --clean --if-exists` → gzip → `openssl enc -aes-256-cbc -pbkdf2`；
- `files-<ts>.tar.gz.enc`：`data/files` tar.gz → 同一口令加密；
- `SHA256SUMS`、`backups/latest` 符号链接；
- 默认保留 14 天，目录 `700`。

```bash
cd /opt/edu-tutor
scripts/backup.sh
ls -lh backups/latest/
```

### 6.2 cron 建议

```cron
# 每天 02:30 备份
30 2 * * * cd /opt/edu-tutor && ./scripts/backup.sh >> logs/backup.log 2>&1
# 每天 03:17 清理过期作业图/音频（先 --dry-run 观察一周）
17 3 * * * cd /opt/edu-tutor && docker compose exec -T edu-api python /app/scripts/retention_cleanup.py >> logs/retention.log 2>&1
```

保留期由 `.env` 的 `RETENTION_IMAGE_DAYS`（默认 30）与 `RETENTION_AUDIO_DAYS`（默认 180）控制；
`retention_cleanup.py` 只处理 `STORAGE_BACKEND=local`，删除失败的文件会保留 key 以便下次重试，退出码非 0 可用于告警。

### 6.3 恢复

```bash
cd /opt/edu-tutor
scripts/restore.sh                     # 默认 backups/latest
# 或指定目录：scripts/restore.sh backups/20261130
```

脚本会要求两次确认（`yes` + `RESTORE`），先校验 SHA256，再停 `edu-api`/`edu-parse-worker`，
以单事务恢复 PostgreSQL，替换 `data/files` 并把旧目录保留为 `data/files.pre-restore.<ts>`，
最后重启 API 并等待 healthy。恢复后：

```bash
scripts/smoke.sh
docker compose logs --tail=100 edu-api
```

若文件属主异常（API 无写权限）：`chown -R 10001:10001 /opt/edu-tutor/data/files`。

## 7. 证书续期

- 续期方式：certbot systemd timer + Cloudflare DNS-01（无需入向 80/443）；
- 部署钩子：`/etc/letsencrypt/renewal-hooks/deploy/edu-tutor.sh` 拷贝证书到 `/opt/edu-tutor/certs/` 并 reload nginx；
- 检查：`systemctl list-timers | grep certbot`、`certbot certificates`、`scripts/preflight.sh`；
- 演练：`certbot renew --dry-run`；
- 手动续期后：

```bash
install -m 644 /etc/letsencrypt/live/edu.v2txt.cn/fullchain.pem /opt/edu-tutor/certs/
install -m 600 /etc/letsencrypt/live/edu.v2txt.cn/privkey.pem  /opt/edu-tutor/certs/
docker exec edu-nginx nginx -t && docker exec edu-nginx nginx -s reload
```

证书剩余不足 14 天时 `preflight.sh` 会 FAIL，应优先处理。

## 8. 日志

```bash
cd /opt/edu-tutor
docker compose ps
docker compose logs -f --tail=100 edu-api
docker compose logs --tail=200 edu-parse-worker
docker compose logs --tail=200 edu-nginx
tail -f logs/nginx/edu-access.log logs/nginx/edu-error.log
```

- 应用日志写 stdout，由 Docker `json-file` 轮转（20m × 3）；
- nginx 访问/错误日志挂载到 `./logs/nginx`；
- API 响应带 `x-request-id`，排查时用它串联 nginx access log 与 API 日志；
- 日志中不得输出 `.env`、Token、密码；发现即按安全事件处理。

## 9. 监控与告警

### 9.1 最小监控（cron + 飞书 webhook）

飞书机器人 webhook 是凭据，放 `/opt/edu-tutor/.feishu_webhook`（600），**不要**写进 crontab 或仓库。
仓库已提供 `scripts/notify.sh`（从该文件读取 webhook，调用飞书 text 消息接口）。手工验证 webhook 时用占位符：

```bash
WEBHOOK_FILE=/opt/edu-tutor/.feishu_webhook
[ -s "$WEBHOOK_FILE" ] || { echo "缺少 webhook 文件"; exit 1; }
curl -fsS -X POST "$(cat "$WEBHOOK_FILE")" \
  -H 'Content-Type: application/json' \
  -d '{"msg_type":"text","content":{"text":"edu-tutor test alert"}}'
```

`__CHANGE_ME__` 只是占位，真实 token 由运维注入；webhook 泄露后立即在飞书群机器人设置中重置。

```cron
# 每 5 分钟冒烟；失败告警
*/5 * * * * cd /opt/edu-tutor && ./scripts/smoke.sh >> logs/smoke.log 2>&1 || ./scripts/notify.sh "[edu-tutor] smoke FAIL $(date '+%F %T')"
# 每天 08:00 预检；有 FAIL 告警
0 8 * * * cd /opt/edu-tutor && ./scripts/preflight.sh >> logs/preflight.log 2>&1 || ./scripts/notify.sh "[edu-tutor] preflight FAIL $(date '+%F %T')"
```

### 9.2 建议观察指标

- 容器健康：`docker compose ps`，重点 `edu-api` health、`edu-parse-worker` running；
- 磁盘：`df -h /`（教材/照片增长）、`du -sh data/* backups`；
- 内存：`free -h`，Redis `INFO memory` 的 `used_memory` 与 `maxmemory`；
- 队列：RQ 队列长度（`redis-cli -a "$REDIS_PASSWORD" LLEN rq:queue:parse`，注意不要在终端回显口令）；
- 成本：`/api/admin/usage?days=30`（管理员）、`DAILY_BUDGET_CNY` 硬闸；
- 错误：nginx 5xx、API 日志 `ERROR`、SSE 中断。

## 10. 常见故障

### 10.1 镜像拉取失败（Docker Hub 403 / 超时）

内网只能走 `docker.1ms.run` 中转，且部分仓库无缓存。处理：

```bash
docker pull docker.1ms.run/library/nginx:1.27-alpine
docker tag  docker.1ms.run/library/nginx:1.27-alpine nginx:1.27-alpine
```

- 先确认 `docker.1ms.run` 可达、镜像 tag 存在；`NAME_UNKNOWN` 表示上游无缓存；
- 基础镜像已本地存在时可 `SKIP_PULL=1 scripts/deploy.sh`；
- 不要把 compose 里的镜像名改成中转地址，否则 `docker tag` 约定失效、离线不可复现。

### 10.2 502 Bad Gateway

```bash
docker compose ps
docker compose logs --tail=100 edu-api
curl -sS http://127.0.0.1:8001/api/health
docker exec edu-nginx wget -qO- http://edu-api:8000/api/health
```

常见原因：API 未启动/崩溃、`.env` 变量缺失、数据库/Redis 未 healthy、`edu-api` 与 `edu-nginx` 不在同一 `edu-net`。
修复后 `docker compose up -d --force-recreate edu-api edu-nginx`。

### 10.3 SSE 不流式（一次性返回或中途断开）

```bash
curl -N -H 'Authorization: Bearer <token>' \
  https://edu.v2txt.cn:52066/api/exercises/<id>/analyze
```

必须满足：

- nginx `/api/` 有 `proxy_buffering off;`、`proxy_request_buffering off;`，响应头 `X-Accel-Buffering: no`；
- `proxy_http_version 1.1` 且 `Connection ""`；
- `proxy_read_timeout 300s` 足够覆盖长回答；
- `gzip_types` 不包含 `text/event-stream`；
- 不走 Cloudflare 代理（当前 DNS 为灰云直连）；若未来开橙云，需确认其不缓冲 SSE。

浏览器侧用 `fetch + ReadableStream`，不要用 `EventSource`（需要 POST + Authorization）。

### 10.4 pgvector 扩展缺失 / 向量检索报错

```bash
docker exec -u postgres edu-postgres psql -d edu_tutor -c '\dx'
docker exec -u postgres edu-postgres psql -d edu_tutor -c 'CREATE EXTENSION IF NOT EXISTS vector;'
docker compose logs --tail=100 edu-api | grep -i vector
```

- 必须使用 `pgvector/pgvector:pg16` 镜像，普通 `postgres:16` 不含扩展；
- 应用启动 `init_db()` 会尝试 `CREATE EXTENSION` 与 HNSW 索引，但数据库用户需有权限（`POSTGRES_USER` 默认为超级用户，满足）；
- 扩展存在但索引缺失时，重建索引后观察检索耗时。

### 10.5 上传 413 / 504

- nginx `client_max_body_size 1024m`（单册上限 1GB），前端分片 8MB、增量 SHA-256；
- `proxy_request_buffering off` 避免大文件先落 nginx 临时盘再转发；
- `proxy_read_timeout 300s`；解析任务应走 RQ，不在请求内同步跑整册；
- 检查磁盘余量：`df -h /`。

### 10.5.1 前端报「计算文件校验值失败」

- 大文件 SHA-256 使用 `hash-wasm`（WASM，快）并带 `@noble/hashes` 纯 JS 回退；
- nginx CSP 必须包含 `'wasm-unsafe-eval'`（已在 `deploy/nginx-edu.conf` 配置），否则 WASM 被拦截；
- 若两者都失败，检查浏览器是否禁用脚本/WASM、或构建产物 `assets/index.esm-*.js` 是否 404。

### 10.6 Redis 内存打满 / 队列异常

`noeviction` 下写满会返回 OOM 错误，而不是淘汰队列。排查：

```bash
docker exec edu-redis redis-cli -a "$REDIS_PASSWORD" --no-auth-warning INFO memory
docker exec edu-redis redis-cli -a "$REDIS_PASSWORD" --no-auth-warning LLEN rq:queue:parse
```

处理：清理失败/重复任务、扩容 `mem_limit` 与 `maxmemory`，或降低解析并发；**禁止**改回 `allkeys-lru`（会静默丢任务）。

### 10.7 容器 unhealthy / 恢复后 API 无写权限

- `docker inspect -f '{{.State.Health.Status}}' edu-api`；看 `docker compose logs`；
- 备份恢复后 `data/files` 属主可能变为 root：`chown -R 10001:10001 /opt/edu-tutor/data/files`；
- `edu-parse-worker` 反复重启时先看日志：若提示 `No module named app.workers.worker`，说明后端尚未提供 worker 入口（`python -m app.workers.worker parse`），需后端补齐后再上线。

### 10.8 证书过期 / 52066 不可达

- `scripts/preflight.sh` 看证书到期与端口监听；
- 外部不可达但本机 `curl --resolve` 正常：多为防火墙未放行 52066 或 NAT 回环限制，用 4G 实测；
- `ss -lntp | grep 52066` 确认只有 `edu-nginx` 监听。

### 10.8.1 飞书免登不可用 / 登录页提示未配置 appId

1. 前端通过 `GET /api/public/config` 运行时读取 `FEISHU_APP_ID`，无需重新构建；
   先在服务器验证：`curl -s https://edu.v2txt.cn:52066/api/public/config`。
2. 返回为空 → 检查服务器 `.env` 的 `FEISHU_APP_ID` / `FEISHU_APP_SECRET` 并重启 `edu-api`。
3. H5 JS-SDK 地址：当前使用 `https://lf-scm-cn.feishucdn.com/lark/op/h5-js-sdk-1.5.48.js`
   （旧地址 `.../goofy/lark/op/h5-js-sdk-1.5.4.js` 已 404，会表现为「SDK 加载超时」）；
   SDK 加载/授权失败时前端会自动跳转 `/api/auth/feishu/login` 走 OAuth 回跳（每会话一次）。
4. 返回正常但飞书内仍失败 → 检查开放平台「网页应用」主页地址、重定向 URL
   `https://edu.v2txt.cn:52066/api/auth/feishu/callback`、权限（contact:user.base:readonly）；
   浏览器控制台看 SDK 是否被 CSP 拦截（script-src 已放行 `*.bytegoofy.com`）。
5. 任何情况下都可用「管理员账号登录」（`POST /api/auth/password`）作为兜底。

### 10.8.2 讲解生成失败：Expecting ',' delimiter / JSON 格式异常

原因：模型把 LaTeX 的 `\frac`、`\left` 直接写进 JSON 字符串（未转义），
或输出被 max_tokens 截断，导致 `json.loads` 报错。

已处理：
- 解析前对常见 LaTeX 命令做转义保护（`\frac` → `\\frac`），正常换行 `\n` 不受影响；
- 失败后用内置修复器补齐括号/非法转义（不引入额外依赖）；
- 讲解 `max_tokens` 提到 3500；
- 模型可能把顶层直接返回成步骤数组（`[{...}]`），已自动包装为 `{"steps":[...]}`；
- `enable_thinking=false` 关闭推理链：长 context 下推理会吃光 max_tokens 导致空响应（finish_reason=length），关闭后正常；
- 空响应自动用更大预算重试一次；
- 最终仍失败时，界面显示「AI 返回格式异常 / 未返回内容，请点击重试生成」，不再暴露 Python 异常。

### 10.9 解析失败：AI 额度不足或模型不存在

现象：管理端教材显示「解析失败」，`jobs.error` 或 `textbooks.parse_stats.fatal_error` 含
`insufficient_quota` / `Access denied` / `Model not exist`。

排查（在容器内直接探测，不打印 Key）：

```bash
docker exec edu-api python -c "
import httpx
from app.config import settings
for m in (settings.llm_model, settings.vlm_model, settings.ocr_model):
    r = httpx.post(settings.dashscope_base_url.rstrip('/') + '/chat/completions',
        headers={'Authorization': 'Bearer ' + settings.dashscope_api_key},
        json={'model': m, 'messages': [{'role': 'user', 'content': 'hi'}], 'max_tokens': 1}, timeout=20)
    print(m, r.status_code, (r.json().get('error') or {}).get('code'))
"
```

- `insufficient_quota` / `AllocationQuota.FreeTierOnly`：百炼免费额度用尽。到阿里云百炼控制台充值，
  或关闭「仅使用免费额度」模式；额度恢复后在管理端点击「重新解析」。
- `model_not_found`：`VLM_MODEL`/`OCR_MODEL` 在该 endpoint 不存在，换成本账号可用的模型。
  2026-11 在该付费空间实测：`qwen3.8-max`（文本）可用；`qwen3.5-omni-plus` / `qwen3.8-omni-flash`
  支持图片且可作为 OCR/VLM；`qwen-vl-max` 不存在，`qwen-vl-ocr`/`qwen3-vl-plus` 仍受免费额度限制。
- 若 `response_format=json_object` 报 “must contain the word json”，客户端会自动降级重试一次（无需手工处理）。
- `access_denied`：模型未在当前 workspace 开通，申请权限或换模型。
- 代码已对 401/403/404 做快速失败（不逐页重试），修复额度/模型后直接重跑即可。

## 11. 安全与变更纪律

- `.env`、`.backup_pass`、`certs/privkey.pem`、飞书 webhook 均 600，且不入库；
- 仓库提交前执行敏感信息扫描（至少 `grep -rnE "password *=|secret|api[_-]?key|AKIA|sk-|xoxb|BEGIN .*PRIVATE KEY" 项目目录`）；
- 不改动现有 `v2txt` 栈的网络、卷、端口、凭据；本项目唯一对外端口 52066；
- 变更顺序：备份 → 预检 → 发布 → 冒烟 → 观察 15 分钟；失败按 §5 回滚；
- 数据库迁移、删除类脚本先在备份副本或 `--dry-run` 验证。

## 12. 上线验收清单

- [ ] `scripts/validate_static.sh` 全 PASS
- [ ] `scripts/preflight.sh` 无 FAIL
- [ ] `scripts/deploy.sh` 完成且 `/api/health` 为 `status=ok`
- [ ] `scripts/smoke.sh` 全 PASS（healthz / api health / 登录失败 / 首页 / no-cache）
- [ ] 飞书内打开 H5，免登成功，能拉取教材列表
- [ ] 上传一册教材，parse worker 有进度并最终 `ready`
- [ ] 问答 SSE 逐字流式，引用页码正确
- [ ] 作业拍照 → OCR → 确认 → 分析 → 错题本闭环
- [ ] `scripts/backup.sh` 成功，`restore.sh` 在测试目录演练通过
- [ ] certbot 自动续期与 deploy hook 已确认
- [ ] 防火墙 52066 放行、ICP 备案覆盖、飞书应用权限审批完成
- [ ] `v2txt` 现有应用无异常
