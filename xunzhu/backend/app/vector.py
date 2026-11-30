"""向量列类型：生产用 pgvector，本地 SQLite 退化为 JSON（检索走 Python 精确余弦）。"""
from __future__ import annotations

from sqlalchemy import JSON, Column

from app.config import settings

if settings.is_postgres:
    from pgvector.sqlalchemy import Vector  # type: ignore


def embedding_column(dim: int | None = None) -> Column:
    dim = dim or settings.embedding_dim
    if settings.is_postgres:
        return Column(Vector(dim), nullable=True)
    return Column(JSON, nullable=True)
