#!/usr/bin/env python3
"""把本目录的 Markdown 指南转成 DOCX（供 office_convert 导出 PDF）。

只覆盖指南实际用到的语法：标题、段落、有序/无序列表、引用、表格、代码块、图片、**粗体**、`行内代码`。

用法：
    <bundled python3> build_docx.py api-key-setup.md
"""
import os
import re
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BASE = os.path.dirname(os.path.abspath(__file__))
CJK_FONT = "PingFang SC"
MONO_FONT = "Menlo"


def style_doc(doc):
    normal = doc.styles["Normal"]
    normal.font.name = CJK_FONT
    normal.font.size = Pt(10.5)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), CJK_FONT)
    for name, size in (("Heading 1", 20), ("Heading 2", 15), ("Heading 3", 12)):
        st = doc.styles[name]
        st.font.name = CJK_FONT
        st.font.size = Pt(size)
        st.font.color.rgb = RGBColor(0x1F, 0x28, 0x37)
        st._element.rPr.rFonts.set(qn("w:eastAsia"), CJK_FONT)


def add_rich_text(par, text):
    """处理 **粗体** 与 `行内代码`。"""
    for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            run = par.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("`") and part.endswith("`"):
            run = par.add_run(part[1:-1])
            run.font.name = MONO_FONT
            run.font.size = Pt(9.5)
            run._element.rPr.rFonts.set(qn("w:eastAsia"), MONO_FONT)
        else:
            par.add_run(part)


def add_code_block(doc, lines):
    par = doc.add_paragraph()
    par.paragraph_format.left_indent = Cm(0.4)
    par.paragraph_format.space_before = Pt(4)
    par.paragraph_format.space_after = Pt(6)
    run = par.add_run("\n".join(lines))
    run.font.name = MONO_FONT
    run.font.size = Pt(9)
    run._element.rPr.rFonts.set(qn("w:eastAsia"), MONO_FONT)
    shading = par._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), "F3F4F6")
    shading.append(shd)


def add_table(doc, rows):
    header = [c.strip() for c in rows[0].strip("|").split("|")]
    body = [[c.strip() for c in r.strip("|").split("|")] for r in rows[2:]]
    table = doc.add_table(rows=1, cols=len(header))
    table.style = "Light Grid Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, cell in enumerate(table.rows[0].cells):
        cell.text = ""
        add_rich_text(cell.paragraphs[0], header[i])
        for run in cell.paragraphs[0].runs:
            run.bold = True
    for row in body:
        cells = table.add_row().cells
        for i, value in enumerate(row[: len(header)]):
            cells[i].text = ""
            add_rich_text(cells[i].paragraphs[0], value)
    # 行内禁止跨页拆分；表头跨页重复
    for tr in table._tbl.tr_lst:
        trPr = tr.get_or_add_trPr()
        cant = OxmlElement("w:cantSplit")
        trPr.append(cant)
    hdr_trPr = table.rows[0]._tr.get_or_add_trPr()
    hdr_trPr.append(OxmlElement("w:tblHeader"))
    doc.add_paragraph()


def convert(md_path, docx_path):
    lines = open(md_path, encoding="utf-8").read().splitlines()
    doc = Document()
    style_doc(doc)
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            block, i = [], i + 1
            while i < n and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            add_code_block(doc, block)
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < n and set(lines[i + 1].strip().replace("|", "").replace("-", "").replace(":", "")) <= {" "}:
            block = []
            while i < n and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            add_table(doc, block)
            continue

        m = re.match(r"^(#{1,3})\s+(.*)$", stripped)
        if m:
            doc.add_heading(m.group(2).strip(), level=len(m.group(1)))
            i += 1
            continue

        m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)", stripped)
        if m:
            img = os.path.join(os.path.dirname(md_path), m.group(2))
            if os.path.exists(img):
                doc.add_picture(img, width=Cm(14))
                cap = doc.add_paragraph(m.group(1))
                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in cap.runs:
                    run.font.size = Pt(9)
                    run.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)
            i += 1
            continue

        if stripped.startswith(">"):
            par = doc.add_paragraph()
            par.paragraph_format.left_indent = Cm(0.4)
            add_rich_text(par, stripped.lstrip("> ").strip())
            for run in par.runs:
                run.italic = True
                run.font.color.rgb = RGBColor(0x4B, 0x55, 0x63)
            i += 1
            continue

        m = re.match(r"^(\d+)\.\s+(.*)$", stripped)
        if m:
            par = doc.add_paragraph(style="List Number")
            add_rich_text(par, m.group(2))
            i += 1
            continue

        if re.match(r"^[-*]\s+", stripped):
            par = doc.add_paragraph(style="List Bullet")
            add_rich_text(par, re.sub(r"^[-*]\s+", "", stripped))
            i += 1
            continue

        if stripped in ("---", "***"):
            doc.add_paragraph()
            i += 1
            continue

        if stripped:
            par = doc.add_paragraph()
            add_rich_text(par, stripped)
        i += 1

    doc.save(docx_path)
    return docx_path


if __name__ == "__main__":
    md = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "api-key-setup.md")
    out = os.path.splitext(md)[0] + ".docx"
    print(convert(md, out))
