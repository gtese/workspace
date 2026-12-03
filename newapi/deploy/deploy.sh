#!/usr/bin/env bash
# ============================================================
# New API 内部 AI 网关（api.tri.local）— 部署/运维脚本
# ============================================================
# 用法（在 /opt/tri-newapi 下，需 root）：
#   ./deploy/deploy.sh build     构建带企业根 CA 的镜像
#   ./deploy/deploy.sh up        启动/更新容器
#   ./deploy/deploy.sh nginx     安装 nginx 站点
#   ./deploy/deploy.sh systemd   注册开机自启
#   ./deploy/deploy.sh cron      安装备份与健康巡检
#   ./deploy/deploy.sh status    状态与站点探测
#   ./deploy/deploy.sh logs      查看日志
#   ./deploy/deploy.sh backup    立即备份数据库
#   ./deploy/deploy.sh restore <dump>  恢复到临时库（演练）
#   ./deploy/deploy.sh down      停止
# ============================================================
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY="$ROOT/deploy"
IMAGE="localhost/tri-newapi:1.0.0-rc.52"
BASE_IMAGE="docker.1panel.live/calciumion/new-api:v1.0.0-rc.52"
DOMAIN="api.tri.local"
HOST_PORT="8097"
NGINX_CONF="/etc/nginx/conf.d/api.tri.local.conf"
CA_FILE="/etc/pki/tls/certs/tri.local_ca.crt"
BACKUP_DIR="/var/backups/tri-newapi"
UNIT="/etc/systemd/system/tri-newapi.service"

say()  { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
ok()   { printf '   \033[32m✓\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

require_root() { [[ "$(id -u)" -eq 0 ]] || die "请用 root 运行：sudo $0 $*"; }

load_env() {
  [[ -f "$DEPLOY/.env" ]] || die "缺少 $DEPLOY/.env（cp env.example .env 后填随机口令）"
  set -a; . "$DEPLOY/.env"; set +a
}

compose() { ( cd "$DEPLOY" && podman-compose -f compose.yaml "$@" ); }

probe() {
  printf '   https://%s/api/status -> ' "$DOMAIN"
  curl -s -o /dev/null -w '%{http_code}\n' --cacert "$CA_FILE" "https://$DOMAIN/api/status" || true
}

cmd_build() {
  say "构建镜像 $IMAGE"
  podman build -t "$IMAGE" -f "$DEPLOY/Dockerfile" \
    --build-arg "NEWAPI_BASE_IMAGE=$BASE_IMAGE" "$ROOT"
  ok "$IMAGE"
}

cmd_up() {
  say "启动 New API + PostgreSQL"
  compose up -d
  for _ in $(seq 1 45); do
    if curl -s -o /dev/null "http://127.0.0.1:${HOST_PORT}/api/status"; then
      ok "网关已就绪（127.0.0.1:${HOST_PORT}）"; return 0
    fi
    sleep 2
  done
  compose logs --tail 50; die "网关未在 90 秒内就绪"
}

cmd_nginx() {
  say "安装 nginx 站点 $DOMAIN"
  install -m 0644 "$DEPLOY/nginx-api.tri.local.conf" "$NGINX_CONF"
  if [[ "$(getenforce 2>/dev/null || true)" == "Enforcing" ]]; then
    setsebool -P httpd_can_network_connect on || true
  fi
  nginx -t
  systemctl reload nginx
  ok "nginx 已重载"
  probe
}

cmd_systemd() {
  say "注册开机自启 tri-newapi.service"
  cat > "$UNIT" <<U
[Unit]
Description=New API 内部 AI 网关（api.tri.local）
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=$DEPLOY
ExecStart=/usr/bin/podman-compose -f $DEPLOY/compose.yaml up -d
ExecStop=/usr/bin/podman-compose -f $DEPLOY/compose.yaml down

[Install]
WantedBy=multi-user.target
U
  systemctl daemon-reload
  systemctl enable tri-newapi.service >/dev/null
  ok "已启用（未重启，避免影响运行中实例）"
}

cmd_cron() {
  say "安装备份与健康巡检"
  install -d -m 0700 "$BACKUP_DIR"
  cat > /etc/cron.d/tri-newapi-backup <<C
# New API 每日备份（02:30，保留 14 天）
30 2 * * * root $ROOT/deploy/deploy.sh backup >> /var/log/tri-newapi-backup.log 2>&1
C
  cat > /etc/cron.d/tri-newapi-health <<C
# New API 健康巡检（每 5 分钟）
*/5 * * * * root /bin/bash -c 'if curl -fsS --cacert $CA_FILE https://$DOMAIN/api/status >/dev/null 2>&1; then echo "\$(date -Is) ok"; else echo "\$(date -Is) FAIL"; fi' >> /var/log/tri-newapi-health.log 2>&1
C
  chmod 0644 /etc/cron.d/tri-newapi-backup /etc/cron.d/tri-newapi-health
  touch /var/log/tri-newapi-backup.log /var/log/tri-newapi-health.log
  ok "cron 已安装"
}

cmd_status() {
  say "容器"; compose ps || true
  say "本机接口"
  printf '   http://127.0.0.1:%s/api/status -> ' "$HOST_PORT"
  curl -s -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:${HOST_PORT}/api/status" || true
  say "站点"; probe
  say "镜像"; podman images --format '{{.Repository}}:{{.Tag}}' | grep tri-newapi || true
}

cmd_logs() { compose logs -f --tail 100; }

cmd_down() { say "停止"; compose down; ok "已停止"; }

cmd_backup() {
  load_env
  install -d -m 0700 "$BACKUP_DIR"
  local ts; ts="$(date +%Y%m%d-%H%M%S)"
  local f="$BACKUP_DIR/newapi-$ts.dump"
  say "备份数据库 → $f"
  podman exec tri-newapi-db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > "$f"
  chmod 0600 "$f"
  install -m 0600 "$DEPLOY/.env" "$BACKUP_DIR/env-$ts"
  find "$BACKUP_DIR" -maxdepth 1 -name '*.dump' -mtime +14 -delete
  find "$BACKUP_DIR" -maxdepth 1 -name 'env-*' -mtime +14 -delete
  ok "完成：$(du -h "$f" | cut -f1)"
}

cmd_restore() {
  local dump="${1:-}"
  [[ -f "$dump" ]] || die "用法：$0 restore <dump 文件>"
  load_env
  say "恢复演练：$dump → 临时库 newapi_restore"
  podman exec -i tri-newapi-db psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS newapi_restore;"
  podman exec -i tri-newapi-db psql -U "$POSTGRES_USER" -d postgres -c "CREATE DATABASE newapi_restore;"
  podman exec -i tri-newapi-db pg_restore -U "$POSTGRES_USER" -d newapi_restore < "$dump"
  printf '   原库 users 表行数：'
  podman exec tri-newapi-db psql -tA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select count(*) from users;"
  printf '   恢复库 users 表行数：'
  podman exec tri-newapi-db psql -tA -U "$POSTGRES_USER" -d newapi_restore -c "select count(*) from users;"
  podman exec -i tri-newapi-db psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE newapi_restore;"
  ok "演练完成（临时库已清理）"
}

case "${1:-}" in
  build)   require_root "$@"; cmd_build ;;
  up)      require_root "$@"; load_env; cmd_up ;;
  nginx)   require_root "$@"; cmd_nginx ;;
  systemd) require_root "$@"; cmd_systemd ;;
  cron)    require_root "$@"; cmd_cron ;;
  status)  require_root "$@"; cmd_status ;;
  logs)    require_root "$@"; cmd_logs ;;
  backup)  require_root "$@"; cmd_backup ;;
  restore) require_root "$@"; cmd_restore "${2:-}" ;;
  down)    require_root "$@"; cmd_down ;;
  *) sed -n '2,18p' "$0"; exit 1 ;;
esac
