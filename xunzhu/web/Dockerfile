# xunzhu H5 前端镜像（Vite 构建 → nginx 静态托管）
# 构建上下文：web/（compose 中 build: ./web）
# 内网环境：npm 走 registry.npmmirror.com；node/nginx 基础镜像由 deploy.sh 经 docker.1ms.run 预拉。

FROM node:22-alpine AS build

WORKDIR /app

# 固定内网可用 registry；--no-audit 避免构建期访问审计接口
RUN npm config set registry https://registry.npmmirror.com

COPY package*.json ./
RUN if [ -f package-lock.json ]; then \
        npm ci --no-audit --no-fund; \
    else \
        npm install --no-audit --no-fund; \
    fi

COPY . .
RUN npm run build

FROM nginx:1.27-alpine

# 静态站点内部配置：hash 路由为主，仍保留 history 回退（try_files）
# 缓存头（index.html no-cache / assets immutable）由外层 edu-nginx 统一加，避免双写
RUN rm -f /etc/nginx/conf.d/default.conf \
    && printf '%s\n' \
        'server {' \
        '    listen 80;' \
        '    server_name _;' \
        '    server_tokens off;' \
        '    root /usr/share/nginx/html;' \
        '    index index.html;' \
        '' \
        '    location = /healthz {' \
        '        access_log off;' \
        '        default_type text/plain;' \
        '        return 200 "edu-web-ok\n";' \
        '    }' \
        '' \
        '    # 带 hash 的构建产物缺失时返回 404，避免把 index.html 当 JS/CSS 返回' \
        '    location /assets/ {' \
        '        try_files $uri =404;' \
        '    }' \
        '' \
        '    # hash 路由不会产生深链请求；仍按 SPA 回退，兼容未来 history 模式' \
        '    location / {' \
        '        try_files $uri $uri/ /index.html;' \
        '    }' \
        '}' > /etc/nginx/conf.d/default.conf \
    && nginx -t

COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1/healthz || exit 1

CMD ["nginx", "-g", "daemon off;"]
