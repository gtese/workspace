from collections.abc import Iterator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

_settings = get_settings()
_settings.data_dir.mkdir(parents=True, exist_ok=True)


class Base(DeclarativeBase):
    pass


engine = create_engine(
    _settings.db_url,
    connect_args={"check_same_thread": False} if _settings.is_sqlite else {},
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from . import models  # noqa: F401  确保模型已注册

    Base.metadata.create_all(bind=engine)
    _migrate()


# 增量迁移：create_all 不会给已有表加列，这里按需 ALTER TABLE ADD COLUMN。
# 新增字段必须登记在这里，生产库才能无损升级（可回滚：旧代码忽略新列即可）。
_ADD_COLUMNS: dict[str, dict[str, str]] = {
    "recordings": {
        "attempt_count": "INTEGER DEFAULT 0",
        "session_span_seconds": "INTEGER DEFAULT 0",
        "capture_alerted_at": "DATETIME",
        "max_attempts": "INTEGER DEFAULT 3",
        "next_attempt_at": "DATETIME",
        "lease_owner": "VARCHAR(80) DEFAULT ''",
        "lease_expires_at": "DATETIME",
        "heartbeat_at": "DATETIME",
        "cancel_requested": "BOOLEAN DEFAULT 0",
        "asr_seconds": "FLOAT DEFAULT 0",
        "summary_seconds": "FLOAT DEFAULT 0",
        "prompt_tokens": "INTEGER DEFAULT 0",
        "completion_tokens": "INTEGER DEFAULT 0",
        "cost_yuan": "FLOAT",
        "cost_source": "VARCHAR(20) DEFAULT ''",
        "share_mode": "VARCHAR(20) DEFAULT 'private'",
        "share_expires_at": "DATETIME",
        "share_allow_download": "BOOLEAN DEFAULT 1",
        "share_allow_copy": "BOOLEAN DEFAULT 1",
        "sensitivity": "VARCHAR(20) DEFAULT 'normal'",
    },
    "deliveries": {
        "attempts": "INTEGER DEFAULT 0",
        "updated_at": "DATETIME",
    },
    "share_accesses": {
        "mode": "VARCHAR(20) DEFAULT 'external'",
        "open_id": "VARCHAR(64) DEFAULT ''",
    },
    "documents": {
        "content_hash": "VARCHAR(64) DEFAULT ''",
        "synced_at": "DATETIME",
        "owner_mode": "VARCHAR(20) DEFAULT 'personal'",
    },
    "employees": {
        "department": "VARCHAR(100) DEFAULT ''",
    },
}


def _migrate() -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, columns in _ADD_COLUMNS.items():
            if table not in tables:
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {ddl}'))
