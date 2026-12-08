#!/bin/bash
# ============================================================================
# slurm-status.sh  —  Slurm 集群资源与作业状态自助查询
#
# 普通用户即可运行，不需要 sudo。
#
# ★ 本脚本是【纯只读】的，绝不会：
#     - 修改任何 Slurm 配置（不调用 scontrol update / reconfigure）
#     - 提交、取消、挂起任何作业（不调用 sbatch / salloc / scancel / scontrol hold）
#     - 重启任何服务
#   只执行 4 条只读查询命令：sinfo、squeue、scontrol show、scontrol ping
#
# 位置：/eda/workspace/reports/slurm-status/slurm-status.sh
# 版本：1.1  (2026-12-08)
# ============================================================================

set -uo pipefail
VERSION="1.0"

TOPN=10
ONLY_USER=""
WATCH=0
SHOW_QUEUE_ONLY=0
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
用法: slurm-status.sh [选项]

  （无参数）        显示集群分区、节点、队列与自己的作业
  -u 用户名        只看某个用户的作业
  -q              只看队列（排队作业 + 原因）
  -n N             列表显示 N 条（默认 10）
  -w 秒数          循环刷新（如 -w 10，Ctrl-C 退出）
  -h, --help       显示本帮助

说明:
  * 只读查询，不需要 sudo。
  * 分区 eda15x 为默认分区；node154 为独立分区。
  * 单作业时限 5 天 8 小时（5-08:00:00）。

示例:
  slurm-status.sh                # 看全貌
  slurm-status.sh -u $USER       # 只看自己的作业
  slurm-status.sh -q             # 谁在排队、为什么排
  slurm-status.sh -w 10          # 每 10 秒刷新
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -u) ONLY_USER="${2:-}"; shift 2 ;;
        -n) TOPN="${2:-10}"; shift 2 ;;
        -w) WATCH="${2:-10}"; shift 2 ;;
        -q) SHOW_QUEUE_ONLY=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "未知参数: $1（-h 查看帮助）" >&2; exit 1 ;;
    esac
done

# ---------------- 对齐工具（中文按 2 列计）----------------
dispw() {
    local s="$1" b c
    b=$(printf '%s' "$s" | wc -c)
    c=$(printf '%s' "$s" | LC_ALL=C.UTF-8 wc -m 2>/dev/null)
    [ -z "$c" ] && c="$b"
    printf '%d' $(( (b + c) / 2 ))
}
padw() { local s="$1" t="$2" l p; l=$(dispw "$s"); p=$((t-l)); [ "$p" -lt 0 ] && p=0; printf '%s%*s' "$s" "$p" ''; }
padl() { local s="$1" t="$2" l p; l=$(dispw "$s"); p=$((t-l)); [ "$p" -lt 0 ] && p=0; printf '%*s%s' "$p" '' "$s"; }

hrb() { awk -v v="$1" 'BEGIN{ if (v>=1048576) printf "%.1f TB", v/1048576; else if (v>=1024) printf "%.1f GB", v/1024; else printf "%.0f GB", v }'; }
# Slurm 内存单位是 MB
mbr() { awk -v v="$1" 'BEGIN{ if (v>=1048576) printf "%.1f TB", v/1048576; else if (v>=1024) printf "%.0f GB", v/1024; else printf "%.0f MB", v }'; }
numclean() { printf '%s' "$1" | sed 's/[^0-9.].*$//'; }

# Slurm 的作业内存字段是 "500G"/"32G"/"N/A" 这类字符串，需按后缀解析
memfmt() {
    local v="$1" num unit
    case "$v" in
        ""|"N/A"|"0"|"0G") echo "-"; return ;;
    esac
    num=$(printf '%s' "$v" | sed 's/[^0-9.]//g')
    unit=$(printf '%s' "$v" | sed 's/[0-9.]//g' | tr 'a-z' 'A-Z')
    [ -z "$num" ] && { echo "-"; return; }
    case "$unit" in
        K) echo "${num} KB" ;;
        M) echo "${num} MB" ;;
        G) echo "${num} GB" ;;
        T) echo "${num} TB" ;;
        *) echo "${num}" ;;
    esac
}

# 作业名可能含 Tab / 多个空格 / 超长路径，统一清理并截断
trunc() {
    local s="$1" n="${2:-24}"
    s=$(printf '%s' "$s" | tr '\t\r\n' '   ' | tr -s ' ')
    s=${s# }
    s=${s% }
    if [ "$(dispw "$s")" -gt "$n" ]; then
        # 按字符截断后补省略号
        printf '%s…' "${s:0:$((n-1))}"
    else
        printf '%s' "$s"
    fi
}

# ---------------- 前置检查 ----------------
MISSING=""
for c in sinfo squeue scontrol; do
    command -v "$c" >/dev/null 2>&1 || MISSING="$MISSING $c"
done
if [ -n "$MISSING" ]; then
    echo "${R}错误: 当前节点缺少 Slurm 命令:$MISSING${N}" >&2
    echo "      请在登录节点（如 131/132/133/150）或提交节点上运行。" >&2
    exit 1
fi

CTL_HOST=$(scontrol show config 2>/dev/null | awk -F= '/^SlurmctldHost/{gsub(/ /,"",$2); print $2}' | head -1)
[ -z "${CTL_HOST:-}" ] && CTL_HOST=$(scontrol ping 2>/dev/null | head -1 | sed -n 's/.*at \([^ ]*\).*/\1/p')
[ -z "${CTL_HOST:-}" ] && CTL_HOST="unknown"

ME=$(id -un)

# ---------------- 各区块 ----------------
show_partitions() {
    echo "${B}【分区概览】${N} ${D}按节点汇总；「空闲」= 尚未分配的资源${N}"
    local data
    data=$(sinfo -N -h -o "%P|%T|%c|%C|%m|%e" 2>/dev/null)
    if [ -z "$data" ]; then echo "  ${Y}无法读取分区信息${N}"; return; fi

    printf "  %s %s %s %s %s\n" \
        "$(padw 分区 12)" "$(padl 节点空闲/总 12)" "$(padl CPU空闲/总 12)" "$(padl 内存空闲 12)" "$(padw 时限 12)"

    local limit
    limit=$(sinfo -h -o "%P|%l" 2>/dev/null | sort -u | head -1 | cut -d'|' -f2)

    echo "$data" | awk -F'|' '
      { p=$1; tot[p]++; if ($2=="idle") idle[p]++;
        split($4,a,"/"); ctot[p]+=a[4]; cfree[p]+=a[2];
        m[p]+=$5; mfree[p]+=$6 }
      END{ for (p in tot) printf "%s|%d|%d|%d|%d|%d|%d\n", p, idle[p], tot[p], cfree[p], ctot[p], mfree[p], m[p] }' \
    | sort | while IFS='|' read -r p idle tot cfree ctot mfree mtot; do
        local pname="$p"; pname=${pname%\*}
        local star=""; [[ "$p" == *"*" ]] && star=" ${C}(默认)${N}"
        printf "  %s %s %s %s %s%s\n" \
            "$(padw "$pname" 12)" \
            "$(padl "$idle/$tot" 12)" \
            "$(padl "$cfree/$ctot" 12)" \
            "$(padl "$(mbr "$mfree")" 12)" \
            "$(padw "$limit" 12)" "$star"
    done
}

show_nodes() {
    echo "${B}【节点明细】${N} ${D}状态: idle 空闲 / mixed 部分占用 / allocated 满载 / drain 已下线${N}"
    printf "  %s %s %s %s %s %s\n" \
        "$(padw 节点 16)" "$(padw 分区 10)" "$(padw 状态 11)" "$(padl CPU占用/总 12)" "$(padl 内存占用/总 13)" "$(padl 负载 7)"
    sinfo -N -h -o "%N|%P|%T|%c|%C|%m|%e|%O|%E" 2>/dev/null \
        | sort -t. -k4 -n \
        | while IFS='|' read -r node part st cpus cap mem freemem load reason; do
            local used_cpu idle_cpu pname mem_used mem_tot stc
            idle_cpu=$(printf '%s' "$cap" | cut -d/ -f2)
            used_cpu=$(( cpus - idle_cpu ))
            pname=${part%\*}
            local mem_clean; mem_clean=$(numclean "$mem")
            local free_clean; free_clean=$(numclean "$freemem")
            mem_tot=${mem_clean:-0}; mem_used=$(( mem_tot - ${free_clean:-0} ))
            case "$st" in
                idle)   stc="${G}$(padw "$st" 11)${N}" ;;
                mixed)  stc="${Y}$(padw "$st" 11)${N}" ;;
                allocated) stc="${R}$(padw "$st" 11)${N}" ;;
                *)      stc="${R}$(padw "$st" 11)${N}" ;;
            esac
            local extra=""
            [ -n "${reason:-}" ] && [ "$reason" != "none" ] && extra="  ${Y}($reason)${N}"
            printf "  %s %s %s %s %s %s%s\n" \
                "$(padw "$node" 16)" "$(padw "$pname" 10)" "$stc" \
                "$(padl "$used_cpu/$cpus" 12)" \
                "$(padl "$(printf '%.0f/%.0fGB' "$(awk -v m=$mem_used 'BEGIN{print m/1024}')" "$(awk -v m=$mem_tot 'BEGIN{print m/1024}')")" 13)" \
                "$(padl "${load:-?}" 7)" "$extra"
        done
}

show_queue_summary() {
    local total run pend other
    total=$(squeue -h 2>/dev/null | wc -l)
    run=$(squeue -h -t RUNNING 2>/dev/null | wc -l)
    pend=$(squeue -h -t PENDING 2>/dev/null | wc -l)
    other=$(( total - run - pend ))
    echo "${B}【队列概况】${N}"
    echo "  运行中: ${G}${run}${N}    排队中: $( [ "$pend" -gt 0 ] && echo "${Y}${pend}${N}" || echo "0" )    其它: ${other}    合计: ${total}"
    echo
    echo "  ${D}按分区：${N}"
    squeue -h -o "%P|%T" 2>/dev/null | awk -F'|' '{c[$1" "$2]++} END{for(k in c) print k"|"c[k]}' \
        | sort | while IFS='|' read -r k n; do
            local p=${k%% *} st=${k#* }
            printf "    %-12s %-10s %s\n" "$p" "$st" "$n"
        done
    echo
    local mj
    mj=$(squeue -h -u "$ME" 2>/dev/null | wc -l)
    echo "  ${B}你（$ME）的作业: ${mj} 个${N}"
}

show_pending() {
    local pend
    pend=$(squeue -h -t PENDING -o "%r|%u|%j|%P|%C|%V" 2>/dev/null)
    echo "${B}【排队作业】${N} ${D}原因: Resources=等资源 / Priority=优先级不够 / Dependency=等前置作业${N}"
    if [ -z "$pend" ]; then
        echo "  ${G}OK  当前没有排队作业${N}"; return
    fi
    printf "  %s %s %s %s %s %s\n" \
        "$(padw 原因 14)" "$(padw 用户 14)" "$(padw 作业名 22)" "$(padw 分区 10)" "$(padl CPU 6)" "$(padw 提交时间 18)"
    echo "$pend" | awk -F'|' '{print $1"|"$2"|"$3"|"$4"|"$5"|"$6}' | head -"$TOPN" \
        | while IFS='|' read -r why user job part cpu sub; do
            printf "  %s %s %s %s %s %s\n" \
                "$(padw "$why" 14)" "$(padw "$user" 14)" "$(padw "$(trunc "$job" 22)" 22)" \
                "$(padw "$(trunc "$part" 16)" 16)" "$(padl "$cpu" 6)" "$(padw "$sub" 18)"
        done
    local more
    more=$(( $(echo "$pend" | wc -l) - TOPN ))
    [ "$more" -gt 0 ] && echo "  ${D}... 另有 $more 个未显示（用 -n 调整）${N}"
}

show_running() {
    echo "${B}【运行中的作业】${N} ${D}Top $TOPN（按占用 CPU 排序）${N}"
    local run
    run=$(squeue -h -t RUNNING -o "%i|%u|%j|%P|%C|%m|%M|%N" 2>/dev/null | sort -t'|' -k5 -rn | head -"$TOPN")
    if [ -z "$run" ]; then echo "  （无运行中作业）"; return; fi
    printf "  %s %s %s %s %s %s %s\n" \
        "$(padw 作业号 8)" "$(padw 用户 14)" "$(padw 作业名 26)" "$(padw 分区 16)" "$(padl CPU 5)" "$(padl 内存 9)" "$(padw 已运行 12)"
    echo "$run" | while IFS='|' read -r jid user job part cpu mem tm node; do
        printf "  %s %s %s %s %s %s %s\n" \
            "$(padw "$jid" 8)" "$(padw "$user" 14)" "$(padw "$(trunc "$job" 26)" 26)" \
            "$(padw "$part" 16)" \
            "$(padl "$cpu" 5)" "$(padl "$(memfmt "$mem")" 9)" "$(padw "$tm" 12)"
    done
}

show_my_jobs() {
    local u="${1:-$ME}"
    echo "${B}【用户 $u 的作业】${N}"
    local list
    list=$(squeue -h -u "$u" -o "%i|%j|%P|%T|%C|%m|%M|%R" 2>/dev/null)
    if [ -z "$list" ]; then
        echo "  ${D}当前没有作业${N}"; return
    fi
    printf "  %s %s %s %s %s %s %s %s\n" \
        "$(padw 作业号 8)" "$(padw 作业名 26)" "$(padw 分区 16)" "$(padw 状态 10)" \
        "$(padl CPU 5)" "$(padl 内存 9)" "$(padw 已运行 12)" "$(padw 节点/原因 18)"
    echo "$list" | while IFS='|' read -r jid job part st cpu mem tm place; do
        local sc="$st"
        case "$st" in
            RUNNING) sc="${G}${st}${N}" ;;
            PENDING) sc="${Y}${st}${N}" ;;
            *)       sc="${R}${st}${N}" ;;
        esac
        printf "  %s %s %s %s %s %s %s %s\n" \
            "$(padw "$jid" 8)" "$(padw "$(trunc "$job" 26)" 26)" "$(padw "$part" 16)" \
            "$(padw "$sc" 10)" "$(padl "$cpu" 5)" "$(padl "$(memfmt "$mem")" 9)" \
            "$(padw "$tm" 12)" "$(padw "$(trunc "$place" 18)" 18)"
    done
}

render() {
    echo
    echo "${B}════════════════════════════════════════════════════════════════════${N}"
    echo "${B} Slurm 集群状态${N}  ${C}${CTL_HOST}${N}"
    echo " $(date '+%Y-%m-%d %H:%M:%S')"
    echo "${B}════════════════════════════════════════════════════════════════════${N}"
    echo

    if [ "$SHOW_QUEUE_ONLY" = "1" ]; then
        show_queue_summary; echo
        show_pending; echo
        show_my_jobs; echo
        return
    fi

    if [ -n "$ONLY_USER" ]; then
        show_my_jobs "$ONLY_USER"; echo
        return
    fi

    show_partitions; echo
    show_nodes; echo
    show_queue_summary; echo
    show_pending; echo
    show_running; echo
    show_my_jobs; echo

    echo "${D}常用命令：${N}"
    echo "${D}  提交: sbatch job.sh | salloc -p eda15x -c 4 --mem=32G -t 24:00:00${N}"
    echo "${D}  查看: squeue -u \$USER | scontrol show job <作业号> | scancel <作业号>${N}"
    echo "${D}  图形: innovus-gui-15x.sh / verdi-gui-15x.sh（在 /eda/workspace/share/）${N}"
    echo "${D}  帮助: slurm-status.sh -h${N}"
    echo
}

if [ "$WATCH" -gt 0 ] 2>/dev/null; then
    while :; do clear; render; echo "${D}每 ${WATCH} 秒刷新，Ctrl-C 退出${N}"; sleep "$WATCH"; done
else
    render
fi
