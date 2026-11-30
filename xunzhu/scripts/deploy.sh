#!/usr/bin/env bash
# 首次部署 / 升级部署：校验 .env → 预拉基础镜像 → 构建 → 启动 → 等健康 → 本机自检
# 运行位置：目标机 /opt/edu-tutor（EDU_HOME 可覆盖）
set -euo pipefail

BASE_DIR="${EDU_HOME:-/opt/edu-tutor}"
ENV_FILE="$BASE_DIR/.env"
MIRROR="${DOCKER_MIRROR:-docker.1ms.run}"
COMPOSE=(docker compose -f "$BASE_DIR/docker-compose.yml")
WAIT_SECONDS="${WAIT_SECONDS:-240}"

log()  { printf '[deploy] %s\n' "$*"; }
warn() { printf '[deploy][WARN] %s\n' "$*" >&2; }
die()  { printf '[deploy][FAIL] %s\n' "$*" >&2; exit 1; }

cd "$BASE_DIR" || die "无法进入 $BASE_DIR"

# ---------------------------------------------------------------- 前置校验
command -v docker >/dev/null 2>&1 || die "未安装 docker"
docker compose version >/dev/null 2>&1 || die "docker compose 插件不可用"

[ -f "$ENV_FILE" ] || die "缺少 $ENV_FILE（从 deploy/.env.example 复制并填值）"
env_mode="$(stat -c '%a' "$ENV_FILE" 2>/dev/null || stat -f '%Lp' "$ENV_FILE" 2>/dev/null || echo unknown)"
[ "$env_mode" = "600" ] || die "$ENV_FILE 权限为 $env_mode，必须 600"
grep -q '__CHANGE_ME__' "$ENV_FILE" && die "$ENV_FILE 仍含 __CHANGE_ME__ 占位符"
grep -qE '^DEV_AUTH=0$' "$ENV_FILE" || die "生产要求 DEV_AUTH=0"
grep -qE '^AI_MOCK=0$' "$ENV_FILE" || die "生产要求 AI_MOCK=0"

[ -f "$BASE_DIR/docker-compose.yml" ] || die "缺少 docker-compose.yml"
[ -f "$BASE_DIR/nginx/conf.d/edu.conf" ] || die "缺少 nginx/conf.d/edu.conf"
[ -f "$BASE_DIR/certs/fullchain.pem" ] || die "缺少 certs/fullchain.pem"
[ -f "$BASE_DIR/certs/privkey.pem" ] || die "缺少 certs/privkey.pem"

# 读取 .env（只用于 compose 插值与本脚本校验，绝不回显）
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
MIRROR="${DOCKER_MIRROR:-$MIRROR}"
: "${POSTGRES_DB:?POSTGRES_DB 未配置}"
: "${POSTGRES_USER:?POSTGRES_USER 未配置}"
: "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD 未配置}"
: "${REDIS_PASSWORD:?REDIS_PASSWORD 未配置}"

mkdir -p "$BASE_DIR/data/files" "$BASE_DIR/data/certbot" "$BASE_DIR/logs/nginx" "$BASE_DIR/backups"
chmod 700 "$BASE_DIR/backups" 2>/dev/null || true
if [ "$(id -u)" -eq 0 ]; then
  chown -R 10001:10001 "$BASE_DIR/data/files"
else
  warn "非 root：跳过 data/files 属主修复（需 10001:10001）"
fi

log "校验 compose 配置"
"${COMPOSE[@]}" config --quiet || die "docker compose config 校验失败"

# ---------------------------------------------------------------- 镜像（内网走中转）
pull_tag() {
  local src="$1" dst="$2"
  log "拉取 $MIRROR/$src → $dst"
  if docker pull "$MIRROR/$src"; then
    docker tag "$MIRROR/$src" "$dst"
  elif docker image inspect "$dst" >/dev/null 2>&1; then
    warn "拉取失败，复用本地已有镜像 $dst"
  else
    die "拉取失败且本地无 $dst：检查 docker.1ms.run 通道或网络白名单"
  fi
}

if [ "${SKIP_PULL:-0}" = "1" ]; then
  log "SKIP_PULL=1，跳过镜像预拉"
else
  pull_tag "library/python:3.12-slim" "python:3.12-slim"
  pull_tag "library/node:22-alpine" "node:22-alpine"
  pull_tag "library/nginx:1.27-alpine" "nginx:1.27-alpine"
  pull_tag "library/redis:7-alpine" "redis:7-alpine"
  pull_tag "pgvector/pgvector:pg16" "pgvector/pgvector:pg16"
fi

# 保留上一版应用镜像，便于快速回滚（见 docs/10 回滚章节）
if docker image inspect edu-tutor-api:local >/dev/null 2>&1; then
  docker tag edu-tutor-api:local edu-tutor-api:previous
  log "已保留上一版 edu-tutor-api:local → edu-tutor-api:previous"
fi
if docker image inspect edu-tutor-web:local >/dev/null 2>&1; then
  docker tag edu-tutor-web:local edu-tutor-web:previous
  log "已保留上一版 edu-tutor-web:local → edu-tutor-web:previous"
fi

# ---------------------------------------------------------------- 构建与启动
log "构建 edu-api / edu-web"
"${COMPOSE[@]}" build edu-api edu-web

log "启动整套服务"
"${COMPOSE[@]}" up -d --remove-orphans

# ---------------------------------------------------------------- 等待健康
wait_one() {
  local name="$1" deadline=$((SECONDS + WAIT_SECONDS)) status
  while [ "$SECONDS" -lt "$deadline" ]; do
    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$name" 2>/dev/null || echo missing)"
    case "$status" in
      healthy|running) printf '[deploy] %-18s %s\n' "$name" "$status"; return 0 ;;
      starting) ;;
      missing) ;;
      *) printf '[deploy] %-18s %s\n' "$name" "$status" ;;
    esac
    sleep 3
  done
  return 1
}

for svc in edu-postgres edu-redis edu-api edu-web edu-nginx; do
  wait_one "$svc" || {
    "${COMPOSE[@]}" ps || true
    "${COMPOSE[@]}" logs --tail=80 "$svc" || true
    die "$svc 未在 ${WAIT_SECONDS}s 内就绪"
  }
done

# worker 无 HTTP 健康检查，确认容器处于 running
worker_state="$(docker inspect -f '{{.State.Status}}' edu-parse-worker 2>/dev/null || echo missing)"
[ "$worker_state" = "running" ] || die "edu-parse-worker 状态为 $worker_state"
log "edu-parse-worker   running"

# ---------------------------------------------------------------- 本机自检
log "本机 HTTPS 自检（严格校验证书，--resolve 绕过 NAT 回环）"
curl -fsS --max-time 10 --resolve edu.v2txt.cn:52066:127.0.0.1 \
  "https://edu.v2txt.cn:52066/healthz" >/dev/null || die "nginx /healthz 失败"
api_health="$(curl -fsS --max-time 10 --resolve edu.v2txt.cn:52066:127.0.0.1 \
  "https://edu.v2txt.cn:52066/api/health")" || die "api /api/health 失败"
printf '%s' "$api_health" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"' \
  || die "api 健康状态非 ok：$api_health"

log "部署完成：https://edu.v2txt.cn:52066"
log "下一步：scripts/smoke.sh 全链路冒烟；scripts/backup.sh 确认备份可用"
