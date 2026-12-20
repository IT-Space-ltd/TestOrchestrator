"""Format builders for TM generated documents and reports (delta D12)."""

from __future__ import annotations

import csv
import html
import io
import re
from html.parser import HTMLParser

from ..branding import PRODUCT_DISPLAY_NAME
from .models import tm_setting, utcnow
from .rich_text import render_markdown

TABLE_OF_CONTENTS_LABEL = "Table of contents"

OUTPUT_FORMATS = {
    "html": ("HTML document", "text/html", ".html"),
    "pdf": ("PDF print layout", "application/pdf", ".pdf"),
    "csv": ("CSV", "text/csv", ".csv"),
    "xlsx": ("Excel workbook",
             "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
             ".xlsx"),
    "docx": ("Word document",
             "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             ".docx"),
    "email_html": ("Mailable HTML", "text/html", ".html"),
}

DOCUMENT_LANGUAGES = {
    "en": {
        "test_specification": "Test cases",
        "requirement_specification": "Requirement specification",
        "table_of_contents": TABLE_OF_CONTENTS_LABEL,
        "summary": "Summary",
        "preconditions": "Preconditions",
        "steps": "Steps",
        "expected_result": "Expected result",
        "postconditions": "Postconditions",
        "keywords": "Keywords",
        "requirements": "Requirements",
        "custom_fields": "Custom fields",
        "attachments": "Attachments",
        "origin": "Origin",
        "cases_without_suite": "Cases without suite",
        "ungrouped_requirements": "Ungrouped requirements",
        "scope": "Scope",
        "acceptance_criteria": "Acceptance criteria",
        "coverage": "Coverage",
        "generated": "Generated",
        "project": "Project",
    },
    "de": {
        "test_specification": "Testfälle",
        "requirement_specification": "Anforderungsspezifikation",
        "table_of_contents": "Inhaltsverzeichnis",
        "summary": "Zusammenfassung",
        "preconditions": "Vorbedingungen",
        "steps": "Schritte",
        "expected_result": "Erwartetes Ergebnis",
        "postconditions": "Nachbedingungen",
        "keywords": "Schlüsselwörter",
        "requirements": "Anforderungen",
        "custom_fields": "Benutzerdefinierte Felder",
        "attachments": "Anhänge",
        "origin": "Herkunft",
        "cases_without_suite": "Fälle ohne Suite",
        "ungrouped_requirements": "Nicht gruppierte Anforderungen",
        "scope": "Umfang",
        "acceptance_criteria": "Akzeptanzkriterien",
        "coverage": "Abdeckung",
        "generated": "Erstellt",
        "project": "Projekt",
    },
    "hu": {
        "test_specification": "Tesztesetek",
        "requirement_specification": "Követelményspecifikáció",
        "table_of_contents": "Tartalomjegyzék",
        "summary": "Összegzés",
        "preconditions": "Előfeltételek",
        "steps": "Lépések",
        "expected_result": "Várt eredmény",
        "postconditions": "Utófeltételek",
        "keywords": "Kulcsszavak",
        "requirements": "Követelmények",
        "custom_fields": "Egyéni mezők",
        "attachments": "Mellékletek",
        "origin": "Eredet",
        "cases_without_suite": "Csomag nélküli tesztek",
        "ungrouped_requirements": "Csoportosítatlan követelmények",
        "scope": "Hatókör",
        "acceptance_criteria": "Elfogadási kritériumok",
        "coverage": "Lefedettség",
        "generated": "Létrehozva",
        "project": "Projekt",
    },
}

SPEC_CONTENT_OPTIONS = (
    "summary", "preconditions", "steps", "expected_results",
    "postconditions", "keywords", "requirements", "custom_fields",
    "attachments", "origin",
)


def document_branding() -> dict:
    return {
        "company_name": (tm_setting("document.company_name", "") or "")[:128],
        "copyright_text": (tm_setting("document.copyright_text", "") or "")[:256],
        "confidentiality": (tm_setting("document.confidentiality_statement", "") or "")[:256],
    }


def labels_for(language: str | None) -> dict:
    return DOCUMENT_LANGUAGES.get(language or "en", DOCUMENT_LANGUAGES["en"])


def default_spec_options() -> dict:
    out = dict.fromkeys(SPEC_CONTENT_OPTIONS, True)
    out["toc"] = True
    out["language"] = "en"
    return out


def normalize_spec_options(values) -> dict:
    def present(key):
        if hasattr(values, "getlist"):
            return bool(values.getlist(key))
        return bool(values.get(key))

    raw_language = values.get("language", "en") if hasattr(values, "get") else "en"
    explicit = bool(values.get("options_present")) if hasattr(values, "get") else True
    defaults = default_spec_options()
    out = {}
    for key in SPEC_CONTENT_OPTIONS:
        out[key] = present(key) if explicit else defaults[key]
    out["toc"] = present("toc") if explicit else defaults["toc"]
    out["language"] = raw_language if raw_language in DOCUMENT_LANGUAGES else "en"
    return out


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.block_tags = {"p", "div", "br", "li", "ul", "ol", "pre", "hr",
                           "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"}

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in {"br", "li", "p", "pre", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.block_tags:
            self.parts.append("\n")

    def text(self):
        lines = [" ".join(line.split()) for line in "".join(self.parts).splitlines()]
        return "\n".join(line for line in lines if line).strip()


def markdown_plain(text: str | None) -> str:
    parser = _PlainText()
    parser.feed(str(render_markdown(text or "")))
    parser.close()
    return parser.text()


def clean_text(value) -> str:
    text = str(value if value is not None else "")
    return "".join(ch for ch in text if ch in "\t\n\r" or ord(ch) >= 0x20)


def csv_safe(value) -> str:
    text = clean_text(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def spreadsheet_cell(value):
    """Return a formula-safe Excel cell while preserving real numeric types."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return csv_safe(value)


def csv_bytes(headers, rows) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow([csv_safe(value) for value in headers])
    for row in rows:
        writer.writerow([csv_safe(value) for value in row])
    return buf.getvalue().encode("utf-8")


def safe_filename_stem(value: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "-", value or "document").strip("-.")
    return (stem or "document")[:120]


def document_filename(content: dict, fmt: str) -> str:
    extension = OUTPUT_FORMATS[fmt][2]
    stem = content.get("filename_stem") or content.get("title", "document")
    return safe_filename_stem(stem) + extension


def _attrs_text(values) -> str:
    return " · ".join(html.escape(str(v)) for v in values if str(v or "").strip())


def _render_html_table(table, mailable=False) -> str:
    headers = table.get("headers", [])
    rows = table.get("rows", [])
    if mailable:
        out = ['<table border="1" cellspacing="0" cellpadding="4" style="border-collapse:collapse;font-family:Arial,sans-serif;font-size:13px">']
    else:
        out = ['<table class="document-table">']
    out.append("<thead><tr>")
    for header in headers:
        out.append(f"<th>{html.escape(str(header))}</th>")
    out.append("</tr></thead><tbody>")
    for row in rows:
        out.append("<tr>")
        for value in row:
            out.append(f"<td>{html.escape(clean_text(value)).replace(chr(10), '<br>')}</td>")
        out.append("</tr>")
    if not rows:
        out.append(f'<tr><td colspan="{max(1, len(headers))}"><em>No rows.</em></td></tr>')
    out.append("</tbody></table>")
    return "".join(out)


def _render_section_paragraphs(section, mailable=False) -> list[str]:
    out = []
    for paragraph in section.get("paragraphs", []):
        rendered = str(render_markdown(
            paragraph, section.get("object_type"), section.get("object_id")))
        if mailable:
            out.append(f'<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.45">{rendered}</div>')
        else:
            out.append(f'<div class="rich-text">{rendered}</div>')
    return out


def _render_section_html(section, mailable=False) -> str:
    level = min(4, max(1, int(section.get("level", 2))))
    anchor = html.escape(section.get("anchor", ""), quote=True)
    heading = html.escape(str(section.get("heading", "")))
    heading_style = "font-family:Arial,sans-serif;color:#1f2937;" if mailable else ""
    out = [f'<h{level} id="{anchor}" style="{heading_style}">{heading}</h{level}>']
    out.extend(_render_section_paragraphs(section, mailable=mailable))
    for table in section.get("tables", []):
        out.append(_render_html_table(table, mailable=mailable))
    return "".join(out)


def _html_header_parts(header_text, company, confidentiality) -> list[str]:
    if not header_text:
        return []
    out = [f'<header><strong>{html.escape(company)}</strong>']
    if confidentiality:
        out.append(f' <span class="confidential">{html.escape(confidentiality)}</span>')
    out.append("</header>")
    return out


def _html_toc_parts(content, sections) -> list[str]:
    if not content.get("toc") or not sections:
        return []
    toc_label = html.escape(str(content.get("toc_label") or TABLE_OF_CONTENTS_LABEL))
    out = [f'<nav class="toc"><h2>{toc_label}</h2><ul>']
    for section in sections:
        if section.get("heading"):
            anchor = html.escape(section.get("anchor", ""), quote=True)
            heading = html.escape(str(section["heading"]))
            out.append(f'<li><a href="#{anchor}">{heading}</a></li>')
    out.append("</ul></nav>")
    return out


def _content_tz(content):
    from .. import usertz
    configured = content.get("timezone")
    return (usertz.coerce_zone(configured) if configured
            else usertz.request_tz())


def _generated_display(value, tz=None) -> str:
    """Document/printout generated instant in the mandated dual form."""
    from .. import usertz
    return usertz.fmt_instant(value, tz or usertz.request_tz()) or \
        str(value or "")


def _generated_export_values(value, tz):
    """Compact local, canonical UTC and zone cells for tabular CSV output."""
    from .. import usertz
    return [usertz.fmt_local(value, tz), usertz.utc_iso(value),
            usertz.zone_display_name(tz)]


def html_bytes(content: dict, branding: dict, mailable=False) -> bytes:
    title = str(content.get("title") or "Document")
    company = branding.get("company_name", "")
    confidentiality = branding.get("confidentiality", "")
    copyright_text = branding.get("copyright_text", "")
    generated = _generated_display(
        content.get("generated_at") or utcnow(), _content_tz(content))
    header_text = _attrs_text((company, confidentiality))
    footer_text = _attrs_text((copyright_text, confidentiality))
    sections = content.get("sections", [])
    body_style = "font-family:Arial,sans-serif;color:#111827;line-height:1.45" if mailable else ""
    out = ["<!doctype html><html><head><meta charset=\"utf-8\">",
           f"<title>{html.escape(title)}</title>"]
    if not mailable:
        out.append("""<style>
body{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:2rem;color:#172033;line-height:1.45}
header,footer{font-size:.85rem;color:#526070;border-bottom:1px solid #d7dde8;padding:.4rem 0;margin-bottom:1rem}
footer{border-bottom:0;border-top:1px solid #d7dde8;margin-top:2rem}
.confidential{font-weight:700;text-transform:uppercase}
.document-table{border-collapse:collapse;width:100%;margin:.6rem 0 1rem;font-size:.9rem}
.document-table th,.document-table td{border:1px solid #b9c2d0;padding:.35rem;vertical-align:top;text-align:left}
.document-table th{background:#eef2f7}.metadata{color:#526070;font-size:.9rem}.toc ul{line-height:1.7}
.rich-text pre{border:1px solid #d7dde8;padding:.5rem;white-space:pre-wrap}.rich-text code{font-family:ui-monospace,monospace}
@media print{body{margin:.5in}a{color:inherit;text-decoration:none}}
</style>""")
    out.append(f'</head><body style="{body_style}">')
    out.extend(_html_header_parts(header_text, company, confidentiality))
    out.append(f"<h1>{html.escape(title)}</h1>")
    metadata = list(content.get("metadata", []))
    metadata.append(("Generated", str(generated)))
    out.extend([
        '<p class="metadata">',
        " · ".join(f"<strong>{html.escape(str(k))}:</strong> {html.escape(str(v))}"
                  for k, v in metadata if str(v or "")),
        "</p>",
    ])
    out.extend(_html_toc_parts(content, sections))
    for section in sections:
        out.append(_render_section_html(section, mailable=mailable))
    if footer_text:
        out.append(f"<footer>{footer_text}</footer>")
    out.append("</body></html>")
    return "".join(out).encode("utf-8")


def _populate_xlsx_metadata(meta, content, branding):
    meta.append(["Arktos Drumlin document"])
    from openpyxl.styles import Font
    meta["A1"].font = Font(bold=True, size=14)
    for key, label in (("company_name", "Company"),
                       ("copyright_text", "Copyright"),
                       ("confidentiality", "Confidentiality")):
        if branding.get(key):
            meta.append([csv_safe(f"{label}: {branding[key]}")])
    for key, value in content.get("metadata", []):
        meta.append([csv_safe(f"{key}: {value}")])
    generated = content.get("generated_at")
    if generated is not None:
        meta.append([csv_safe(
            "Generated: " + _generated_display(
                generated, _content_tz(content)))])
    meta.column_dimensions["A"].width = 120


def _populate_xlsx_export_table(data, table):
    from openpyxl.styles import Font
    headers = table.get("headers", [])
    data.append([csv_safe(value) for value in headers])
    for cell in data[1]:
        cell.font = Font(bold=True)
    for row in table.get("rows", []):
        data.append([spreadsheet_cell(value) for value in row])
    data.freeze_panes = "A2"
    data.auto_filter.ref = data.dimensions


def _populate_xlsx_sections(data, sections):
    from openpyxl.styles import Font
    for section in sections:
        data.append([csv_safe(section.get("heading", ""))])
        data[data.max_row][0].font = Font(bold=True)
        for paragraph in section.get("paragraphs", []):
            data.append([csv_safe(markdown_plain(paragraph))])
        for table in section.get("tables", []):
            data.append([csv_safe(value) for value in table.get("headers", [])])
            for row in table.get("rows", []):
                data.append([csv_safe(value) for value in row])


def _apply_xlsx_header_footer(ws, branding):
    ws.oddHeader.center.text = clean_text(
        branding.get("company_name", PRODUCT_DISPLAY_NAME))[:120]
    footer_parts = [branding.get("copyright_text", ""),
                    branding.get("confidentiality", ""), "Page &P of &N"]
    ws.oddFooter.center.text = clean_text(
        " | ".join(part for part in footer_parts if part))[:240]


def xlsx_bytes(content: dict, branding: dict) -> bytes:
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise RuntimeError("Excel export dependency openpyxl is unavailable") from exc
    workbook = Workbook()
    meta = workbook.active
    meta.title = "Metadata"
    _populate_xlsx_metadata(meta, content, branding)

    data = workbook.create_sheet("Document")
    table = content.get("export_table") or {}
    if table.get("headers", []):
        _populate_xlsx_export_table(data, table)
    else:
        _populate_xlsx_sections(data, content.get("sections", []))
    for ws in (meta, data):
        _apply_xlsx_header_footer(ws, branding)
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def _docx_widest_table(content) -> int:
    return max((len((content.get("export_table") or {}).get("headers", [])),
                max((len(tbl.get("headers", []))
                     for sec in content.get("sections", [])
                     for tbl in sec.get("tables", [])), default=0)))


def _configure_docx_section(section, content, branding):
    from docx.enum.section import WD_ORIENT
    from docx.shared import Inches
    if _docx_widest_table(content) > 5:
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = \
            section.page_height, section.page_width
    section.left_margin = section.right_margin = Inches(0.55)
    header = section.header.paragraphs[0]
    header.text = clean_text(" — ".join(part for part in
                                        (branding.get("company_name", ""),
                                         branding.get("confidentiality", "")) if part))
    footer = section.footer.paragraphs[0]
    footer.text = clean_text(" — ".join(part for part in
                                        (branding.get("copyright_text", ""),
                                         branding.get("confidentiality", "")) if part))


def _add_docx_toc(doc, content):
    if not content.get("toc"):
        return
    doc.add_heading(clean_text(content.get("toc_label") or TABLE_OF_CONTENTS_LABEL),
                    level=2)
    for sec in content.get("sections", []):
        if sec.get("heading"):
            doc.add_paragraph(clean_text(sec["heading"]), style="List Bullet")


def _add_docx_table(doc, table):
    headers = [clean_text(value) for value in table.get("headers", [])]
    rows = table.get("rows", [])
    if not headers:
        return
    grid = doc.add_table(rows=1, cols=len(headers))
    grid.style = "Table Grid"
    for pos, value in enumerate(headers):
        grid.rows[0].cells[pos].text = value
    for row in rows:
        cells = grid.add_row().cells
        for pos, value in enumerate(row[:len(headers)]):
            cells[pos].text = clean_text(value)


def _add_docx_sections(doc, sections):
    for sec in sections:
        level = min(4, max(1, int(sec.get("level", 2))))
        doc.add_heading(clean_text(sec.get("heading", "")), level=level)
        for paragraph in sec.get("paragraphs", []):
            doc.add_paragraph(clean_text(markdown_plain(paragraph)))
        for table in sec.get("tables", []):
            _add_docx_table(doc, table)


def docx_bytes(content: dict, branding: dict) -> bytes:
    try:
        from docx import Document
        from docx.shared import Pt
    except ImportError as exc:
        raise RuntimeError("Word export dependency python-docx is unavailable") from exc
    doc = Document()
    _configure_docx_section(doc.sections[0], content, branding)
    styles = doc.styles
    styles["Normal"].font.name = "DejaVu Sans"
    styles["Normal"].font.size = Pt(9)
    doc.add_heading(clean_text(content.get("title") or "Document"), level=1)
    for key, value in content.get("metadata", []):
        doc.add_paragraph(clean_text(f"{key}: {value}"))
    generated = content.get("generated_at")
    if generated is not None:
        doc.add_paragraph(clean_text(
            "Generated: " + _generated_display(
                generated, _content_tz(content))))
    _add_docx_toc(doc, content)
    _add_docx_sections(doc, content.get("sections", []))
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _pdf_fit(pdf, text, width):
    text = " ".join(clean_text(text).split())
    if not text:
        return ""
    if pdf.get_string_width(text) <= width - 1:
        return text
    ellipsis = "…"
    while text and pdf.get_string_width(text + ellipsis) > width - 1:
        text = text[:-1]
    return (text + ellipsis) if text else ""


def _pdf_metadata_rows(content):
    metadata = list(content.get("metadata", []))
    generated = content.get("generated_at")
    if generated is not None:
        metadata.append(("Generated", _generated_display(
            generated, _content_tz(content))))
    return metadata


def _write_pdf_metadata(pdf, content):
    from fpdf.enums import XPos, YPos
    pdf.set_font("DejaVu", "", 8)
    for key, value in _pdf_metadata_rows(content):
        pdf.multi_cell(0, 4.5, clean_text(f"{key}: {value}"),
                       new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)


def _write_pdf_toc(pdf, content, sections):
    from fpdf.enums import XPos, YPos
    if not content.get("toc") or not sections:
        return
    pdf.set_font("DejaVu", "B", 10)
    pdf.multi_cell(0, 6, clean_text(content.get("toc_label") or TABLE_OF_CONTENTS_LABEL),
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("DejaVu", "", 8)
    for toc_sec in sections:
        if not toc_sec.get("heading"):
            continue
        indent = min(12, max(0, int(toc_sec.get("level", 1)) - 1) * 3)
        if indent:
            pdf.set_x(pdf.l_margin + indent)
        pdf.multi_cell(0, 4.5, clean_text(toc_sec["heading"]),
                       new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)


def _write_pdf_table(pdf, table):
    from fpdf.enums import WrapMode
    from fpdf.fonts import FontFace
    headers = [clean_text(value) for value in table.get("headers", [])]
    rows = table.get("rows", [])
    if not headers:
        return
    usable = pdf.w - pdf.l_margin - pdf.r_margin
    if pdf.get_y() > pdf.page_break_trigger - 12:
        pdf.add_page()
    pdf.set_font("DejaVu", "", 6.5)
    with pdf.table(width=usable, line_height=4.2, text_align="LEFT",
                   wrapmode=WrapMode.CHAR, padding=0.6,
                   headings_style=FontFace(emphasis="B", size_pt=6.5)) as pdf_table:
        heading_row = pdf_table.row()
        for header in headers:
            heading_row.cell(clean_text(header))
        for row in rows:
            body_row = pdf_table.row()
            values = list(row[:len(headers)])
            values.extend([""] * (len(headers) - len(values)))
            for value in values:
                body_row.cell(clean_text(value))
    pdf.ln(1)


def _write_pdf_section(pdf, sec):
    from fpdf.enums import XPos, YPos
    if pdf.get_y() > pdf.page_break_trigger - 18:
        pdf.add_page()
    level = min(4, max(1, int(sec.get("level", 2))))
    pdf.set_font("DejaVu", "B", max(9, 14 - level))
    pdf.multi_cell(0, 6, clean_text(sec.get("heading", "")),
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("DejaVu", "", 8)
    for paragraph in sec.get("paragraphs", []):
        text = markdown_plain(paragraph)
        if text:
            pdf.multi_cell(0, 4.5, clean_text(text),
                           new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    for table in sec.get("tables", []):
        _write_pdf_table(pdf, table)


def _pdf_widest_table(content) -> int:
    return max((len((content.get("export_table") or {}).get("headers", [])),
                max((len(tbl.get("headers", []))
                     for sec in content.get("sections", [])
                     for tbl in sec.get("tables", [])), default=0)))


def pdf_bytes(content: dict, branding: dict) -> bytes:
    try:
        from fpdf import FPDF
        from fpdf.enums import XPos, YPos
        from ..reporting.exports import ExportResourceError, _validated_font_path
    except ImportError as exc:
        raise RuntimeError("PDF export dependency fpdf2 is unavailable") from exc

    class DocumentPDF(FPDF):
        def header(self):
            self.set_font("DejaVu", "B", 8)
            self.set_text_color(90, 90, 90)
            text = " — ".join(part for part in
                              (branding.get("company_name", ""),
                               branding.get("confidentiality", "")) if part) or \
                "Arktos Drumlin document"
            self.cell(0, 5, _pdf_fit(self, text, self.w - self.l_margin - self.r_margin), align="R")
            self.ln(7)

        def footer(self):
            self.set_y(-12)
            self.set_font("DejaVu", "", 7)
            self.set_text_color(110, 110, 110)
            lead = " — ".join(part for part in
                              (branding.get("copyright_text", ""),
                               branding.get("confidentiality", "")) if part)
            text = f"{lead} · " if lead else ""
            self.cell(0, 6, f"{text}Page {self.page_no()}/{{nb}}", align="C")

    pdf = DocumentPDF(orientation="L" if _pdf_widest_table(content) > 5 else "P",
                      unit="mm", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=16)
    try:
        pdf.add_font("DejaVu", "", str(_validated_font_path("DejaVuSans.ttf")))
        pdf.add_font("DejaVu", "B", str(_validated_font_path("DejaVuSans-Bold.ttf")))
    except ExportResourceError:
        raise
    except Exception as exc:
        raise ExportResourceError(f"packaged PDF font could not be loaded: {exc}") from exc
    pdf.add_page()
    pdf.set_font("DejaVu", "B", 15)
    pdf.multi_cell(0, 8, clean_text(content.get("title") or "Document"),
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    _write_pdf_metadata(pdf, content)
    sections = content.get("sections", [])
    _write_pdf_toc(pdf, content, sections)
    for sec in sections:
        _write_pdf_section(pdf, sec)
    return bytes(pdf.output())


def export_table_csv(content: dict) -> bytes:
    table = content.get("export_table") or {}
    tz = _content_tz(content)
    generated = content.get("generated_at") or utcnow()
    headers = list(table.get("headers", [])) + [
        "generated_at_local", "generated_at_utc", "timezone"]
    generated_values = _generated_export_values(generated, tz)
    rows = [list(row) + generated_values for row in table.get("rows", [])]
    return csv_bytes(headers, rows)


def build_document_output(content: dict, fmt: str, branding=None) -> bytes:
    if fmt not in OUTPUT_FORMATS:
        raise ValueError("unknown output format")
    branding = branding if branding is not None else document_branding()
    if fmt == "csv":
        return export_table_csv(content)
    if fmt == "html":
        return html_bytes(content, branding, mailable=False)
    if fmt == "email_html":
        return html_bytes(content, branding, mailable=True)
    if fmt == "xlsx":
        return xlsx_bytes(content, branding)
    if fmt == "docx":
        return docx_bytes(content, branding)
    return pdf_bytes(content, branding)
