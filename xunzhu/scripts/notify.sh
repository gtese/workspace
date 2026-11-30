#!/usr/bin/env bash
# 飞书群机器人告警（供 cron 调用）；webhook 从 600 文件读取，绝不落库/回显
# 用法：scripts/notify.sh "消息文本"
set -euo pipefail

BASE_DIR="${EDU_HOME:-/opt/edu-tutor}"
WEBHOOK_FILE="${FEISHU_WEBHOOK_FILE:-$BASE_DIR/.feishu_webhook}"
MSG="${1:-edu-tutor alert}"

if [ ! -s "$WEBHOOK_FILE" ]; then
  echo "[notify][WARN] 缺少 $WEBHOOK_FILE，跳过告警" >&2
  exit 0
fi
command -v curl >/dev/null 2>&1 || { echo "[notify][WARN] 缺少 curl" >&2; exit 0; }

WEBHOOK="$(cat "$WEBHOOK_FILE")"
# 用 Python 生成合法 JSON，避免消息里的引号/换行破坏请求体
PAYLOAD="$(python3 -c 'import json,sys; print(json.dumps({"msg_type":"text","content":{"text":sys.argv[1]}}, ensure_ascii=False))' "$MSG")"

curl -fsS --max-time 10 -X POST "$WEBHOOK" \
  -H 'Content-Type: application/json' \
  -d "$PAYLOAD" >/dev/null
echo "[notify] 已发送告警"
