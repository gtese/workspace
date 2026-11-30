#!/usr/bin/env python3
"""静态校验 deploy/docker-compose.yml（无需 Docker）。

检查项：
  1. 必备服务齐全，edu-net 网络、restart、mem_limit、json-file 日志
  2. 端口：仅 52066 对外；其余发布端口必须绑 127.0.0.1/::1
  3. PG 调优参数、shm_size、healthcheck；Redis noeviction + AOF + healthcheck
  4. api/worker 同镜像、build 上下文、.env 注入、依赖 healthy
  5. 无明文口令/密钥、无 privileged/host 网络/docker.sock 挂载
退出码：0 通过；1 校验失败；2 环境缺少 PyYAML。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

REQUIRED_SERVICES = [
    "edu-postgres",
    "edu-redis",
    "edu-nginx",
    "edu-web",
    "edu-api",
    "edu-parse-worker",
]

SECRET_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)",
    re.IGNORECASE,
)
RAW_SECRET_PATTERNS = [
    re.compile(r"__CHANGE_ME__"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
]

failures: list[str] = []


def ok(msg: str) -> None:
    print(f"[OK]   {msg}")


def fail(msg: str) -> None:
    failures.append(msg)
    print(f"[FAIL] {msg}")


def is_interpolation(value: Any) -> bool:
    return isinstance(value, str) and bool(re.search(r"\$\{[^}]+\}", value))


def normalize(value: Any) -> str:
    return str(value).strip().lower()


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def check_ports(service: str, ports: Any) -> None:
    """解析 short/long 两种 ports 语法，校验对外暴露。"""
    for entry in as_list(ports):
        host_ip = "0.0.0.0"
        published: int | None = None
        target: int | None = None

        if isinstance(entry, int):
            published = target = entry
        elif isinstance(entry, str):
            spec = entry.split("/", 1)[0]
            parts = spec.split(":")
            try:
                if len(parts) == 3:
                    host_ip, host_port, container_port = parts
                    published, target = int(host_port), int(container_port)
                elif len(parts) == 2:
                    host_ip = "0.0.0.0"
                    published, target = int(parts[0]), int(parts[1])
                elif len(parts) == 1:
                    published = target = int(parts[0])
                else:
                    raise ValueError
            except ValueError:
                fail(f"{service} 端口格式无法解析：{entry!r}")
                continue
        elif isinstance(entry, dict):
            host_ip = str(entry.get("host_ip", "0.0.0.0"))
            try:
                published = int(entry.get("published")) if entry.get("published") is not None else None
                target = int(entry.get("target")) if entry.get("target") is not None else None
            except (TypeError, ValueError):
                fail(f"{service} long syntax 端口无法解析")
                continue
        else:
            fail(f"{service} 端口类型不支持：{type(entry).__name__}")
            continue

        if published is None:
            continue

        loopback = host_ip in {"127.0.0.1", "::1", "[::1]"}
        wildcard = host_ip in {"0.0.0.0", "", "::", "[::]"}

        if published == 52066:
            if service != "edu-nginx":
                fail(f"{service} 占用了对外端口 52066（只允许 edu-nginx）")
            elif not wildcard:
                fail(f"edu-nginx 的 52066 必须监听 0.0.0.0，当前 host_ip={host_ip}")
            elif target != 52066:
                fail(f"edu-nginx 52066 映射的容器端口应为 52066，当前 {target}")
            else:
                ok(f"端口：edu-nginx 0.0.0.0:52066 → {target}")
        elif wildcard:
            fail(f"{service} 端口 {published} 对外监听 {host_ip}，必须改绑 127.0.0.1")
        elif not loopback:
            fail(f"{service} 端口 {published} 绑定了非回环地址 {host_ip}")
        else:
            ok(f"端口：{service} {host_ip}:{published} → {target}")


def check_env(service: str, env: Any) -> None:
    if isinstance(env, dict):
        for key, value in env.items():
            if SECRET_KEY_RE.search(str(key)) and not is_interpolation(value) and str(value) != "":
                fail(f"{service}.environment.{key} 不是 ${{VAR}} 插值（疑似明文）")
    elif isinstance(env, list):
        for item in env:
            if not isinstance(item, str) or "=" not in item:
                continue
            key, value = item.split("=", 1)
            if SECRET_KEY_RE.search(key) and not is_interpolation(value) and value != "":
                fail(f"{service}.environment 中 {key} 不是 ${{VAR}} 插值（疑似明文）")


def check_command_secrets(service: str, command: Any) -> None:
    cmd = as_list(command)
    for idx, item in enumerate(cmd):
        if item in {"--requirepass", "--masterauth"}:
            if idx + 1 >= len(cmd) or not is_interpolation(cmd[idx + 1]):
                fail(f"{service}.command 的 {item} 后必须是 ${{REDIS_PASSWORD}} 插值")


def main() -> int:
    parser = argparse.ArgumentParser(description="静态校验 edu-tutor compose")
    default_path = Path(__file__).resolve().parent.parent / "deploy" / "docker-compose.yml"
    parser.add_argument("-f", "--file", default=str(default_path), help="compose 文件路径")
    args = parser.parse_args()

    try:
        import yaml  # noqa: PLC0415
    except ImportError:
        print(
            "缺少 PyYAML。请用临时 venv：\n"
            "  python3 -m venv /tmp/xunzhu-validate-venv\n"
            "  /tmp/xunzhu-validate-venv/bin/pip install -i https://mirrors.aliyun.com/pypi/simple pyyaml\n"
            "  /tmp/xunzhu-validate-venv/bin/python scripts/validate_compose.py",
            file=sys.stderr,
        )
        return 2

    path = Path(args.file)
    if not path.is_file():
        print(f"文件不存在：{path}", file=sys.stderr)
        return 1
    raw = path.read_text(encoding="utf-8")

    for pattern in RAW_SECRET_PATTERNS:
        if pattern.search(raw):
            fail(f"compose 文本命中敏感信息模式：{pattern.pattern}")

    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        print(f"YAML 解析失败：{exc}", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print("compose 顶层不是 mapping", file=sys.stderr)
        return 1

    if data.get("name") != "edu-tutor":
        fail("顶层 name 必须为 edu-tutor")

    services = data.get("services") or {}
    if not isinstance(services, dict):
        print("services 不是 mapping", file=sys.stderr)
        return 1

    missing = [name for name in REQUIRED_SERVICES if name not in services]
    if missing:
        fail(f"缺少服务：{', '.join(missing)}")
    else:
        ok(f"服务齐全：{', '.join(REQUIRED_SERVICES)}")

    networks = data.get("networks") or {}
    if not isinstance(networks, dict) or "edu-net" not in networks:
        fail("缺少顶层 networks.edu-net")
    else:
        net = networks["edu-net"] or {}
        if net.get("name") != "edu-net":
            fail("networks.edu-net.name 必须为 edu-net")
        else:
            ok("网络：edu-net 独立 bridge")

    for name in REQUIRED_SERVICES:
        svc = services.get(name)
        if not isinstance(svc, dict):
            continue
        if svc.get("restart") != "unless-stopped":
            fail(f"{name}.restart 必须为 unless-stopped")
        if not svc.get("mem_limit"):
            fail(f"{name} 缺少 mem_limit")
        logging = svc.get("logging") or {}
        if logging.get("driver") != "json-file":
            fail(f"{name}.logging.driver 必须为 json-file")
        else:
            options = logging.get("options") or {}
            if not options.get("max-size") or not options.get("max-file"):
                fail(f"{name}.logging 缺少 max-size/max-file")
        svc_networks = svc.get("networks")
        if isinstance(svc_networks, dict):
            has_net = "edu-net" in svc_networks
        else:
            has_net = "edu-net" in as_list(svc_networks)
        if not has_net:
            fail(f"{name} 未接入 edu-net")
        if svc.get("network_mode") == "host":
            fail(f"{name} 不允许使用 host 网络")
        if svc.get("privileged") is True:
            fail(f"{name} 不允许 privileged")
        for volume in as_list(svc.get("volumes")):
            vol = volume if isinstance(volume, str) else str((volume or {}).get("source", ""))
            if "docker.sock" in vol:
                fail(f"{name} 不允许挂载 docker.sock")

    # ---- 端口 ----
    for name in REQUIRED_SERVICES:
        svc = services.get(name) or {}
        check_ports(name, svc.get("ports"))

    # ---- PostgreSQL ----
    pg = services.get("edu-postgres") or {}
    if pg.get("image") != "pgvector/pgvector:pg16":
        fail("edu-postgres.image 必须为 pgvector/pgvector:pg16")
    pg_cmd = " ".join(str(x) for x in as_list(pg.get("command")))
    for token in ("shared_buffers=384MB", "work_mem=16MB", "maintenance_work_mem=256MB"):
        if token not in pg_cmd:
            fail(f"edu-postgres.command 缺少 {token}")
        else:
            ok(f"postgres 调优：{token}")
    if "256" not in normalize(pg.get("shm_size", "")):
        fail("edu-postgres.shm_size 必须为 256mb")
    else:
        ok("postgres shm_size=256mb")
    pg_health = str((pg.get("healthcheck") or {}).get("test", ""))
    if "pg_isready" not in pg_health:
        fail("edu-postgres 缺少 pg_isready healthcheck")
    else:
        ok("postgres healthcheck pg_isready")

    # ---- Redis ----
    redis = services.get("edu-redis") or {}
    redis_cmd = " ".join(str(x) for x in as_list(redis.get("command")))
    if "--maxmemory-policy noeviction" not in redis_cmd:
        fail("edu-redis.command 缺少 --maxmemory-policy noeviction（队列安全）")
    else:
        ok("redis：noeviction（队列键不被淘汰）")
    if "--appendonly yes" not in redis_cmd:
        fail("edu-redis.command 必须保留 --appendonly yes（AOF）")
    else:
        ok("redis：AOF 开启")
    if "--maxmemory 192mb" not in redis_cmd:
        fail("edu-redis.command 缺少 --maxmemory 192mb")
    redis_health = str((redis.get("healthcheck") or {}).get("test", ""))
    if "redis-cli" not in redis_health or "ping" not in redis_health:
        fail("edu-redis 缺少 redis-cli ping healthcheck")
    else:
        ok("redis healthcheck ping")

    # ---- Nginx ----
    nginx = services.get("edu-nginx") or {}
    if nginx.get("image") != "nginx:1.27-alpine":
        fail("edu-nginx.image 必须为 nginx:1.27-alpine")
    nginx_vols = " ".join(str(v) for v in as_list(nginx.get("volumes")))
    if "./certs" not in nginx_vols:
        fail("edu-nginx 未挂载 ./certs")
    if "./nginx/conf.d" not in nginx_vols:
        fail("edu-nginx 未挂载 ./nginx/conf.d")
    if nginx_vols and "./certs" in nginx_vols and "./nginx/conf.d" in nginx_vols:
        ok("nginx 挂载 certs 与 conf.d")

    # ---- Web / API / Worker ----
    web = services.get("edu-web") or {}
    web_build = web.get("build") or {}
    web_ctx = str(web_build.get("context", "")).strip().rstrip("/")
    if not isinstance(web_build, dict) or web_ctx not in {"./web", "web"}:
        fail("edu-web.build.context 必须为 ./web")
    else:
        ok("web 构建上下文：./web")
    if "80" not in {str(x) for x in as_list(web.get("expose"))}:
        fail("edu-web 必须 expose 80")

    api = services.get("edu-api") or {}
    api_build = api.get("build") or {}
    api_ctx = str(api_build.get("context", "")).strip().rstrip("/")
    if not isinstance(api_build, dict) or api_ctx not in {"./backend", "backend"}:
        fail("edu-api.build.context 必须为 ./backend")
    else:
        ok("api 构建上下文：./backend")
    if ".env" not in {str(x) for x in as_list(api.get("env_file"))}:
        fail("edu-api 必须通过 env_file 注入 .env")
    else:
        ok("api env_file: .env")
    api_dep = api.get("depends_on") or {}
    for dep in ("edu-postgres", "edu-redis"):
        if not isinstance(api_dep, dict) or (api_dep.get(dep) or {}).get("condition") != "service_healthy":
            fail(f"edu-api 必须 depends_on {dep} (service_healthy)")
    else:
        ok("api 依赖 postgres/redis healthy")
    api_vols = " ".join(str(v) for v in as_list(api.get("volumes")))
    if "./data/files" not in api_vols:
        fail("edu-api 未挂载 ./data/files（本地存储）")

    worker = services.get("edu-parse-worker") or {}
    if worker.get("image") != api.get("image"):
        fail("edu-parse-worker 必须复用 edu-api 同一镜像")
    else:
        ok(f"worker 复用镜像：{api.get('image')}")
    worker_cmd = [str(x) for x in as_list(worker.get("command"))]
    if worker_cmd != ["python", "-m", "app.workers.worker", "parse"]:
        fail("edu-parse-worker.command 必须为 python -m app.workers.worker parse")
    else:
        ok("worker command：parse 队列")
    if "1" not in {
        str((worker.get("environment") or {}).get("PARSE_WORKER_CONCURRENCY", ""))
    }:
        fail("edu-parse-worker 必须设置 PARSE_WORKER_CONCURRENCY=1")
    worker_dep = worker.get("depends_on") or {}
    for dep in ("edu-postgres", "edu-redis"):
        if not isinstance(worker_dep, dict) or (worker_dep.get(dep) or {}).get("condition") != "service_healthy":
            fail(f"edu-parse-worker 必须 depends_on {dep} (service_healthy)")
    worker_vols = " ".join(str(v) for v in as_list(worker.get("volumes")))
    if "./data/files" not in worker_vols:
        fail("edu-parse-worker 未挂载 ./data/files")

    # ---- 凭据扫描 ----
    for name, svc in services.items():
        if not isinstance(svc, dict):
            continue
        check_env(name, svc.get("environment"))
        check_command_secrets(name, svc.get("command"))
    ok("environment 中的口令/密钥均为 ${VAR} 插值")

    print()
    if failures:
        print(f"校验失败：{len(failures)} 项")
        return 1
    print("校验通过：compose 结构、端口、资源、队列安全与凭据占位均符合约定")
    return 0


if __name__ == "__main__":
    sys.exit(main())
