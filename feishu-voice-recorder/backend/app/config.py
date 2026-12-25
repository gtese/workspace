"""全局配置。凭据优先级：环境变量 > ~/.mm 密钥文件 > 默认值。"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_VERSION = "1.1.3"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"), env_prefix="FM_", extra="ignore"
    )

    app_name: str = "feishu-minutes"
    data_dir: Path = REPO_ROOT / "data"
    database_url: str = ""
    secret_key: str = "dev-only-change-me"
    public_base_url: str = "http://127.0.0.1:8000"
    media_url_ttl_seconds: int = 3600
    share_ttl_days: int = 7
    sync_pipeline: bool = False
    worker_enabled: bool = True
    worker_count: int = 2
    monitoring_enabled: bool = True
    watchdog_seconds: int = 300
    ops_token: str = ""
    alert_open_ids: str = ""
    alert_repeat_seconds: int = 6 * 3600
    admin_open_ids: str = ""
    retention_days: int = 30
    retention_check_seconds: int = 6 * 3600
    build_sha: str = ""

    # 会话
    session_ttl_seconds: int = 7 * 24 * 3600

    # 任务可靠性与租约
    worker_lease_seconds: int = 30 * 60
    worker_max_attempts: int = 3
    retry_backoff_seconds: int = 30
    heartbeat_stale_seconds: int = 10 * 60

    # 备份与恢复
    backup_enabled: bool = True
    backup_interval_seconds: int = 24 * 3600
    backup_keep: int = 7
    backup_dir: str = ""
    backup_max_age_hours: int = 36

    # 分享治理
    share_default_mode: str = "org"  # org | external
    share_max_ttl_days: int = 30
    share_external_allowed: bool = True

    # 成本与配额（0 表示不限制；不使用配置价臆算真实账单）
    monthly_minutes_per_user: float = 0.0
    monthly_budget_yuan: float = 0.0

    # ASR
    asr_provider: str = "mock"  # mock | tencent
    tencent_secret_id: str = ""
    tencent_secret_key: str = ""
    tencent_region: str = "ap-guangzhou"
    tencent_engine_model: str = "16k_zh_en_meeting"
    asr_price_per_hour: float = 0.8

    # 阿里云百炼 / MaaS（OpenAI 兼容）
    aliyun_api_key: str = ""
    aliyun_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    asr_model: str = "qwen3-asr-flash"
    asr_filetrans_model: str = "qwen-audio-3.1-asr-flash-filetrans"
    asr_diarization: bool = True
    asr_chunk_concurrency: int = 3

    # LLM
    llm_provider: str = "mock"  # mock | deepseek | aliyun
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-chat"

    # 飞书
    feishu_mode: str = "mock"  # mock | real
    feishu_doc_enabled: bool = True  # 纪要同步为飞书云文档
    feishu_doc_owner_mode: str = "personal"  # personal | org（org 需配置 feishu_org_folder_token）
    feishu_org_folder_token: str = ""
    feishu_app_id: str = ""
    feishu_app_secret: str = ""

    # 网站回调
    website_callback_url: str = ""
    website_callback_secret: str = ""

    # 邮件
    email_mode: str = "mock"  # mock | real
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_sender: str = ""

    @property
    def db_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{self.data_dir / 'app.db'}"

    @property
    def is_sqlite(self) -> bool:
        return self.db_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    try:  # 凭据文件缺失或异常不影响启动
        from .secrets import apply_mm_secrets

        settings = apply_mm_secrets(settings)
    except Exception:  # noqa: BLE001
        pass
    return settings
