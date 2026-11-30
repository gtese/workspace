"""检索单测：向量+词法 RRF、年级/版本过滤、heading 上限、Mock 不走网络。"""
# ruff: noqa: E402,I001
from __future__ import annotations

import os
import tempfile
import uuid

if "DATABASE_URL" not in os.environ:
    _TMP = tempfile.mkdtemp(prefix="xunzhu-svc-")
    os.environ.update(
        {
            "APP_ENV": "test",
            "AI_MOCK": "1",
            "DEV_AUTH": "1",
            "APP_SECRET_KEY": "test-secret-key-not-for-production",
            "DATABASE_URL": f"sqlite:///{_TMP}/test.db",
            "STORAGE_LOCAL_DIR": f"{_TMP}/files",
            "REDIS_URL": "",
        }
    )

import httpx  # noqa: E402
import pytest  # noqa: E402
from app.ai.client import MockAI  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import DocChunk, Textbook, UsageLog, User  # noqa: E402
from app.services.retrieval import ChunkHit, prepare_qa, search  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _user(db) -> User:
    user = User(
        feishu_open_id=f"u-{uuid.uuid4().hex[:8]}",
        name="小明",
        role="student",
        grade="高一",
        edition="人教版",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _textbook(db, *, grade="高一", edition="人教版", subject="物理", status="ready") -> Textbook:
    book = Textbook(
        subject=subject,
        grade=grade,
        edition=edition,
        title=f"{subject}-{grade}-{edition}",
        file_key=f"textbooks/{uuid.uuid4().hex}.pdf",
        file_sha256=uuid.uuid4().hex * 2,
        status=status,
    )
    db.add(book)
    db.commit()
    db.refresh(book)
    return book


def _chunk(db, book, index, page_no, heading, content) -> DocChunk:
    vector = MockAI().embed([content])[0]
    chunk = DocChunk(
        textbook_id=book.id,
        chunk_index=index,
        page_no=page_no,
        heading_path=heading,
        content=content,
        content_type="text",
        token_count=len(content) // 2,
        search_text=content,
        embedding=vector,
    )
    db.add(chunk)
    db.commit()
    db.refresh(chunk)
    return chunk


def test_search_hits_in_scope_and_heading_limit(db):
    student = _user(db)
    book = _textbook(db)
    pending = _textbook(db, status="pending")
    other_grade = _textbook(db, grade="高二")
    other_edition = _textbook(db, edition="苏教版")
    _chunk(db, book, 0, 57, ["2.3 牛顿第二定律"], "牛顿第二定律 物体加速度与合外力成正比，与质量成反比")
    _chunk(db, book, 1, 58, ["2.3 牛顿第二定律"], "牛顿第二定律 例题 加速度计算")
    _chunk(db, book, 2, 59, ["2.3 牛顿第二定律"], "牛顿第二定律 练习题 加速度")
    _chunk(db, pending, 0, 1, ["2.3 牛顿第二定律"], "牛顿第二定律 未就绪教材")
    _chunk(db, other_grade, 0, 1, ["2.3 牛顿第二定律"], "牛顿第二定律 高二教材")
    _chunk(db, other_edition, 0, 1, ["2.3 牛顿第二定律"], "牛顿第二定律 苏教版")

    hits = search(db, student, "牛顿第二定律 加速度")
    assert hits
    assert {hit.textbook_id for hit in hits} == {book.id}
    same_heading = [hit for hit in hits if hit.heading_path == ["2.3 牛顿第二定律"]]
    assert 1 <= len(same_heading) <= 2
    assert isinstance(hits[0], ChunkHit)
    assert hits[0].score > 0
    assert hits[0].vector_score > 0 or hits[0].lexical_score > 0
    citation = hits[0].as_citation()
    assert citation["chunk_id"] == hits[0].chunk_id
    assert citation["page_no"] == hits[0].page_no
    # 查询向量调用已落 usage_log（日预算/限流依赖）
    assert db.query(UsageLog).filter(UsageLog.kind == "retrieval").count() >= 1


def test_search_filters_subject_and_textbook(db):
    student = _user(db)
    physics = _textbook(db, subject="物理")
    math = _textbook(db, subject="数学")
    p_chunk = _chunk(db, physics, 0, 10, ["3.1 摩擦力"], "摩擦力 大小与压力有关")
    m_chunk = _chunk(db, math, 0, 20, ["3.1 摩擦力"], "摩擦力 数学建模中的摩擦系数")

    hits = search(db, student, "摩擦力", subject="数学")
    assert hits and all(hit.textbook_id == math.id for hit in hits)

    hits = search(db, student, "摩擦力", textbook_id=physics.id)
    assert [hit.chunk_id for hit in hits] == [p_chunk.id]

    # 越界 textbook_id（别的年级）不能绕过范围限制
    other = _textbook(db, grade="高二")
    _chunk(db, other, 0, 1, ["3.1 摩擦力"], "摩擦力 高二")
    assert search(db, student, "摩擦力", textbook_id=other.id) == []
    assert m_chunk.id != p_chunk.id


def test_search_top_k_and_prepare_qa(db):
    student = _user(db)
    book = _textbook(db)
    for i in range(6):
        _chunk(db, book, i, 10 + i, [f"第{i + 1}节 牛顿运动定律"], f"牛顿运动定律 内容 {i} 加速度")
    assert len(search(db, student, "牛顿运动定律", top_k=3)) <= 3

    hits = prepare_qa(db, student, "牛顿运动定律")
    assert hits

    empty_student = User(feishu_open_id="nobody", role="student", grade=None)
    db.add(empty_student)
    db.commit()
    assert search(db, empty_student, "牛顿运动定律") == []
    assert prepare_qa(db, empty_student, "牛顿运动定律") == []


def test_search_never_touches_network_in_mock(db, monkeypatch):
    student = _user(db)
    book = _textbook(db)
    _chunk(db, book, 0, 30, ["2.4 自由落体"], "自由落体运动 加速度等于重力加速度 g")

    def _boom(*_args, **_kwargs):
        raise AssertionError("Mock 模式不应发起网络请求")

    monkeypatch.setattr(httpx, "Client", _boom)
    hits = search(db, student, "自由落体 加速度")
    assert hits
