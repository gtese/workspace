#!/usr/bin/env bash
# 上线后本机冒烟：nginx 健康、API 健康、登录失败路径、静态首页
# 默认 --resolve 到 127.0.0.1（绕过内网 NAT 回环），并严格校验 TLS 证书
set -euo pipefail

ENV_FILE="${EDU_HOME:-/opt/edu-tutor}/.env"
if [ -r "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

BASE_URL="${SMOKE_BASE_URL:-https://edu.v2txt.cn:52066}"
SMOKE_RESOLVE="${SMOKE_RESOLVE:-1}"
SMOKE_INSECURE="${SMOKE_INSECURE:-0}"

CURL=(curl -sS --max-time 15)
if [ "$SMOKE_RESOLVE" = "1" ]; then
  CURL+=(--resolve edu.v2txt.cn:52066:127.0.0.1)
fi
if [ "$SMOKE_INSECURE" = "1" ]; then
  CURL+=(-k)
fi

TMP_BODY="$(mktemp "${TMPDIR:-/tmp}/edu-smoke.XXXXXX")"
trap 'rm -f "$TMP_BODY"' EXIT

PASS=0
FAIL=0

ok()   { PASS=$((PASS + 1)); printf 'PASS  %s\n' "$*"; }
bad()  { FAIL=$((FAIL + 1)); printf 'FAIL  %s\n' "$*"; }

# fetch <url> <extra curl args...>：输出 HTTP 状态码，响应体写入 $TMP_BODY
fetch() {
  local url="$1"; shift
  local code
  code="$("${CURL[@]}" -o "$TMP_BODY" -w '%{http_code}' "$@" "$url")" || code="000"
  printf '%s' "$code"
}

check_code() {
  local name="$1" expected="$2" code="$3"
  if [ "$code" = "$expected" ]; then ok "$name (HTTP $code)"; else bad "$name（期望 $expected，实际 $code）"; fi
}

# 1. nginx /healthz
code="$(fetch "$BASE_URL/healthz")"
if [ "$code" = "200" ] && grep -q 'edu-tutor-nginx-ok' "$TMP_BODY"; then
  ok "nginx /healthz"
else
  bad "nginx /healthz（HTTP $code，正文见下）"
  sed -n '1,3p' "$TMP_BODY" >&2 || true
fi

# 2. API /api/health 且 status=ok
code="$(fetch "$BASE_URL/api/health")"
if [ "$code" = "200" ] && grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"' "$TMP_BODY"; then
  ok "API /api/health status=ok"
else
  bad "API /api/health（HTTP $code）"
  sed -n '1,5p' "$TMP_BODY" >&2 || true
fi

# 3. 登录失败路径：非法 refresh_token 必须 4xx（401/400/422），不能 200/5xx
code="$(fetch "$BASE_URL/api/auth/refresh" -X POST -H 'Content-Type: application/json' -d '{"refresh_token":"invalid-smoke-token"}')"
case "$code" in
  400|401|403|422) ok "登录失败路径 /api/auth/refresh 返回 $code" ;;
  *) bad "登录失败路径 /api/auth/refresh（实际 $code，期望 400/401/403/422）" ;;
esac

# 4. 静态首页
code="$(fetch "$BASE_URL/")"
ctype="$("${CURL[@]}" -o /dev/null -D - "$BASE_URL/" 2>/dev/null | tr -d '\r' | awk -F': ' 'tolower($1)=="content-type"{print tolower($2); exit}')"
if [ "$code" = "200" ] && printf '%s' "$ctype" | grep -q 'text/html'; then
  ok "静态首页 / (HTTP 200, $ctype)"
else
  bad "静态首页 /（HTTP $code，Content-Type: ${ctype:-未知}）"
fi

# 5. index.html 不应被缓存
cache_ctl="$("${CURL[@]}" -o /dev/null -D - "$BASE_URL/index.html" 2>/dev/null | tr -d '\r' | awk -F': ' 'tolower($1)=="cache-control"{print $2; exit}')"
if printf '%s' "$cache_ctl" | grep -qi 'no-cache'; then
  ok "index.html Cache-Control: $cache_ctl"
else
  bad "index.html 缺少 no-cache（实际：${cache_ctl:-无}）"
fi

printf '\n结果：PASS=%d FAIL=%d\n' "$PASS" "$FAIL"
if [ "$FAIL" -gt 0 ]; then
  printf '排查：docker compose ps；docker compose logs --tail=100 edu-api edu-nginx\n' >&2
  exit 1
fi
