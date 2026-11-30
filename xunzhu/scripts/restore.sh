#!/usr/bin/env bash
# 从加密备份恢复 PostgreSQL 与 data/files
# 用法：scripts/restore.sh [备份目录]   # 默认取 backups/latest
# 安全：需两次交互确认；恢复前停止 API/worker，失败时自动拉起
set -euo pipefail
umask 077

BASE_DIR="${EDU_HOME:-/opt/edu-tutor}"
ENV_FILE="$BASE_DIR/.env"
COMPOSE=(docker compose -f "$BASE_DIR/docker-compose.yml")

log()  { printf '[restore] %s\n' "$*"; }
warn() { printf '[restore][WARN] %s\n' "$*" >&2; }
die()  { printf '[restore][FAIL] %s\n' "$*" >&2; exit 1; }

[ -f "$ENV_FILE" ] || die "缺少 $ENV_FILE"
env_mode="$(stat -c '%a' "$ENV_FILE" 2>/dev/null || stat -f '%Lp' "$ENV_FILE" 2>/dev/null || echo unknown)"
[ "$env_mode" = "600" ] || die "$ENV_FILE 权限为 $env_mode，必须 600"

set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
BACKUP_ROOT="${BACKUP_DIR:-$BASE_DIR/backups}"
PASS_FILE="${BACKUP_PASS_FILE:-$BASE_DIR/.backup_pass}"

[ -f "$PASS_FILE" ] || die "缺少备份口令文件 $PASS_FILE"
pass_mode="$(stat -c '%a' "$PASS_FILE" 2>/dev/null || stat -f '%Lp' "$PASS_FILE" 2>/dev/null || echo unknown)"
[ "$pass_mode" = "600" ] || die "$PASS_FILE 权限为 $pass_mode，必须 600"

: "${POSTGRES_DB:?POSTGRES_DB 未配置}"
: "${POSTGRES_USER:?POSTGRES_USER 未配置}"

target="${1:-$BACKUP_ROOT/latest}"
target="$(readlink -f "$target" 2>/dev/null || echo "$target")"
[ -d "$target" ] || die "备份目录不存在：$target"

db_enc="$(find "$target" -maxdepth 1 -type f -name 'db-*.sql.gz.enc' -print | sort | tail -n 1)"
files_enc="$(find "$target" -maxdepth 1 -type f -name 'files-*.tar.gz.enc' -print | sort | tail -n 1)"
[ -n "$db_enc" ] || die "备份目录内没有 db-*.sql.gz.enc"
[ -n "$files_enc" ] || die "备份目录内没有 files-*.tar.gz.enc"

if [ -f "$target/SHA256SUMS" ]; then
  log "校验备份完整性"
  ( cd "$target" && sha256sum -c SHA256SUMS ) || die "SHA256 校验失败，拒绝恢复"
fi

printf '\n即将恢复：\n  数据库：%s\n  文件：  %s\n  目标库：%s@edu-postgres/%s\n\n' \
  "$db_enc" "$files_enc" "$POSTGRES_USER" "$POSTGRES_DB"
read -r -p "确认继续？输入 yes：" ans1
[ "$ans1" = "yes" ] || die "已取消"
read -r -p "二次确认：将覆盖现有数据库与 data/files，输入 RESTORE：" ans2
[ "$ans2" = "RESTORE" ] || die "已取消"

restart_needed=1
tmp=""
old_dir=""
cleanup() {
  local rc=$?
  # 若文件目录已移走但新目录未就位，优先恢复旧目录，避免 API 启动后无数据
  if [ -n "$old_dir" ] && [ -d "$old_dir" ] && [ ! -d "$BASE_DIR/data/files" ]; then
    mv "$old_dir" "$BASE_DIR/data/files" 2>/dev/null || true
  fi
  if [ -n "$tmp" ] && [ -d "$tmp" ]; then rm -rf -- "$tmp"; fi
  if [ "$restart_needed" -eq 1 ]; then
    warn "恢复未完成或异常退出，尝试重新拉起 edu-api / edu-parse-worker"
    "${COMPOSE[@]}" start edu-api edu-parse-worker >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

log "停止 API / worker，避免恢复期间写入"
"${COMPOSE[@]}" stop edu-api edu-parse-worker

log "恢复 PostgreSQL（单事务，出错即回滚）"
openssl enc -d -aes-256-cbc -pbkdf2 -pass "file:$PASS_FILE" -in "$db_enc" \
  | gunzip \
  | docker exec -i -u postgres edu-postgres \
      psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
        -v ON_ERROR_STOP=1 --single-transaction

tmp="$(mktemp -d /tmp/edu-restore.XXXXXX)"
log "解压并校验文件备份"
openssl enc -d -aes-256-cbc -pbkdf2 -pass "file:$PASS_FILE" -in "$files_enc" \
  | tar -xzf - -C "$tmp"
[ -d "$tmp/files" ] || die "文件备份结构异常：缺少 files/ 目录"

old_dir="$BASE_DIR/data/files.pre-restore.$(date +%Y%m%d-%H%M%S)"
log "替换 data/files（旧目录保留为 $(basename "$old_dir")）"
mv "$BASE_DIR/data/files" "$old_dir"
mv "$tmp/files" "$BASE_DIR/data/files"
if [ "$(id -u)" -eq 0 ]; then
  chown -R 10001:10001 "$BASE_DIR/data/files"
fi
chmod 700 "$BASE_DIR/data/files" 2>/dev/null || true

log "重新启动 API / worker"
"${COMPOSE[@]}" start edu-api edu-parse-worker
restart_needed=0

for _ in $(seq 1 60); do
  status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' edu-api 2>/dev/null || echo missing)"
  [ "$status" = "healthy" ] && break
  sleep 3
done
[ "$status" = "healthy" ] || die "edu-api 恢复后未就绪：$status"

log "恢复完成。旧文件目录：$old_dir"
log "建议执行 scripts/smoke.sh 并抽查登录/教材列表"
