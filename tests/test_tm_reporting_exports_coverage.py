"""Behavioral coverage for canonical report export construction."""

import base64
import io
import json
from pathlib import Path

import pytest
from PIL import Image
from docx import Document
from openpyxl import Workbook, load_workbook

from testorchestrator.reporting import exports


UTC = "UTC"
REPORT_TYPE = "execution-summary"
GENERATED = "2026-01-01T00:00:00+00:00"
PASSED = "passed"
FAILED = "failed"
NO_TEXT = "not a png"
TITLE = "Export coverage"
OUTCOMES_KEY = "outcomes"
HEAT_KEY = "heat"
CATEGORY_A = "Alpha"
CATEGORY_B = "Beta"
PNG_DATA_URL_PREFIX = "data:image/png;base64,"


def make_png(width=8, height=6, mode="RGB"):
    color = (20, 80, 160, 255) if mode == "RGBA" else (20, 80, 160)
    image = Image.new(mode, (width, height), color)
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def make_animated_png():
    first = Image.new("RGB", (4, 4), (200, 20, 20))
    second = Image.new("RGB", (4, 4), (20, 20, 200))
    out = io.BytesIO()
    first.save(out, format="PNG", save_all=True, append_images=[second],
               duration=50, loop=0)
    return out.getvalue()


def png_data_url(raw=None):
    return PNG_DATA_URL_PREFIX + base64.b64encode(raw or make_png()).decode("ascii")


def validated_chart(width=8, height=6):
    return exports.validate_chart_pngs([make_png(width, height)])[0]


def report_pdf():
    pdf = exports._ReportPDF(orientation="L", unit="mm", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.add_font("DejaVu", "", str(exports._validated_font_path("DejaVuSans.ttf")))
    pdf.add_font("DejaVu", "B", str(exports._validated_font_path("DejaVuSans-Bold.ttf")))
    pdf.add_page()
    return pdf


def canonical_csv(rows=None):
    rows = rows if rows is not None else [["Alpha case", "1"]]
    lines = ["case,value,generated_at_utc,tz,report_type,truncated,max_rows,filters_json"]
    for case, value in rows:
        lines.append(f"{case},{value},{GENERATED},{UTC},{REPORT_TYPE},false,5000,{{}}")
    return "\n".join(lines) + "\n"


def pdf_bytes(pdf):
    return bytes(pdf.output())


def test_csv_table_separates_repeated_metadata_from_canonical_rows():
    body = (
        "case,status,tz,generated_at_utc,total_cases,custom_total\n"
        "case one,passed,UTC,2026-01-01T00:00:00+00:00,2,not-metadata\n"
        "case two,failed,UTC,2026-01-01T00:00:00+00:00,2,still-data\n"
    )

    table = exports.csv_table(body)

    assert table["headers"] == ["case", "status", "custom_total"]
    assert table["rows"] == [
        {"case": "case one", "status": PASSED, "custom_total": "not-metadata"},
        {"case": "case two", "status": FAILED, "custom_total": "still-data"},
    ]
    assert table["metadata"] == {
        "tz": UTC,
        "generated_at_utc": GENERATED,
        "total_cases": "2",
    }
    assert table["row_count"] == 2
    assert exports.csv_table("") == {
        "headers": [], "rows": [], "metadata": {}, "row_count": 0}


def test_decode_png_text_accepts_base64_and_rejects_bad_envelopes():
    raw = make_png()
    encoded = base64.b64encode(raw).decode("ascii")

    assert exports._decode_png_text(encoded) == raw
    assert exports._decode_png_text(PNG_DATA_URL_PREFIX + encoded) == raw
    for invalid in (
            "data:image/png;base64",
            "data:image/png,abc",
            "data:image/jpeg;base64,abc"):
        with pytest.raises(ValueError, match="invalid png envelope"):
            exports._decode_png_text(invalid)
    with pytest.raises(ValueError, match="invalid png base64"):
        exports._decode_png_text("not valid base64!!!")


def test_png_bytes_accepts_bytes_and_text_and_enforces_both_budgets(monkeypatch):
    raw = make_png()
    encoded = base64.b64encode(raw).decode("ascii")

    assert exports._png_bytes(raw) == raw
    assert exports._png_bytes(encoded) == raw

    monkeypatch.setattr(exports, "MAX_IMAGE_ENCODED_BYTES", 4)
    with pytest.raises(ValueError, match="png too large"):
        exports._png_bytes(raw)

    monkeypatch.setattr(exports, "MAX_IMAGE_ENCODED_BYTES", 1024 * 1024)
    monkeypatch.setattr(exports, "MAX_IMAGE_DECODED_BYTES", 2)
    with pytest.raises(ValueError, match="png decoded too large"):
        exports._png_bytes(encoded)


def test_validated_png_rejects_bad_signature_animation_dimensions_and_corruption():
    with pytest.raises(ValueError, match=NO_TEXT):
        exports._validated_png(b"plain text")

    animated = make_animated_png()
    probe = Image.open(io.BytesIO(animated))
    assert getattr(probe, "n_frames", 1) > 1
    with pytest.raises(ValueError, match="animated png rejected"):
        exports._validated_png(animated)

    oversized = make_png(exports.MAX_IMAGE_WIDTH + 1, 1)
    with pytest.raises(ValueError, match="png dimensions rejected"):
        exports._validated_png(oversized)

    truncated = make_png()[:24]
    with pytest.raises(ValueError, match="invalid png"):
        exports._validated_png(truncated)


def test_validated_png_reencodes_palette_and_rgb_images():
    palette = Image.new("P", (3, 2))
    palette.putpalette([255, 0, 0, 0, 255, 0] + [0, 0, 0] * 254)
    out = io.BytesIO()
    palette.save(out, format="PNG")

    converted = exports._validated_png(out.getvalue())
    with Image.open(io.BytesIO(converted["bytes"])) as image:
        assert image.format == "PNG"
        assert image.mode == "RGBA"
    assert (converted["width"], converted["height"]) == (3, 2)

    rgb = exports._validated_png(make_png(mode="RGB"))
    with Image.open(io.BytesIO(rgb["bytes"])) as image:
        assert image.mode == "RGB"


def test_validated_png_translates_probe_failures_without_parser_internals(monkeypatch):
    class Probe:
        def __init__(self, *, image_format="PNG", frames=1, verify_error=None):
            self.format = image_format
            self.n_frames = frames
            self.size = (2, 2)
            self.verify_error = verify_error

        def verify(self):
            if self.verify_error is not None:
                raise self.verify_error

    def use_probe(probe):
        monkeypatch.setattr(exports.Image, "open", lambda _stream: probe)

    png = make_png()
    use_probe(Probe(image_format="JPEG"))
    with pytest.raises(ValueError, match=NO_TEXT):
        exports._validated_png(png)

    use_probe(Probe(frames=2))
    with pytest.raises(ValueError, match="animated png rejected"):
        exports._validated_png(png)

    use_probe(Probe(verify_error=ValueError("specific corrupt chunk")))
    with pytest.raises(ValueError, match="specific corrupt chunk"):
        exports._validated_png(png)

    use_probe(Probe(verify_error=RuntimeError("parser internals")))
    with pytest.raises(ValueError, match="invalid png"):
        exports._validated_png(png)


def test_validate_chart_pngs_enforces_count_and_total_byte_budgets(monkeypatch):
    assert exports.validate_chart_pngs(None) == []
    accepted = exports.validate_chart_pngs([png_data_url()])
    assert len(accepted) == 1
    assert accepted[0]["bytes"].startswith(b"\x89PNG\r\n\x1a\n")

    monkeypatch.setattr(exports, "MAX_IMAGE_COUNT", 1)
    over_limit = [make_png(), make_png()]
    with pytest.raises(ValueError, match="too many images"):
        exports.validate_chart_pngs(over_limit)

    monkeypatch.setattr(exports, "MAX_IMAGE_COUNT", 8)
    raw = make_png()
    monkeypatch.setattr(exports, "MAX_TOTAL_IMAGE_BYTES", len(raw))
    assert len(exports.validate_chart_pngs([raw])) == 1
    with pytest.raises(ValueError, match="image total too large"):
        exports.validate_chart_pngs([raw, raw])


def test_validated_font_path_accepts_signature_and_reports_resource_failures(
        monkeypatch, tmp_path):
    monkeypatch.setattr(exports, "_font_path", lambda name: tmp_path / name)

    with pytest.raises(exports.ExportResourceError, match="font is missing"):
        exports._validated_font_path("missing.ttf")

    invalid = tmp_path / "invalid.ttf"
    invalid.write_bytes(b"bad!")
    with pytest.raises(exports.ExportResourceError,
                       match="not a valid TrueType/OpenType"):
        exports._validated_font_path(invalid.name)

    valid = tmp_path / "valid.ttf"
    valid.write_bytes(b"\x00\x01\x00\x00font-body")
    assert exports._validated_font_path(valid.name) == valid

    original_read_bytes = Path.read_bytes

    def denied_read_bytes(path, *args, **kwargs):
        if path == valid:
            raise OSError("permission denied")
        return original_read_bytes(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", denied_read_bytes)
    with pytest.raises(exports.ExportResourceError, match="font is unreadable"):
        exports._validated_font_path(valid.name)


def test_write_filters_records_absent_and_present_filter_snapshots():
    pdf = report_pdf()

    exports._write_filters(pdf, None)
    exports._write_filters(pdf, {"filters": {}})
    exports._write_filters(pdf, {"filters": {"project": "Példa", "days": 30}})

    output = pdf_bytes(pdf)
    assert output.startswith(b"%PDF-")
    assert len(output) > 1000


def test_write_table_handles_missing_headers_wide_empty_tables_and_filters():
    pdf = report_pdf()

    exports._write_table(pdf, {"headers": [], "rows": [{"case": "ignored"}]})
    pdf.add_page()
    wide_headers = [f"column-{index}" for index in range(40)]
    exports._write_table(pdf, {"headers": wide_headers, "rows": []})

    output = pdf_bytes(pdf)
    assert output.startswith(b"%PDF-")
    assert pdf.page_no() == 2


def test_write_table_paginates_and_repeats_header_rows():
    pdf = report_pdf()
    pdf.page_break_trigger = pdf.get_y() + 5
    rows = [{"case": f"case {index}", "status": PASSED} for index in range(45)]

    exports._write_table(pdf, {"headers": ["case", "status"], "rows": rows})

    assert pdf.page_no() >= 3
    assert pdf_bytes(pdf).startswith(b"%PDF-")


def test_write_pdf_charts_handles_notes_failures_and_multiple_images():
    pdf = report_pdf()

    exports._write_pdf_charts(pdf, [], "renderer note")
    pdf.add_page()
    exports._write_pdf_charts(pdf, [], None)
    pdf.add_page()
    exports._write_pdf_charts(
        pdf, [validated_chart(12, 5), validated_chart(5, 12)], "embedded note")

    assert pdf.page_no() >= 3
    assert pdf_bytes(pdf).startswith(b"%PDF-")


def test_build_pdf_rejects_chart_count_mismatch_and_builds_canonical_document():
    csv_body = canonical_csv()
    report = {"title": TITLE, "filters": {"days": 30}}

    with pytest.raises(ValueError, match="chart count mismatch"):
        exports.build_pdf(REPORT_TYPE, csv_body, report, [], UTC,
                          expected_charts=1)

    payload, meta = exports.build_pdf(
        REPORT_TYPE, csv_body, report, [png_data_url()], UTC,
        expected_charts=1, chart_note="chart note")

    assert payload.startswith(b"%PDF-")
    assert meta["table"]["rows"][0]["case"] == "Alpha case"
    assert meta["table"]["rows"][0]["value"] == "1"
    assert len(meta["charts"]) == 1

    without_charts, without_meta = exports.build_pdf(
        REPORT_TYPE, canonical_csv([["Second case", "2"]]), report, [], UTC)
    assert without_charts.startswith(b"%PDF-")
    assert without_meta["charts"] == []
    assert without_meta["table"]["row_count"] == 1


def test_docx_text_removes_only_xml_forbidden_controls():
    assert exports._docx_text("a\x00b\x0bc\td\ne\rf") == "abc\td\ne\rf"
    assert exports._docx_text(None) == ""


def test_docx_charts_cover_no_slot_failure_fallback_and_image_widths():
    doc = Document()

    exports._docx_charts(doc, [], 0, "ignored")
    assert not doc.paragraphs

    exports._docx_charts(doc, [], 1, "operator chart note")
    exports._docx_charts(doc, [], 1, None)
    charts = [validated_chart(12, 5), validated_chart(5, 12)]
    exports._docx_charts(doc, charts, 2, None)

    text = "\n".join(paragraph.text for paragraph in doc.paragraphs)
    assert "operator chart note" in text
    assert "Chart rendering failed" in text
    assert "Chart 1" in text
    assert "Chart 2" in text
    assert len(doc.inline_shapes) == 2
    assert doc.inline_shapes[0].width != doc.inline_shapes[1].width


def test_docx_table_handles_empty_and_populated_tables_with_safe_text():
    doc = Document()

    exports._docx_table(doc, {"headers": [], "rows": [{"case": "ignored"}]})
    exports._docx_table(doc, {"headers": ["case", "status"], "rows": []})
    exports._docx_table(doc, {
        "headers": ["case", "status"],
        "rows": [{"case": "bad\x0bcase", "status": PASSED}],
    })

    text = "\n".join(paragraph.text for paragraph in doc.paragraphs)
    assert exports.NO_TABULAR_DATA in text
    assert "No rows match the report filters." in text
    assert len(doc.tables) == 2
    assert doc.tables[-1].cell(1, 0).text == "badcase"
    assert doc.tables[-1].cell(1, 1).text == PASSED


def test_build_docx_rejects_chart_count_mismatch_and_builds_canonical_document():
    csv_body = canonical_csv()
    report = {"title": TITLE, "filters": {"days": 30}}

    with pytest.raises(ValueError, match="chart count mismatch"):
        exports.build_docx(REPORT_TYPE, csv_body, report, [], UTC,
                           expected_charts=1)

    payload, meta = exports.build_docx(
        REPORT_TYPE, csv_body, report, [png_data_url()], UTC,
        expected_charts=1, chart_note="chart note")

    assert payload.startswith(b"PK")
    assert meta["table"]["rows"][0]["case"] == "Alpha case"
    assert len(meta["charts"]) == 1
    doc = Document(io.BytesIO(payload))
    assert doc.tables[0].cell(1, 0).text == "Alpha case"
    assert len(doc.inline_shapes) == 1


def test_xlsx_safe_text_and_number_coercion_cover_scalar_boundaries():
    assert exports._xlsx_safe_text("=formula") == "'=formula"
    assert exports._xlsx_safe_text("+formula") == "'+formula"
    assert exports._xlsx_safe_text("-formula") == "'-formula"
    assert exports._xlsx_safe_text("@formula") == "'@formula"
    assert exports._xlsx_safe_text("plain") == "plain"
    assert exports._xlsx_safe_text(None) == ""

    assert exports._number_or_none(True) is None
    assert exports._number_or_none(None) is None
    assert exports._number_or_none(2) == 2
    assert exports._number_or_none(2.5) == 2.5
    assert exports._number_or_none("3.5") == 3.5
    assert exports._number_or_none("not numeric") is None

    class Unstringable:
        def __str__(self):
            raise TypeError("no text representation")

    assert exports._number_or_none(Unstringable()) is None


def plotly_figure(kind="bar", orientation="v", title=None):
    trace = {
        "type": kind,
        "x": [CATEGORY_A, CATEGORY_B],
        "y": [1, 2],
        "name": "Cases",
        "orientation": orientation,
    }
    if kind == "bar" and orientation == "h":
        trace["x"] = [1, 2]
        trace["y"] = [CATEGORY_A, CATEGORY_B]
    layout = {"barmode": "group"}
    if isinstance(title, dict) or isinstance(title, str):
        layout["title"] = title
    return json.dumps({"data": [trace], "layout": layout})


def test_plotly_traces_rejects_malformed_and_mixed_figures_and_accepts_supported():
    assert exports._plotly_traces("{") is None
    assert exports._plotly_traces(json.dumps([])) is None
    assert exports._plotly_traces(json.dumps({"data": []})) is None
    assert exports._plotly_traces(json.dumps({
        "data": [{"type": "heatmap", "z": [[1]]}]})) is None
    assert exports._plotly_traces(json.dumps({
        "data": [{"type": "bar"}, {"type": "scatter"}]})) is None

    bar_json = plotly_figure()
    fig, traces, kind = exports._plotly_traces(bar_json)
    assert fig == json.loads(bar_json)
    assert traces == fig["data"]
    assert kind == "bar"

    scatter_json = plotly_figure(kind="scatter")
    _fig, _traces, scatter_kind = exports._plotly_traces(scatter_json)
    assert scatter_kind == "scatter"


def test_plotly_trace_values_reject_bad_shapes_and_normalize_orientation():
    assert exports._plotly_trace_values(
        [{"x": [], "y": [1]}], "bar", "v") is None
    assert exports._plotly_trace_values(
        [{"x": [CATEGORY_A], "y": [1, 2]}], "bar", "v") is None
    assert exports._plotly_trace_values([
        {"x": [CATEGORY_A], "y": [1]},
        {"x": [CATEGORY_B], "y": [1]},
    ], "bar", "v") is None

    vertical = exports._plotly_trace_values([
        {"x": [CATEGORY_A, CATEGORY_B], "y": ["1.5", "bad"]},
    ], "bar", "v")
    assert vertical == ([CATEGORY_A, CATEGORY_B], [[1.5, None]])

    horizontal = exports._plotly_trace_values([
        {"x": [2], "y": [CATEGORY_A]},
    ], "bar", "h")
    assert horizontal == ([CATEGORY_A], [[2]])


def test_plotly_chart_spec_rejects_inconsistent_shapes_and_builds_native_specs():
    assert exports._plotly_chart_spec("broken", "{") is None

    inconsistent = json.dumps({"data": [
        {"type": "bar", "x": [CATEGORY_A], "y": [1], "orientation": "v"},
        {"type": "bar", "x": [CATEGORY_A], "y": [2], "orientation": "h"},
    ], "layout": {}})
    assert exports._plotly_chart_spec("mixed", inconsistent) is None

    mismatched = json.dumps({"data": [
        {"type": "bar", "x": [CATEGORY_A], "y": [1, 2], "orientation": "v"},
    ], "layout": {}})
    assert exports._plotly_chart_spec("mismatched", mismatched) is None

    vertical = exports._plotly_chart_spec(
        OUTCOMES_KEY, plotly_figure(title={"text": "Outcome chart"}))
    assert vertical["kind"] == "bar"
    assert vertical["orientation"] == "v"
    assert vertical["headers"] == ["Category", "Cases"]
    assert vertical["rows"] == [[CATEGORY_A, 1], [CATEGORY_B, 2]]
    assert vertical["title"] == "Outcome chart"
    assert vertical["barmode"] == "group"

    horizontal = exports._plotly_chart_spec(
        "horizontal_chart", plotly_figure(orientation="h"))
    assert horizontal["orientation"] == "h"
    assert horizontal["title"] == "horizontal chart"
    assert horizontal["rows"] == [[CATEGORY_A, 1], [CATEGORY_B, 2]]

    scatter = exports._plotly_chart_spec(
        "trend", plotly_figure(kind="scatter", title="Trend title"))
    assert scatter["kind"] == "scatter"
    assert scatter["title"] == "Trend title"


def test_write_xlsx_data_handles_empty_tables_and_formula_safe_rows():
    workbook = Workbook()
    empty_ws = workbook.active
    exports._write_xlsx_data(empty_ws, {"headers": [], "rows": []})
    assert empty_ws["A1"].value == exports.NO_TABULAR_DATA

    data_ws = workbook.create_sheet("data")
    exports._write_xlsx_data(data_ws, {
        "headers": ["case", "value", "status"],
        "rows": [
            {"case": "=danger", "value": "+2", "status": PASSED},
            {"case": "ordinary", "value": "3", "status": FAILED},
        ],
    })

    assert data_ws.freeze_panes == "A2"
    assert data_ws.auto_filter.ref == "A1:C3"
    assert data_ws["A2"].value == "'=danger"
    assert data_ws["B2"].value == "'+2"
    assert data_ws["A3"].value == "ordinary"
    assert all(cell.font.bold for cell in data_ws[1])


def test_fallback_chart_prefers_keyed_then_positional_images():
    keyed_image = {"bytes": b"keyed", "width": 1, "height": 1}
    positional_image = {"bytes": b"positional", "width": 1, "height": 1}

    assert exports._fallback_chart(
        "key", 0, 1, {"key": keyed_image}, [positional_image]) is keyed_image
    assert exports._fallback_chart(
        "missing", 0, 1, {}, [positional_image]) is positional_image
    assert exports._fallback_chart(
        "missing", 0, 2, {}, [positional_image]) is None
    assert exports._fallback_chart(
        "missing", 1, 1, {}, [positional_image]) is None


def test_xlsx_chart_input_accepts_keyed_and_ordered_submissions():
    raw = make_png()
    charts, keyed = exports._xlsx_chart_input({"first": raw})
    assert len(charts) == 1
    assert set(keyed) == {"first"}
    assert keyed["first"]["bytes"].startswith(b"\x89PNG")

    ordered_charts, ordered_keys = exports._xlsx_chart_input([raw])
    assert len(ordered_charts) == 1
    assert ordered_keys == {}


def test_write_xlsx_charts_records_empty_and_omitted_chart_states():
    workbook = Workbook()
    chart_data_ws = workbook.active
    charts_ws = workbook.create_sheet("Charts")

    ordered, native, embedded, omitted = exports._write_xlsx_charts(
        {}, {}, [], chart_data_ws, charts_ws)
    assert ordered == []
    assert (native, embedded, omitted) == (0, 0, 0)
    assert charts_ws["A2"].value == "No chart data for the selected report scope."

    unsupported = json.dumps({"data": [{"type": "heatmap", "z": [[1]]}],
                              "layout": {}})
    ordered, native, embedded, omitted = exports._write_xlsx_charts(
        {HEAT_KEY: unsupported}, {}, [], chart_data_ws, charts_ws)
    assert len(ordered) == 1
    assert (native, embedded, omitted) == (0, 0, 1)
    values = [cell.value for row in charts_ws.iter_rows() for cell in row
              if cell.value]
    assert any("chart rendering unavailable" in str(value) for value in values)


def test_build_xlsx_embeds_native_and_keyed_png_fallback_charts():
    heat = json.dumps({"data": [{"type": "heatmap", "z": [[1]]}],
                       "layout": {"title": {"text": "Heatmap"}}})
    figures = {
        OUTCOMES_KEY: plotly_figure(title={"text": "Outcome chart"}),
        HEAT_KEY: heat,
    }

    payload, meta = exports.build_xlsx(
        REPORT_TYPE, canonical_csv(), {"title": TITLE, "filters": {"days": 30}},
        figures, {HEAT_KEY: png_data_url()}, UTC, expected_charts=2)

    assert payload.startswith(b"PK")
    assert meta["native_charts"] == 1
    assert meta["embedded_chart_images"] == 1
    assert meta["omitted_chart_images"] == 0
    assert meta["table"]["rows"][0]["case"] == "Alpha case"
    workbook = load_workbook(io.BytesIO(payload))
    assert {"Metadata", "Report data", "Chart data", "Charts"} <= set(
        workbook.sheetnames)
    assert len(workbook["Charts"]._charts) == 1
    assert len(workbook["Charts"]._images) == 1
    assert workbook["Report data"]["A2"].value == "Alpha case"


def test_build_xlsx_accepts_ordered_positional_png_fallback():
    heat = json.dumps({"data": [{"type": "heatmap", "z": [[1]]}],
                       "layout": {}})

    payload, meta = exports.build_xlsx(
        REPORT_TYPE, canonical_csv(), {"title": TITLE, "filters": {}},
        {HEAT_KEY: heat}, [png_data_url()], UTC, expected_charts=1)

    assert payload.startswith(b"PK")
    assert meta["native_charts"] == 0
    assert meta["embedded_chart_images"] == 1
    assert len(load_workbook(io.BytesIO(payload))["Charts"]._images) == 1


def test_build_xlsx_refuses_a_chart_without_native_or_png_representation():
    heat = json.dumps({"data": [{"type": "heatmap", "z": [[1]]}],
                       "layout": {}})

    csv_text = canonical_csv()
    with pytest.raises(ValueError, match="chart representation mismatch"):
        exports.build_xlsx(
            REPORT_TYPE, csv_text, {"title": TITLE, "filters": {}},
            {HEAT_KEY: heat}, [], UTC, expected_charts=1)
