#!/bin/bash
# 把报表上传到 EDA 集群 NFS 共享盘（/eda/workspace 在所有节点可见）
#
# 用法：
#   ./deploy.sh                                     # 上传 reports/ 下默认报表
#   ./deploy.sh reports/ai-3cloud-nov2026.xlsx      # 上传指定文件
#   DEST=/eda/workspace/reports/llm_statistic/202612 ./deploy.sh
#
# 依赖：到登录节点的 SSH 免密（key）已配置；目标目录需对当前用户可写
set -euo pipefail

HOST="${EDA_HOST:-172.16.50.133}"
USER_="${EDA_USER:-linyiyao}"
DEST="${DEST:-/eda/workspace/reports/llm_statistic/202611}"
BASE="$(cd "$(dirname "$0")" && pwd)"

FILES=("$@")
if [ ${#FILES[@]} -eq 0 ]; then
  FILES=("$BASE/reports/ai-3cloud-nov2026.xlsx" "$BASE/reports/ai-3cloud-nov2026.md")
fi

echo "目标：$USER_@$HOST:$DEST"
scp -o BatchMode=yes -o ConnectTimeout=10 "${FILES[@]}" "$USER_@$HOST:$DEST/"

echo "校验："
for f in "${FILES[@]}"; do
  local_sum=$(md5 -q "$f" 2>/dev/null || md5sum "$f" | cut -d' ' -f1)
  name=$(basename "$f")
  remote_sum=$(ssh -o BatchMode=yes "$USER_@$HOST" "cd '$DEST' && (md5sum '$name' 2>/dev/null | cut -d' ' -f1)")
  if [ "$local_sum" = "$remote_sum" ]; then
    echo "  ✓ $name  md5=$local_sum"
  else
    echo "  ✗ $name  校验失败 local=$local_sum remote=$remote_sum" >&2
    exit 1
  fi
done

ssh -o BatchMode=yes "$USER_@$HOST" "ls -l '$DEST'"
