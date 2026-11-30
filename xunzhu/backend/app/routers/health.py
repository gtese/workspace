from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from app.config import settings
from app.db import SessionLocal
from app.storage import get_storage

router = APIRouter(tags=["health"])


@router.get("/api/health")
def health() -> dict:
    checks = {"db": False, "storage": False, "redis": None, "ai": "mock" if settings.ai_mock else "dashscope"}
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
        checks["db"] = True
    except Exception:  # pragma: no cover
        checks["db"] = False
    try:
        get_storage().root.mkdir(parents=True, exist_ok=True)
        checks["storage"] = True
    except Exception:  # pragma: no cover
        checks["storage"] = False
    if settings.redis_url:
        try:
            from redis import Redis

            Redis.from_url(settings.redis_url, socket_connect_timeout=1).ping()
            checks["redis"] = True
        except Exception:  # pragma: no cover
            checks["redis"] = False
    ok = checks["db"] and checks["storage"] and checks["redis"] is not False
    return {"status": "ok" if ok else "degraded", "version": "0.1.0", "checks": checks}
