"""教材解析管线：三档分流 + 页级幂等 + 切分 + 向量化。"""
from __future__ import annotations

import logging
import re
import statistics
import time

import jieba
import pymupdf as fitz
from sqlalchemy.orm import Session

from app.ai import prompts
from app.ai.client import AIAuthError, AIError, AIModelError, AIResult, get_ai
from app.config import settings
from app.errors import not_found
from app.models import DocChunk, Textbook, TextbookPage
from app.services.ai_usage import estimate_result, record_ai_usage
from app.services.chunker import chunk_markdown
from app.storage import get_storage

logger = logging.getLogger(__name__)

COST_WARN_CNY = 20.0
MAX_REGIONS = 6
EMBED_BATCH = 10

_FONT_OK = re.compile(
    r"(song|simsun|nsimsun|hei|simhei|yahei|kai|kaiti|fang|fangsong|ming|noto|source ?han|"
    r"pingfang|stsong|stheiti|dengxian|times|arial|helvetica|cambria|calibri|verdana|tahoma|"
    r"georgia|courier|consol|dejavu|liberation|symbol|stix|cjk|china)",
    re.IGNORECASE,
)
_GARBLED = re.compile("[\ufffd\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd]")
_BASE14 = {"helvetica", "times-roman", "courier", "symbol", "zapfdingbats", "helv", "times", "cour"}

L2_PROMPT = """你是教材版面识别助手。把图片中的正文、公式、图表说明完整转写为 Markdown：
1. 公式统一使用 $$...$$，上下标用 LaTeX；
2. 保留标题、列表、表格结构；
3. 不要解释、不要输出代码块围栏。
[[TASK:L2]]
"""


# ------------------------------------------------------------------ 工具

def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _cjk_count(text: str) -> int:
    return sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff" or "\u3400" <= ch <= "\u4dbf")


def _font_ok(name: str) -> bool:
    base = (name or "").split("+")[-1].strip().lower()
    if not base:
        return False
    if base in _BASE14:
        return True
    return bool(_FONT_OK.search(base))


def _page_font_suspicious(doc: "fitz.Document", page: "fitz.Page") -> bool:
    """缺 ToUnicode 且字体不在白名单 → 该页文字层不可信。"""
    try:
        fonts = page.get_fonts(full=True)
    except Exception:
        return False
    for font in fonts:
        try:
            xref, _ext, _ftype, basefont = font[0], font[1], font[2], font[3]
        except (IndexError, TypeError):
            continue
        if _font_ok(basefont or ""):
            continue
        try:
            kind, _value = doc.xref_get_key(xref, "ToUnicode")
        except Exception:
            continue
        if kind == "null":
            return True
    return False


def _span_bad_regions(page: "fitz.Page") -> list["fitz.Rect"]:
    regions: list["fitz.Rect"] = []
    try:
        data = page.get_text("dict")
    except Exception:
        return regions
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text") or ""
                font = span.get("font") or ""
                if not text.strip():
                    continue
                if _GARBLED.search(text) or not _font_ok(font):
                    try:
                        regions.append(fitz.Rect(span["bbox"]))
                    except (KeyError, TypeError, ValueError):
                        continue
    return regions


def _image_regions(page: "fitz.Page") -> tuple[list["fitz.Rect"], float]:
    page_area = max(1.0, page.rect.get_area())
    regions: list["fitz.Rect"] = []
    covered = 0.0
    try:
        infos = page.get_image_info()
    except Exception:
        infos = []
    for info in infos:
        try:
            rect = fitz.Rect(info["bbox"]) & page.rect
        except (KeyError, TypeError, ValueError):
            continue
        if rect.is_empty:
            continue
        area = rect.get_area()
        if area / page_area < 0.005:  # 忽略图标/装饰
            continue
        regions.append(rect)
        covered += area
    return regions, min(1.0, covered / page_area)


def _center_in(rect: "fitz.Rect", outer: "fitz.Rect") -> bool:
    cx = (rect.x0 + rect.x1) / 2
    cy = (rect.y0 + rect.y1) / 2
    return outer.x0 <= cx <= outer.x1 and outer.y0 <= cy <= outer.y1


def _merge_rects(rects: list["fitz.Rect"], page_rect: "fitz.Rect", max_regions: int = MAX_REGIONS):
    cleaned: list["fitz.Rect"] = []
    for rect in rects:
        merged = fitz.Rect(rect) & page_rect
        if merged.is_empty or merged.get_area() <= 0:
            continue
        cleaned.append(merged)
    if not cleaned:
        return []
    # 相邻/重叠区域反复合并
    changed = True
    while changed:
        changed = False
        out: list["fitz.Rect"] = []
        for rect in cleaned:
            target = None
            for idx, existing in enumerate(out):
                expanded = fitz.Rect(existing.x0 - 6, existing.y0 - 6, existing.x1 + 6, existing.y1 + 6)
                if not (expanded & rect).is_empty:
                    target = idx
                    break
            if target is None:
                out.append(fitz.Rect(rect))
            else:
                out[target] = out[target] | rect
                changed = True
        cleaned = out
    # 超过上限时合并距离最近的一对
    while len(cleaned) > max_regions:
        best: tuple[float, int, int] | None = None
        for i in range(len(cleaned)):
            for j in range(i + 1, len(cleaned)):
                a, b = cleaned[i], cleaned[j]
                dx = max(0.0, max(a.x0, b.x0) - min(a.x1, b.x1))
                dy = max(0.0, max(a.y0, b.y0) - min(a.y1, b.y1))
                dist = dx * dx + dy * dy
                if best is None or dist < best[0]:
                    best = (dist, i, j)
        if best is None:
            break
        _, i, j = best
        merged = cleaned[i] | cleaned[j]
        cleaned = [r for k, r in enumerate(cleaned) if k not in (i, j)]
        cleaned.append(merged)
    cleaned.sort(key=lambda r: (round(r.y0, 1), r.x0))
    return cleaned


def _pixmap_png(page: "fitz.Page", clip: "fitz.Rect | None", dpi: int = 200) -> bytes:
    zoom = dpi / 72.0
    matrix = fitz.Matrix(zoom, zoom)
    if clip is None:
        pix = page.get_pixmap(matrix=matrix, colorspace=fitz.csRGB, alpha=False)
    else:
        pix = page.get_pixmap(matrix=matrix, clip=clip, colorspace=fitz.csRGB, alpha=False)
    return pix.tobytes("png")


def _normalize_math(text: str) -> str:
    text = (text or "").replace("\\[", "$$").replace("\\]", "$$")
    text = re.sub(r"\\\((.*?)\\\)", r"$\1$", text, flags=re.S)
    return text.strip()


def _heading_prefix(stripped: str) -> str | None:
    if not stripped or len(stripped) > 80:
        return None
    if re.match(r"^第[一二三四五六七八九十百千零〇两\d]+章", stripped):
        return "#"
    if re.match(r"^第[一二三四五六七八九十百千零〇两\d]+节", stripped):
        return "##"
    if re.match(r"^\d+(?:[.．]\d+)+", stripped):
        return "##"
    return None


def _mdify_headings(text: str) -> str:
    lines = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        prefix = _heading_prefix(stripped)
        lines.append(f"{prefix} {stripped}" if prefix else line)
    return "\n".join(lines).strip()


def _ocr_text_from_result(result) -> str:
    raw = (result.text or "").strip()
    if raw.startswith("{"):
        try:
            import json

            body = json.loads(raw)
            if isinstance(body, dict):
                ocr_text = body.get("ocr_text")
                if isinstance(ocr_text, str) and ocr_text.strip():
                    return _normalize_math(ocr_text)
                questions = body.get("questions") or []
                stems = [q.get("stem") for q in questions if isinstance(q, dict) and q.get("stem")]
                if stems:
                    return _normalize_math("\n".join(str(s) for s in stems))
        except (ValueError, TypeError):
            pass
    return _normalize_math(raw)


# ------------------------------------------------------------------ 单页解析

def _parse_page(doc, page, median_chars: float, ai) -> dict:
    raw_text = page.get_text("text") or ""
    compact = _compact(raw_text)
    char_count = len(compact)
    cjk_ratio = _cjk_count(compact) / max(1, char_count)
    low_chars = char_count == 0 or (median_chars > 0 and char_count < max(1, 0.35 * median_chars))
    low_cjk = char_count >= 20 and cjk_ratio < 0.5
    font_suspicious = _page_font_suspicious(doc, page) if char_count > 0 else False

    if low_chars or low_cjk or font_suspicious:
        # L3：整页渲染 200dpi 走 qwen-vl-ocr
        png = _pixmap_png(page, None, dpi=200)
        result = ai.vision(png, prompts.OCR_SYSTEM, model=settings.ocr_model)
        md = _ocr_text_from_result(result)
        if not md:
            md = raw_text.strip()
        return {
            "tier": "L3",
            "md": _mdify_headings(md),
            "char_count": len(_compact(md)),
            "tokens_in": int(getattr(result, "input_tokens", 0) or 0),
            "tokens_out": int(getattr(result, "output_tokens", 0) or 0),
            "cost_cny": float(getattr(result, "cost_cny", 0.0) or 0.0),
        }

    bad_regions = _span_bad_regions(page)
    image_regions, image_coverage = _image_regions(page)
    bad_regions.extend(image_regions)
    if image_coverage > 0.6:
        logger.debug("page %s image coverage %.2f", page.number + 1, image_coverage)
    regions = _merge_rects(bad_regions, page.rect, MAX_REGIONS)

    if not regions:
        # L1：纯文字直抽，保留块级阅读顺序
        blocks = [b for b in page.get_text("blocks") if str(b[4] or "").strip()]
        blocks.sort(key=lambda b: (round(float(b[1]), 1), float(b[0])))
        md = "\n\n".join(str(b[4]).strip() for b in blocks) or raw_text.strip()
        return {
            "tier": "L1",
            "md": _mdify_headings(md),
            "char_count": char_count,
            "tokens_in": 0,
            "tokens_out": 0,
            "cost_cny": 0.0,
        }

    # L2：L1 文本 + 命中区域裁切转 LaTeX，按阅读顺序回填
    blocks = page.get_text("blocks")
    used: set[int] = set()
    items: list[tuple[float, float, str]] = []
    tokens_in = tokens_out = 0
    cost = 0.0
    for region in regions:
        for idx, block in enumerate(blocks):
            if idx in used:
                continue
            try:
                bbox = fitz.Rect(block[:4])
            except (TypeError, ValueError):
                continue
            inter = bbox & region
            if inter.is_empty:
                continue
            ratio = inter.get_area() / max(1.0, bbox.get_area())
            if ratio >= 0.3 or _center_in(bbox, region):
                used.add(idx)
        png = _pixmap_png(page, region, dpi=200)
        result = ai.vision(png, L2_PROMPT, model=settings.vlm_model, json_mode=False)
        tokens_in += int(getattr(result, "input_tokens", 0) or 0)
        tokens_out += int(getattr(result, "output_tokens", 0) or 0)
        cost += float(getattr(result, "cost_cny", 0.0) or 0.0)
        md_part = _normalize_math(result.text)
        if md_part:
            items.append((region.y0, region.x0, md_part))

    for idx, block in enumerate(blocks):
        if idx in used:
            continue
        text = str(block[4] or "").strip()
        if text:
            items.append((float(block[1]), float(block[0]), text))
    items.sort(key=lambda item: (round(item[0], 1), item[1]))
    md = "\n\n".join(item[2] for item in items if item[2])
    return {
        "tier": "L2",
        "md": _mdify_headings(md),
        "char_count": len(_compact(md)),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_cny": cost,
    }


def _upsert_page(db: Session, textbook_id: int, page_no: int, **fields) -> TextbookPage:
    page = (
        db.query(TextbookPage)
        .filter(TextbookPage.textbook_id == textbook_id, TextbookPage.page_no == page_no)
        .one_or_none()
    )
    if page is None:
        page = TextbookPage(textbook_id=textbook_id, page_no=page_no)
        db.add(page)
    for key, value in fields.items():
        setattr(page, key, value)
    return page


# ------------------------------------------------------------------ 切分 + 向量

def _embed_text(chunk: dict) -> str:
    heading = " / ".join(chunk.get("heading_path") or [])
    return f"{heading}\n{chunk.get('content') or ''}".strip()


def _embed_and_store(db: Session, textbook_id: int) -> int:
    """读取 done 页 → 切分 → jieba 分词 → 批量 embedding → 幂等写 doc_chunks。"""
    pages = (
        db.query(TextbookPage)
        .filter(TextbookPage.textbook_id == textbook_id, TextbookPage.status == "done")
        .order_by(TextbookPage.page_no)
        .all()
    )
    chunks = chunk_markdown(
        [{"page_no": page.page_no, "md": page.md or ""} for page in pages if (page.md or "").strip()]
    )
    db.query(DocChunk).filter(DocChunk.textbook_id == textbook_id).delete(synchronize_session="fetch")
    db.flush()
    if not chunks:
        db.commit()
        return 0

    rows: list[DocChunk] = []
    for index, chunk in enumerate(chunks):
        content = chunk["content"]
        search_text = " ".join(jieba.lcut_for_search(content))
        row = DocChunk(
            textbook_id=textbook_id,
            chunk_index=index,
            page_no=int(chunk["page_no"]),
            heading_path=chunk.get("heading_path") or [],
            content=content,
            content_type=chunk.get("content_type") or "text",
            token_count=int(chunk.get("token_count") or 0),
            search_text=search_text,
        )
        db.add(row)
        rows.append(row)
    db.flush()

    textbook = db.get(Textbook, textbook_id)
    owner_id = textbook.created_by if textbook is not None else None
    ai = get_ai()
    for start in range(0, len(rows), EMBED_BATCH):
        batch = rows[start : start + EMBED_BATCH]
        texts = [
            _embed_text({"heading_path": row.heading_path, "content": row.content}) for row in batch
        ]
        vectors = ai.embed(texts)
        record_ai_usage(
            db,
            owner_id,
            "parse",
            estimate_result(settings.embedding_model, input_text="\n".join(texts)),
        )
        for row, vector in zip(batch, vectors, strict=False):
            row.embedding = vector
    db.commit()
    return len(rows)


# ------------------------------------------------------------------ 主流程

def _notify(progress, done: int, total: int) -> None:
    if not progress:
        return
    try:
        progress(done, total)
    except Exception:  # 进度回调不能影响解析
        logger.warning("parse progress callback failed", exc_info=True)


def parse_textbook(db: Session, textbook_id: int, progress=None) -> dict:
    """解析整册，返回 parse_stats；已 done 的页直接跳过。"""
    started = time.monotonic()
    textbook = db.get(Textbook, textbook_id)
    if textbook is None:
        raise not_found("教材不存在")

    stats: dict = {
        "total_pages": 0,
        "l1": 0,
        "l2": 0,
        "l3": 0,
        "failed": 0,
        "skipped": 0,
        "chunks": 0,
        "cost_cny": 0.0,
        "elapsed_seconds": 0.0,
    }

    storage = get_storage()
    try:
        pdf_path = storage.path(textbook.file_key)
    except Exception:
        textbook.status = "failed"
        textbook.parse_stats = {**stats, "error": "invalid file_key"}
        db.commit()
        raise
    if not pdf_path.exists():
        textbook.status = "failed"
        textbook.parse_stats = {**stats, "error": "file not found"}
        db.commit()
        raise FileNotFoundError(f"教材文件不存在: {textbook.file_key}")

    try:
        doc = fitz.open(str(pdf_path))
    except Exception as exc:
        textbook.status = "failed"
        textbook.parse_stats = {**stats, "error": f"open pdf failed: {exc}"}
        db.commit()
        raise

    total = int(doc.page_count)
    stats["total_pages"] = total
    textbook.page_count = total
    db.commit()

    # 全书中位字符数（跳过空页）
    counts: list[int] = []
    for page in doc:
        try:
            counts.append(len(_compact(page.get_text("text") or "")))
        except Exception:
            counts.append(0)
    nonzero = [c for c in counts if c > 0]
    median_chars = float(statistics.median(nonzero)) if nonzero else 0.0

    done_pages = {
        row[0]
        for row in db.query(TextbookPage.page_no)
        .filter(TextbookPage.textbook_id == textbook_id, TextbookPage.status == "done")
        .all()
    }

    owner_id = textbook.created_by
    ai = get_ai()
    done_count = 0
    fatal_error: str | None = None
    _notify(progress, 0, total)
    for index in range(total):
        page_no = index + 1
        if page_no in done_pages:
            stats["skipped"] += 1
            done_count += 1
            _notify(progress, done_count, total)
            continue
        try:
            page = doc[index]
            result = _parse_page(doc, page, median_chars, ai)
            if result["tokens_in"] or result["tokens_out"]:
                page_model = settings.ocr_model if result["tier"] == "L3" else settings.vlm_model
                record_ai_usage(
                    db,
                    owner_id,
                    "parse",
                    AIResult(
                        text="",
                        model=page_model,
                        input_tokens=result["tokens_in"],
                        output_tokens=result["tokens_out"],
                    ),
                )
            _upsert_page(
                db,
                textbook_id,
                page_no,
                tier=result["tier"],
                status="done",
                md=result["md"],
                char_count=result["char_count"],
                tokens_in=result["tokens_in"],
                tokens_out=result["tokens_out"],
                cost_cny=result["cost_cny"],
                error=None,
            )
            db.commit()
            tier = result["tier"].lower()
            if tier in ("l1", "l2", "l3"):
                stats[tier] += 1
            stats["cost_cny"] = round(stats["cost_cny"] + result["cost_cny"], 6)
            done_count += 1
        except (AIAuthError, AIModelError) as exc:
            # 额度耗尽/模型未开通：继续跑只会重复失败并浪费时间，立即中止
            logger.error("parse aborted at page %s: %s", page_no, exc)
            db.rollback()
            stats["failed"] += 1
            fatal_error = str(exc)[:500]
            stats["fatal_error"] = fatal_error
            done_count += 1
            try:
                _upsert_page(db, textbook_id, page_no, status="failed", error=fatal_error)
                db.commit()
            except Exception:
                db.rollback()
            _notify(progress, done_count, total)
            break
        except AIError as exc:
            logger.warning("parse page %s ai error: %s", page_no, exc)
            db.rollback()
            stats["failed"] += 1
            done_count += 1
            try:
                _upsert_page(db, textbook_id, page_no, status="failed", error=str(exc)[:2000])
                db.commit()
            except Exception:
                db.rollback()
            _notify(progress, done_count, total)
            continue
        except Exception as exc:
            logger.exception("parse page %s failed", page_no)
            db.rollback()
            stats["failed"] += 1
            done_count += 1
            try:
                _upsert_page(
                    db,
                    textbook_id,
                    page_no,
                    status="failed",
                    error=str(exc)[:2000],
                )
                db.commit()
            except Exception:
                db.rollback()
                logger.exception("mark page %s failed", page_no)
        _notify(progress, done_count, total)

    # 切分 + 向量化（失败则整册标记 failed，可重跑补齐）
    chunks_error: str | None = None
    try:
        stats["chunks"] = _embed_and_store(db, textbook_id)
    except Exception as exc:
        logger.exception("embed and store failed")
        db.rollback()
        chunks_error = str(exc)[:500]
        stats["chunks_error"] = chunks_error

    stats["processed"] = done_count
    stats["elapsed_seconds"] = round(time.monotonic() - started, 3)
    textbook = db.get(Textbook, textbook_id)
    if textbook is not None:
        textbook.page_count = total
        textbook.parse_stats = stats
        done_total = (
            db.query(TextbookPage)
            .filter(TextbookPage.textbook_id == textbook_id, TextbookPage.status == "done")
            .count()
        )
        if fatal_error or chunks_error or done_total == 0:
            textbook.status = "failed"
        else:
            textbook.status = "ready"
        db.commit()
    if stats["cost_cny"] >= COST_WARN_CNY:
        logger.warning(
            "教材 %s 解析成本 %.2f 元，超过单册告警阈值 %.2f 元",
            textbook_id,
            stats["cost_cny"],
            COST_WARN_CNY,
        )
    _notify(progress, total, total)
    return stats
