#!/usr/bin/env bash
# 网关客户端环境模板（示例，不含任何令牌）
# 用法：复制到 ~/.config/ai-gateway/env，chmod 600，并由 shell rc source。
# 令牌只放在 ~/.mm/gateway-token（0600），不要写进本文件或仓库。

export ANTHROPIC_BASE_URL="https://api.tri.local"
export ANTHROPIC_AUTH_TOKEN="$(cat "$HOME/.mm/gateway-token")"

export OPENAI_BASE_URL="https://api.tri.local/v1"
export OPENAI_API_KEY="$(cat "$HOME/.mm/gateway-token")"

# 可选：仅对该进程生效的 HTTP(S) 代理（如确有受控出口）
# export HTTPS_PROXY="http://127.0.0.1:8080"
