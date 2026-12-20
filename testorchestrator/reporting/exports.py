"""Server-side report export helpers.

CSV remains the canonical row serialization. PDF/DOCX/XLSX builders consume
that same CSV table so the visible/downloadable numbers cannot diverge by
format. Server-rendered chart PNGs are validated and re-encoded before
embedding so every export format shares the same bounded image pipeline.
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

from ..branding import PRODUCT_DISPLAY_NAME

NO_FILTERS_APPLIED = 'No filters applied.'
NO_TABULAR_DATA = 'No tabular data.'
FILTER_SNAPSHOT = 'Filter snapshot'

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
    "tz", "generated_at_utc", "generated_at_local", "report_type",
    "truncated", "max_rows",
    "max_case_rows", "filters_json", "filters_a_json", "filters_b_json",
    "selected_sections_json", "trigger_origin_disclosure",
    "tag_snapshot_disclosure",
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


def _decode_png_text(text):
    if text.startswith("data:"):
        prefix, sep, payload = text.partition(",")
        if (not sep or not prefix.startswith("data:image/png")
                or ";base64" not in prefix):
            raise ValueError("invalid png envelope")
        text = payload
    try:
        return base64.b64decode(text, validate=True)
    except ValueError:
        raise ValueError("invalid png base64") from None


def _png_bytes(submission):
    """Decode either a PNG data URL or raw PNG bytes/str input."""
    if isinstance(submission, bytes):
        raw = submission
        encoded_size = len(raw)
    else:
        text = str(submission or "").strip()
        encoded_size = len(text.encode("utf-8", "replace"))
        raw = _decode_png_text(text)
    if encoded_size > MAX_IMAGE_ENCODED_BYTES:
        raise ValueError("png too large")
    if len(raw) > MAX_IMAGE_DECODED_BYTES:
        raise ValueError("png decoded too large")
    return raw


def _validated_png(raw):
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a png")
    try:
        probe = Image.open(io.BytesIO(raw))
        if probe.format != "PNG":
            raise ValueError("not a png")
        if getattr(probe, "n_frames", 1) != 1:
            raise ValueError("animated png rejected")
        width, height = probe.size
        if (width <= 0 or height <= 0 or width > MAX_IMAGE_WIDTH
                or height > MAX_IMAGE_HEIGHT
                or width * height > MAX_IMAGE_PIXELS):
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
    return {"bytes": out.getvalue(), "width": width, "height": height}


def validate_chart_pngs(submissions):
    """Validate/re-encode chart PNG input.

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
        accepted.append(_validated_png(raw))
    return accepted


class ExportResourceError(RuntimeError):
    """Packaged export resource is missing, corrupt or unloadable."""


def _font_path(name):
    return Path(__file__).resolve().parent.parent / "export_assets" / "fonts" / name


def _validated_font_path(name):
    """Return a packaged font path after deployment/resource validation.

    fpdf/fonttools otherwise surface library-specific exceptions (or, worse,
    host-dependent behaviour) deep inside document construction. Export fonts
    are part of the shipped payload, so an invalid one is an installation
    resource failure with an explicit operator-facing cause.
    """
    path = _font_path(name)
    if not path.is_file():
        raise ExportResourceError(f"packaged PDF font is missing: {path}")
    try:
        signature = path.read_bytes()[:4]
    except OSError as exc:
        raise ExportResourceError(
            f"packaged PDF font is unreadable: {path}") from exc
    if signature not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf"):
        raise ExportResourceError(
            f"packaged PDF font is not a valid TrueType/OpenType file: {path}")
    return path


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
        self.cell(0, 5, f"{PRODUCT_DISPLAY_NAME} report export", align="R")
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
    from .. import usertz
    display_zone = usertz.coerce_zone(zone)
    generated_display = metadata.get("generated_at_local") or \
        usertz.fmt_instant(generated, display_zone)
    lines = [
        f"Report type: {report_type}",
        f"Generated: {generated_display}",
        f"Canonical generated UTC: {generated}",
        f"Viewer time zone: {zone}",
        f"Rows in export table: {table['row_count']}",
        f"Truncated: {truncated or 'false'}",
    ]
    if supplied_charts is not None:
        lines.append(f"Chart images embedded: {supplied_charts} of {expected_charts}")
    max_rows = metadata.get("max_rows") or metadata.get("max_case_rows")
    if max_rows:
        lines.append(f"Row limit: {max_rows}")
    return lines


def _write_filters(pdf, report):
    filters = report.get("filters") if isinstance(report, dict) else {}
    pdf.set_font("DejaVu", "B", 9)
    pdf.cell(0, 6, FILTER_SNAPSHOT)
    pdf.ln()
    pdf.set_font("DejaVu", "", 7)
    if not filters:
        _multi_cell(pdf, 0, 4, NO_FILTERS_APPLIED)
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
        _multi_cell(pdf, 0, 5, NO_TABULAR_DATA)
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


def _write_pdf_chart(pdf, index, chart):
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


def _write_pdf_charts(pdf, charts, chart_note):
    pdf.ln(2)
    pdf.set_font("DejaVu", "B", 10)
    pdf.cell(0, 6, "Charts")
    pdf.ln()
    if chart_note:
        pdf.set_font("DejaVu", "", 8)
        _multi_cell(pdf, 0, 5, chart_note)
    if not charts:
        pdf.set_font("DejaVu", "", 8)
        _multi_cell(pdf, 0, 5, "Chart rendering failed; the export must be regenerated after the rendering error is resolved.")
    for index, chart in enumerate(charts, 1):
        _write_pdf_chart(pdf, index, chart)


def build_pdf(report_type, csv_body, report, chart_submissions, viewer_tz,
              expected_charts=0, chart_note=None):
    """Build a bounded landscape PDF from the canonical CSV table."""
    charts = validate_chart_pngs(chart_submissions)
    if expected_charts and len(charts) != expected_charts:
        raise ValueError(
            f"chart count mismatch: expected {expected_charts}, got {len(charts)}")
    table = csv_table(csv_body)
    pdf = _ReportPDF(orientation="L", unit="mm", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=16)
    try:
        pdf.add_font("DejaVu", "", str(_validated_font_path("DejaVuSans.ttf")))
        pdf.add_font("DejaVu", "B", str(_validated_font_path("DejaVuSans-Bold.ttf")))
    except ExportResourceError:
        raise
    except Exception as exc:
        raise ExportResourceError(
            f"packaged PDF font could not be loaded: {type(exc).__name__}: {exc}") from exc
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
        _write_pdf_charts(pdf, charts, chart_note)
    _write_table(pdf, table)
    return bytes(pdf.output()), {"table": table, "charts": charts}


def _docx_text(value):
    """Remove XML-forbidden control characters without changing ordinary text."""
    text = str(value or "")
    return "".join(ch for ch in text if ch in "\t\n\r" or ord(ch) >= 0x20)


def _prepare_docx_document():
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.shared import Inches, Pt
    doc = Document()
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    section.left_margin = section.right_margin = Inches(0.35)
    section.top_margin = section.bottom_margin = Inches(0.45)
    styles = doc.styles
    styles["Normal"].font.name = "DejaVu Sans"
    styles["Normal"].font.size = Pt(8)
    return doc


def _docx_charts(doc, charts, expected_charts, chart_note):
    from docx.shared import Inches
    if not expected_charts:
        return
    doc.add_heading("Charts", level=2)
    if chart_note:
        doc.add_paragraph(_docx_text(chart_note))
    if not charts:
        doc.add_paragraph(
            chart_note or
            "Chart rendering failed; the export must be regenerated after the rendering error is resolved.")
    for index, chart in enumerate(charts, 1):
        doc.add_paragraph(f"Chart {index}")
        width = Inches(7.4)
        if chart["width"] / chart["height"] < 1.2:
            width = Inches(5.8)
        doc.add_picture(io.BytesIO(chart["bytes"]), width=width)


def _docx_table_rows(grid, headers, rows):
    for row in rows:
        cells = grid.add_row().cells
        for pos, header in enumerate(headers):
            cells[pos].text = _docx_text(row.get(header, ""))


def _docx_shrink_table_font(grid):
    from docx.shared import Pt
    for row in grid.rows:
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(5.5)


def _docx_table(doc, table):
    doc.add_heading("Data table", level=2)
    headers = table["headers"]
    rows = table["rows"]
    if not headers:
        doc.add_paragraph(NO_TABULAR_DATA)
        return
    grid = doc.add_table(rows=1, cols=len(headers))
    grid.style = "Table Grid"
    for pos, header in enumerate(headers):
        grid.rows[0].cells[pos].text = _docx_text(header)
    if not rows:
        doc.add_paragraph("No rows match the report filters.")
    _docx_table_rows(grid, headers, rows)
    _docx_shrink_table_font(grid)


def build_docx(report_type, csv_body, report, chart_submissions, viewer_tz,
               expected_charts=0, chart_note=None):
    """Build a DOCX report from the same canonical CSV table as PDF/CSV."""
    charts = validate_chart_pngs(chart_submissions)
    if expected_charts and len(charts) != expected_charts:
        raise ValueError(
            f"chart count mismatch: expected {expected_charts}, got {len(charts)}")
    table = csv_table(csv_body)
    doc = _prepare_docx_document()
    title = str((report or {}).get("title") or report_type).replace("-", " ")
    doc.add_heading(title, level=1)
    for line in _metadata_lines(report_type, table, report, viewer_tz,
                                expected_charts, len(charts)):
        doc.add_paragraph(_docx_text(line))
    doc.add_heading(FILTER_SNAPSHOT, level=2)
    filters = report.get("filters") if isinstance(report, dict) else {}
    filter_text = json.dumps(filters, sort_keys=True, ensure_ascii=False) \
        if filters else NO_FILTERS_APPLIED
    doc.add_paragraph(_docx_text(filter_text))
    _docx_charts(doc, charts, expected_charts, chart_note)
    _docx_table(doc, table)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue(), {"table": table, "charts": charts}


def _xlsx_safe_text(value):
    """Escape spreadsheet-formula control characters in text cells."""
    text = str(value if value is not None else "")
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _number_or_none(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return None


def _plotly_traces(fig_json):
    try:
        fig = json.loads(fig_json)
    except (TypeError, ValueError):
        return None
    if not isinstance(fig, dict):
        return None
    traces = fig.get("data") or []
    if not traces:
        return None
    kinds = {t.get("type") for t in traces}
    if not kinds <= {"bar", "scatter"} or len(kinds) != 1:
        return None
    return fig, traces, kinds.pop()


def _plotly_trace_values(traces, kind, orientation):
    category_lists = []
    series_values = []
    for trace in traces:
        x = list(trace.get("x") or [])
        y = list(trace.get("y") or [])
        if not x or not y or len(x) != len(y):
            return None
        if kind == "bar" and orientation == "h":
            categories, values = y, x
        else:
            categories, values = x, y
        category_lists.append([str(v) for v in categories])
        series_values.append([_number_or_none(v) for v in values])
    categories = category_lists[0]
    if any(other != categories for other in category_lists[1:]):
        return None
    if not categories:
        return None
    return categories, series_values


def _plotly_chart_spec(key, fig_json):
    """Convert a supported Plotly bar/line figure to worksheet chart data.

    Returns None for chart types with no straightforward native Excel
    equivalent; callers may fall back to the server-rendered PNG.
    """
    parsed = _plotly_traces(fig_json)
    if parsed is None:
        return None
    fig, traces, kind = parsed
    orientation = traces[0].get("orientation", "v")
    if any(t.get("orientation", "v") != orientation for t in traces):
        return None
    values = _plotly_trace_values(traces, kind, orientation)
    if values is None:
        return None
    categories, series_values = values
    headers = ["Category"] + [str(t.get("name") or f"Series {i + 1}")
                              for i, t in enumerate(traces)]
    rows = []
    for idx, category in enumerate(categories):
        rows.append([category] + [values[idx] for values in series_values])
    layout = fig.get("layout") or {}
    title = ((layout.get("title") or {}).get("text")
             if isinstance(layout.get("title"), dict) else layout.get("title"))
    return {"kind": kind, "orientation": orientation, "headers": headers,
            "rows": rows, "title": str(title or key).replace("_", " "),
            "barmode": layout.get("barmode")}


def _xlsx_chart_input(chart_submissions):
    if isinstance(chart_submissions, dict):
        chart_keys = list(chart_submissions.keys())
        raw_charts = list(chart_submissions.values())
    else:
        raw_charts = list(chart_submissions or [])
        chart_keys = [None] * len(raw_charts)
    charts = validate_chart_pngs(raw_charts)
    keyed_charts = {key: chart for key, chart in zip(chart_keys, charts)
                    if key}
    return charts, keyed_charts


def _write_xlsx_metadata(meta_ws, report_type, table, report, viewer_tz,
                         expected_charts):
    from openpyxl.styles import Font
    meta_ws.append([f"{PRODUCT_DISPLAY_NAME} report export"])
    meta_ws["A1"].font = Font(bold=True, size=14)
    for line in _metadata_lines(report_type, table, report, viewer_tz,
                                expected_charts, None):
        meta_ws.append([_xlsx_safe_text(line)])
    meta_ws.append([f"Chart slots in report definition: {expected_charts}"])
    filters = report.get("filters") if isinstance(report, dict) else {}
    meta_ws.append([FILTER_SNAPSHOT])
    meta_ws.append([_xlsx_safe_text(
        json.dumps(filters, sort_keys=True, ensure_ascii=False)
        if filters else NO_FILTERS_APPLIED)])
    meta_ws.column_dimensions["A"].width = 120


def _write_xlsx_data(data_ws, table):
    from openpyxl.styles import Font
    headers = table["headers"]
    rows = table["rows"]
    if not headers:
        data_ws.append([NO_TABULAR_DATA])
        return
    data_ws.append([_xlsx_safe_text(h) for h in headers])
    for cell in data_ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        data_ws.append([_xlsx_safe_text(row.get(h, "")) for h in headers])
    data_ws.freeze_panes = "A2"
    data_ws.auto_filter.ref = data_ws.dimensions


def _write_native_chart_data(chart_data_ws, spec, data_row):
    from openpyxl.styles import Font
    start_col = 1
    chart_data_ws.cell(data_row, start_col, str(spec["title"]))
    chart_data_ws.cell(data_row, start_col).font = Font(bold=True)
    header_row = data_row + 1
    for col, header in enumerate(spec["headers"], start_col):
        chart_data_ws.cell(header_row, col, header)
    for row_index, row in enumerate(spec["rows"], header_row + 1):
        for col_index, value in enumerate(row, start_col):
            chart_data_ws.cell(row_index, col_index, value)
    max_row = header_row + len(spec["rows"])
    max_col = start_col + len(spec["headers"]) - 1
    return start_col, header_row, max_row, max_col


def _add_native_xlsx_chart(chart_data_ws, charts_ws, spec, data_row, anchor_row):
    from openpyxl.chart import BarChart, LineChart, Reference
    start_col, header_row, max_row, max_col = _write_native_chart_data(
        chart_data_ws, spec, data_row)
    if spec["kind"] == "bar":
        chart = BarChart()
        chart.type = "bar" if spec["orientation"] == "h" else "col"
        chart.grouping = "stacked" if spec.get("barmode") == "stack" else "clustered"
    else:
        chart = LineChart()
    chart.title = spec["title"]
    chart.height = 8
    chart.width = 15
    values = Reference(chart_data_ws, min_col=start_col + 1,
                       max_col=max_col, min_row=header_row,
                       max_row=max_row)
    categories = Reference(chart_data_ws, min_col=start_col,
                           min_row=header_row + 1, max_row=max_row)
    chart.add_data(values, titles_from_data=True)
    chart.set_categories(categories)
    charts_ws.add_chart(chart, f"A{anchor_row}")
    return max_row


def _fallback_chart(key, fig_index, ordered_count, keyed_charts, charts):
    fallback = keyed_charts.get(key)
    if fallback is None and len(charts) == ordered_count and fig_index < len(charts):
        fallback = charts[fig_index]
    return fallback


def _embed_xlsx_fallback(charts_ws, fallback_chart, anchor_row):
    from openpyxl.drawing.image import Image as XlsxImage
    image = XlsxImage(io.BytesIO(fallback_chart["bytes"]))
    image.width = min(image.width, 900)
    image.height = min(image.height, 540)
    charts_ws.add_image(image, f"A{anchor_row}")


def _write_one_xlsx_chart(key, fig_json, fig_index, ordered_count,
                          keyed_charts, charts, chart_data_ws, charts_ws,
                          data_row, anchor_row):
    spec = _plotly_chart_spec(key, fig_json)
    if spec is not None:
        max_row = _add_native_xlsx_chart(
            chart_data_ws, charts_ws, spec, data_row, anchor_row)
        return max_row + 3, anchor_row + 17, 1, 0, 0
    fallback = _fallback_chart(
        key, fig_index, ordered_count, keyed_charts, charts)
    if fallback is not None:
        _embed_xlsx_fallback(charts_ws, fallback, anchor_row)
        return data_row, anchor_row + 17, 0, 1, 0
    charts_ws.cell(anchor_row, 1,
                   f"{key}: chart rendering unavailable; export incomplete.")
    return data_row, anchor_row + 17, 0, 0, 1


def _write_xlsx_charts(figures, keyed_charts, charts, chart_data_ws, charts_ws):
    from openpyxl.styles import Font
    chart_data_ws.append(["Native chart source series"])
    chart_data_ws["A1"].font = Font(bold=True)
    charts_ws.append(["Report charts"])
    charts_ws["A1"].font = Font(bold=True, size=14)
    native_count = embedded_count = omitted_count = 0
    data_row = anchor_row = 3
    ordered_figs = list((figures or {}).items())
    for fig_index, (key, fig_json) in enumerate(ordered_figs):
        data_row, anchor_row, native, embedded, omitted = _write_one_xlsx_chart(
            key, fig_json, fig_index, len(ordered_figs), keyed_charts,
            charts, chart_data_ws, charts_ws, data_row, anchor_row)
        native_count += native
        embedded_count += embedded
        omitted_count += omitted
    if not ordered_figs:
        charts_ws.append(["No chart data for the selected report scope."])
    return ordered_figs, native_count, embedded_count, omitted_count


def _format_xlsx_columns(data_ws, chart_data_ws):
    from openpyxl.utils import get_column_letter
    for worksheet in (data_ws, chart_data_ws):
        for col in range(1, min(worksheet.max_column, 12) + 1):
            worksheet.column_dimensions[get_column_letter(col)].width = 18


def build_xlsx(report_type, csv_body, report, figures, chart_submissions,
               viewer_tz, expected_charts=0):
    """Build an XLSX report with native Excel charts where representable."""
    from openpyxl import Workbook
    charts, keyed_charts = _xlsx_chart_input(chart_submissions)
    table = csv_table(csv_body)
    workbook = Workbook()
    meta_ws = workbook.active
    meta_ws.title = "Metadata"
    _write_xlsx_metadata(meta_ws, report_type, table, report, viewer_tz,
                         expected_charts)
    data_ws = workbook.create_sheet("Report data")
    _write_xlsx_data(data_ws, table)
    chart_data_ws = workbook.create_sheet("Chart data")
    charts_ws = workbook.create_sheet("Charts")
    ordered_figs, native_count, embedded_count, omitted_count = _write_xlsx_charts(
        figures, keyed_charts, charts, chart_data_ws, charts_ws)
    meta_ws.append([f"Native Excel charts: {native_count}"])
    meta_ws.append([f"Server-rendered PNG fallback charts: {embedded_count}"])
    if omitted_count:
        meta_ws.append([f"Charts omitted because no native/PNG representation was available: {omitted_count}"])
    _format_xlsx_columns(data_ws, chart_data_ws)
    if len(ordered_figs) and native_count + embedded_count != len(ordered_figs):
        raise ValueError(
            f"chart representation mismatch: expected {len(ordered_figs)}, "
            f"native {native_count}, embedded {embedded_count}")
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue(), {"table": table, "charts": charts,
                            "native_charts": native_count,
                            "embedded_chart_images": embedded_count,
                            "omitted_chart_images": omitted_count}
