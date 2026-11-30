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
        if settings.is_postgres:
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_doc_chunks_embedding "
                    "ON doc_chunks USING hnsw (embedding vector_cosine_ops)"
                    " WITH (m = 16, ef_construction = 64)"
                )
            )
