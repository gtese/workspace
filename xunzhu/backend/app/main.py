"""FastAPI 应用入口。"""
from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai.client import AIError
from app.config import settings
from app.db import init_db
from app.errors import AppError

logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("xunzhu")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.app_env != "test":
        init_db()
        logger.info("database ready: %s", "postgres" if settings.is_postgres else "sqlite")
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="xunzhu · 教材知识库与作业辅导",
        version="0.1.0",
        docs_url="/api/docs" if settings.debug else None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        return response

    @app.exception_handler(AIError)
    async def ai_error_handler(_request: Request, exc: AIError):
        return JSONResponse(
            status_code=503,
            content={"detail": str(exc), "code": "ai_unavailable"},
        )

    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code},
            headers={"x-error-code": exc.code},
        )

    from app.routers import (
        admin,
        attempts,
        auth,
        exercises,
        files,
        health,
        invites,
        jobs,
        me,
        mistakes,
        parent,
        public,
        qa,
        stats,
        textbooks,
    )

    for module in (
        health,
        auth,
        me,
        textbooks,
        jobs,
        exercises,
        attempts,
        qa,
        mistakes,
        stats,
        parent,
        admin,
        files,
        public,
        invites,
    ):
        app.include_router(module.router)
    return app


app = create_app()
