from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import textwrap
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
        if stripped[:2].isdigit() and len(stripped) > 2 and stripped[1] == "." and stripped[2] == " ":
            flush_paragraph()
            blocks.append(Block("numbered", stripped))
            continue
        paragraph.append(stripped)

    flush_paragraph()
    return blocks


def wrap_block_text(text: str, width: int, initial_indent: str = "", subsequent_indent: str = "") -> list[str]:
    return textwrap.wrap(
        text,
        width=width,
        break_long_words=False,
        break_on_hyphens=False,
        initial_indent=initial_indent,
        subsequent_indent=subsequent_indent,
    ) or [initial_indent.rstrip()]


def pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf_pages(blocks: list[Block]) -> list[str]:
    page_width = 595
    page_height = 842
    left = 52
    right = 52
    top = 60
    bottom = 55
    usable_width = page_width - left - right

    styles = {
        "heading1": {"font": "F2", "size": 18, "leading": 24, "space_before": 4, "space_after": 8},
        "heading2": {"font": "F2", "size": 14, "leading": 18, "space_before": 8, "space_after": 4},
        "heading3": {"font": "F2", "size": 12, "leading": 16, "space_before": 6, "space_after": 2},
        "paragraph": {"font": "F1", "size": 10.5, "leading": 14, "space_before": 0, "space_after": 6},
        "bullet": {"font": "F1", "size": 10.5, "leading": 14, "space_before": 0, "space_after": 2},
        "numbered": {"font": "F1", "size": 10.5, "leading": 14, "space_before": 0, "space_after": 2},
    }

    pages: list[str] = []
    current_commands: list[str] = []
    y = page_height - top

    def new_page() -> None:
        nonlocal current_commands, y
        if current_commands:
            pages.append("\n".join(current_commands))
        current_commands = []
        y = page_height - top

    def ensure_room(lines_needed: int, leading: float, before: float, after: float) -> None:
        nonlocal y
        needed = before + (lines_needed * leading) + after
        if y - needed < bottom:
            new_page()

    def add_line(text: str, font: str, size: float, x: float, y_pos: float) -> None:
        current_commands.append(f"BT /{font} {size:.2f} Tf {x:.2f} {y_pos:.2f} Td ({pdf_escape(text)}) Tj ET")

    for block in blocks:
        if block.kind == "heading":
            key = "heading1" if block.level <= 1 else "heading2" if block.level == 2 else "heading3"
            style = styles[key]
            approx_width = max(20, int(usable_width / (style["size"] * 0.58)))
            lines = wrap_block_text(block.text, approx_width)
            ensure_room(len(lines), style["leading"], style["space_before"], style["space_after"])
            y -= style["space_before"]
            for line in lines:
                add_line(line, style["font"], style["size"], left, y)
                y -= style["leading"]
            y -= style["space_after"]
            continue

        if block.kind == "bullet":
            style = styles["bullet"]
            approx_width = max(30, int((usable_width - 14) / (style["size"] * 0.55)))
            lines = wrap_block_text(block.text, approx_width, initial_indent="- ", subsequent_indent="  ")
            ensure_room(len(lines), style["leading"], style["space_before"], style["space_after"])
            y -= style["space_before"]
            for line in lines:
                add_line(line, style["font"], style["size"], left + 6, y)
                y -= style["leading"]
            y -= style["space_after"]
            continue

        key = "numbered" if block.kind == "numbered" else "paragraph"
        style = styles[key]
        approx_width = max(35, int(usable_width / (style["size"] * 0.55)))
        lines = wrap_block_text(block.text, approx_width)
        ensure_room(len(lines), style["leading"], style["space_before"], style["space_after"])
        y -= style["space_before"]
        for line in lines:
            add_line(line, style["font"], style["size"], left, y)
            y -= style["leading"]
        y -= style["space_after"]

    if current_commands:
        pages.append("\n".join(current_commands))
    return pages


def write_pdf(path: Path, blocks: list[Block]) -> None:
    page_width = 595
    page_height = 842
    page_streams = build_pdf_pages(blocks)

    objects: list[bytes | None] = [None, None, None, None]
    font_regular_id = 3
    font_bold_id = 4
    page_ids: list[int] = []

    for stream in page_streams:
        stream_bytes = stream.encode("ascii", errors="replace")
        content_obj = len(objects) + 1
        objects.append(
            b"<< /Length "
            + str(len(stream_bytes)).encode("ascii")
            + b" >>\nstream\n"
            + stream_bytes
            + b"\nendstream"
        )
        page_obj = len(objects) + 1
        page_ids.append(page_obj)
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_width} {page_height}] "
                f"/Resources << /Font << /F1 {font_regular_id} 0 R /F2 {font_bold_id} 0 R >> >> "
                f"/Contents {content_obj} 0 R >>"
            ).encode("ascii")
        )

    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Count {len(page_ids)} /Kids [{kids}] >>".encode("ascii")
    objects[2] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"

    pdf = bytearray()
    pdf.extend(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{idx} 0 obj\n".encode("ascii"))
        pdf.extend(obj or b"")
        pdf.extend(b"\nendobj\n")

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )

    path.write_bytes(pdf)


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
    help_blocks = parse_markdown(HELP_MD)
    report_blocks = parse_markdown(REPORT_MD)
    write_pdf(HELP_PDF, help_blocks)
    write_docx(REPORT_DOCX, report_blocks, "GeoDigitizer Lite - Plugin Structure Report")
    print(f"Generated: {HELP_PDF.name}")
    print(f"Generated: {REPORT_DOCX.name}")


if __name__ == "__main__":
    main()
