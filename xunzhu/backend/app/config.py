"""应用配置：全部来自环境变量 / .env，不写死任何凭据。"""
from __future__ import annotations

import hashlib
import hmac
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR / ".env", PROJECT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "xunzhu"
    app_env: str = "development"
    debug: bool = False
    public_base_url: str = "http://127.0.0.1:8001"
    frontend_base_url: str = ""
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    database_url: str = f"sqlite:///{BACKEND_DIR / 'data' / 'app.db'}"
    redis_url: str = ""

    app_secret_key: str = "dev-only-change-me"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 7

    feishu_app_id: str = ""
    feishu_app_secret: str = ""
    feishu_redirect_uri: str = ""

    dev_auth: bool = True
    dev_admin_open_id: str = ""

    ai_mock: bool = True
    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen-plus"
    hard_model: str = "qwen-max"
    vlm_model: str = "qwen-vl-max"
    ocr_model: str = "qwen-vl-ocr"
    embedding_model: str = "text-embedding-v3"
    embedding_dim: int = 1024
    tts_model: str = "cosyvoice-v1"
    tts_voice: str = "longxiaochun"

    storage_backend: str = "local"
    storage_local_dir: str = "./data/files"

    max_upload_mb: int = 1024
    max_image_mb: int = 8
    max_images_per_exercise: int = 9
    image_max_side: int = 2000
    image_max_pixels: int = 40_000_000

    daily_budget_cny: float = 30.0
    per_user_daily_explain: int = 30
    rate_limit_per_minute: int = 30

    parse_job_timeout: int = 3600
    parse_worker_concurrency: int = 1
    realtime_worker_concurrency: int = 2

    retention_image_days: int = 30
    retention_audio_days: int = 180
    invite_ttl_hours: int = 24
    signed_url_ttl_seconds: int = 300
    retrieval_top_k: int = 8
    retrieval_min_score: float = 0.35

    # ---- 派生密钥：同一主密钥按用途隔离，避免一处泄露全链路伪造 ----
    def _derive(self, purpose: str) -> str:
        return hmac.new(self.app_secret_key.encode("utf-8"), purpose.encode("utf-8"), hashlib.sha256).hexdigest()

    @property
    def jwt_secret(self) -> str:
        return self._derive("jwt")

    @property
    def invite_secret(self) -> str:
        return self._derive("invite")

    @property
    def file_secret(self) -> str:
        return self._derive("file")

    @property
    def frontend_base(self) -> str:
        return (self.frontend_base_url or self.public_base_url).rstrip("/")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def storage_dir(self) -> Path:
        p = Path(self.storage_local_dir)
        return p if p.is_absolute() else (BACKEND_DIR / p).resolve()

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def queue_enabled(self) -> bool:
        return bool(self.redis_url) and self.app_env != "test"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
