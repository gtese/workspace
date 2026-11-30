#!/usr/bin/env bash
# 上线/升级前检查：.env 权限、证书有效期、端口、磁盘、内存、容器健康、备份存在
# 用法：scripts/preflight.sh
# 说明：首次部署时容器/备份尚不存在，这两项记为 WARN，不阻塞；升级前应为 PASS。
set -euo pipefail

BASE_DIR="${EDU_HOME:-/opt/edu-tutor}"
ENV_FILE="$BASE_DIR/.env"
CERT="$BASE_DIR/certs/fullchain.pem"
CERT_KEY="$BASE_DIR/certs/privkey.pem"
PASS=0
WARN=0
FAIL=0

ok()   { PASS=$((PASS + 1)); printf 'PASS  %s\n' "$*"; }
warn() { WARN=$((WARN + 1)); printf 'WARN  %s\n' "$*"; }
bad()  { FAIL=$((FAIL + 1)); printf 'FAIL  %s\n' "$*"; }

mode_of() {
  stat -c '%a' "$1" 2>/dev/null || stat -f '%Lp' "$1" 2>/dev/null || echo unknown
}

echo "== xunzhu preflight：$BASE_DIR =="

# ---------------------------------------------------------------- 基础文件
for cmd in docker openssl curl df; do
  if command -v "$cmd" >/dev/null 2>&1; then ok "命令存在：$cmd"; else bad "缺少命令：$cmd"; fi
done
docker compose version >/dev/null 2>&1 && ok "docker compose 可用" || bad "docker compose 不可用"

if [ -f "$ENV_FILE" ]; then
  mode="$(mode_of "$ENV_FILE")"
  [ "$mode" = "600" ] && ok ".env 权限 600" || bad ".env 权限为 $mode（必须 600）"
  if grep -q '__CHANGE_ME__' "$ENV_FILE"; then bad ".env 仍有 __CHANGE_ME__ 占位符"; else ok ".env 无占位符"; fi
else
  bad "缺少 $ENV_FILE"
fi

[ -f "$BASE_DIR/docker-compose.yml" ] && ok "docker-compose.yml 存在" || bad "缺少 docker-compose.yml"
[ -f "$BASE_DIR/nginx/conf.d/edu.conf" ] && ok "nginx conf 存在" || bad "缺少 nginx/conf.d/edu.conf"
[ -d "$BASE_DIR/data/files" ] && ok "data/files 存在" || warn "缺少 data/files（deploy.sh 会创建）"

if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi
PASS_FILE="${BACKUP_PASS_FILE:-$BASE_DIR/.backup_pass}"
if [ -f "$PASS_FILE" ]; then
  pmode="$(mode_of "$PASS_FILE")"
  [ "$pmode" = "600" ] && ok "备份口令文件权限 600" || bad "$PASS_FILE 权限为 $pmode（必须 600）"
else
  warn "缺少备份口令文件 $PASS_FILE（备份/恢复不可用）"
fi

# 首次部署允许无备份；升级前应存在 48 小时内的备份
latest_backup="$(find "$BASE_DIR/backups" -maxdepth 2 -type f -name 'db-*.sql.gz.enc' -mtime -2 -print -quit 2>/dev/null || true)"
if [ -n "$latest_backup" ]; then
  ok "48 小时内备份存在：${latest_backup#"$BASE_DIR"/}"
else
  warn "48 小时内无数据库备份（首次部署可忽略，升级前必须备）"
fi

if [ -f "$ENV_FILE" ] && docker compose -f "$BASE_DIR/docker-compose.yml" config --quiet >/dev/null 2>&1; then
  ok "docker compose config 通过"
else
  bad "docker compose config 失败（检查 .env 变量是否齐全）"
fi

# ---------------------------------------------------------------- 证书
if [ -f "$CERT" ] && [ -f "$CERT_KEY" ]; then
  end_date="$(openssl x509 -in "$CERT" -noout -enddate 2>/dev/null | cut -d= -f2- || true)"
  if [ -n "$end_date" ]; then
    ok "证书存在，到期：$end_date"
    if openssl x509 -in "$CERT" -noout -checkend 1209600 >/dev/null 2>&1; then
      ok "证书剩余有效期 > 14 天"
      if ! openssl x509 -in "$CERT" -noout -checkend 2592000 >/dev/null 2>&1; then
        warn "证书剩余有效期不足 30 天，关注 certbot 续期"
      fi
    else
      bad "证书将在 14 天内过期，立即执行 certbot renew"
    fi
  else
    bad "证书无法解析：$CERT"
  fi
  [ -s "$CERT_KEY" ] && ok "证书私钥存在" || bad "证书私钥为空或缺失"
  key_mode="$(mode_of "$CERT_KEY")"
  [ "$key_mode" = "600" ] && ok "证书私钥权限 600" || warn "证书私钥权限为 $key_mode（建议 600 root）"
else
  bad "证书文件缺失（certs/fullchain.pem / certs/privkey.pem）"
fi

# ---------------------------------------------------------------- 端口
ss_out="$(ss -lntH 2>/dev/null || true)"
if printf '%s\n' "$ss_out" | grep -Eq '(^|[[:space:]])(\*|0\.0\.0\.0|\[::\]):52066[[:space:]]'; then
  ok "52066 正在监听"
else
  warn "52066 未监听（首次部署前正常）"
fi
for port in 8001 5433 6380; do
  lines="$(printf '%s\n' "$ss_out" | grep -E "[:.]${port}[[:space:]]" || true)"
  if [ -z "$lines" ]; then
    warn "端口 $port 未监听（首次部署/服务未起时正常）"
  elif printf '%s\n' "$lines" | grep -Eq '(\*|0\.0\.0\.0|\[::\]):'"$port"'[[:space:]]'; then
    bad "端口 $port 对外监听，必须绑 127.0.0.1"
  else
    ok "端口 $port 仅回环监听"
  fi
done
if printf '%s\n' "$ss_out" | grep -Eq '(\*|0\.0\.0\.0|\[::\]):8080[[:space:]]'; then
  warn "8080 由现有 v2txt 栈占用（本项目不得使用该端口）"
fi

# ---------------------------------------------------------------- 磁盘 / 内存
avail_kb="$(df -Pk "$BASE_DIR" | awk 'NR==2 {print $4}')"
avail_gb=$((avail_kb / 1024 / 1024))
if [ "$avail_gb" -lt 20 ]; then
  bad "磁盘可用 ${avail_gb}G < 20G"
elif [ "$avail_gb" -lt 50 ]; then
  warn "磁盘可用 ${avail_gb}G，建议保持 50G 以上"
else
  ok "磁盘可用 ${avail_gb}G"
fi

if [ -r /proc/meminfo ]; then
  mem_mb="$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)"
  if [ "$mem_mb" -lt 1024 ]; then
    bad "可用内存 ${mem_mb}MB < 1024MB"
  elif [ "$mem_mb" -lt 4096 ]; then
    warn "可用内存 ${mem_mb}MB，低于建议值 4G"
  else
    ok "可用内存 ${mem_mb}MB"
  fi
else
  warn "无法读取 /proc/meminfo"
fi

# ---------------------------------------------------------------- 容器
for c in edu-postgres edu-redis edu-nginx edu-web edu-api edu-parse-worker; do
  state="$(docker inspect -f '{{.State.Status}}' "$c" 2>/dev/null || echo missing)"
  if [ "$state" = "missing" ]; then
    warn "容器 $c 不存在（首次部署前正常）"
    continue
  fi
  health="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$c" 2>/dev/null || echo unknown)"
  if [ "$state" != "running" ]; then
    bad "容器 $c 状态 $state"
  elif [ "$health" != "none" ] && [ "$health" != "healthy" ]; then
    bad "容器 $c 健康状态 $health"
  else
    ok "容器 $c running/${health}"
  fi
done

printf '\n== 结果：PASS=%d WARN=%d FAIL=%d ==\n' "$PASS" "$WARN" "$FAIL"
if [ "$FAIL" -gt 0 ]; then
  echo "存在阻塞项，修复后再上线" >&2
  exit 1
fi
echo "预检通过（WARN 项按需处理）"
