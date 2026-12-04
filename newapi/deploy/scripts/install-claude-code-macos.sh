#!/usr/bin/env bash
# ============================================================
# macOS 一键安装 Claude Code 并接入 TRI AI 网关（api.tri.local）
# ============================================================
# 依赖检查：macOS、Node.js(>=18.17)/npm、内网连通性、企业根 CA
# 安装：@anthropic-ai/claude-code（npm 全局）
# 配置：~/.mm/claude-code（600，含令牌），并写入 shell 启动文件
# 验收：claude -p 冒烟测试
#
# 用法：
#   ./install-claude-code-macos.sh                       # 交互式
#   ./install-claude-code-macos.sh --yes                 # 缺 Node 时自动 brew 安装
#   ./install-claude-code-macos.sh --model claude-sonnet-5-5 --small-model claude-haiku-5-5
#   ./install-claude-code-macos.sh --token-file ~/.mm/xxx
#   ./install-claude-code-macos.sh --skip-test
# ============================================================
set -Eeuo pipefail

BASE_URL="${TRI_AI_BASE_URL:-https://api.tri.local}"
MODEL="deepseek-flash"
SMALL_MODEL="deepseek-flash"
CA_PATH="$HOME/.mm/tri-ca.crt"
ENV_FILE="$HOME/.mm/claude-code"
TOKEN_FILE=""
ASSUME_YES=0
SKIP_TEST=0

say()  { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
ok()   { printf '   \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '   \033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

usage() { sed -n '2,20p' "$0"; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --model)       MODEL="$2"; shift 2 ;;
    --small-model) SMALL_MODEL="$2"; shift 2 ;;
    --base-url)    BASE_URL="$2"; shift 2 ;;
    --ca)          CA_PATH="$2"; shift 2 ;;
    --token-file)  TOKEN_FILE="$2"; shift 2 ;;
    --yes|-y)      ASSUME_YES=1; shift ;;
    --skip-test)   SKIP_TEST=1; shift ;;
    -h|--help)     usage ;;
    *) die "未知参数：$1（--help 查看用法）" ;;
  esac
done

# ---------- 1. 平台检查 ----------
say "检查运行环境"
[[ "$(uname -s)" == "Darwin" ]] || die "此脚本只支持 macOS（当前 $(uname -s)）"
ok "macOS $(sw_vers -productVersion)（$(uname -m)）"
mkdir -p "$HOME/.mm"
chmod 700 "$HOME/.mm"

# ---------- 2. 企业根 CA ----------
say "检查企业根 CA"
if [[ ! -f "$CA_PATH" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  REPO_CA="$SCRIPT_DIR/../../certs/tri.local_ca.crt"
  if [[ -f "$REPO_CA" ]]; then
    install -m 0644 "$REPO_CA" "$CA_PATH"
    ok "已从仓库复制 CA → $CA_PATH"
  else
    die "缺少 CA：$CA_PATH。可执行：
  scp linyiyao@172.16.50.122:/etc/pki/tls/certs/tri.local_ca.crt ~/.mm/tri-ca.crt"
  fi
else
  ok "$CA_PATH"
fi

# ---------- 3. 网关连通性 ----------
say "检查网关连通性 $BASE_URL"
NETWORK_OK=0
if curl -fsS --cacert "$CA_PATH" --connect-timeout 5 --max-time 10 "$BASE_URL/api/status" >/dev/null 2>&1; then
  NETWORK_OK=1
  ok "网关可达，证书校验通过"
else
  warn "当前无法访问 $BASE_URL（可能不在内网/VPN 未连）。仍会完成安装与配置，联网后即可使用"
fi

# ---------- 4. Node / npm ----------
say "检查 Node.js / npm"
node_ok() {
  command -v node >/dev/null 2>&1 || return 1
  node -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>18||(a===18&&b>=17)?0:1)' 2>/dev/null
}
if node_ok && command -v npm >/dev/null 2>&1; then
  ok "Node $(node -v)，npm $(npm -v)"
else
  warn "未找到可用的 Node.js（需要 >=18.17）或 npm"
  if command -v brew >/dev/null 2>&1; then
    if [[ "$ASSUME_YES" -eq 0 ]]; then
      printf '   用 Homebrew 安装 Node？[y/N] '
      read -r ans
      [[ "$ans" =~ ^[Yy]$ ]] || die "已取消。请手动安装 Node 18+ 后重跑"
    fi
    brew install node
    node_ok || die "Node 安装后仍不可用，请检查 PATH"
    ok "Node $(node -v)"
  else
    die "未安装 Homebrew。请先安装 Node 18+：
  /bin/bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)\" && brew install node"
  fi
fi

# ---------- 5. Claude Code ----------
say "检查 Claude Code"
if command -v claude >/dev/null 2>&1; then
  ok "已安装 $(claude --version 2>/dev/null || echo claude)"
else
  npm install -g @anthropic-ai/claude-code
  command -v claude >/dev/null 2>&1 || die "claude 安装后不在 PATH（npm prefix -g 查看全局 bin 目录）"
  ok "已安装 $(claude --version)"
fi

# ---------- 6. 令牌 ----------
say "检查网关令牌"
TOKEN=""
if [[ -n "$TOKEN_FILE" ]]; then
  [[ -f "$TOKEN_FILE" ]] || die "令牌文件不存在：$TOKEN_FILE"
  TOKEN="$(tr -d '\r\n' < "$TOKEN_FILE")"
elif [[ -f "$ENV_FILE" ]]; then
  TOKEN="$(grep -E '^export ANTHROPIC_AUTH_TOKEN=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
fi
if [[ -z "$TOKEN" ]]; then
  warn "未找到令牌，请在 https://api.tri.local 控制台「令牌」页新建后粘贴（输入不回显）"
  printf '   粘贴 API Key: '
  read -rs TOKEN
  printf '\n'
  [[ -n "$TOKEN" ]] || die "令牌为空"
fi
ok "令牌已就绪（长度 ${#TOKEN}）"

# ---------- 7. 写配置 ----------
say "写入配置 $ENV_FILE"
umask 077
cat > "$ENV_FILE" <<EOF
# Claude Code → TRI AI 网关（api.tri.local）
# 由 install-claude-code-macos.sh 生成；令牌仅存本机，勿入库/外发
export ANTHROPIC_BASE_URL=$BASE_URL
export ANTHROPIC_AUTH_TOKEN=$TOKEN
export ANTHROPIC_MODEL=$MODEL
export ANTHROPIC_SMALL_FAST_MODEL=$SMALL_MODEL
export ANTHROPIC_DEFAULT_SONNET_MODEL=$MODEL
export ANTHROPIC_DEFAULT_OPUS_MODEL=$MODEL
export ANTHROPIC_DEFAULT_HAIKU_MODEL=$MODEL
export NODE_EXTRA_CA_CERTS=$CA_PATH
export CLAUDE_CODE_MAX_CONTEXT_TOKENS=1000000
EOF
chmod 600 "$ENV_FILE"
ok "$ENV_FILE（600）"

# ---------- 8. 写入 shell 启动文件 ----------
say "配置 shell 启动文件"
RC_LINE='[ -f "$HOME/.mm/claude-code" ] && source "$HOME/.mm/claude-code"'
add_rc() {
  local rc="$1"
  [[ -f "$rc" ]] || touch "$rc"
  grep -qF '.mm/claude-code' "$rc" || printf '\n# Claude Code → TRI AI 网关\n%s\n' "$RC_LINE" >> "$rc"
  ok "已配置 $rc"
}
case "$(basename "${SHELL:-/bin/bash}")" in
  zsh)   add_rc "$HOME/.zshrc" ;;
  bash)  add_rc "$HOME/.bash_profile"; add_rc "$HOME/.bashrc" ;;
  *)     add_rc "$HOME/.profile" ;;
esac

# ---------- 9. 冒烟测试 ----------
if [[ "$SKIP_TEST" -eq 1 || "$NETWORK_OK" -eq 0 ]]; then
  warn "跳过冒烟测试（网关不可达）"
else
  say "冒烟测试（claude -p）"
  set -a; . "$ENV_FILE"; set +a
  OUT="$(claude -p "只回复两个字：可用" --max-turns 1 2>&1 || true)"
  if printf '%s' "$OUT" | grep -q '可用'; then
    ok "网关调用成功"
  else
    warn "冒烟测试未拿到预期回复，输出如下："
    printf '%s\n' "$OUT" | tail -8
    warn "不中断安装；可检查令牌分组/模型是否可用"
  fi
fi

say "完成"
cat <<EOF
   安装/配置已就绪：
     - claude:  $(command -v claude) $(claude --version 2>/dev/null || true)
     - 端点:    $BASE_URL
     - 模型:    $MODEL
     - 配置:    $ENV_FILE（600，已写入 shell 启动文件）

   新开一个终端（或执行 source ~/.mm/claude-code）后：
     cd ~/your-project && claude
     claude -p "解释这个仓库"

   切换模型示例：
     $0 --model claude-sonnet-5-5 --small-model claude-haiku-5-5
   （需要该账号有 svip 分组权限）
EOF
