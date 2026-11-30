"""chunker 单测：标题路径、公式完整性、代码/表格不切、overlap。"""
# ruff: noqa: E402,I001
from __future__ import annotations

import os
import tempfile

if "DATABASE_URL" not in os.environ:  # 兼容 --noconftest 单独运行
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

from app.services.chunker import chunk_markdown, estimate_tokens  # noqa: E402


def test_heading_path_hierarchy_and_token_range():
    body = "物体运动需要参考系，参考系不同则描述不同。" * 40
    pages = [
        {"page_no": 1, "md": "第一章 运动的描述\n" + body},
        {"page_no": 2, "md": "第二章 牛顿运动定律\n2.1 牛顿第一定律\n" + body},
        {"page_no": 3, "md": "2.2 牛顿第二定律\n" + body},
    ]
    chunks = chunk_markdown(pages)
    assert chunks
    assert chunks[0]["heading_path"] == ["第一章 运动的描述"]
    assert any(c["heading_path"] == ["第二章 牛顿运动定律", "2.1 牛顿第一定律"] for c in chunks)
    assert any(c["heading_path"] == ["第二章 牛顿运动定律", "2.2 牛顿第二定律"] for c in chunks)
    for chunk in chunks:
        assert chunk["page_no"] in (1, 2, 3)
        assert chunk["content"]
        assert chunk["token_count"] == estimate_tokens(chunk["content"])
        assert chunk["content_type"] in {"text", "formula", "table", "code"}
        # 除小节末的收尾外，聚合块应落在 512~1024 量级
        assert chunk["token_count"] <= 1100


def test_formula_block_never_split_and_unbalanced_merged():
    formula = "$$\nUNIQUE_FORMULA = \\frac{a}{b} + \\sqrt{c^2 + d^2}\n$$"
    filler = "公式前面的说明文字，用于把 chunk 撑大。" * 60
    pages = [
        {
            "page_no": 5,
            "md": "第二章 牛顿运动定律\n2.3 牛顿第二定律\n" + filler + "\n" + formula + "\n" + filler,
        }
    ]
    chunks = chunk_markdown(pages)
    holders = [c for c in chunks if "UNIQUE_FORMULA" in c["content"]]
    assert len(holders) == 1
    assert "$$" in holders[0]["content"]

    # 不配对的 $$ 必须向后合并，不能把公式切成两半
    broken = "第一章 测试\n$$ a+b \n\n中间段落不应被单独切开。\n$$\n后续正文。"
    chunks2 = chunk_markdown([{"page_no": 1, "md": broken}])
    assert len(chunks2) == 1
    assert chunks2[0]["content"].count("$$") % 2 == 0
    assert "中间段落不应被单独切开" in chunks2[0]["content"]


def test_code_block_and_table_not_split():
    code_lines = "\n".join(f"print('line {i}')  # CODE_MARKER_{i}" for i in range(220))
    table_lines = "\n".join(f"| 项目{i} | 数值{i} |" for i in range(160))
    md = "第一章 数据\n代码如下：\n```python\n" + code_lines + "\n```\n\n表格：\n" + table_lines
    chunks = chunk_markdown([{"page_no": 1, "md": md}])
    code_chunks = [c for c in chunks if "CODE_MARKER_0" in c["content"]]
    assert len(code_chunks) == 1
    assert "CODE_MARKER_219" in code_chunks[0]["content"]
    assert code_chunks[0]["content"].count("```") == 2
    table_chunks = [c for c in chunks if "| 项目0 |" in c["content"]]
    assert len(table_chunks) == 1
    assert "| 项目159 |" in table_chunks[0]["content"]


def test_overlap_between_adjacent_chunks():
    body = "牛顿第二定律说明加速度与合外力成正比，与质量成反比。" * 70
    md = "第二章 牛顿运动定律\n2.3 牛顿第二定律\n" + body + "\n$$\nF = ma\n$$\n" + body
    chunks = chunk_markdown([{"page_no": 7, "md": md}])
    assert len(chunks) >= 2
    normalize = lambda s: "".join(s.split())  # noqa: E731
    first, second = normalize(chunks[0]["content"]), normalize(chunks[1]["content"])
    longest = 0
    for size in range(40, min(len(first), len(second)) + 1):
        if first[-size:] == second[:size]:
            longest = size
    assert longest >= 120  # 约 128 token 的 overlap


def test_toc_sets_heading_at_page_start():
    chunks = chunk_markdown(
        [{"page_no": 3, "md": "正文内容，介绍牛顿第一定律。"}],
        toc=[[1, "第二章 牛顿运动定律", 3]],
    )
    assert chunks[0]["heading_path"] == ["第二章 牛顿运动定律"]
