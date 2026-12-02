"""无需鉴权的公开配置（前端运行时读取，避免把 appId 打进构建产物）。"""
from __future__ import annotations

from fastapi import APIRouter

from app.config import settings

router = APIRouter(prefix="/api/public", tags=["public"])


@router.get("/config")
def public_config() -> dict:
    return {
        "app_name": settings.app_name,
        "feishu_app_id": settings.feishu_app_id or "",
        "public_base_url": settings.public_base_url,
    }
