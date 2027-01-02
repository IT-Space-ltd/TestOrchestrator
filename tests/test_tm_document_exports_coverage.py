"""Behavioral coverage for generated-document output format builders."""

import builtins
import csv
import io
from datetime import datetime, timezone

import pytest
from openpyxl import load_workbook
from werkzeug.datastructures import MultiDict

from testorchestrator.reporting import exports as reporting_exports
from testorchestrator.reporting.exports import ExportResourceError
from testorchestrator.tm.document_exports import (
    _pdf_fit, csv_bytes, csv_safe, normalize_spec_options, pdf_bytes,
    xlsx_bytes)

GENERATED = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)


def _branding():
    return {"company_name": "Example Corp",
            "copyright_text": "Copyright 2027",
            "confidentiality": "Internal use only"}


def _metadata_text(workbook):
    return "\n".join(
        str(row[0]) for row in workbook["Metadata"].iter_rows(values_only=True)
        if row and row[0])


def test_normalize_spec_options_explicit_multidict_honours_absent_checkboxes():
    values = MultiDict([("options_present", "1"), ("summary", "1"),
                        ("toc", "1"), ("language", "de")])

    normalized = normalize_spec_options(values)

    assert normalized["summary"] is True
    assert normalized["steps"] is False
    assert normalized["expected_results"] is False
    assert normalized["toc"] is True
    assert normalized["language"] == "de"


def test_normalize_spec_options_plain_dict_defaults_and_language_fallback():
    explicit = normalize_spec_options({
        "options_present": "1", "summary": "1", "language": "unsupported"})
    assert explicit["summary"] is True
    assert explicit["steps"] is False
    assert explicit["toc"] is False
    assert explicit["language"] == "en"

    defaulted = normalize_spec_options({"language": "hu"})
    assert all(defaulted[key] is True for key in (
        "summary", "preconditions", "steps", "expected_results",
        "postconditions", "keywords", "requirements", "custom_fields",
        "attachments", "origin", "toc"))
    assert defaulted["language"] == "hu"


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@"])
def test_csv_safe_prefixes_spreadsheet_formula_prefixes(prefix):
    assert csv_safe(prefix + "1+1") == "'" + prefix + "1+1"


def test_csv_safe_strips_control_characters_and_csv_bytes_preserves_prefixes():
    assert csv_safe("plain\x00text") == "plaintext"
    assert csv_safe("ordinary") == "ordinary"

    rows = list(csv.reader(io.StringIO(
        csv_bytes(["=name"], [["@cmd"], ["plain"]]).decode("utf-8"))))

    assert rows == [["'=name"], ["'@cmd"], ["plain"]]


def test_xlsx_sections_render_plain_markdown_and_neutralize_formulas():
    content = {
        "title": "Specification export",
        "generated_at": GENERATED,
        "timezone": "UTC",
        "metadata": [("Project", "Documentation")],
        "sections": [
            {"heading": "Narrative section",
             "paragraphs": ["**Bold** intro\n\nsecond line"],
             "tables": []},
            {"heading": "", "paragraphs": [], "tables": []},
            {"heading": "Detail section", "paragraphs": [], "tables": [
                {"headers": ["Field", "Value"],
                 "rows": [["=SUM(1,2)", "plain"],
                          ["+plus", "-minus"]]},
            ]},
        ],
    }

    payload = xlsx_bytes(content, _branding())

    assert payload.startswith(b"PK")
    workbook = load_workbook(io.BytesIO(payload))
    metadata = _metadata_text(workbook)
    assert "Company: Example Corp" in metadata
    assert "Copyright: Copyright 2027" in metadata
    assert "Confidentiality: Internal use only" in metadata
    assert "Project: Documentation" in metadata
    assert "Generated: 2027-01-02 12:00:00 +00:00 UTC" in metadata

    document = workbook["Document"]
    values = [cell.value for row in document.iter_rows()
              for cell in row if cell.value not in (None, "")]
    assert "Narrative section" in values
    assert "Detail section" in values
    plain_markdown = [value for value in values
                      if isinstance(value, str) and "Bold intro" in value]
    assert plain_markdown
    assert "second line" in plain_markdown[0]
    assert "**" not in plain_markdown[0]
    assert "'=SUM(1,2)" in values
    assert "'+plus" in values
    assert "'-minus" in values
    assert document["A1"].font.bold is True
    assert document.oddHeader.center.text == "Example Corp"
    assert "Copyright 2027" in document.oddFooter.center.text
    assert "Internal use only" in document.oddFooter.center.text


def test_xlsx_export_table_preserves_numeric_cells_and_formula_safety():
    content = {
        "title": "Report export",
        "generated_at": GENERATED,
        "timezone": "UTC",
        "metadata": [],
        "export_table": {
            "headers": ["identifier", "count", "formula"],
            "rows": [["TC-1", 7, "=1+1"], ["TC-2", 2.5, "plain"]],
        },
    }

    workbook = load_workbook(io.BytesIO(xlsx_bytes(content, _branding())))
    document = workbook["Document"]

    assert document["A1"].value == "identifier"
    assert document["B2"].value == 7
    assert document["B3"].value == 2.5
    assert document["C2"].value == "'=1+1"
    assert document["C3"].value == "plain"
    assert document.freeze_panes == "A2"
    assert document.auto_filter.ref == "A1:C3"


def test_xlsx_bytes_reports_missing_openpyxl_dependency(monkeypatch):
    real_import = builtins.__import__

    def blocking_import(name, *args, **kwargs):
        if name == "openpyxl":
            raise ImportError("blocked openpyxl")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocking_import)
    with pytest.raises(RuntimeError,
                       match="Excel export dependency openpyxl is unavailable"):
        xlsx_bytes({"title": "No workbook"}, {})


def test_pdf_fit_empty_short_truncated_and_impossible_text():
    class WidthProbe:
        @staticmethod
        def get_string_width(text):
            return float(len(text))

    probe = WidthProbe()
    assert _pdf_fit(probe, " \x00\t", 10) == ""
    assert _pdf_fit(probe, "short", 6) == "short"
    assert _pdf_fit(probe, "x" * 20, 10) == "xxxxxxxx…"
    assert _pdf_fit(probe, "xxxxx", 1) == ""


def test_pdf_bytes_renders_wide_toc_document_with_real_fonts():
    content = {
        "title": "Wide specification export",
        "generated_at": GENERATED,
        "timezone": "UTC",
        "metadata": [("Project", "Documentation")],
        "toc": True,
        "toc_label": "Contents",
        "sections": [
            {"heading": "Overview", "level": 1,
             "paragraphs": ["**Important** generated evidence"],
             "tables": []},
            {"heading": "Wide matrix", "level": 2,
             "paragraphs": [""],
             "tables": [{"headers": ["one", "two", "three", "four", "five", "six"],
                         "rows": [["a", "b", "c", "d", "e", "f"]]}]},
        ],
    }

    payload = pdf_bytes(content, _branding())

    assert payload.startswith(b"%PDF-")
    assert b"%%EOF" in payload[-1024:]
    assert len(payload) > 1000


def test_pdf_bytes_reports_missing_fpdf_dependency(monkeypatch):
    real_import = builtins.__import__

    def blocking_import(name, *args, **kwargs):
        if name == "fpdf":
            raise ImportError("blocked fpdf")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocking_import)
    with pytest.raises(RuntimeError,
                       match="PDF export dependency fpdf2 is unavailable"):
        pdf_bytes({"title": "No PDF"}, {})


def test_pdf_bytes_preserves_font_validation_failure(monkeypatch):
    def missing_font(_name):
        raise ExportResourceError("packaged font missing")

    monkeypatch.setattr(reporting_exports, "_validated_font_path", missing_font)
    with pytest.raises(ExportResourceError, match="packaged font missing"):
        pdf_bytes({"title": "Invalid font", "timezone": "UTC"}, {})


def test_pdf_bytes_wraps_unexpected_font_loading_failure(monkeypatch):
    def unreadable_font(_name):
        raise OSError("font unreadable")

    monkeypatch.setattr(reporting_exports, "_validated_font_path",
                        unreadable_font)
    with pytest.raises(ExportResourceError,
                       match="packaged PDF font could not be loaded") as excinfo:
        pdf_bytes({"title": "Unreadable font", "timezone": "UTC"}, {})
    assert isinstance(excinfo.value.__cause__, OSError)
