"""演示数据：不依赖 PDF 与真实模型，直接生成可检索的教材分块。

用法：
    cd backend && ./.venv/bin/python -m app.seed_demo
仅在 Mock 模式（AI_MOCK=1）下生成演示向量，避免误产生外部调用费用。
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import re

import jieba

from app.ai.client import get_ai
from app.config import settings
from app.db import init_db, session_scope
from app.models import DocChunk, KnowledgePoint, ParentStudent, Textbook, User

logger = logging.getLogger("xunzhu.seed")

DEMO_PAGES = [
    (
        57,
        ["第二章 相互作用", "2.3 牛顿第二定律"],
        "牛顿第二定律指出，物体加速度的大小跟作用力成正比，跟物体的质量成反比，"
        "加速度的方向跟作用力的方向相同。表达式为 $$F=ma$$，其中 F 为合外力（单位 N），"
        "m 为质量（单位 kg），a 为加速度（单位 m/s²）。",
    ),
    (
        58,
        ["第二章 相互作用", "2.3 牛顿第二定律"],
        "应用牛顿第二定律的一般步骤：1. 确定研究对象；2. 受力分析并画受力图；"
        "3. 规定正方向，求合外力；4. 由 $$F_{合}=ma$$ 列方程求解。\n"
        "例题：质量 m=2kg 的物体在水平面上受到 F=6N 的恒力，若地面光滑，则 a=F/m=3 m/s²。",
    ),
    (
        59,
        ["第二章 相互作用", "2.4 摩擦力"],
        "滑动摩擦力 $$f=\\mu N$$，其中 μ 为动摩擦因数，N 为正压力。"
        "当物体在水平面上运动时 N=mg，因此 f=μmg。"
        "存在摩擦时合外力为 F-f，加速度 $$a=\\frac{F-\\mu mg}{m}$$。",
    ),
]


def _search_text(content: str) -> str:
    return " ".join(jieba.cut(re.sub(r"[$$\\{}\\]", " ", content)))[:4000]


def create_demo() -> None:
    if not settings.ai_mock:
        raise SystemExit("AI_MOCK=0 时会调用真实 embedding 接口，拒绝生成演示数据；请设置 AI_MOCK=1")
    ai = get_ai()
    texts = [p[2] for p in DEMO_PAGES]
    vectors = ai.embed(texts)

    with session_scope() as db:
        admin = db.query(User).filter(User.feishu_open_id == "dev-admin").one_or_none()
        if admin is None:
            admin = User(feishu_open_id="dev-admin", name="管理员", role="admin", edition="人教版")
            db.add(admin)
            db.flush()
        student = db.query(User).filter(User.feishu_open_id == "dev-student").one_or_none()
        if student is None:
            student = User(
                feishu_open_id="dev-student", name="小明", role="student", grade="高一", edition="人教版"
            )
            db.add(student)
            db.flush()
        parent = db.query(User).filter(User.feishu_open_id == "dev-parent").one_or_none()
        if parent is None:
            parent = User(feishu_open_id="dev-parent", name="小明家长", role="parent", edition="人教版")
            db.add(parent)
            db.flush()
        if db.query(ParentStudent).filter_by(parent_id=parent.id, student_id=student.id).one_or_none() is None:
            db.add(ParentStudent(parent_id=parent.id, student_id=student.id, is_primary=True))
            db.flush()

        sha = hashlib.sha256(b"xunzhu-demo-textbook").hexdigest()
        book = db.query(Textbook).filter(Textbook.file_sha256 == sha).one_or_none()
        if book is None:
            book = Textbook(
                subject="物理",
                grade="高一",
                edition="人教版",
                volume="必修一",
                title="物理 必修一（演示）",
                file_key=f"textbooks/{sha[:2]}/{sha}.pdf",
                file_sha256=sha,
                file_size=0,
                page_count=len(DEMO_PAGES),
                status="ready",
                is_active=True,
                parse_stats={"total_pages": len(DEMO_PAGES), "l1": len(DEMO_PAGES), "l2": 0, "l3": 0,
                             "failed": 0, "cost_cny": 0.0, "elapsed_seconds": 0.0},
                created_by=admin.id,
            )
            db.add(book)
            db.flush()
            for idx, ((page_no, heading, content), vec) in enumerate(zip(DEMO_PAGES, vectors, strict=False)):
                db.add(
                    DocChunk(
                        textbook_id=book.id,
                        chunk_index=idx,
                        page_no=page_no,
                        heading_path=heading,
                        content=content,
                        content_type="text",
                        token_count=len(content),
                        search_text=_search_text(content),
                        embedding=vec,
                    )
                )
            for name, page in (("牛顿第二定律", 57), ("摩擦力", 59)):
                db.add(KnowledgePoint(textbook_id=book.id, subject="物理", name=name, page_no=page))
            logger.info("created demo textbook id=%s chunks=%s", book.id, len(DEMO_PAGES))
        else:
            logger.info("demo textbook exists id=%s", book.id)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING if args.quiet else logging.INFO)
    logging.getLogger("jieba").setLevel(logging.WARNING)
    init_db()
    create_demo()
    print("demo seed done")


if __name__ == "__main__":
    main()
