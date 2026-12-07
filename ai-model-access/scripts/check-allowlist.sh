#!/usr/bin/env bash
# 出口白名单体检（只读）
# 从 Mac 执行，依赖到 131-133 的免密 SSH。检查：
#   1) 白名单域名是否可达（TLS 握手成功 + 任意 HTTP 状态码）
#   2) 非白名单（example/baidu/1.1.1.1/DoH/80 端口）是否被拒绝
#   3) 可达域名的实际 remote_ip（用于确认是否经 253 出海）
# 用法：bash scripts/check-allowlist.sh
set -uo pipefail

SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=6 -o StrictHostKeyChecking=accept-new -o LogLevel=ERROR)
HOSTS=(131 132 133)
HERE=$(cd "$(dirname "$0")" && pwd)
LIST="$HERE/../deploy/allowlist-domains.txt"

allowed=""
optional=""
while read -r vendor domain level note; do
  case "$vendor" in ''|'#'*) continue ;; esac
  case "$level" in
    required|recommended) allowed="$allowed $domain" ;;
    optional) optional="$optional $domain" ;;
  esac
done < "$LIST"

if [ -z "${allowed// /}" ]; then
  echo "无法解析 $LIST" >&2
  exit 2
fi

REMOTE_SCRIPT=$(cat <<'EOS'
check_allow() {
  local d="$1" out code ip
  out=$(curl -4 -sS -o /dev/null -w "%{http_code} %{remote_ip}" --max-time 8 "https://$d/" 2>/dev/null)
  code=${out%% *}; ip=${out##* }
  [ -z "$code" ] && code=000
  printf "ALLOW|%s|%s|%s\n" "$d" "$code" "$ip"
}
check_deny() {
  local u="$1" code
  code=$(curl -4 -sS -o /dev/null -w "%{http_code}" --max-time 6 "$u" 2>/dev/null) || code=000
  [ -z "$code" ] && code=000
  printf "DENY|%s|%s\n" "$u" "$code"
}
for d in __DOMAINS__; do check_allow "$d"; done
for u in https://example.com/ https://www.baidu.com/ https://1.1.1.1/ "https://dns.google/resolve?name=example.com&type=A" http://api.anthropic.com/; do check_deny "$u"; done
EOS
)

for h in "${HOSTS[@]}"; do
  echo "########## trivm$h ##########"
  script="${REMOTE_SCRIPT/__DOMAINS__/$allowed}"
  out=$(ssh "${SSH_OPTS[@]}" "linyiyao@172.16.50.$h" "bash -s" <<<"$script" 2>/dev/null)
  if [ -z "$out" ]; then
    echo "  UNREACHABLE"
    continue
  fi
  printf '%s\n' "$out" | while IFS='|' read -r kind d code ip; do
    if [ "$kind" = "ALLOW" ]; then
      if [ "$code" = "000" ]; then
        printf '  ✗ %-45s blocked\n' "$d"
      else
        printf '  ✓ %-45s %s  (%s)\n' "$d" "$code" "$ip"
      fi
    else
      if [ "$code" = "000" ]; then
        printf '  ✓ deny %-42s blocked\n' "$d"
      else
        printf '  ✗ deny %-42s STILL REACHABLE (%s)\n' "$d" "$code"
      fi
    fi
  done
done

echo
echo "可选域名（未自动测试）：${optional:-none}"
echo "判定：✓ 白名单可达且非白名单被拒绝，才算通过。"
