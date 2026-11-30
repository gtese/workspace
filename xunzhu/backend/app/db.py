"""数据库连接与会话管理。SQLite 用于本地测试，PostgreSQL + pgvector 用于生产。"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import BACKEND_DIR, settings


class Base(DeclarativeBase):
    pass


def _engine_kwargs() -> dict:
    kwargs: dict = {"pool_pre_ping": True, "future": True}
    if settings.is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    return kwargs


engine = create_engine(settings.database_url, **_engine_kwargs())


if settings.is_sqlite:

    @event.listens_for(engine, "connect")
    def _sqlite_pragma(dbapi_conn, _record):  # pragma: no cover - 仅 SQLite
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _ensure_user_columns(conn) -> None:
    """轻量迁移：给已存在的 users 表补 username / password_hash（幂等）。"""
    if settings.is_postgres:
        conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR(64)"))
        conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username ON users (username)"))
    else:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info('users')")}
        if "username" not in cols:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN username VARCHAR(64)")
        if "password_hash" not in cols:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN password_hash VARCHAR(255)")
        conn.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username ON users (username)"
        )


def init_db() -> None:
    """建表 + 必要扩展/索引。幂等，可重复调用。"""
    from app import models  # noqa: F401  确保模型注册

    if settings.is_sqlite:
        BACKEND_DIR.joinpath("data").mkdir(parents=True, exist_ok=True)
    with engine.begin() as conn:
        if settings.is_postgres:
            # 多进程（uvicorn 2 workers + parse worker）并发启动时会同时建表：
            # 用事务级 advisory lock 串行化 DDL，避免 pg_class 唯一键冲突。
            conn.execute(text("SELECT pg_advisory_xact_lock(917263451)"))
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(bind=conn)
        _ensure_user_columns(conn)
        if settings.is_postgres:
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_doc_chunks_embedding "
                    "ON doc_chunks USING hnsw (embedding vector_cosine_ops)"
                    " WITH (m = 16, ef_construction = 64)"
                )
            )
