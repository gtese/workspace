"""混合检索：向量召回 + 词法召回 + RRF 融合，范围限定学生年级与教材版本。"""
from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass, field

import jieba
import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ai.client import get_ai
from app.config import settings
from app.models import DocChunk, Textbook, User
from app.services.ai_usage import estimate_result, record_ai_usage

logger = logging.getLogger(__name__)

RRF_K = 60
RRF_VECTOR_WEIGHT = 1.0
RRF_LEXICAL_WEIGHT = 0.7
RECALL_TOP_N = 30
_HEADING_LIMIT = 2

_TOKEN_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
_STOPWORDS = {
    "的", "了", "是", "在", "和", "与", "及", "或", "也", "就", "都", "而", "其", "等",
    "中", "对", "为", "以", "一个", "一种", "如何", "什么", "怎么", "怎样", "请问", "为什么",
    "这个", "那个", "我们", "你们", "他们", "可以", "需要", "应该", "已经", "进行", "通过",
}


@dataclass
class ChunkHit:
    chunk_id: int
    textbook_id: int
    page_no: int
    heading_path: list[str] = field(default_factory=list)
    content: str = ""
    score: float = 0.0
    vector_score: float = 0.0
    lexical_score: float = 0.0

    def as_citation(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "textbook_id": self.textbook_id,
            "page_no": self.page_no,
            "heading_path": self.heading_path,
            "quote": self.content[:200],
        }

    def as_context(self) -> dict:
        return {"page_no": self.page_no, "heading_path": self.heading_path, "content": self.content}


# ------------------------------------------------------------------ 范围

def _scope_ids(db: Session, student: User, subject: str | None, textbook_id: int | None) -> list[int]:
    """范围=学生年级+版本+is_active+status=ready；textbook_id 越界直接返回空。"""
    if not student.grade:
        return []
    q = db.query(Textbook.id).filter(
        Textbook.grade == student.grade,
        Textbook.is_active.is_(True),
        Textbook.status == "ready",
    )
    if student.edition:
        q = q.filter(Textbook.edition == student.edition)
    if subject:
        q = q.filter(Textbook.subject == subject)
    if textbook_id is not None:
        q = q.filter(Textbook.id == textbook_id)
    return [row[0] for row in q.all()]


def _cosine(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
    if denom <= 0:
        return 0.0
    return float(np.dot(va, vb) / denom)


# ------------------------------------------------------------------ 向量召回

def _vector_candidates_pg(
    db: Session, scope_ids: list[int], query_vec: list[float], limit: int
) -> dict[int, tuple[DocChunk, float]]:
    """PostgreSQL/pgvector：``<=>`` 余弦距离排序，取 topN。"""
    try:  # HNSW 召回面；失败不影响主流程
        db.execute(text("SET hnsw.ef_search = 100"))
    except Exception:  # pragma: no cover - 仅 PG
        pass
    distance = DocChunk.embedding.cosine_distance(query_vec)
    rows = (
        db.query(DocChunk, distance.label("distance"))
        .filter(
            DocChunk.textbook_id.in_(scope_ids),
            DocChunk.embedding.isnot(None),
        )
        .order_by(distance)
        .limit(limit)
        .all()
    )
    out: dict[int, tuple[DocChunk, float]] = {}
    for chunk, dist in rows:
        score = max(0.0, min(1.0, 1.0 - float(dist or 0.0)))
        if score > 0.0:
            out[chunk.id] = (chunk, score)
    return out


def _vector_candidates_sqlite(
    db: Session, scope_ids: list[int], query_vec: list[float], limit: int
) -> dict[int, tuple[DocChunk, float]]:
    """SQLite：numpy 精确余弦。"""
    chunks = (
        db.query(DocChunk)
        .filter(DocChunk.textbook_id.in_(scope_ids), DocChunk.embedding.isnot(None))
        .all()
    )
    scored = [(chunk, _cosine(chunk.embedding, query_vec)) for chunk in chunks]
    scored = [item for item in scored if item[1] > 0.0]
    scored.sort(key=lambda item: item[1], reverse=True)
    return {chunk.id: (chunk, score) for chunk, score in scored[:limit]}


def _vector_recall(
    db: Session,
    scope_ids: list[int],
    query: str,
    user_id: int | None,
    limit: int = RECALL_TOP_N,
) -> dict[int, tuple[DocChunk, float]]:
    if not scope_ids:
        return {}
    try:
        query_vec = get_ai().embed([query])[0]
    except Exception:  # pragma: no cover - 模型异常时退化为纯词法
        logger.warning("query embedding failed, fallback to lexical only", exc_info=True)
        return {}
    # 查询向量也是一次真实模型调用，计入日预算/速率限制（kind=retrieval）
    record_ai_usage(
        db,
        user_id,
        "retrieval",
        estimate_result(settings.embedding_model, input_text=query),
    )
    if settings.is_postgres:
        return _vector_candidates_pg(db, scope_ids, query_vec, limit)
    return _vector_candidates_sqlite(db, scope_ids, query_vec, limit)


# ------------------------------------------------------------------ 词法召回

def _tokenize(text_value: str) -> list[str]:
    tokens: list[str] = []
    for tok in jieba.lcut_for_search(text_value or ""):
        tok = tok.strip().lower()
        if not tok or not _TOKEN_RE.search(tok) or tok in _STOPWORDS:
            continue
        tokens.append(tok)
    return tokens


def _lexical_recall(
    db: Session, scope_ids: list[int], query: str, limit: int = RECALL_TOP_N
) -> dict[int, tuple[DocChunk, float]]:
    q_tokens = _tokenize(query)
    if not q_tokens or not scope_ids:
        return {}
    q_unique = list(dict.fromkeys(q_tokens))
    chunks = db.query(DocChunk).filter(DocChunk.textbook_id.in_(scope_ids)).all()
    if not chunks:
        return {}
    doc_tokens: dict[int, set[str]] = {}
    df: Counter[str] = Counter()
    for chunk in chunks:
        toks = set(_tokenize(chunk.search_text or chunk.content or ""))
        doc_tokens[chunk.id] = toks
        for tok in set(q_unique) & toks:
            df[tok] += 1
    total_docs = len(chunks)
    idf = {tok: math.log((total_docs + 1) / (df.get(tok, 0) + 1)) + 1.0 for tok in q_unique}
    denom = sum(idf.values()) or 1.0
    scored: list[tuple[DocChunk, float]] = []
    for chunk in chunks:
        matched = sum(idf[tok] for tok in q_unique if tok in doc_tokens[chunk.id])
        if matched <= 0:
            continue
        scored.append((chunk, min(1.0, matched / denom)))
    scored.sort(key=lambda item: item[1], reverse=True)
    return {chunk.id: (chunk, score) for chunk, score in scored[:limit]}


# ------------------------------------------------------------------ RRF

def _rrf_fuse(
    vector_hits: dict[int, tuple[DocChunk, float]],
    lexical_hits: dict[int, tuple[DocChunk, float]],
) -> list[ChunkHit]:
    vec_ranked = sorted(vector_hits.items(), key=lambda kv: kv[1][1], reverse=True)
    lex_ranked = sorted(lexical_hits.items(), key=lambda kv: kv[1][1], reverse=True)

    fused: dict[int, ChunkHit] = {}
    for rank, (chunk_id, (chunk, score)) in enumerate(vec_ranked, start=1):
        hit = fused.get(chunk_id)
        if hit is None:
            hit = fused[chunk_id] = ChunkHit(
                chunk_id=chunk.id,
                textbook_id=chunk.textbook_id,
                page_no=chunk.page_no,
                heading_path=list(chunk.heading_path or []),
                content=chunk.content or "",
            )
        hit.score += RRF_VECTOR_WEIGHT / (RRF_K + rank)
        hit.vector_score = max(hit.vector_score, score)
    for rank, (chunk_id, (chunk, score)) in enumerate(lex_ranked, start=1):
        hit = fused.get(chunk_id)
        if hit is None:
            hit = fused[chunk_id] = ChunkHit(
                chunk_id=chunk.id,
                textbook_id=chunk.textbook_id,
                page_no=chunk.page_no,
                heading_path=list(chunk.heading_path or []),
                content=chunk.content or "",
            )
        hit.score += RRF_LEXICAL_WEIGHT / (RRF_K + rank)
        hit.lexical_score = max(hit.lexical_score, score)

    hits = sorted(
        fused.values(),
        key=lambda h: (-h.score, -h.vector_score, -h.lexical_score, h.page_no, h.chunk_id),
    )

    # 同一 heading_path 最多 2 条；heading 为空的按页去重，避免整本只剩 2 条
    counts: Counter[tuple] = Counter()
    picked: list[ChunkHit] = []
    for hit in hits:
        key = (hit.textbook_id, tuple(hit.heading_path) if hit.heading_path else ("__page__", hit.page_no))
        if counts[key] >= _HEADING_LIMIT:
            continue
        counts[key] += 1
        picked.append(hit)
    return picked


# ------------------------------------------------------------------ 公共接口

def search(
    db: Session,
    student: User,
    query: str,
    subject: str | None = None,
    textbook_id: int | None = None,
    top_k: int | None = None,
) -> list[ChunkHit]:
    """混合检索，返回按 RRF 融合分数排序的 top_k。"""
    query = (query or "").strip()
    if not query:
        return []
    scope_ids = _scope_ids(db, student, subject, textbook_id)
    if not scope_ids:
        return []
    vector_hits = _vector_recall(db, scope_ids, query, student.id)
    lexical_hits = _lexical_recall(db, scope_ids, query)
    if not vector_hits and not lexical_hits:
        return []
    hits = _rrf_fuse(vector_hits, lexical_hits)
    k = top_k if top_k is not None else settings.retrieval_top_k
    return hits[: max(0, k)]


def prepare_qa(
    db: Session, student: User, question: str, subject: str | None = None, textbook_id: int | None = None
) -> list[ChunkHit]:
    """问答前的检索；无命中返回空列表（调用方据此拒答）。"""
    hits = search(db, student, question, subject=subject, textbook_id=textbook_id)
    if not hits:
        return []
    # RRF 分数量纲与相似度不同：向量很弱且词法也没有实质重叠时视为未命中
    best_vector = max(h.vector_score for h in hits)
    best_lexical = max(h.lexical_score for h in hits)
    if best_vector < settings.retrieval_min_score and best_lexical < 0.2:
        return []
    return hits
