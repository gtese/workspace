#!/usr/bin/env bash
# 一键静态校验（本机无 Docker 也可运行）
#   1. 所有 shell 脚本 bash -n
#   2. 所有 Python 脚本 ast 解析
#   3. docker-compose.yml 结构与端口/凭据（PyYAML，缺失时用 /tmp venv）
#   4. nginx 关键指令 grep 断言
#   5. Dockerfile / .dockerignore / .env.example 断言
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PASS=0
FAIL=0
ok()  { PASS=$((PASS + 1)); printf 'PASS  %s\n' "$*"; }
bad() { FAIL=$((FAIL + 1)); printf 'FAIL  %s\n' "$*"; }

assert_grep() {
  local file="$1" pattern="$2" desc="$3"
  if [ ! -f "$file" ]; then bad "$desc（文件缺失：$file）"; return; fi
  if grep -Eq -- "$pattern" "$file"; then ok "$desc"; else bad "$desc（未匹配：$pattern）"; fi
}

assert_absent() {
  local file="$1" pattern="$2" desc="$3"
  if [ ! -f "$file" ]; then bad "$desc（文件缺失：$file）"; return; fi
  if grep -Eq -- "$pattern" "$file"; then bad "$desc（命中了禁止模式：$pattern）"; else ok "$desc"; fi
}

echo "== 1. shell 语法（bash -n） =="
for f in scripts/*.sh; do
  if bash -n "$f" 2>/dev/null; then ok "bash -n ${f#./}"; else bad "bash -n ${f#./}"; bash -n "$f" || true; fi
done

echo "== 2. Python 语法（ast） =="
for f in scripts/*.py; do
  if python3 -c 'import ast,sys; ast.parse(open(sys.argv[1], encoding="utf-8").read(), sys.argv[1])' "$f"; then
    ok "ast ${f#./}"
  else
    bad "ast ${f#./}"
  fi
done

echo "== 3. compose 静态校验 =="
COMPOSE="deploy/docker-compose.yml"
if [ ! -f "$COMPOSE" ]; then
  bad "缺少 $COMPOSE"
else
  PYTHON_BIN=""
  if python3 -c 'import yaml' >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
  else
    VENV="${VALIDATE_VENV:-/tmp/xunzhu-validate-venv}"
    if [ ! -x "$VENV/bin/python" ]; then
      echo "  → 创建临时 venv：$VENV"
      python3 -m venv "$VENV"
    fi
    if ! "$VENV/bin/python" -c 'import yaml' >/dev/null 2>&1; then
      echo "  → 安装 PyYAML（aliyun 镜像）"
      "$VENV/bin/pip" install --disable-pip-version-check -q \
        -i https://mirrors.aliyun.com/pypi/simple pyyaml
    fi
    PYTHON_BIN="$VENV/bin/python"
  fi
  if "$PYTHON_BIN" scripts/validate_compose.py -f "$COMPOSE"; then
    ok "validate_compose.py"
  else
    bad "validate_compose.py"
  fi
fi

echo "== 4. nginx 关键指令 =="
NGINX="deploy/nginx-edu.conf"
assert_grep "$NGINX" 'listen 52066 ssl;' 'TLS 监听 52066'
assert_grep "$NGINX" 'http2 on;' 'HTTP/2 开启'
assert_grep "$NGINX" 'server_tokens off;' '隐藏版本号'
assert_grep "$NGINX" 'ssl_certificate ' 'TLS 证书配置'
assert_grep "$NGINX" 'add_header Strict-Transport-Security "max-age=31536000"' 'HSTS 1 年'
assert_grep "$NGINX" 'X-Content-Type-Options "nosniff"' 'nosniff'
assert_grep "$NGINX" 'Referrer-Policy' 'Referrer-Policy'
assert_grep "$NGINX" 'frame-ancestors .*feishu' 'CSP 允许飞书 frame-ancestors'
assert_grep "$NGINX" "style-src 'self' 'unsafe-inline'" 'CSP 允许 inline 样式'
assert_grep "$NGINX" 'font-src .*data:' 'CSP 允许 KaTeX data: 字体'
assert_grep "$NGINX" 'proxy_pass http://edu-api:8000' '/api 反代 edu-api'
assert_grep "$NGINX" 'proxy_pass http://edu-web:80' '/ 反代 edu-web'
assert_grep "$NGINX" 'proxy_buffering off;' 'SSE 关闭响应缓冲'
assert_grep "$NGINX" 'X-Accel-Buffering "no"' 'X-Accel-Buffering no'
assert_grep "$NGINX" 'proxy_request_buffering off;' '上传关闭请求缓冲'
assert_grep "$NGINX" 'proxy_read_timeout 300s;' '读超时 300s'
assert_grep "$NGINX" 'client_max_body_size 300m;' '请求体上限 300m'
assert_grep "$NGINX" 'limit_req_zone .*rate=10r/m;' '登录限流 10r/m'
assert_grep "$NGINX" 'limit_req_zone .*rate=30r/s;' 'API 限流 30r/s'
assert_grep "$NGINX" 'limit_req_status 429;' '限流返回 429'
assert_grep "$NGINX" 'location = /healthz' 'healthz 探针'
assert_grep "$NGINX" 'no-cache' 'index.html no-cache'
assert_grep "$NGINX" 'immutable' 'assets immutable'
if python3 - "$NGINX" <<'PY'
import re, sys
text = re.sub(r"#[^\n]*", "", open(sys.argv[1], encoding="utf-8").read())
if text.count("{") != text.count("}"):
    raise SystemExit(1)
PY
then ok "nginx 花括号配对"; else bad "nginx 花括号不配对"; fi

echo "== 5. Dockerfile / dockerignore / env =="
BE_DOCKER="backend/Dockerfile"
WEB_DOCKER="web/Dockerfile"
assert_grep "$BE_DOCKER" '^FROM python:3\.12-slim$' 'backend 基础镜像 python:3.12-slim'
assert_grep "$BE_DOCKER" 'mirrors\.aliyun\.com/pypi/simple' 'backend pip 阿里云镜像'
assert_grep "$BE_DOCKER" '^USER app$' 'backend 非 root 用户'
assert_grep "$BE_DOCKER" '"uvicorn", "app\.main:app", "--host", "0\.0\.0\.0", "--port", "8000", "--workers", "2"' 'backend uvicorn 2 workers（exec form）'
assert_grep "$BE_DOCKER" '/api/health' 'backend 健康检查 /api/health'
assert_grep "$BE_DOCKER" 'uid 10001|--uid 10001|10001' 'backend 固定 UID 10001'
assert_grep "backend/.dockerignore" '^\.venv/$' '.dockerignore 排除 .venv'
assert_grep "backend/.dockerignore" '^data/$' '.dockerignore 排除 data'
assert_grep "backend/.dockerignore" '^tests/$' '.dockerignore 排除 tests'

assert_grep "$WEB_DOCKER" '^FROM node:22-alpine AS build$' 'web 构建镜像 node:22-alpine'
assert_grep "$WEB_DOCKER" 'registry\.npmmirror\.com' 'web npm 国内镜像'
assert_grep "$WEB_DOCKER" 'npm ci' 'web npm ci'
assert_grep "$WEB_DOCKER" 'npm run build' 'web 构建 dist'
assert_grep "$WEB_DOCKER" '^FROM nginx:1\.27-alpine$' 'web 运行镜像 nginx:1.27-alpine'
assert_grep "$WEB_DOCKER" 'try_files \$uri \$uri/ /index\.html;' 'web history 回退 try_files'
assert_grep "$WEB_DOCKER" '/app/dist' 'web 复制 dist'
assert_grep "web/.dockerignore" '^node_modules/$' 'web .dockerignore 排除 node_modules'

ENV_EXAMPLE="deploy/.env.example"
assert_grep "$ENV_EXAMPLE" '^POSTGRES_PASSWORD=__CHANGE_ME__$' '.env.example PG 密码占位'
assert_grep "$ENV_EXAMPLE" '^REDIS_PASSWORD=__CHANGE_ME__$' '.env.example Redis 密码占位'
assert_grep "$ENV_EXAMPLE" '^APP_SECRET_KEY=__CHANGE_ME__$' '.env.example 主密钥占位'
assert_grep "$ENV_EXAMPLE" '^FEISHU_APP_SECRET=__CHANGE_ME__$' '.env.example 飞书密钥占位'
assert_grep "$ENV_EXAMPLE" '^DASHSCOPE_API_KEY=__CHANGE_ME__$' '.env.example DashScope Key 占位'
assert_grep "$ENV_EXAMPLE" '^AI_MOCK=0$' '.env.example 生产 AI_MOCK=0'
assert_grep "$ENV_EXAMPLE" '^DEV_AUTH=0$' '.env.example 生产 DEV_AUTH=0'
assert_grep "$ENV_EXAMPLE" '^BACKUP_PASS_FILE=' '.env.example 备份口令路径'
assert_grep "$ENV_EXAMPLE" 'HMAC-SHA256' '.env.example 说明子密钥派生'
assert_absent "$ENV_EXAMPLE" '^[A-Z_]*(PASSWORD|SECRET|API_KEY)=[^_$<]' '.env.example 无明文密钥'
assert_absent "$ENV_EXAMPLE" 'sk-[A-Za-z0-9]{20,}' '.env.example 无 sk- key'

echo "== 6. Makefile 目标 =="
for target in help dev test build deploy smoke backup; do
  assert_grep "Makefile" "^${target}:" "Makefile 目标 ${target}"
done

echo
printf '静态校验结果：PASS=%d FAIL=%d\n' "$PASS" "$FAIL"
if [ "$FAIL" -gt 0 ]; then
  echo "存在失败项，请修复后重跑 scripts/validate_static.sh" >&2
  exit 1
fi
echo "全部静态校验通过"
