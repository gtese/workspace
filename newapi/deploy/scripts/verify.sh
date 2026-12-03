#!/usr/bin/env bash
# ============================================================
# New API 端到端验收（在能访问 api.tri.local 的机器上运行）
# 用法：
#   ./verify.sh <token> [base_url] [ca_file]
#   ./verify.sh                 # 只跑无需令牌的检查
# ============================================================
set -uo pipefail

BASE="${2:-https://api.tri.local}"
CA="${3:-}"
TOKEN="${1:-}"
CURL=(curl -s)
[[ -n "$CA" && -f "$CA" ]] && CURL+=(--cacert "$CA")
pass=0; fail=0
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; pass=$((pass+1)); }
bad()  { printf '  \033[31m✗\033[0m %s\n' "$*"; fail=$((fail+1)); }

printf '\n== 站点与健康 ==\n'
code=$("${CURL[@]}" -o /dev/null -w '%{http_code}' "$BASE/api/status")
[[ "$code" == "200" ]] && ok "GET /api/status 200" || bad "GET /api/status $code"

printf '\n== 未授权访问 ==\n'
code=$("${CURL[@]}" -o /dev/null -w '%{http_code}' "$BASE/v1/models")
[[ "$code" == "401" ]] && ok "无令牌访问 /v1/models 返回 401" || bad "无令牌访问 /v1/models 返回 $code"

if [[ -n "$TOKEN" ]]; then
  printf '\n== 令牌能力 ==\n'
  code=$("${CURL[@]}" -H "Authorization: Bearer $TOKEN" -o /tmp/newapi_models.json -w '%{http_code}' "$BASE/v1/models")
  if [[ "$code" == "200" ]]; then
    n=$(python3 -c "import json;print(len(json.load(open('/tmp/newapi_models.json')).get('data',[])))" 2>/dev/null || echo '?')
    ok "/v1/models 200（$n 个模型）"
  else
    bad "/v1/models $code"; cat /tmp/newapi_models.json | head -c 300; echo
  fi

  printf '\n== 流式对话（SSE 不缓冲）==\n'
  model=$(python3 -c "import json;d=json.load(open('/tmp/newapi_models.json'))['data'];print(d[0]['id'] if d else '')" 2>/dev/null || true)
  if [[ -n "${model:-}" ]]; then
    start=$(date +%s)
    out=$("${CURL[@]}" -N --max-time 90 -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
      -d "{\"model\":\"$model\",\"messages\":[{\"role\":\"user\",\"content\":\"ping\"}],\"stream\":true,\"max_tokens\":16}" \
      "$BASE/v1/chat/completions" | head -c 2000)
    dur=$(( $(date +%s) - start ))
    if grep -q 'data:' <<<"$out"; then ok "SSE 有数据（首次响应 ${dur}s，模型 $model）"; else bad "SSE 无数据（模型 $model）"; fi
  else
    bad "模型列表为空，跳过对话测试"
  fi
fi

printf '\n结果：%d 通过，%d 失败\n' "$pass" "$fail"
[[ "$fail" -eq 0 ]]
