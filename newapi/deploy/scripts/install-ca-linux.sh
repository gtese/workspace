#!/usr/bin/env bash
# ============================================================================
# Linux：安装 TRI 企业根 CA，让 AI 客户端（DSH / Claude Code / CC Switch 等
# Electron/Node 应用）信任 https://api.tri.local
#
# 同时处理三套信任来源，缺一不可：
#   1) 系统 CA 包（OpenSSL：curl / python / git / Go）
#   2) NODE_EXTRA_CA_CERTS（Node / Electron 自带 CA 包，不读系统库）
#   3) NSS 数据库（Chromium 系 GUI，若安装了 certutil）
#
# 支持 Debian/Ubuntu（update-ca-certificates）与 RHEL/CentOS/openEuler（update-ca-trust）
#
# 用法：
#   sudo bash install-ca-linux.sh             # 安装
#   bash install-ca-linux.sh --dry-run        # 只下载并校验指纹，不改系统
# ============================================================================
set -euo pipefail

CA_URL="${TRI_CA_URL:-https://api.tri.local/tri-ca.crt}"
EXPECTED_SHA256="B430C84A27936BEE974CF646A22B8F7AA90ACFD24E963C6F4EC8813795C245EF"

CA_DEBIAN="/usr/local/share/ca-certificates/tri-local-ca.crt"
CA_RHEL="/etc/pki/ca-trust/source/anchors/tri-local-ca.crt"

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m错误：\033[0m %s\n' "$*" >&2; exit 1; }

TMP="$(mktemp -d "${TMPDIR:-/tmp}/tri-ca.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
CA_TMP="$TMP/tri-ca.crt"

log "下载 $CA_URL"
curl -fsSk --max-time 30 "$CA_URL" -o "$CA_TMP" || die "下载失败，检查是否能访问 api.tri.local"

actual="$(openssl x509 -in "$CA_TMP" -noout -fingerprint -sha256 2>/dev/null | sed 's/.*=//; s/://g')"
[ "$actual" = "$EXPECTED_SHA256" ] || die "证书指纹不匹配（期望 $EXPECTED_SHA256，实际 $actual），已中止"
log "指纹校验通过：${actual:0:16}…"

if [ "$DRY_RUN" = 1 ]; then
  log "dry-run：证书有效，未修改系统"
  openssl x509 -in "$CA_TMP" -noout -subject -dates
  exit 0
fi

[ "$(id -u)" = 0 ] || die "请用 sudo 运行"

# ---------- 1) 系统 CA 包 ----------
BUNDLE=""
if command -v update-ca-certificates >/dev/null 2>&1; then
  log "Debian/Ubuntu：update-ca-certificates"
  install -d -m 755 /usr/local/share/ca-certificates
  install -m 644 "$CA_TMP" "$CA_DEBIAN"
  update-ca-certificates >/dev/null
  BUNDLE="/etc/ssl/certs/ca-certificates.crt"
elif command -v update-ca-trust >/dev/null 2>&1; then
  log "RHEL 系：update-ca-trust"
  install -d -m 755 /etc/pki/ca-trust/source/anchors
  install -m 644 "$CA_TMP" "$CA_RHEL"
  update-ca-trust extract
  BUNDLE="/etc/pki/tls/certs/ca-bundle.crt"
else
  die "未找到 update-ca-certificates / update-ca-trust，请手动把证书加入系统信任库"
fi
CA_SYS="$CA_DEBIAN"
[ -f "$CA_SYS" ] || CA_SYS="$CA_RHEL"

# ---------- 2) NSS（Chromium/Electron GUI） ----------
if command -v certutil >/dev/null 2>&1; then
  for db in "$HOME/.pki/nssdb" "/root/.pki/nssdb"; do
    [ -d "$db" ] || continue
    log "NSS 数据库：$db"
    certutil -d "sql:$db" -A -t "C,," -n "TRI Enterprise Root CA" -i "$CA_TMP" >/dev/null 2>&1 || true
  done
else
  log "未安装 certutil（libnss3-tools），跳过 Chromium NSS；Electron 应用多数走 Node 侧，不影响"
fi

# ---------- 3) 环境变量 ----------
log "写入 /etc/profile.d/tri-ca.sh（登录 shell）"
cat > /etc/profile.d/tri-ca.sh <<EOF
# TRI CA BEGIN —— 让 Node/Python/curl/git 信任 api.tri.local
export NODE_EXTRA_CA_CERTS="$CA_SYS"
export SSL_CERT_FILE="${BUNDLE:-$CA_SYS}"
export REQUESTS_CA_BUNDLE="${BUNDLE:-$CA_SYS}"
export CURL_CA_BUNDLE="${BUNDLE:-$CA_SYS}"
export GIT_SSL_CAINFO="${BUNDLE:-$CA_SYS}"
export PIP_CERT="${BUNDLE:-$CA_SYS}"
# TRI CA END
EOF
chmod 644 /etc/profile.d/tri-ca.sh

# 图形界面/桌面启动的应用不读 profile.d，补 /etc/environment（幂等）
log "写入 /etc/environment（GUI 会话）"
touch /etc/environment
if ! grep -q "NODE_EXTRA_CA_CERTS" /etc/environment 2>/dev/null; then
  {
    echo "NODE_EXTRA_CA_CERTS=$CA_SYS"
    echo "SSL_CERT_FILE=${BUNDLE:-$CA_SYS}"
  } >> /etc/environment
fi

# ---------- 自检 ----------
log "自检"
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 https://api.tri.local/api/status || true)"
[ "$code" = "200" ] && log "curl 访问 https://api.tri.local/api/status → 200" || log "curl 返回 $code（检查网络/VPN 与 DNS）"

if command -v node >/dev/null 2>&1; then
  NODE_EXTRA_CA_CERTS="$CA_SYS" node -e '
    fetch("https://api.tri.local/api/status")
      .then(r => console.log("[node] status:", r.status))
      .catch(e => { console.error("[node] 失败:", e.cause?.code || e.message); process.exit(1); });
  ' || log "node fetch 失败：确认 Node 版本 ≥ 18"
fi

log "完成。请完全退出并重启 AI 客户端；图形会话可能需要注销重新登录"
