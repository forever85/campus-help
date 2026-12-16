"""
校园帮文档构建脚本：把 Markdown 转成 Word（.docx）
用法：
    python tools/build_docx.py                       # 转换默认的全部文档
    python tools/build_docx.py 校园帮-需求规格说明书.md   # 只转换指定文件

说明：
    1. 需要 python-docx：pip install python-docx
    2. 生成的 .docx 与同名 .md 放在同一目录，Word 打开后按提示"更新域"即可生成目录。
    3. 支持的 Markdown 语法：标题、段落、引用、有序/无序列表、GFM 表格、
       围栏代码块（含 mermaid）、分隔线、行内的 **加粗**、`代码`、[链接](地址)。
"""

import re
import sys
from pathlib import Path

try:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
except ImportError:
    sys.exit("缺少依赖，请先执行：pip install python-docx")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DOCS = [
    "校园帮-需求规格说明书.md",
    "database/数据库设计说明.md",
    "database/数据字典.md",
]

CJK_FONT = "Microsoft YaHei"
MONO_FONT = "Consolas"
CODE_BG = "F4F5F7"
TABLE_HEADER_BG = "EAF2FB"


# ---------------------------------------------------------------- 基础工具

def set_cell_background(cell, color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    tc_pr.append(shd)


def configure_styles(doc: Document) -> None:
    """设置正文与标题的中文字体，避免 Word 里出现方框或字体不一致。"""
    normal = doc.styles["Normal"]
    normal.font.name = CJK_FONT
    normal.font.size = Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), CJK_FONT)

    for name, size in (("Heading 1", 18), ("Heading 2", 15), ("Heading 3", 13), ("Heading 4", 11.5)):
        try:
            style = doc.styles[name]
        except KeyError:
            continue
        style.font.name = CJK_FONT
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(0x1A, 0x1A, 0x1A)
        style.font.bold = True
        style.element.rPr.rFonts.set(qn("w:eastAsia"), CJK_FONT)


def add_toc(doc: Document) -> None:
    """插入一个可更新的目录域。"""
    paragraph = doc.add_paragraph()
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    begin.set(qn("w:dirty"), "true")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = r' TOC \o "1-3" \h \z \u '
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")

    run._r.append(begin)
    run._r.append(instr)
    run._r.append(separate)
    paragraph.add_run("（在 Word 中按 Ctrl+A 后按 F9，或右键“更新域”生成目录）")
    run2 = paragraph.add_run()
    run2._r.append(end)


# ---------------------------------------------------------------- 行内格式

INLINE_PATTERN = re.compile(
    r"(\*\*.+?\*\*)"          # 加粗
    r"|(`[^`]+`)"             # 行内代码
    r"|(\[[^\]]+\]\([^)]+\))" # 链接
    r"|(\*[^*]+\*)"           # 斜体
)


def add_inline(paragraph, text: str) -> None:
    """把一行 Markdown 文本按行内语法渲染到段落里。"""
    pos = 0
    for match in INLINE_PATTERN.finditer(text):
        if match.start() > pos:
            paragraph.add_run(text[pos : match.start()])
        bold, code, link, italic = match.groups()
        if bold:
            paragraph.add_run(bold[2:-2]).bold = True
        elif code:
            run = paragraph.add_run(code[1:-1])
            run.font.name = MONO_FONT
            run.font.size = Pt(9.5)
            run._element.rPr.rFonts.set(qn("w:eastAsia"), MONO_FONT)
        elif link:
            label = link[1:link.index("]")]
            url = link[link.index("](") + 2 : -1]
            run = paragraph.add_run(f"{label}（{url}）")
            run.font.color.rgb = RGBColor(0x1A, 0x5F, 0xB4)
        else:
            paragraph.add_run(italic[1:-1]).italic = True
        pos = match.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])


# ---------------------------------------------------------------- 块级解析

def split_table_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def render_table(doc: Document, rows: list[str]) -> None:
    table = doc.add_table(rows=1, cols=len(split_table_row(rows[0])))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    header_cells = table.rows[0].cells
    for idx, value in enumerate(split_table_row(rows[0])):
        cell = header_cells[idx]
        cell.text = ""
        add_inline(cell.paragraphs[0], value)
        for run in cell.paragraphs[0].runs:
            run.bold = True
        set_cell_background(cell, TABLE_HEADER_BG)

    for line in rows[1:]:
        values = split_table_row(line)
        cells = table.add_row().cells
        for idx in range(len(cells)):
            text = values[idx] if idx < len(values) else ""
            cells[idx].text = ""
            add_inline(cells[idx].paragraphs[0], text)

    doc.add_paragraph()


def render_code_block(doc: Document, code: str, lang: str) -> None:
    label = f"{lang}" if lang else "code"
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.left_indent = Pt(12)
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(8)
    run = paragraph.add_run(code.rstrip("\n"))
    run.font.name = MONO_FONT
    run.font.size = Pt(8.5)
    run._element.rPr.rFonts.set(qn("w:eastAsia"), MONO_FONT)
    run.font.color.rgb = RGBColor(0x22, 0x22, 0x22)
    p_pr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), CODE_BG)
    p_pr.append(shd)


def convert(md_path: Path) -> Path:
    lines = md_path.read_text(encoding="utf-8").split("\n")
    doc = Document()
    configure_styles(doc)

    doc.add_heading(md_path.stem, level=0)
    add_toc(doc)
    doc.add_page_break()

    index = 0
    total = len(lines)
    while index < total:
        line = lines[index]
        stripped = line.strip()

        # 代码块
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            index += 1
            buffer = []
            while index < total and not lines[index].strip().startswith("```"):
                buffer.append(lines[index])
                index += 1
            index += 1
            render_code_block(doc, "\n".join(buffer), lang)
            continue

        # 分隔线
        if stripped in ("---", "***", "___"):
            paragraph = doc.add_paragraph()
            p_pr = paragraph._p.get_or_add_pPr()
            borders = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), "6")
            bottom.set(qn("w:color"), "D0D0D0")
            borders.append(bottom)
            p_pr.append(borders)
            index += 1
            continue

        # 标题
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            doc.add_heading(level=min(level, 4))
            add_inline(doc.paragraphs[-1], heading.group(2))
            index += 1
            continue

        # 表格
        if stripped.startswith("|") and index + 1 < total and re.match(
            r"^\|[\s\-:|]+\|$", lines[index + 1].strip()
        ):
            rows = [line]
            index += 2
            while index < total and lines[index].strip().startswith("|"):
                rows.append(lines[index])
                index += 1
            render_table(doc, rows)
            continue

        # 引用
        if stripped.startswith(">"):
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Pt(18)
            add_inline(paragraph, stripped.lstrip(">").strip())
            for run in paragraph.runs:
                run.italic = True
                run.font.color.rgb = RGBColor(0x44, 0x44, 0x44)
            index += 1
            continue

        # 列表
        bullet = re.match(r"^([-*+])\s+(.*)$", stripped)
        numbered = re.match(r"^(\d+)\.\s+(.*)$", stripped)
        if bullet or numbered:
            style = "List Bullet" if bullet else "List Number"
            paragraph = doc.add_paragraph(style=style)
            add_inline(paragraph, (bullet or numbered).group(2))
            index += 1
            continue

        # 空行
        if not stripped:
            index += 1
            continue

        # 普通段落（连续非空行合并为一段）
        buffer = [stripped]
        index += 1
        while index < total and lines[index].strip() and not re.match(
            r"^(#{1,6}\s|[-*+]\s|\d+\.\s|>|\||```)", lines[index].strip()
        ):
            buffer.append(lines[index].strip())
            index += 1
        paragraph = doc.add_paragraph()
        add_inline(paragraph, " ".join(buffer))

    docx_path = md_path.with_suffix(".docx")
    doc.save(docx_path)
    return docx_path


def main() -> None:
    targets = sys.argv[1:] or DEFAULT_DOCS
    for name in targets:
        md_path = (PROJECT_ROOT / name).resolve()
        if not md_path.exists():
            print(f"[跳过] 找不到 {md_path}")
            continue
        out = convert(md_path)
        print(f"[OK] {md_path.name} -> {out.name}")


if __name__ == "__main__":
    main()
