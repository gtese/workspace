# xunzhu 后端镜像（API 与 RQ parse worker 共用）
# 构建上下文：backend/（compose 中 build: ./backend）
# 内网环境：PyPI 统一走 mirrors.aliyun.com；基础镜像由 deploy.sh 经 docker.1ms.run 预拉并打短标签。
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Shanghai \
    FORWARDED_ALLOW_IPS="*"

WORKDIR /app

# 先装依赖，代码变更可复用缓存
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir \
        --index-url https://mirrors.aliyun.com/pypi/simple \
        --timeout 60 --retries 3 \
        -r requirements.txt

# 非 root 运行；UID/GID 固定为 10001，备份恢复后按此属主修复 data/files
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin app

COPY --chown=app:app . .

# 本地卷挂载点：容器内与宿主 /opt/edu-tutor/data/files 对齐（STORAGE_LOCAL_DIR）
RUN mkdir -p /opt/edu-tutor/data/files \
    && chown -R app:app /opt/edu-tutor

USER app

EXPOSE 8000

# 健康检查走 /api/health，并要求 status=ok（degraded 视为不健康）
HEALTHCHECK --interval=30s --timeout=6s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import json,urllib.request,sys; d=json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)); sys.exit(0 if d.get('status') == 'ok' else 1)"]

# 生产固定 2 worker；解析任务由独立 RQ worker 承担
# 等价命令：uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
