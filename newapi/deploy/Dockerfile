# ============================================================
# 仅在官方镜像上追加企业根 CA（访问 sso.tri.local 需要）
# 不修改产品代码；版本与 compose.yaml 中 pin 的 tag 保持一致。
# ============================================================
ARG NEWAPI_BASE_IMAGE=docker.1panel.live/calciumion/new-api:v1.0.0-rc.52
FROM ${NEWAPI_BASE_IMAGE}

COPY certs/tri.local_ca.crt /usr/local/share/ca-certificates/tri-ca.crt

RUN set -eux; \
    if command -v update-ca-certificates >/dev/null 2>&1; then \
        update-ca-certificates; \
    else \
        cat /usr/local/share/ca-certificates/tri-ca.crt >> /etc/ssl/certs/ca-certificates.crt; \
    fi
