#!/usr/bin/env bash
# ============================================================================
# macOS：安装 TRI 企业根 CA，让 AI 客户端（DSH / Claude Code / CC Switch / Cursor
# 等 Electron/Node 应用）信任 https://api.tri.local
#
# 为什么需要：Electron/Node 自带 CA 包，不读 macOS 钥匙串；只把证书拖进
# “钥匙串访问”往往不起作用，必须同时设置 NODE_EXTRA_CA_CERTS 等环境变量。
#
# 用法：
#   sudo bash install-ca-macos.sh            # 安装
#   bash install-ca-macos.sh --dry-run       # 只下载并校验指纹，不改系统
#
# 安装后：完全退出 AI 客户端（Cmd+Q）再重新打开，新会话才生效。
# ============================================================================
set -euo pipefail

CA_URL="${TRI_CA_URL:-https://api.tri.local/tri-ca.crt}"
# CA 证书 SHA-256 指纹（下载后强校验，防止被中间人替换）
EXPECTED_SHA256="B430C84A27936BEE974CF646A22B8F7AA90ACFD24E963C6F4EC8813795C245EF"

CA_INSTALL="/usr/local/share/ca-certificates/tri-local-ca.crt"
BUNDLE_INSTALL="/usr/local/share/ca-certificates/tri-bundle.pem"

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m错误：\033[0m %s\n' "$*" >&2; exit 1; }

TMP="$(mktemp -d "${TMPDIR:-/tmp}/tri-ca.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
CA_TMP="$TMP/tri-ca.crt"

log "下载 $CA_URL"
# 此时系统还没信任该证书，先跳过 TLS 校验；下一步用指纹强校验
curl -fsSk --max-time 30 "$CA_URL" -o "$CA_TMP" || die "下载失败，检查是否能访问 api.tri.local"

actual="$(openssl x509 -in "$CA_TMP" -noout -fingerprint -sha256 2>/dev/null | sed 's/.*=//; s/://g')"
[ "$actual" = "$EXPECTED_SHA256" ] || die "证书指纹不匹配（期望 $EXPECTED_SHA256，实际 $actual），已中止"
log "指纹校验通过：${actual:0:16}…"

if [ "$DRY_RUN" = 1 ]; then
  log "dry-run：证书有效，未修改系统"
  openssl x509 -in "$CA_TMP" -noout -subject -dates
  exit 0
fi

[ "$(id -u)" = 0 ] || die "请用 sudo 运行（需要写入系统钥匙串）"

log "安装到系统钥匙串（System.keychain，全机器信任）"
security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain "$CA_TMP"

log "复制证书到固定路径"
mkdir -p /usr/local/share/ca-certificates
cp "$CA_TMP" "$CA_INSTALL"
chmod 644 "$CA_INSTALL"

# 组合信任包：macOS 系统根 + 企业根，供 OpenSSL 系工具（curl/python/git）使用，
# 避免把 SSL_CERT_FILE 只指向企业根导致访问公网 HTTPS 失败
log "生成组合信任包 $BUNDLE_INSTALL"
if [ -f /etc/ssl/cert.pem ]; then
  cat /etc/ssl/cert.pem > "$BUNDLE_INSTALL"
else
  : > "$BUNDLE_INSTALL"
fi
cat "$CA_INSTALL" >> "$BUNDLE_INSTALL"
chmod 644 "$BUNDLE_INSTALL"

# 用户目录留一份，方便脚本/客户端引用
if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
  USER_HOME="$(eval echo "~$SUDO_USER")"
else
  USER_HOME="${HOME:-/root}"
fi
mkdir -p "$USER_HOME/.mm"
cp "$CA_TMP" "$USER_HOME/.mm/tri-ca.crt"
chown "${SUDO_USER:-root}:staff" "$USER_HOME/.mm/tri-ca.crt" 2>/dev/null || true
chmod 644 "$USER_HOME/.mm/tri-ca.crt"

# GUI 应用（Finder 启动的 Electron）不继承 shell 环境变量，用 launchctl 注入
log "为 GUI 应用注入 NODE_EXTRA_CA_CERTS（重启客户端后生效）"
launchctl setenv NODE_EXTRA_CA_CERTS "$CA_INSTALL" || true

# shell 环境：追加一段幂等配置
[ -f "$USER_HOME/.zshrc" ] || : > "$USER_HOME/.zshrc"
for rc in "$USER_HOME/.zshrc" "$USER_HOME/.bash_profile"; do
  [ -e "$rc" ] || continue
  if ! grep -q "TRI CA BEGIN" "$rc" 2>/dev/null; then
    log "追加环境变量到 $rc"
    cat >> "$rc" <<EOF

# TRI CA BEGIN —— 让 Node/Python/curl/git 信任 api.tri.local
export NODE_EXTRA_CA_CERTS="$CA_INSTALL"
export SSL_CERT_FILE="$BUNDLE_INSTALL"
export REQUESTS_CA_BUNDLE="$BUNDLE_INSTALL"
export CURL_CA_BUNDLE="$BUNDLE_INSTALL"
export GIT_SSL_CAINFO="$BUNDLE_INSTALL"
export PIP_CERT="$BUNDLE_INSTALL"
# TRI CA END
EOF
  fi
done

log "自检"
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 https://api.tri.local/api/status || true)"
[ "$code" = "200" ] && log "curl 访问 https://api.tri.local/api/status → 200" || log "curl 返回 $code（检查网络/VPN 与 DNS）"

if command -v node >/dev/null 2>&1; then
  NODE_EXTRA_CA_CERTS="$CA_INSTALL" node -e '
    fetch("https://api.tri.local/api/status")
      .then(r => console.log("[node] status:", r.status))
      .catch(e => { console.error("[node] 失败:", e.cause?.code || e.message); process.exit(1); });
  ' || log "node fetch 失败：确认 Node 版本 ≥ 18，且 api.tri.local 可解析"
fi

log "完成。请完全退出并重启 AI 客户端（Cmd+Q 后重新打开）"
log "若客户端仍报证书错误：确认它启动时继承了 NODE_EXTRA_CA_CERTS（可从终端启动一次验证）"
