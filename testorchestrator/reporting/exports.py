"""Server-side report export helpers.

CSV remains the canonical row serialization. PDF/DOCX/XLSX builders consume
that same CSV table so the visible/downloadable numbers cannot diverge by
format. Browser-rendered chart PNGs are untrusted input and are validated and
re-encoded before embedding.
"""
import base64
import binascii
import csv
import io
import json
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image
from fpdf import FPDF
from fpdf.enums import XPos, YPos

MAX_IMAGE_COUNT = 8
MAX_IMAGE_ENCODED_BYTES = 6 * 1024 * 1024
MAX_IMAGE_DECODED_BYTES = 4 * 1024 * 1024
MAX_TOTAL_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_WIDTH = 4000
MAX_IMAGE_HEIGHT = 3000
MAX_IMAGE_PIXELS = 12_000_000

# The only Pillow consumer in the product is the bounded export path. Keep the
# decompression-bomb ceiling aligned with the explicit export contract.
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

_METADATA_EXACT = {
    "tz", "generated_at_utc", "report_type", "truncated", "max_rows",
    "max_case_rows", "filters_json", "filters_a_json", "filters_b_json",
    "trigger_origin_disclosure", "tag_snapshot_disclosure",
}


def csv_table(csv_body):
    """Parse a canonical report CSV into data rows plus repeated metadata.

    Metadata columns are per-row repeats generated for portable CSV evidence;
    document exports present them once in the header instead of widening every
    table. Columns not recognized as metadata remain data columns verbatim.
    """
    reader = csv.DictReader(io.StringIO(csv_body or ""))
    fields = list(reader.fieldnames or [])
    rows = []
    metadata = {}
    for raw in reader:
        clean = {str(k): ("" if v is None else str(v))
                 for k, v in raw.items() if k is not None}
        rows.append(clean)
        for key, value in clean.items():
            metadata.setdefault(key, value)
    def is_meta(key):
        return key in _METADATA_EXACT or key.startswith("total_")
    data_fields = [f for f in fields if not is_meta(f)]
    meta = {k: v for k, v in metadata.items() if is_meta(k)}
    return {"headers": data_fields,
            "rows": [{k: row.get(k, "") for k in data_fields}
                     for row in rows],
            "metadata": meta,
            "row_count": len(rows)}


def _multi_cell(pdf, width, height, text):
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(width, height, text, new_x=XPos.LMARGIN,
                   new_y=YPos.NEXT)


def _png_bytes(submission):
    """Decode either a PNG data URL or raw PNG bytes/str input."""
    if isinstance(submission, bytes):
        raw = submission
        encoded_size = len(raw)
    else:
        text = str(submission or "").strip()
        encoded_size = len(text.encode("utf-8", "replace"))
        if text.startswith("data:"):
            prefix, sep, payload = text.partition(",")
            if not sep or not prefix.startswith("data:image/png") or \
                    ";base64" not in prefix:
                raise ValueError("invalid png envelope")
            try:
                raw = base64.b64decode(payload, validate=True)
            except (binascii.Error, ValueError):
                raise ValueError("invalid png base64") from None
        else:
            try:
                raw = base64.b64decode(text, validate=True)
            except (binascii.Error, ValueError):
                raise ValueError("invalid png base64") from None
    if encoded_size > MAX_IMAGE_ENCODED_BYTES:
        raise ValueError("png too large")
    if len(raw) > MAX_IMAGE_DECODED_BYTES:
        raise ValueError("png decoded too large")
    return raw


def validate_chart_pngs(submissions):
    """Validate/re-encode browser PNG submissions.

    Only single-frame PNG is accepted. Metadata is stripped by re-encoding;
    the original byte stream is never embedded. Rejections raise ValueError
    with a generic category and no parser internals.
    """
    submissions = list(submissions or [])
    if len(submissions) > MAX_IMAGE_COUNT:
        raise ValueError("too many images")
    total = 0
    accepted = []
    for submission in submissions:
        raw = _png_bytes(submission)
        total += len(raw)
        if total > MAX_TOTAL_IMAGE_BYTES:
            raise ValueError("image total too large")
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("not a png")
        try:
            probe = Image.open(io.BytesIO(raw))
            if probe.format != "PNG":
                raise ValueError("not a png")
            if getattr(probe, "n_frames", 1) != 1:
                raise ValueError("animated png rejected")
            width, height = probe.size
            if width <= 0 or height <= 0 or width > MAX_IMAGE_WIDTH or \
                    height > MAX_IMAGE_HEIGHT or width * height > MAX_IMAGE_PIXELS:
                raise ValueError("png dimensions rejected")
            probe.verify()
            image = Image.open(io.BytesIO(raw))
            image.load()
        except ValueError:
            raise
        except Exception:
            raise ValueError("invalid png") from None
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA")
        out = io.BytesIO()
        image.save(out, format="PNG", optimize=True)
        accepted.append({"bytes": out.getvalue(), "width": width,
                         "height": height})
    return accepted


def _font_path(name):
    return Path(__file__).resolve().parent.parent / "export_assets" / "fonts" / name


def _fit_text(pdf, text, width):
    text = " ".join(str(text or "").split())
    if not text:
        return ""
    if pdf.get_string_width(text) <= width - 1:
        return text
    ellipsis = "…"
    while text and pdf.get_string_width(text + ellipsis) > width - 1:
        text = text[:-1]
    return (text + ellipsis) if text else ""


class _ReportPDF(FPDF):
    def header(self):
        self.set_font("DejaVu", "B", 8)
        self.set_text_color(90, 90, 90)
        self.cell(0, 5, "TestOrchestrator report export", align="R")
        self.ln(7)

    def footer(self):
        self.set_y(-12)
        self.set_font("DejaVu", "", 7)
        self.set_text_color(110, 110, 110)
        self.cell(0, 6, f"Page {self.page_no()}/{{nb}}", align="C")


def _metadata_lines(report_type, table, report, viewer_tz, expected_charts,
                    supplied_charts):
    metadata = table["metadata"]
    generated = metadata.get("generated_at_utc")
    if not generated and isinstance(report, dict) and report.get("generated_at"):
        generated = report["generated_at"].isoformat()
    if not generated:
        generated = datetime.now(timezone.utc).isoformat()
    zone = metadata.get("tz") or (report.get("timezone") if isinstance(report, dict) else "") or str(viewer_tz or "UTC")
    truncated = metadata.get("truncated")
    if truncated == "" and isinstance(report, dict):
        truncated = "true" if report.get("truncated") else "false"
    lines = [
        f"Report type: {report_type}",
        f"Generated at UTC: {generated}",
        f"Viewer time zone: {zone}",
        f"Rows in export table: {table['row_count']}",
        f"Truncated: {truncated or 'false'}",
        f"Chart images embedded: {supplied_charts} of {expected_charts}",
    ]
    max_rows = metadata.get("max_rows") or metadata.get("max_case_rows")
    if max_rows:
        lines.append(f"Row limit: {max_rows}")
    return lines


def _write_filters(pdf, report):
    filters = report.get("filters") if isinstance(report, dict) else {}
    pdf.set_font("DejaVu", "B", 9)
    pdf.cell(0, 6, "Filter snapshot")
    pdf.ln()
    pdf.set_font("DejaVu", "", 7)
    if not filters:
        _multi_cell(pdf, 0, 4, "No filters applied.")
        return
    text = json.dumps(filters, sort_keys=True, ensure_ascii=False)
    _multi_cell(pdf, 0, 4, text)


def _write_table(pdf, table):
    headers = table["headers"]
    rows = table["rows"]
    pdf.ln(2)
    pdf.set_font("DejaVu", "B", 10)
    pdf.cell(0, 6, "Data table")
    pdf.ln()
    if not headers:
        pdf.set_font("DejaVu", "", 8)
        _multi_cell(pdf, 0, 5, "No tabular data.")
        return
    usable = pdf.w - pdf.l_margin - pdf.r_margin
    count = len(headers)
    width = max(9.0, usable / count)
    if width * count > usable:
        width = usable / count

    def header_row():
        pdf.set_font("DejaVu", "B", 5.5)
        pdf.set_fill_color(232, 236, 241)
        for header in headers:
            pdf.cell(width, 6, _fit_text(pdf, header, width), border=1,
                     fill=True)
        pdf.ln(6)

    if pdf.get_y() > pdf.page_break_trigger - 8:
        pdf.add_page()
    header_row()
    pdf.set_font("DejaVu", "", 5.5)
    if not rows:
        pdf.set_font("DejaVu", "", 8)
        pdf.cell(0, 6, "No rows match the report filters.", border=1)
        pdf.ln(8)
        return
    for row in rows:
        if pdf.get_y() > pdf.page_break_trigger - 7:
            pdf.add_page()
            header_row()
            pdf.set_font("DejaVu", "", 5.5)
        for header in headers:
            pdf.cell(width, 5, _fit_text(pdf, row.get(header, ""), width),
                     border=1)
        pdf.ln(5)


def build_pdf(report_type, csv_body, report, chart_submissions, viewer_tz,
              expected_charts=0):
    """Build a bounded landscape PDF from the canonical CSV table."""
    charts = validate_chart_pngs(chart_submissions)
    table = csv_table(csv_body)
    pdf = _ReportPDF(orientation="L", unit="mm", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.add_font("DejaVu", "", str(_font_path("DejaVuSans.ttf")))
    pdf.add_font("DejaVu", "B", str(_font_path("DejaVuSans-Bold.ttf")))
    pdf.add_page()
    pdf.set_font("DejaVu", "B", 15)
    title = str((report or {}).get("title") or report_type).replace("-", " ")
    pdf.cell(0, 9, title)
    pdf.ln()
    pdf.ln(1)
    pdf.set_font("DejaVu", "", 8)
    for line in _metadata_lines(report_type, table, report, viewer_tz,
                                expected_charts, len(charts)):
        _multi_cell(pdf, 0, 4.5, line)
    pdf.ln(1)
    _write_filters(pdf, report)
    if expected_charts:
        pdf.ln(2)
        pdf.set_font("DejaVu", "B", 10)
        pdf.cell(0, 6, "Charts")
        pdf.ln()
        if not charts:
            pdf.set_font("DejaVu", "", 8)
            _multi_cell(pdf, 0, 5, "No browser chart image was supplied; data tables are authoritative.")
        for index, chart in enumerate(charts, 1):
            if pdf.get_y() > pdf.page_break_trigger - 70:
                pdf.add_page()
            pdf.set_font("DejaVu", "B", 8)
            pdf.cell(0, 5, f"Chart {index}")
            pdf.ln()
            usable = pdf.w - pdf.l_margin - pdf.r_margin
            width = min(180.0, usable)
            height = width * chart["height"] / chart["width"]
            max_height = pdf.page_break_trigger - pdf.get_y() - 3
            if height > max_height:
                height = max(35.0, max_height)
                width = height * chart["width"] / chart["height"]
            pdf.image(io.BytesIO(chart["bytes"]), x=pdf.l_margin,
                      y=pdf.get_y(), w=width, h=height)
            pdf.set_y(pdf.get_y() + height + 3)
    _write_table(pdf, table)
    return bytes(pdf.output()), {"table": table, "charts": charts}


def _docx_text(value):
    """Remove XML-forbidden control characters without changing ordinary text."""
    text = str(value or "")
    return "".join(ch for ch in text if ch in "\t\n\r" or ord(ch) >= 0x20)


def build_docx(report_type, csv_body, report, chart_submissions, viewer_tz,
               expected_charts=0):
    """Build a DOCX report from the same canonical CSV table as PDF/CSV."""
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.shared import Inches, Pt

    charts = validate_chart_pngs(chart_submissions)
    table = csv_table(csv_body)
    doc = Document()
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    section.left_margin = section.right_margin = Inches(0.35)
    section.top_margin = section.bottom_margin = Inches(0.45)
    styles = doc.styles
    styles["Normal"].font.name = "DejaVu Sans"
    styles["Normal"].font.size = Pt(8)

    title = str((report or {}).get("title") or report_type).replace("-", " ")
    doc.add_heading(title, level=1)
    for line in _metadata_lines(report_type, table, report, viewer_tz,
                                expected_charts, len(charts)):
        doc.add_paragraph(_docx_text(line))

    doc.add_heading("Filter snapshot", level=2)
    filters = report.get("filters") if isinstance(report, dict) else {}
    filter_text = json.dumps(filters, sort_keys=True, ensure_ascii=False) \
        if filters else "No filters applied."
    doc.add_paragraph(_docx_text(filter_text))

    if expected_charts:
        doc.add_heading("Charts", level=2)
        if not charts:
            doc.add_paragraph(
                "No browser chart image was supplied; data tables are authoritative.")
        for index, chart in enumerate(charts, 1):
            doc.add_paragraph(f"Chart {index}")
            width = Inches(7.4)
            if chart["width"] / chart["height"] < 1.2:
                width = Inches(5.8)
            doc.add_picture(io.BytesIO(chart["bytes"]), width=width)

    doc.add_heading("Data table", level=2)
    headers = table["headers"]
    rows = table["rows"]
    if not headers:
        doc.add_paragraph("No tabular data.")
    else:
        grid = doc.add_table(rows=1, cols=len(headers))
        grid.style = "Table Grid"
        for pos, header in enumerate(headers):
            grid.rows[0].cells[pos].text = _docx_text(header)
        if not rows:
            doc.add_paragraph("No rows match the report filters.")
        for row in rows:
            cells = grid.add_row().cells
            for pos, header in enumerate(headers):
                cells[pos].text = _docx_text(row.get(header, ""))
        for row in grid.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.font.size = Pt(5.5)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue(), {"table": table, "charts": charts}
