from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
import sys
import xml.sax.saxutils as saxutils
import zipfile


DOCS_DIR = Path(__file__).resolve().parent
HELP_MD = DOCS_DIR / "GeoDigitizerLite_Help.md"
REPORT_MD = DOCS_DIR / "GeoDigitizerLite_Plugin_Structure_Report.md"
HELP_PDF = DOCS_DIR / "GeoDigitizerLite_Help.pdf"
REPORT_DOCX = DOCS_DIR / "GeoDigitizerLite_Plugin_Structure_Report.docx"


@dataclass
class Block:
    kind: str
    text: str
    level: int = 0


def parse_markdown(path: Path) -> list[Block]:
    blocks: list[Block] = []
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        if paragraph:
            blocks.append(Block("paragraph", " ".join(paragraph).strip()))
            paragraph.clear()

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped:
            flush_paragraph()
            continue
        if stripped.startswith("#"):
            flush_paragraph()
            level = len(stripped) - len(stripped.lstrip("#"))
            text = stripped[level:].strip()
            blocks.append(Block("heading", text, level))
            continue
        if stripped.startswith("- "):
            flush_paragraph()
            blocks.append(Block("bullet", stripped[2:].strip()))
            continue
        if re.match(r"\d+\. ", stripped):
            flush_paragraph()
            blocks.append(Block("numbered", stripped))
            continue
        paragraph.append(stripped)

    flush_paragraph()
    return blocks


def inline_markup(text: str) -> str:
    """Markdown **bold**, *italic* and `code` as ReportLab paragraph markup."""
    out = []
    for index, part in enumerate(text.split("`")):
        part = saxutils.escape(part)
        if index % 2:
            out.append(f'<font face="Courier" size="9">{part}</font>')
            continue
        out.append(part)
    joined = "".join(out)
    codes: list[str] = []

    def keep(match: re.Match) -> str:  # asterisks inside code are not markup
        codes.append(match.group(0))
        return f"\x00{len(codes) - 1}\x00"

    joined = re.sub(r"<font.*?</font>", keep, joined)
    joined = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", joined)
    joined = re.sub(r"\*(.+?)\*", r"<i>\1</i>", joined)
    return re.sub("\x00(\\d+)\x00", lambda m: codes[int(m.group(1))], joined)


def write_pdf(path: Path, blocks: list[Block]) -> None:
    """Manual as PDF, with linked contents, bookmarks and page numbers.

    Needs ReportLab, which the QGIS Windows installer includes; the plugin itself does not use it.
    """
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import BaseDocTemplate, Frame, PageBreak, PageTemplate, Paragraph, Spacer
    from reportlab.platypus.tableofcontents import TableOfContents

    dark = HexColor("#17324a")
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=14, spaceAfter=6)
    item = ParagraphStyle("item", parent=body, leftIndent=14, bulletIndent=3, spaceAfter=3)
    title = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=22, leading=28, textColor=dark, spaceAfter=4)
    heading = ParagraphStyle("heading", fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=dark,
                             spaceBefore=12, spaceAfter=5, keepWithNext=1)
    doc_title = next(block.text for block in blocks if block.kind == "heading" and block.level == 1)

    class Manual(BaseDocTemplate):
        def afterFlowable(self, flowable):
            key = getattr(flowable, "section_key", None)
            if key:
                self.canv.bookmarkPage(key)
                self.canv.addOutlineEntry(flowable.getPlainText(), key, level=0)
                self.notify("TOCEntry", (0, flowable.getPlainText(), self.page, key))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(HexColor("#5c6b78"))
        canvas.drawString(20 * mm, 11 * mm, doc_title)
        canvas.drawRightString(A4[0] - 20 * mm, 11 * mm, str(doc.page))
        canvas.restoreState()

    doc = Manual(str(path), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                 bottomMargin=20 * mm, title=doc_title, author="SismoLab-3D (F. Maesano)")
    doc.addPageTemplates(PageTemplate("page", [Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")],
                                      onPage=footer))
    contents = TableOfContents(dotsMinLevel=0)
    contents.levelStyles = [ParagraphStyle("toc", fontName="Helvetica", fontSize=10.5, leading=17)]

    story, section = [], 0
    for block in blocks:
        text = inline_markup(block.text)
        if block.kind == "heading" and block.level <= 1:
            story.append(Paragraph(text, title))
        elif block.kind == "heading":
            section += 1
            if section == 1:
                story += [Spacer(1, 10), contents, PageBreak()]
            flowable = Paragraph(text, heading)
            flowable.section_key = f"section-{section}"
            story.append(flowable)
        elif block.kind == "bullet":
            story.append(Paragraph(text, item, bulletText="\u2022"))
        elif block.kind == "numbered":
            number, rest = text.split(" ", 1)
            story.append(Paragraph(rest, item, bulletText=number))
        else:
            story.append(Paragraph(text, body))
    doc.multiBuild(story)


def xml_text(text: str) -> str:
    return saxutils.escape(text)


def build_docx_document_xml(blocks: list[Block]) -> str:
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">',
        "<w:body>",
    ]

    for block in blocks:
        if block.kind == "heading":
            style = "Heading1" if block.level <= 1 else "Heading2" if block.level == 2 else "Heading3"
            parts.append(
                f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>'
                f'<w:r><w:t xml:space="preserve">{xml_text(block.text)}</w:t></w:r></w:p>'
            )
        elif block.kind == "bullet":
            text = f"- {block.text}"
            parts.append(
                f'<w:p><w:r><w:t xml:space="preserve">{xml_text(text)}</w:t></w:r></w:p>'
            )
        else:
            parts.append(
                f'<w:p><w:r><w:t xml:space="preserve">{xml_text(block.text)}</w:t></w:r></w:p>'
            )

    parts.append(
        '<w:sectPr>'
        '<w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1134" w:bottom="1440" w:left="1134" w:header="708" w:footer="708" w:gutter="0"/>'
        '</w:sectPr>'
    )
    parts.append("</w:body></w:document>")
    return "".join(parts)


def write_docx(path: Path, blocks: list[Block], title: str) -> None:
    created = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>
"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>
"""
    app = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
 xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Application>GeoDigitizer Lite Docs Generator</Application>
</Properties>
"""
    core = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:dcterms="http://purl.org/dc/terms/"
 xmlns:dcmitype="http://purl.org/dc/dcmitype/"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>{xml_text(title)}</dc:title>
  <dc:creator>Codex</dc:creator>
  <cp:lastModifiedBy>Codex</cp:lastModifiedBy>
  <dcterms:created xsi:type="dcterms:W3CDTF">{created}</dcterms:created>
  <dcterms:modified xsi:type="dcterms:W3CDTF">{created}</dcterms:modified>
</cp:coreProperties>
"""
    styles = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:qFormat/>
    <w:rPr>
      <w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>
      <w:sz w:val="22"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/>
    <w:next w:val="Normal"/>
    <w:qFormat/>
    <w:pPr><w:spacing w:before="240" w:after="120"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="32"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading2">
    <w:name w:val="heading 2"/>
    <w:basedOn w:val="Normal"/>
    <w:next w:val="Normal"/>
    <w:qFormat/>
    <w:pPr><w:spacing w:before="180" w:after="80"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="26"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading3">
    <w:name w:val="heading 3"/>
    <w:basedOn w:val="Normal"/>
    <w:next w:val="Normal"/>
    <w:qFormat/>
    <w:pPr><w:spacing w:before="120" w:after="60"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="24"/></w:rPr>
  </w:style>
</w:styles>
"""
    document = build_docx_document_xml(blocks)

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("docProps/app.xml", app)
        zf.writestr("docProps/core.xml", core)
        zf.writestr("word/document.xml", document)
        zf.writestr("word/styles.xml", styles)


def main() -> None:
    """Build the Help PDF; with ``--report`` also the DOCX of the structure report."""
    write_pdf(HELP_PDF, parse_markdown(HELP_MD))
    print(f"Generated: {HELP_PDF.name}")
    if "--report" in sys.argv[1:]:
        write_docx(REPORT_DOCX, parse_markdown(REPORT_MD), "GeoDigitizer Lite - Plugin Structure Report")
        print(f"Generated: {REPORT_DOCX.name}")


if __name__ == "__main__":
    main()
