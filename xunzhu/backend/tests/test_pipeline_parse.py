"""PDF 解析管线测试：现场生成中文 PDF、Mock 模型、落库、断点续跑、失败页不阻断。"""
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
import pymupdf as fitz  # noqa: E402
import pytest  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import DocChunk, Job, Textbook, TextbookPage, UsageLog  # noqa: E402
from app.services import pdf_parser  # noqa: E402
from app.services.pdf_parser import parse_textbook  # noqa: E402
from app.storage import get_storage  # noqa: E402

PAGE_TEXTS = [
    "第一章 运动的描述\n物体运动需要参考系，参考系不同则描述不同。研究运动首先要选择参考系。",
    "第二章 牛顿运动定律\n2.1 牛顿第一定律\n一切物体在没有受到外力作用时，总保持静止或匀速直线运动状态。",
    "2.2 牛顿第二定律\n物体加速度与合外力成正比，与质量成反比，公式为 F=ma。加速度方向与合外力方向相同。",
]


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _pdf_bytes(texts: list[str], blank_pages: int = 0) -> bytes:
    doc = fitz.open()
    for text in texts:
        page = doc.new_page(width=595, height=842)
        page.insert_textbox(fitz.Rect(72, 72, 523, 770), text, fontname="china-s", fontsize=14)
    for _ in range(blank_pages):
        doc.new_page(width=595, height=842)
    data = doc.tobytes()
    doc.close()
    return data


def _textbook(db, pdf: bytes, *, key: str | None = None) -> Textbook:
    key = key or f"textbooks/{uuid.uuid4().hex}.pdf"
    get_storage().save_bytes(key, pdf)
    textbook = Textbook(
        subject="物理",
        grade="高一",
        edition="人教版",
        title="物理必修一",
        file_key=key,
        file_sha256=uuid.uuid4().hex * 2,
        status="pending",
    )
    db.add(textbook)
    db.commit()
    db.refresh(textbook)
    return textbook


def test_parse_pdf_persists_pages_chunks_and_embeddings(db, monkeypatch):
    textbook = _textbook(db, _pdf_bytes(PAGE_TEXTS))

    def _boom(*_args, **_kwargs):
        raise AssertionError("Mock 模式不应发起网络请求")

    monkeypatch.setattr(httpx, "Client", _boom)
    progress: list[tuple[int, int]] = []
    stats = parse_textbook(db, textbook.id, progress=lambda done, total: progress.append((done, total)))

    assert stats["total_pages"] == 3
    assert stats["l1"] == 3 and stats["failed"] == 0
    assert stats["chunks"] >= 1
    assert stats["cost_cny"] == 0.0
    assert progress[0] == (0, 3) and progress[-1] == (3, 3)

    pages = db.query(TextbookPage).order_by(TextbookPage.page_no).all()
    assert [page.page_no for page in pages] == [1, 2, 3]
    assert all(page.status == "done" and page.tier == "L1" for page in pages)
    assert "牛顿" in (pages[1].md or "")
    assert all(page.char_count > 0 for page in pages)

    chunks = db.query(DocChunk).order_by(DocChunk.chunk_index).all()
    assert len(chunks) == stats["chunks"]
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert any(chunk.heading_path for chunk in chunks)
    assert all(chunk.search_text and " " in (chunk.search_text or "") for chunk in chunks)
    assert all(chunk.embedding is not None and len(chunk.embedding) == 1024 for chunk in chunks)
    assert any("牛顿" in chunk.content for chunk in chunks)

    db.refresh(textbook)
    assert textbook.status == "ready"
    assert textbook.page_count == 3
    assert textbook.parse_stats["chunks"] == stats["chunks"]
    # L2/L3 与 embedding 调用都落 usage_log（kind=parse）
    parse_usage = db.query(UsageLog).filter(UsageLog.kind == "parse").all()
    assert parse_usage
    assert all(row.model in {"text-embedding-v3", "qwen-vl-max", "qwen-vl-ocr"} for row in parse_usage)
    from app.services.usage import today_cost

    assert today_cost(db) > 0


def test_parse_breakpoint_skips_done_pages(db):
    textbook = _textbook(db, _pdf_bytes(PAGE_TEXTS))
    parse_textbook(db, textbook.id)

    page = db.query(TextbookPage).filter_by(textbook_id=textbook.id, page_no=2).one()
    page.md = "SENTINEL-PAGE-TWO"
    db.commit()

    stats = parse_textbook(db, textbook.id)
    assert stats["skipped"] == 3
    assert stats["l1"] == 0 and stats["failed"] == 0

    db.refresh(page)
    assert page.md == "SENTINEL-PAGE-TWO"
    assert db.query(DocChunk).filter_by(textbook_id=textbook.id).count() >= 1
    db.refresh(textbook)
    assert textbook.status == "ready"


def test_parse_blank_page_falls_back_to_l3(db):
    pages = ["第一章 图文\n这里是一段正文内容，用于说明插图与文字混排的页面。"] + PAGE_TEXTS[1:]
    textbook = _textbook(db, _pdf_bytes(pages, blank_pages=1))
    stats = parse_textbook(db, textbook.id)
    assert stats["l3"] == 1
    assert stats["failed"] == 0
    page = db.query(TextbookPage).filter_by(textbook_id=textbook.id, page_no=4).one()
    assert page.tier == "L3"
    assert page.status == "done"
    assert "已知物体质量" in (page.md or "")  # Mock qwen-vl-ocr 的 ocr_text


def test_failed_page_does_not_block_others(db, monkeypatch):
    textbook = _textbook(db, _pdf_bytes(PAGE_TEXTS))
    original = pdf_parser._parse_page

    def flaky(doc, page, median_chars, ai):
        if page.number == 1:
            raise RuntimeError("模拟单页解析失败")
        return original(doc, page, median_chars, ai)

    monkeypatch.setattr(pdf_parser, "_parse_page", flaky)
    stats = parse_textbook(db, textbook.id)

    assert stats["failed"] == 1
    assert stats["l1"] == 2
    failed = db.query(TextbookPage).filter_by(textbook_id=textbook.id, page_no=2).one()
    assert failed.status == "failed"
    assert "模拟单页解析失败" in (failed.error or "")
    assert db.query(TextbookPage).filter_by(textbook_id=textbook.id, status="done").count() == 2
    db.refresh(textbook)
    assert textbook.status == "ready"
    assert stats["chunks"] >= 1


def test_parse_job_updates_job_status(db):
    textbook = _textbook(db, _pdf_bytes(PAGE_TEXTS))
    job = Job(id="job-test-1", kind="parse", ref_id=textbook.id, status="queued", total=0)
    db.add(job)
    db.commit()

    from app.workers.jobs import parse_textbook_job

    result = parse_textbook_job(textbook.id, "job-test-1")
    assert result["ok"] is True
    db.expire_all()
    job = db.get(Job, "job-test-1")
    assert job.status == "done"
    assert job.total == 3
    assert job.progress == 3
    assert job.result["parse_stats"]["chunks"] >= 1


def test_image_region_uses_l2_vision(db):
    image = Image.new("RGB", (800, 600), (245, 245, 245))
    draw = ImageDraw.Draw(image)
    draw.rectangle([60, 60, 740, 540], outline="black", width=4)
    draw.text((200, 260), "figure", fill="black")
    import io

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_textbox(
        fitz.Rect(72, 72, 523, 180), "第一章 图形\n下面是一个示意图。", fontname="china-s", fontsize=14
    )
    page.insert_image(fitz.Rect(80, 220, 520, 700), stream=buffer.getvalue())
    pdf = doc.tobytes()
    doc.close()

    textbook = _textbook(db, pdf)
    stats = parse_textbook(db, textbook.id)
    assert stats["l2"] == 1 and stats["failed"] == 0
    page_row = db.query(TextbookPage).filter_by(textbook_id=textbook.id, page_no=1).one()
    assert page_row.tier == "L2"
    assert page_row.md
    assert page_row.tokens_in > 0 and page_row.cost_cny > 0


def test_worker_requires_redis(monkeypatch):
    from app.workers import worker

    monkeypatch.setattr(worker.settings, "redis_url", "")
    assert worker.main(["parse"]) == 2


def test_parse_job_failure_marks_job_failed(db, monkeypatch):
    textbook = _textbook(db, _pdf_bytes(PAGE_TEXTS))
    job = Job(id="job-fail-1", kind="parse", ref_id=textbook.id, status="queued", total=0)
    db.add(job)
    db.commit()

    from app.workers import jobs as jobs_module

    def _boom(*_args, **_kwargs):
        raise RuntimeError("解析失败")

    monkeypatch.setattr(jobs_module, "parse_textbook", _boom)
    result = jobs_module.parse_textbook_job(textbook.id, "job-fail-1")
    assert result["ok"] is False
    db.expire_all()
    job = db.get(Job, "job-fail-1")
    assert job.status == "failed"
    assert "解析失败" in (job.error or "")
