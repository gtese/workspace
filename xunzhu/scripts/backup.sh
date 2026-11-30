#!/usr/bin/env bash
# 每日备份：PostgreSQL（pg_dump + gzip + AES-256-CBC）+ data/files（tar.gz + 同口令加密）
# 输出：$BACKUP_DIR/YYYYMMDD/db-*.sql.gz.enc、files-*.tar.gz.enc、SHA256SUMS
# 保留：默认 14 天；口令来自 $BACKUP_PASS_FILE（600），绝不回显
set -euo pipefail
umask 077

BASE_DIR="${EDU_HOME:-/opt/edu-tutor}"
ENV_FILE="$BASE_DIR/.env"

log()  { printf '[backup] %s\n' "$*"; }
warn() { printf '[backup][WARN] %s\n' "$*" >&2; }
die()  { printf '[backup][FAIL] %s\n' "$*" >&2; exit 1; }

[ -f "$ENV_FILE" ] || die "缺少 $ENV_FILE"

mode_of() {
  stat -c '%a' "$1" 2>/dev/null || stat -f '%Lp' "$1" 2>/dev/null || echo unknown
}

env_mode="$(mode_of "$ENV_FILE")"
[ "$env_mode" = "600" ] || die "$ENV_FILE 权限为 $env_mode，必须 600"

set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
BACKUP_DIR="${BACKUP_DIR:-$BASE_DIR/backups}"
PASS_FILE="${BACKUP_PASS_FILE:-$BASE_DIR/.backup_pass}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"

[ -f "$PASS_FILE" ] || die "缺少备份口令文件 $PASS_FILE（600，内容为随机口令）"
[ -s "$PASS_FILE" ] || die "备份口令文件为空：$PASS_FILE"
pass_mode="$(mode_of "$PASS_FILE")"
[ "$pass_mode" = "600" ] || die "$PASS_FILE 权限为 $pass_mode，必须 600"

: "${POSTGRES_DB:?POSTGRES_DB 未配置}"
: "${POSTGRES_USER:?POSTGRES_USER 未配置}"

command -v openssl >/dev/null 2>&1 || die "缺少 openssl"
pg_running="$(docker inspect -f '{{.State.Running}}' edu-postgres 2>/dev/null || echo false)"
[ "$pg_running" = "true" ] || die "edu-postgres 未运行"
[ -d "$BASE_DIR/data/files" ] || die "缺少 $BASE_DIR/data/files"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR" 2>/dev/null || true

# 防止 cron 重叠执行
if command -v flock >/dev/null 2>&1; then
  exec 9>"/tmp/edu-tutor-backup.lock"
  flock -n 9 || die "已有备份任务在运行"
fi

day="$(date +%Y%m%d)"
ts="$(date +%Y%m%d-%H%M%S)"
dest="$BACKUP_DIR/$day"
mkdir -p "$dest"
chmod 700 "$dest" 2>/dev/null || true

db_file="$dest/db-$ts.sql.gz.enc"
files_file="$dest/files-$ts.tar.gz.enc"

cleanup() {
  local rc=$?
  if [ "$rc" -ne 0 ]; then
    warn "备份失败（exit=$rc），清理不完整文件"
    rm -f -- "$db_file" "$files_file"
  fi
}
trap cleanup EXIT

log "备份 PostgreSQL：$POSTGRES_DB"
# 容器内本地 socket 为 trust 认证；经宿主 docker exec 执行，不把口令写进 argv
docker exec -u postgres edu-postgres \
  pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  --no-owner --no-privileges --clean --if-exists \
  | gzip -9 \
  | openssl enc -aes-256-cbc -pbkdf2 -salt \
      -pass "file:$PASS_FILE" -out "$db_file"
[ -s "$db_file" ] || die "数据库备份文件为空"

log "备份文件目录：$BASE_DIR/data/files"
tar -C "$BASE_DIR/data" --numeric-owner -czf - files \
  | openssl enc -aes-256-cbc -pbkdf2 -salt \
      -pass "file:$PASS_FILE" -out "$files_file"
[ -s "$files_file" ] || die "文件备份为空"

( cd "$dest" && sha256sum "$(basename "$db_file")" "$(basename "$files_file")" > SHA256SUMS )

ln -sfn "$dest" "$BACKUP_DIR/latest"

log "备份完成：$dest"
du -sh "$db_file" "$files_file" 2>/dev/null || true

# 保留 N 天（只清理 YYYYMMDD 形式的日期目录，latest 为符号链接不受影响）
if [ "$RETENTION_DAYS" -gt 0 ] 2>/dev/null; then
  while IFS= read -r -d '' old; do
    log "清理过期备份：$(basename "$old")"
    rm -rf -- "$old"
  done < <(find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -name '20*' -mtime "+$RETENTION_DAYS" -print0)
fi
