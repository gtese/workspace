#!/bin/bash
# ============================================================================
# host-status.sh  —  集群节点资源自助检查
#
# 普通用户即可运行，不需要 sudo。
# 用途：开 Innovus / Calibre 等重负载工具前，先看看这台机器还有多少余量、
#       是谁在占内存、自己的任务有没有被系统 OOM 杀掉。
#
# 位置：/eda/workspace/reports/host-status/host-status.sh
# 版本：1.1  (2026-12-08)
# ============================================================================

set -uo pipefail
VERSION="1.1"

TOPN=10
ONLY_USER=""
WATCH=0
ONLY_OOM=0
USE_COLOR=1
[[ -t 1 ]] || USE_COLOR=0

if [ "$USE_COLOR" = 1 ]; then
    B=$'\033[1m'; D=$'\033[2m'; R=$'\033[31m'; G=$'\033[32m'
    Y=$'\033[33m'; C=$'\033[36m'; N=$'\033[0m'
else
    B=""; D=""; R=""; G=""; Y=""; C=""; N=""
fi

usage() {
    cat <<'EOF'
用法: host-status.sh [选项]

  （无参数）        显示节点资源概览
  -n N             Top 列表显示 N 条（默认 10）
  -u 用户名        只看某个用户的占用
  -o              只看最近 OOM（内存不足被杀的进程）记录
  -w 秒数          循环刷新模式（如 -w 5，Ctrl-C 退出）
  -h, --help       显示本帮助

说明:
  * 所有信息都是只读查询，不修改任何内容，不需要 sudo。
  * 内存数据来自 cgroup（比 ps 累加更准确，含页缓存）。
  * 若提示"无法读取内核日志"，说明该节点限制了 dmesg，请找管理员查询 OOM。

示例:
  host-status.sh                 # 看这台机器整体情况
  host-status.sh -u zhoutao      # 看 zhoutao 占了什么
  host-status.sh -n 20           # Top 20
  host-status.sh -w 5            # 每 5 秒刷新
  host-status.sh -o              # 只查 OOM 记录
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -n) TOPN="${2:-10}"; shift 2 ;;
        -u) ONLY_USER="${2:-}"; shift 2 ;;
        -w) WATCH="${2:-5}"; shift 2 ;;
        -o) ONLY_OOM=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "未知参数: $1（-h 查看帮助）" >&2; exit 1 ;;
    esac
done
[[ "$TOPN" =~ ^[0-9]+$ ]] || { echo "错误: -n 需要数字" >&2; exit 1; }

# ---------------- 显示宽度对齐工具 ----------------
# 中文占 2 个显示列，printf 的 %s 按字节算，这里手动对齐
dispw() {
    local s="$1" b c
    b=$(printf '%s' "$s" | wc -c)
    c=$(printf '%s' "$s" | LC_ALL=C.UTF-8 wc -m 2>/dev/null)
    [ -z "$c" ] && c="$b"
    # UTF-8 中文 3 字节 2 列：显示宽度 = (字节数 + 字符数) / 2
    printf '%d' $(( (b + c) / 2 ))
}
# 左对齐
padw() {
    local s="$1" target="$2" len pad
    len=$(dispw "$s"); pad=$((target-len)); [ "$pad" -lt 0 ] && pad=0
    printf '%s%*s' "$s" "$pad" ''
}
# 右对齐
padl() {
    local s="$1" target="$2" len pad
    len=$(dispw "$s"); pad=$((target-len)); [ "$pad" -lt 0 ] && pad=0
    printf '%*s%s' "$pad" '' "$s"
}

hrb() { awk -v v="$1" 'BEGIN{ if (v>=1073741824) printf "%.1f GB", v/1073741824; else if (v>=1048576) printf "%.0f MB", v/1048576; else printf "%.0f KB", v/1024 }'; }

UP_SEC=$(awk '{print int($1)}' /proc/uptime 2>/dev/null)
BOOT_TS=$(( $(date +%s) - ${UP_SEC:-0} ))
dmesg_ts() { date -d "@$(( BOOT_TS + $1 ))" '+%m-%d %H:%M' 2>/dev/null || echo "?"; }

MEM_TOTAL_KB=$(awk '/^MemTotal:/{print $2}' /proc/meminfo)
MEM_AVAIL_KB=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
SWAP_TOTAL_KB=$(awk '/^SwapTotal:/{print $2}' /proc/meminfo)
SWAP_FREE_KB=$(awk '/^SwapFree:/{print $2}' /proc/meminfo)

pct_of() { awk -v p="$1" -v t="$2" 'BEGIN{ if (t>0) printf "%.1f", p*100/t; else print "0.0" }'; }
pctc() {
    local p="$1"
    awk -v p="$p" 'BEGIN{ if (p>=90) exit 2; else if (p>=75) exit 1; else exit 0 }'
    case $? in
        2) printf "%s%s%%%s" "$R" "$p" "$N" ;;
        1) printf "%s%s%%%s" "$Y" "$p" "$N" ;;
        *) printf "%s%s%%%s" "$G" "$p" "$N" ;;
    esac
}

MEM_TOTAL_B=$(( MEM_TOTAL_KB * 1024 ))
MEM_USED_B=$(( (MEM_TOTAL_KB - MEM_AVAIL_KB) * 1024 ))
MEM_AVAIL_B=$(( MEM_AVAIL_KB * 1024 ))
SWAP_USED_B=$(( (SWAP_TOTAL_KB - SWAP_FREE_KB) * 1024 ))

# ---------------- 各区块 ----------------
show_oom() {
    echo "${B}【最近 OOM 记录】${N} ${D}内存不足时内核会杀掉最大的进程 —— Innovus 突然消失多半是这个原因${N}"
    local raw
    raw=$(dmesg 2>/dev/null | grep -i "Out of memory: Killed process" | tail -"$TOPN")
    if [ -z "$raw" ]; then
        if dmesg >/dev/null 2>&1; then
            echo "  ${G}OK  未发现 OOM 记录（本机内存充足）${N}"
        else
            echo "  ${Y}!!  本机限制读取内核日志，无法查询 OOM，请联系管理员${N}"
        fi
        return
    fi
    echo "  ${R}!! 发现以下任务曾被系统杀掉：${N}"
    printf "  %s %s %s %s\n" "$(padw 时间 12)" "$(padw 进程 20)" "$(padl 被杀时内存 12)" "$(padw 用户 14)"
    echo "$raw" | sed -E 's/^\[ *([0-9]+)\.[0-9]+\].*Killed process [0-9]+ \(([^)]+)\).*anon-rss:([0-9]+)kB.*UID:([0-9]+).*/\1|\2|\3|\4/' \
    | while IFS='|' read -r ts proc rss uid; do
        [ -z "${ts:-}" ] && continue
        local nm; nm=$(getent passwd "$uid" 2>/dev/null | cut -d: -f1)
        printf "  %s %s %s %s\n" \
            "$(padw "$(dmesg_ts "$ts")" 12)" \
            "$(padw "$proc" 20)" \
            "$(padl "$(hrb $((rss*1024)))" 12)" \
            "$(padw "${nm:-uid=$uid}" 14)"
    done
}

show_per_user() {
    echo "${B}【各用户内存占用】${N} ${D}来源 cgroup（含页缓存），比 ps 累加更准${N}"
    local me uid_name rows="" found=0
    me=$(id -un)

    if [ -d /sys/fs/cgroup/memory/user.slice ]; then
        for s in /sys/fs/cgroup/memory/user.slice/user-*.slice; do
            [ -d "$s" ] || continue
            local u=${s##*/user-}; u=${u%.slice}
            [ "$u" = "0" ] && continue
            local v; v=$(cat "$s/memory.usage_in_bytes" 2>/dev/null) || continue
            [ -z "$v" ] && continue
            local nm; nm=$(getent passwd "$u" 2>/dev/null | cut -d: -f1)
            [ -z "$nm" ] && nm="uid=$u"
            [ "$u" = "42" ] && nm="gdm"
            local pc; pc=$(ps -u "$u" --no-headers 2>/dev/null | wc -l)
            rows+="${v}|${nm}|${pc}|${u}"$'\n'; found=1
        done
    elif [ -d /sys/fs/cgroup/user.slice ]; then
        for s in /sys/fs/cgroup/user.slice/user-*.slice; do
            [ -d "$s" ] || continue
            local u=${s##*/user-}; u=${u%.slice}
            [ "$u" = "0" ] && continue
            local v; v=$(cat "$s/memory.current" 2>/dev/null) || continue
            [ -z "$v" ] && continue
            local nm; nm=$(getent passwd "$u" 2>/dev/null | cut -d: -f1)
            [ -z "$nm" ] && nm="uid=$u"
            local pc; pc=$(ps -u "$u" --no-headers 2>/dev/null | wc -l)
            rows+="${v}|${nm}|${pc}|${u}"$'\n'; found=1
        done
    fi

    if [ "$found" = 0 ]; then
        echo "  ${Y}（无法读取 cgroup，改用 ps 汇总，数值偏大）${N}"
        ps -eo user,rss --no-headers 2>/dev/null \
            | awk '{m[$1]+=$2} END{for(u in m) printf "%d|%s|0|?\n", m[u]*1024, u}' \
            | sort -t'|' -k1 -rn | head -15 \
            | while IFS='|' read -r v nm pc u; do
                printf "  %s %s\n" "$(padw "$nm" 16)" "$(padl "$(hrb "$v")" 10)"
            done
        return
    fi

    printf "  %s %s %s %s\n" "$(padw 用户 16)" "$(padl 内存 10)" "$(padl 占比 7)" "$(padl 进程数 7)"
    echo "$rows" | sort -t'|' -k1 -rn | head -20 | while IFS='|' read -r v nm pc u; do
        [ -z "${v:-}" ] && continue
        local pct heavy=""
        pct=$(pct_of "$v" "$MEM_TOTAL_B")
        awk -v p="$pct" 'BEGIN{ exit !(p>=30) }' && heavy=" ${R}<< 占用超过 30%${N}"
        local mark=""; [ "$nm" = "$me" ] && mark=" ${C}<- 你${N}"
        printf "  %s %s %s %s%s%s\n" \
            "$(padw "$nm" 16)" \
            "$(padl "$(hrb "$v")" 10)" \
            "$(padl "${pct}%" 7)" \
            "$(padl "$pc" 7)" \
            "$mark" "$heavy"
    done
}

show_top_proc() {
    local sortkey="$1" title="$2"
    echo "${B}${title}${N}"
    printf "  %s %s %s %s %s %s\n" \
        "$(padw 用户 14)" "$(padw PID 9)" "$(padl 内存 10)" "$(padl CPU% 7)" "$(padw 已运行 12)" "$(padw 程序 16)"
    ps -eo user,pid,rss,pcpu,etime,comm --sort="-$sortkey" --no-headers 2>/dev/null \
        | head -"$TOPN" \
        | while read -r u pid rss cpu etime comm; do
            local m; m=$(hrb $((rss*1024)))
            printf "  %s %s %s %s %s %s\n" \
                "$(padw "$u" 14)" "$(padw "$pid" 9)" "$(padl "$m" 10)" \
                "$(padl "$cpu" 7)" "$(padw "$etime" 12)" "$(padw "$comm" 16)"
        done
}

show_my() {
    local me uid
    me=$(id -un); uid=$(id -u)
    echo "${B}【你的占用】${N} ${D}$me${N}"
    local cnt mem cpu
    read -r cnt mem cpu < <(ps -u "$uid" -o rss=,pcpu= --no-headers 2>/dev/null \
        | awk '{c++; m+=$1; p+=$2} END{printf "%d %.1f %.1f\n", c, m/1048576, p}')
    cnt=${cnt:-0}; mem=${mem:-0}; cpu=${cpu:-0}
    echo "  进程数: ${cnt}   内存合计: ${mem} GB   CPU 合计: ${cpu}%"
    local eda
    eda=$(ps -u "$uid" -o comm= 2>/dev/null | grep -cE 'innovus|pt_shell|calibrewb|calibre|icc2|dc_shell|vcs|verdi|spectre|virtuoso|hspice|xrun|questa')
    [ "${eda:-0}" -gt 0 ] && echo "  其中 EDA 进程: ${eda} 个"
    local sw
    sw=$(for f in /proc/[0-9]*/status; do
            [ "$(stat -c %u "$f" 2>/dev/null)" = "$uid" ] || continue
            awk '/^VmSwap:/{print $2}' "$f" 2>/dev/null
         done | awk '{s+=$1} END{printf "%.1f", s/1048576}')
    if [ -n "${sw:-}" ] && awk -v s="$sw" 'BEGIN{exit !(s>=0.1)}'; then
        echo "  被换出到 swap: ${sw} GB ${Y}（这部分内存访问会很慢）${N}"
    fi
}

show_user_detail() {
    local u="$1" uid
    uid=$(id -u "$u" 2>/dev/null)
    if [ -z "$uid" ]; then echo "  ${R}用户 $u 不存在${N}"; return; fi
    echo "${B}【用户 $u 的占用】${N}"
    local cg=""
    [ -f "/sys/fs/cgroup/memory/user.slice/user-${uid}.slice/memory.usage_in_bytes" ] && \
        cg=$(cat "/sys/fs/cgroup/memory/user.slice/user-${uid}.slice/memory.usage_in_bytes")
    [ -n "$cg" ] && echo "  cgroup 内存占用: $(hrb "$cg")  ($(pct_of "$cg" "$MEM_TOTAL_B")% of 本机内存)"
    echo "  进程数: $(ps -u "$uid" --no-headers 2>/dev/null | wc -l)"
    echo
    printf "  %s %s %s %s %s\n" "$(padw PID 9)" "$(padl 内存 10)" "$(padl CPU% 7)" "$(padw 已运行 12)" "$(padw 程序 16)"
    ps -u "$uid" -o pid,rss,pcpu,etime,comm --sort=-rss --no-headers 2>/dev/null | head -20 \
        | while read -r pid rss cpu etime comm; do
            printf "  %s %s %s %s %s\n" \
                "$(padw "$pid" 9)" "$(padl "$(hrb $((rss*1024)))" 10)" \
                "$(padl "$cpu" 7)" "$(padw "$etime" 12)" "$(padw "$comm" 16)"
        done
}

render() {
    local load cores mem_pct swap_pct
    load=$(cut -d' ' -f1-3 /proc/loadavg)
    cores=$(nproc)
    mem_pct=$(pct_of "$MEM_USED_B" "$MEM_TOTAL_B")
    swap_pct=0
    [ "$SWAP_TOTAL_KB" -gt 0 ] && swap_pct=$(pct_of "$SWAP_USED_B" "$((SWAP_TOTAL_KB*1024))")

    echo
    echo "${B}════════════════════════════════════════════════════════════════════${N}"
    echo "${B} 节点资源状态${N}  ${C}$(hostname -f 2>/dev/null || hostname)${N}"
    echo " $(date '+%Y-%m-%d %H:%M:%S')   $(uptime -p 2>/dev/null | sed 's/^up /已运行 /')   在线 $(who 2>/dev/null | wc -l) 人"
    echo "${B}════════════════════════════════════════════════════════════════════${N}"
    echo

    if [ "$ONLY_OOM" = "1" ]; then show_oom; echo; return; fi
    if [ -n "$ONLY_USER" ]; then show_user_detail "$ONLY_USER"; echo; return; fi

    echo "${B}【负载】${N}"
    echo "  load average: ${load}      CPU 核数: ${cores}"
    echo

    echo "${B}【内存 / Swap】${N}"
    printf "  物理内存: %s 总 / %s 已用 / %s 可用    已用 %s\n" \
        "$(padl "$(hrb "$MEM_TOTAL_B")" 10)" "$(padl "$(hrb "$MEM_USED_B")" 10)" \
        "$(padl "$(hrb "$MEM_AVAIL_B")" 10)" "$(pctc "$mem_pct")"
    if [ "$SWAP_TOTAL_KB" -gt 0 ]; then
        local swarn=""
        awk -v p="$swap_pct" 'BEGIN{exit !(p>=80)}' && swarn="  ${R}!! 很高，整机都会变慢${N}"
        awk -v p="$swap_pct" 'BEGIN{exit !(p>=50 && p<80)}' && swarn="  ${Y}!! 已换出较多，重负载会更慢${N}"
        printf "  Swap    : %s 总 / %s 已用                  已用 %s%s\n" \
            "$(padl "$(hrb $((SWAP_TOTAL_KB*1024)))" 10)" "$(padl "$(hrb "$SWAP_USED_B")" 10)" \
            "$(pctc "$swap_pct")" "$swarn"
    fi
    echo

    show_per_user; echo
    show_top_proc rss "【内存占用 Top $TOPN】"; echo
    show_top_proc pcpu "【CPU 占用 Top $TOPN】"; echo
    show_my; echo
    show_oom; echo

    echo "${D}提示: 重负载作业建议提交到 eda15x 分区（151-155，每台 1900GB 内存 + 112 核）${N}"
    echo "${D}      脚本: /eda/workspace/reports/host-status/host-status.sh     帮助: -h${N}"
    echo
}

if [ "$WATCH" -gt 0 ] 2>/dev/null; then
    while :; do clear; render; echo "${D}每 ${WATCH} 秒刷新，Ctrl-C 退出${N}"; sleep "$WATCH"; done
else
    render
fi
