#!/usr/bin/env bash
# 把 workspace 中的 xunzhu 项目发布到独立仓库 https://github.com/gtese/xunzhu
#
# 约定：
#   - workspace 仓库仍是唯一的开发源（符合常驻规范），本脚本只做「已提交快照」的单向镜像；
#   - 使用 git archive 导出，天然只包含被 git 跟踪的文件，.env / 证书 / 教材图片不会外泄；
#   - 不 force push，远端历史线性追加。
#
# 用法：
#   ./sync-xunzhu.sh                      # 用默认提交信息
#   ./sync-xunzhu.sh "feat(xunzhu): ..."  # 指定提交信息
set -euo pipefail

WS="${WORKSPACE_DIR:-$HOME/deepseek/workspace}"
PROJECT="xunzhu"
REMOTE="https://github.com/gtese/xunzhu.git"
MSG="${1:-chore(xunzhu): 同步项目快照}"

if ! git -C "$WS" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "错误：$WS 不是 git 仓库" >&2
  exit 1
fi
if ! git -C "$WS" ls-tree -r --name-only HEAD -- "$PROJECT" | grep -q .; then
  echo "错误：workspace 未跟踪 $PROJECT" >&2
  exit 1
fi

TMP="$(mktemp -d "${TMPDIR:-/tmp}/xunzhu-publish.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

# 1) 只导出被 git 跟踪的文件（HEAD 快照）
mkdir -p "$TMP/src"
git -C "$WS" archive --format=tar HEAD:"$PROJECT" | tar -x -C "$TMP/src"

# 2) 拉取远端并清空工作区（保留 .git），再用快照覆盖
git clone --depth 1 "$REMOTE" "$TMP/repo" >/dev/null 2>&1
find "$TMP/repo" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
cp -R "$TMP/src/." "$TMP/repo/"

cd "$TMP/repo"
git add -A
if git diff --cached --quiet; then
  echo "远端已是最新，无需推送。"
  exit 0
fi

git -c user.name=gtese -c user.email=gtese@msn.com commit -m "$MSG"
git push origin main
echo "已推送到 $REMOTE"
