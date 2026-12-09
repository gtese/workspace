#!/bin/bash
# 在桌面 VM 上建立 Codex 共享入口软链（可重复执行，不需要 /eda/apps 可写）
set -e
sudo ln -sfn /eda/apps/codex/bin/codex-ds /usr/local/bin/codex-ds
sudo ln -sfn /eda/apps/codex/bin/codex-ds /usr/local/bin/codex
echo "已建立：/usr/local/bin/codex -> /eda/apps/codex/bin/codex-ds"
