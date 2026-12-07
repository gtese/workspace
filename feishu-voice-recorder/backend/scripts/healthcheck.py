"""容器健康检查：GET /health，非 200 或数据库不可用则退出 1。

给 compose / Dockerfile 的 HEALTHCHECK 用（不依赖 shell 引号，
避免 podman-compose 把 `python -c "..."` 拼成语法错误的字符串）。
"""

from __future__ import annotations

import json
import urllib.request


def main() -> int:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=3) as resp:
            status = resp.status
            data = json.loads(resp.read().decode() or "{}")
    except Exception as exc:  # noqa: BLE001
        print(f"unhealthy: {exc}")
        return 1
    if status != 200:
        print(f"unhealthy: HTTP {status}")
        return 1
    if not data.get("db_ok", True):
        print(f"unhealthy: db_ok=false {json.dumps(data, ensure_ascii=False)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
