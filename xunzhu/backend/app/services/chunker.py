"""章节感知切分：书签/编号识别标题，公式完整性校验，chunk 512~1024 token。

设计要点
--------
1. 先把每页 Markdown 解析成「原子块」：代码块、表格、展示公式（``$$`` / ``\\[`` /
   ``\\begin{env}`` / ``\\left(``）永远不拆开；不配对的公式块向后合并直到闭合。
2. 普通段落再按句末标点切成「句子段」，用于在节内做 512~1024 token 的聚合；
   切句时跟踪数学定界符深度，深度不为 0 的位置绝不落刀。
3. 标题识别：Markdown 标题、``第X章/节``、``2.3``/``2.3.1`` 编号；
   维护 ``heading_path`` 层级；遇到标题先收口当前 chunk，再开启新节。
4. 相邻 chunk 在同一节内保留约 128 token 的 overlap（按原子块回取，避免切断公式）。
"""

from __future__ import annotations

import math
import re

# ------------------------------------------------------------------ 常量

TARGET_MIN_TOKENS = 512
TARGET_MAX_TOKENS = 1024
OVERLAP_TOKENS = 128

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_CHAPTER = re.compile(r"^第([一二三四五六七八九十百千零〇两\d]+)(章|节)\s*(.*)$")
_NUMBERED = re.compile(r"^(\d+(?:[.．]\d+)+)\s*(.*)$")
_ARABIC_CHAPTER = re.compile(r"^(\d{1,2})\s+([\u4e00-\u9fff].{0,39})$")
_NUMBERED_LIST = re.compile(r"^\d+[、.．]\s*")
_FORMULA_MARKERS = ("$$", "\\[", "\\begin{", "\\left")
_CJK_RANGES = ((0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF))
_PUNCT_SPLIT = "。！？；!?;"
_CODE_FENCE = re.compile(r"^(```|~~~)")


# ------------------------------------------------------------------ 文本估算

def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return any(lo <= code <= hi for lo, hi in _CJK_RANGES)


def estimate_tokens(text: str) -> int:
    """中文按字符数/1.6 估算，其他字符按 4 字符/token 估算。"""
    if not text:
        return 0
    cjk = 0
    other = 0
    for ch in text:
        if ch.isspace():
            continue
        if _is_cjk(ch):
            cjk += 1
        else:
            other += 1
    return max(1, int(math.ceil(cjk / 1.6 + other / 4.0)))


def _split_sentences(text: str) -> list[str]:
    """按句末标点切句；数学/代码定界符内部不切。"""
    out: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(text)
    # 各类定界符深度
    display = 0  # $$ 与 \[...\]
    env = 0  # \begin{}...\end{}
    left = 0  # \left...\right
    inline = 0  # $...$
    code = 0  # `...`
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            # 转义字符原样保留
            buf.append(ch)
            buf.append(nxt)
            i += 2
            continue
        if text.startswith("$$", i):
            display = 0 if display else 1
            buf.append("$$")
            i += 2
            continue
        if text.startswith("\\[", i):
            display += 1
            buf.append("\\[")
            i += 2
            continue
        if text.startswith("\\]", i):
            display = max(0, display - 1)
            buf.append("\\]")
            i += 2
            continue
        if text.startswith("\\begin{", i):
            env += 1
            buf.append("\\begin{")
            i += 7
            continue
        if text.startswith("\\end{", i):
            env = max(0, env - 1)
            buf.append("\\end{")
            i += 5
            continue
        if text.startswith("\\left", i):
            left += 1
            buf.append("\\left")
            i += 5
            continue
        if text.startswith("\\right", i):
            left = max(0, left - 1)
            buf.append("\\right")
            i += 6
            continue
        if ch == "$":
            inline = 0 if inline else 1
            buf.append(ch)
            i += 1
            continue
        if ch == "`":
            code = 0 if code else 1
            buf.append(ch)
            i += 1
            continue
        if ch in _PUNCT_SPLIT and display == 0 and env == 0 and left == 0 and inline == 0 and code == 0:
            buf.append(ch)
            piece = "".join(buf).strip()
            if piece:
                out.append(piece)
            buf = []
            i += 1
            continue
        if ch == "\n" and display == 0 and env == 0 and left == 0 and inline == 0 and code == 0:
            piece = "".join(buf).strip()
            if piece:
                out.append(piece)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    piece = "".join(buf).strip()
    if piece:
        out.append(piece)
    return out


def _delimiters_balanced(text: str) -> bool:
    """公式/代码定界符是否全部闭合。"""
    display = env = left = inline = code = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            if text.startswith("\\[", i):
                display += 1
                i += 2
                continue
            if text.startswith("\\]", i):
                display = max(0, display - 1)
                i += 2
                continue
            if text.startswith("\\begin{", i):
                env += 1
                i += 7
                continue
            if text.startswith("\\end{", i):
                env = max(0, env - 1)
                i += 5
                continue
            if text.startswith("\\left", i):
                left += 1
                i += 5
                continue
            if text.startswith("\\right", i):
                left = max(0, left - 1)
                i += 6
                continue
            i += 2
            continue
        if text.startswith("$$", i):
            display = 0 if display else 1
            i += 2
            continue
        if ch == "$":
            inline = 0 if inline else 1
            i += 1
            continue
        if ch == "`":
            code = 0 if code else 1
            i += 1
            continue
        i += 1
    return display == 0 and env == 0 and left == 0 and inline == 0 and code == 0


# ------------------------------------------------------------------ 块解析

def _is_table_line(line: str) -> bool:
    s = line.strip()
    return s.startswith("|") and ("|" in s[1:] or len(s) > 1)


def _collect_block(lines: list[str], start: int) -> tuple[str, int]:
    """从 start 起收集一个原子块，返回 (text, next_index)。"""
    line = lines[start]
    stripped = line.strip()

    # 代码围栏
    fence = _CODE_FENCE.match(stripped)
    if fence:
        marker = fence.group(1)
        buf = [line]
        i = start + 1
        while i < len(lines):
            buf.append(lines[i])
            if lines[i].strip().startswith(marker):
                i += 1
                break
            i += 1
        return "\n".join(buf).strip(), i

    # 表格：连续以 | 开头的行
    if _is_table_line(line):
        buf = [line]
        i = start + 1
        while i < len(lines) and _is_table_line(lines[i]):
            buf.append(lines[i])
            i += 1
        return "\n".join(buf).strip(), i

    # 展示公式 / 环境 / \left：按定界符配平向后合并
    if any(marker in stripped for marker in _FORMULA_MARKERS):
        buf = [line]
        i = start + 1
        while not _delimiters_balanced("\n".join(buf)) and i < len(lines):
            buf.append(lines[i])
            i += 1
        return "\n".join(buf).strip(), i

    # 普通段落：直到空行或新的块起始
    buf = [line]
    i = start + 1
    while i < len(lines):
        nxt = lines[i]
        ns = nxt.strip()
        if not ns:
            i += 1
            break
        if _CODE_FENCE.match(ns) or _is_table_line(nxt):
            break
        if any(marker in ns for marker in _FORMULA_MARKERS):
            # 段落中出现的展示公式单独成块
            break
        if _looks_like_heading(ns):
            break
        buf.append(nxt)
        i += 1
    return "\n".join(buf).strip(), i


def _looks_like_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 80:
        return False
    if _MD_HEADING.match(s):
        return True
    if _CHAPTER.match(s):
        return True
    m = _NUMBERED.match(s)
    if m and m.group(2):
        return True
    if _ARABIC_CHAPTER.match(s) and not s.endswith(("。", "，", "；", "：", "、", ".", ",")):
        return True
    return False


def _heading_info(line: str) -> tuple[int, str] | None:
    s = line.strip()
    if not s:
        return None
    m = _MD_HEADING.match(s)
    if m:
        return len(m.group(1)), m.group(2).strip()
    m = _CHAPTER.match(s)
    if m:
        level = 1 if m.group(2) == "章" else 2
        title = s.strip()
        return level, title
    m = _NUMBERED.match(s)
    if m and m.group(2):
        depth = m.group(1).replace("．", ".").count(".") + 1
        return max(2, depth), s.strip()
    m = _ARABIC_CHAPTER.match(s)
    if m:
        return 1, s.strip()
    return None


def _parse_page_blocks(page_no: int, md: str) -> list[dict]:
    lines = (md or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[dict] = []
    i = 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        if _looks_like_heading(lines[i]):
            blocks.append({"text": lines[i].strip(), "page_no": page_no, "kind": "heading"})
            i += 1
            continue
        text, nxt = _collect_block(lines, i)
        i = nxt
        if not text:
            continue
        raw_lines = text.split("\n")
        if len(raw_lines) == 1 and _looks_like_heading(text):
            blocks.append({"text": text, "page_no": page_no, "kind": "heading"})
            continue
        stripped = text.lstrip()
        if stripped.startswith(("```", "~~~")):
            blocks.append({"text": text, "page_no": page_no, "kind": "code"})
        elif stripped.startswith("|"):
            blocks.append({"text": text, "page_no": page_no, "kind": "table"})
        elif any(marker in text for marker in _FORMULA_MARKERS) and _delimiters_balanced(text):
            if estimate_tokens(text) >= 32 or stripped.startswith(("$$", "\\[", "\\begin{")):
                blocks.append({"text": text, "page_no": page_no, "kind": "formula"})
            else:
                for sent in _split_sentences(text):
                    blocks.append({"text": sent, "page_no": page_no, "kind": "text"})
        else:
            # 段落中的展示公式（$$...$$ 与正文混排）先整体作为 formula，避免切句破坏
            if any(marker in text for marker in _FORMULA_MARKERS):
                blocks.append({"text": text, "page_no": page_no, "kind": "formula"})
            else:
                for sent in _split_sentences(text):
                    blocks.append({"text": sent, "page_no": page_no, "kind": "text"})
    return blocks


def _hard_split(text: str, max_tokens: int) -> list[str]:
    """超长原子块的安全切分：只在定界符深度为 0 且非公式区域下刀。"""
    if estimate_tokens(text) <= max_tokens:
        return [text]
    # 以句子边界作为候选，若某个句子仍超长则按中文标点/空白退让
    sents = _split_sentences(text)
    if len(sents) > 1:
        out: list[str] = []
        buf: list[str] = []
        for s in sents:
            if buf and estimate_tokens("".join(buf) + s) > max_tokens:
                out.append("".join(buf))
                buf = []
            if estimate_tokens(s) > max_tokens:
                out.extend(_hard_split(s, max_tokens))
            else:
                buf.append(s)
        if buf:
            out.append("".join(buf))
        return out
    # 单句仍然超长：扫描安全落点
    target_chars = max(64, int(max_tokens * 1.6))
    out = []
    rest = text
    while rest and estimate_tokens(rest) > max_tokens:
        cut = -1
        depth = 0
        i = 0
        n = min(len(rest), target_chars * 2)
        while i < n:
            if rest.startswith("$$", i):
                depth = 0 if depth == 0 else -depth
                i += 2
                continue
            ch = rest[i]
            if ch == "\\" and i + 1 < len(rest):
                i += 2
                continue
            if ch in "。！？；!?;，、 \n" and depth == 0 and i >= target_chars:
                cut = i + 1
                break
            i += 1
        if cut <= 0:
            cut = target_chars
            # 落在公式定界符上则继续后移，宁可超长也不切断
            while cut < len(rest) and not _delimiters_balanced(rest[:cut]):
                cut += 1
            if cut >= len(rest):
                break
        out.append(rest[:cut])
        rest = rest[cut:]
    if rest:
        out.append(rest)
    return out


# ------------------------------------------------------------------ 打包

def _chunk_content_type(segments: list[dict]) -> str:
    total = sum(estimate_tokens(s["text"]) for s in segments)
    if total <= 0:
        return "text"
    counts: dict[str, int] = {}
    for s in segments:
        counts[s["kind"]] = counts.get(s["kind"], 0) + estimate_tokens(s["text"])
    for kind in ("formula", "table", "code"):
        if counts.get(kind, 0) / total >= 0.5:
            return kind
    return "text"


def _join_segments(segments: list[dict]) -> str:
    parts = []
    for s in segments:
        text = s["text"].strip("\n")
        if not text:
            continue
        parts.append(text)
    # 代码块/表格内部保留换行，块之间空一行
    return "\n\n".join(parts).strip()


def _overlap_tail(segments: list[dict]) -> list[dict]:
    """从尾部回取约 OVERLAP_TOKENS 的整块，避免切断公式。"""
    tail: list[dict] = []
    tokens = 0
    for seg in reversed(segments):
        t = estimate_tokens(seg["text"])
        if t > OVERLAP_TOKENS + 16:
            break
        if tail and tokens + t > OVERLAP_TOKENS + 16:
            break
        tail.append(seg)
        tokens += t
        if tokens >= OVERLAP_TOKENS:
            break
    tail.reverse()
    return tail


def _update_heading(path: list[dict], level: int, title: str) -> list[dict]:
    path = [h for h in path if h["level"] < level]
    if not path or path[-1]["title"] != title:
        path.append({"level": level, "title": title})
    return path


def _toc_entries(toc: list | None) -> list[dict]:
    entries: list[dict] = []
    for item in toc or []:
        try:
            if isinstance(item, dict):
                level = int(item.get("level") or item.get("lvl") or 1)
                title = str(item.get("title") or "").strip()
                page_no = int(item.get("page") or item.get("page_no") or 0)
            else:
                level, title, page_no = int(item[0]), str(item[1]).strip(), int(item[2])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if title and page_no > 0:
            entries.append({"level": max(1, level), "title": title, "page_no": page_no})
    entries.sort(key=lambda x: (x["page_no"], x["level"]))
    return entries


def chunk_markdown(pages: list[dict], toc: list | None = None) -> list[dict]:
    """pages: [{page_no, md}]；返回 [{page_no, heading_path, content, content_type, token_count}]。"""
    ordered = sorted(pages or [], key=lambda p: int(p.get("page_no") or 0))
    toc_entries = _toc_entries(toc)
    chunks: list[dict] = []

    heading: list[dict] = []
    current: list[dict] = []
    current_page: int | None = None
    overlap: list[dict] = []

    def flush(carry: bool) -> None:
        nonlocal current, current_page, overlap
        if not current:
            return
        content = _join_segments(current)
        if content:
            chunks.append(
                {
                    "page_no": int(current_page or current[0]["page_no"]),
                    "heading_path": [h["title"] for h in heading],
                    "content": content,
                    "content_type": _chunk_content_type(current),
                    "token_count": estimate_tokens(content),
                }
            )
        overlap = _overlap_tail(current) if carry else []
        current = []
        current_page = None

    for page in ordered:
        page_no = int(page.get("page_no") or 0)
        # TOC 在页首生效
        for entry in toc_entries:
            if entry["page_no"] == page_no:
                heading = _update_heading(heading, entry["level"], entry["title"])

        for block in _parse_page_blocks(page_no, page.get("md") or ""):
            info = _heading_info(block["text"]) if block["kind"] == "heading" else None
            if info is not None:
                prev_level = heading[-1]["level"] if heading else 0
                heading_only = bool(current) and all(s["kind"] == "heading" for s in current)
                if not heading_only:
                    flush(carry=False)
                    current_page = page_no
                    heading = _update_heading(heading, info[0], info[1])
                    current = [block]
                else:
                    # 连续标题（章→节）不单独成块，避免产生几个 token 的碎片
                    heading = _update_heading(heading, info[0], info[1])
                    if info[0] <= prev_level:
                        current = [block]
                        current_page = page_no
                    else:
                        current.append(block)
                continue

            segs = [block]
            if block["kind"] == "text":
                segs = [block]
            for seg in segs:
                # 超长块安全拆分（公式块不拆）
                if block["kind"] == "text" and estimate_tokens(seg["text"]) > TARGET_MAX_TOKENS:
                    pieces = _hard_split(seg["text"], TARGET_MAX_TOKENS)
                else:
                    pieces = [seg["text"]]
                for piece in pieces:
                    piece_seg = {
                        "text": piece,
                        "page_no": seg.get("page_no", page_no),
                        "kind": seg.get("kind", "text"),
                    }
                    if not current:
                        if overlap:
                            current = list(overlap)
                            current_page = int(overlap[0].get("page_no") or page_no)
                            overlap = []
                        if not current:
                            current_page = piece_seg["page_no"]
                    else:
                        projected = sum(estimate_tokens(s["text"]) for s in current) + estimate_tokens(
                            piece_seg["text"]
                        )
                        if projected > TARGET_MAX_TOKENS:
                            flush(carry=True)
                            if overlap:
                                current = list(overlap)
                                current_page = int(overlap[0].get("page_no") or piece_seg["page_no"])
                                overlap = []
                            else:
                                current_page = piece_seg["page_no"]
                    current.append(piece_seg)
                    if sum(estimate_tokens(s["text"]) for s in current) >= TARGET_MAX_TOKENS:
                        flush(carry=True)

    flush(carry=False)
    return chunks
