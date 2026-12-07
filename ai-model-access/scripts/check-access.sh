#!/usr/bin/env bash
# 131-133 三模型接入现状体检（只读）
# 从个人 Mac 执行；依赖免密 SSH（BatchMode）。不读取、不打印任何凭据。
set -uo pipefail

SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=6 -o StrictHostKeyChecking=accept-new -o LogLevel=ERROR)
HOSTS=(131 132 133)

check_remote() {
  local ip="$1"
  ssh "${SSH_OPTS[@]}" "linyiyao@${ip}" '
    printf "hostname=%s\n" "$(hostname)"
    printf "firewalld=%s/%s\n" "$(systemctl is-enabled firewalld 2>/dev/null || echo n/a)" "$(systemctl is-active firewalld 2>/dev/null || echo n/a)"
    printf "dsh=%s\n" "$(dsh --version 2>/dev/null | head -1 || echo none)"
    printf "claude=%s\n" "$("$HOME/.local/bin/claude" --version 2>/dev/null | head -1 || echo none)"
    if ss -tln 2>/dev/null | grep -q ":10808 "; then printf "port10808=yes\n"; else printf "port10808=no\n"; fi
    for u in https://www.baidu.com https://api.anthropic.com https://api.openai.com \
             https://generativelanguage.googleapis.com https://api.modelverse.cn/v1/models \
             https://api.tri.local/; do
      if ! code=$(curl -4 -sS -o /dev/null -w "%{http_code}" --max-time 6 "$u" 2>/dev/null); then code=timeout; fi
      printf "egress %s %s\n" "$u" "$code"
    done
  ' 2>/dev/null
}

printf "%-8s %-10s %-20s %-10s\n" "HOST" "FIREWALLD" "10808" "DSH/CLAUDE"
for h in "${HOSTS[@]}"; do
  out=$(check_remote "172.16.50.$h")
  if [ -z "$out" ]; then
    printf "%-8s %-10s %-20s %-10s\n" "$h" "UNREACHABLE" "-" "-"
    continue
  fi
  fw=$(printf '%s\n' "$out" | sed -n 's/^firewalld=//p')
  p8=$(printf '%s\n' "$out" | sed -n 's/^port10808=//p')
  dsh=$(printf '%s\n' "$out" | sed -n 's/^dsh=//p')
  cl=$(printf '%s\n' "$out" | sed -n 's/^claude=//p')
  printf "%-8s %-10s %-20s %s / %s\n" "$h" "$fw" "$p8" "${dsh:-none}" "${cl:-none}"
  printf '%s\n' "$out" | grep '^egress ' | sed 's/^egress /    /'
done

echo
echo "== 132 代理出口（若 10808 存在） =="
ssh "${SSH_OPTS[@]}" linyiyao@172.16.50.132 '
  if ss -tln 2>/dev/null | grep -q ":10808 "; then
    printf "exit_ip="; curl -sS --max-time 8 -x http://127.0.0.1:10808 https://api.ipify.org 2>/dev/null || echo n/a
    echo
    printf "anthropic_via_proxy="; curl -sS -o /dev/null -w "%{http_code}\n" --max-time 8 -x http://127.0.0.1:10808 https://api.anthropic.com 2>/dev/null || echo timeout
  else
    echo "no 10808 listener"
  fi
' 2>/dev/null
