"""Behavior-focused manual print-builder locale and failure coverage."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    IndirectObject,
    NameObject,
    NumberObject,
)

ROOT = Path(__file__).resolve().parents[1]
BUILDER_PATH = ROOT / "Manuals-Doc" / "build_manual_pdfs.py"
UTF8 = "utf-8"
PAGES_INFO = "Pages: 7\n"
MANUALS_DIR = "Manuals-Doc"
MANUAL_MD = "Manual.md"
SNOWMAN_TEXT = "Snowman ☃ and emoji 💡."
USER_PRINT_NAME = "User-Manual.print.html"
ADMIN_PRINT_NAME = "Admin-Manual.print.html"
USER_PDF_NAME = "Arktos-Cryosphere-2.9.0-User-Manual.pdf"
ADMIN_PDF_NAME = "Arktos-Cryosphere-2.9.0-Admin-Manual.pdf"


def _load_builder():
    spec = importlib.util.spec_from_file_location(
        "build_manual_pdfs_coverage", BUILDER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def builder():
    return _load_builder()


def _first_page_reference(writer):
    return writer.root_object[NameObject("/Pages")][NameObject("/Kids")][0]


def _destination(writer, kind):
    page = _first_page_reference(writer)
    if kind == "missing-page":
        page = IndirectObject(page.idnum + 999, page.generation, writer)
    if kind == "short":
        return ArrayObject([page, NameObject("/XYZ")])
    return ArrayObject([
        page,
        NameObject("/XYZ"),
        NumberObject(10),
        NumberObject(90),
        NumberObject(0),
    ])


def _write_pdf_with_dests(path, entries):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    destinations = DictionaryObject()
    for name, kind in entries.items():
        destinations[NameObject(f"/{name}")] = _destination(writer, kind)
    writer.root_object[NameObject("/Dests")] = destinations
    with path.open("wb") as output:
        writer.write(output)


def _write_plain_pdf(path):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    with path.open("wb") as output:
        writer.write(output)


def _write_manual_repo(repo):
    manuals = repo / MANUALS_DIR
    release = repo / "release"
    manuals.mkdir(parents=True)
    release.mkdir()
    (release / "release.json").write_bytes(
        json.dumps({
            "version": "2.9.0",
            "notes": "Unicode — “metadata” ☃ 💡",
        }).encode(UTF8))
    source = """# Unicode — “Manual” ☃

- [Introduction](#introduction)

## Introduction

Snowman ☃ and emoji 💡.

```mermaid
flowchart TD
```
"""
    (manuals / "User-Manual.md").write_text(source, encoding=UTF8)
    (manuals / "Admin-Manual.md").write_text(source, encoding=UTF8)
    return repo


def _fake_browser_pdf(call):
    pdf = Path(call[-1])
    _write_pdf_with_dests(pdf, {"introduction": "valid"})
    return subprocess.CompletedProcess(call, 0)


def test_render_writes_utf8_print_html_without_mermaid_source(builder, tmp_path):
    source = tmp_path / "Unicode.md"
    output = tmp_path / "Unicode.print.html"
    source.write_bytes(
        "# Unicode — “print” ☃\n\n- [Introduction](#introduction)\n\n"
        "## Introduction\n\nSnowman ☃ and emoji 💡.\n\n"
        "```mermaid\nflowchart TD\n```\n".encode(UTF8))

    builder.render(source, output, 'Locale <Unicode> “title”')

    rendered = output.read_text(encoding=UTF8)
    assert '<meta charset="utf-8">' in rendered
    assert "Unicode — “print” ☃" in rendered
    assert SNOWMAN_TEXT in rendered
    assert "Locale &lt;Unicode&gt; “title”" in rendered
    assert "flowchart TD" not in rendered


def test_render_rejects_unresolved_internal_links_before_writing(builder, tmp_path):
    source = tmp_path / "Broken.md"
    output = tmp_path / "Broken.print.html"
    source.write_text("# Broken\n\n[missing](#missing-anchor)\n", encoding=UTF8)

    with pytest.raises(RuntimeError, match="unresolved internal links") as excinfo:
        builder.render(source, output, "Broken")

    assert "missing-anchor" in str(excinfo.value)
    assert not output.exists()


def test_render_write_error_propagates_with_output_path(builder, tmp_path):
    source = tmp_path / MANUAL_MD
    blocked_output = tmp_path / "blocked.print.html"
    source.write_text("# Manual\n", encoding=UTF8)
    blocked_output.mkdir()

    with pytest.raises(OSError, match=r"blocked\.print\.html") as excinfo:
        builder.render(source, blocked_output, "Manual")

    assert str(blocked_output) in str(excinfo.value)


def test_toc_titles_extracts_plain_titles_from_supported_bullet_lines(builder, tmp_path):
    source = tmp_path / MANUAL_MD
    source.write_text(
        "not a toc line\n"
        "- [*Intro* `code`](#intro)\n"
        "  - [Nested entry](#nested)\n"
        "- [External](https://example.test)\n"
        "- [Missing destination]\n"
        "1. [Ordered](#ordered)\n",
        encoding=UTF8,
    )

    assert builder.toc_titles(source) == {
        "intro": "Intro code",
        "nested": "Nested entry",
    }


def test_add_pdf_outlines_adds_real_matching_entries_and_skips_unusable_dests(
        builder, tmp_path):
    pdf = tmp_path / "manual.pdf"
    markdown = tmp_path / MANUAL_MD
    markdown.write_text(
        "- [Introduction](#intro)\n"
        "- [Short](#short)\n"
        "- [Missing](#missing)\n",
        encoding=UTF8,
    )
    _write_pdf_with_dests(pdf, {
        "intro": "valid",
        "untitled": "valid",
        "short": "short",
        "missing": "missing-page",
    })
    original_size = pdf.stat().st_size

    added = builder.add_pdf_outlines(pdf, markdown)

    assert added == 2
    assert pdf.stat().st_size != original_size
    outlined = PdfReader(str(pdf))
    titles = {str(item["/Title"]) for item in outlined.outline}
    assert titles == {"Introduction", "Short"}


def test_add_pdf_outlines_rejects_pdf_without_usable_outlines(builder, tmp_path):
    pdf = tmp_path / "plain.pdf"
    markdown = tmp_path / MANUAL_MD
    markdown.write_text("- [Introduction](#intro)\n", encoding=UTF8)
    _write_plain_pdf(pdf)

    with pytest.raises(RuntimeError, match="no PDF outlines") as excinfo:
        builder.add_pdf_outlines(pdf, markdown)

    assert str(pdf) in str(excinfo.value)


def test_add_pdf_outlines_write_error_preserves_original_pdf(builder, tmp_path):
    pdf = tmp_path / "manual.pdf"
    markdown = tmp_path / MANUAL_MD
    markdown.write_text("- [Introduction](#intro)\n", encoding=UTF8)
    _write_pdf_with_dests(pdf, {"intro": "valid"})
    original = pdf.read_bytes()
    (tmp_path / "manual.outlined.pdf").mkdir()

    with pytest.raises(OSError, match=r"manual\.outlined\.pdf"):
        builder.add_pdf_outlines(pdf, markdown)

    assert pdf.read_bytes() == original


def test_build_uses_utf8_metadata_and_real_outline_pipeline(
        builder, tmp_path, monkeypatch):
    repo = _write_manual_repo(tmp_path / "repo")
    outdir = tmp_path / "out"
    browser_calls = []
    pdfinfo_calls = []

    def fake_run(call, check):
        browser_calls.append((call, check))
        return _fake_browser_pdf(call)

    def fake_check_output(call, text, encoding):
        pdfinfo_calls.append((call, text, encoding))
        return PAGES_INFO

    monkeypatch.setattr(builder.subprocess, "run", fake_run)
    monkeypatch.setattr(builder.subprocess, "check_output", fake_check_output)

    results = builder.build(repo, outdir)

    assert [(path.name, pages, outlines) for path, pages, outlines in results] == [
        (USER_PDF_NAME, 7, 1),
        (ADMIN_PDF_NAME, 7, 1),
    ]
    assert len(browser_calls) == 2
    assert all(check is True for _call, check in browser_calls)
    assert all(call[0] == sys.executable for call, _check in browser_calls)
    assert all("sync_playwright" in call[2] for call, _check in browser_calls)
    assert all(call[-2].startswith("file://") for call, _check in browser_calls)
    assert len(pdfinfo_calls) == 2
    assert all(call[0] == "pdfinfo" for call, _text, _encoding in pdfinfo_calls)
    assert all(text is True for _call, text, _encoding in pdfinfo_calls)
    assert all(encoding == UTF8 for _call, _text, encoding in pdfinfo_calls)
    user_html = (repo / MANUALS_DIR / USER_PRINT_NAME).read_text(
        encoding=UTF8)
    assert "Unicode — “Manual” ☃" in user_html
    assert SNOWMAN_TEXT in user_html
    user_pdf = outdir / USER_PDF_NAME
    outline_titles = [str(item["/Title"]) for item in PdfReader(str(user_pdf)).outline]
    assert outline_titles == ["Introduction"]


def test_build_missing_pdfinfo_fails_before_reporting_success(
        builder, tmp_path, monkeypatch):
    repo = _write_manual_repo(tmp_path / "repo")
    outdir = tmp_path / "out"

    def fake_run(call, check):
        assert check is True
        return _fake_browser_pdf(call)

    def missing_pdfinfo(*_args, **_kwargs):
        raise FileNotFoundError(2, "No such file or directory", "pdfinfo")

    monkeypatch.setattr(builder.subprocess, "run", fake_run)
    monkeypatch.setattr(builder.subprocess, "check_output", missing_pdfinfo)

    with pytest.raises(FileNotFoundError, match="No such file or directory") as excinfo:
        builder.build(repo, outdir)

    assert excinfo.value.filename == "pdfinfo"
    assert (outdir / USER_PDF_NAME).is_file()
    assert not (outdir / ADMIN_PDF_NAME).exists()


def test_build_browser_failure_stops_before_second_manual(
        builder, tmp_path, monkeypatch):
    repo = _write_manual_repo(tmp_path / "repo")
    browser_calls = []

    def failing_browser(call, check):
        browser_calls.append((call, check))
        raise subprocess.CalledProcessError(3, call)

    monkeypatch.setattr(builder.subprocess, "run", failing_browser)

    with pytest.raises(
            subprocess.CalledProcessError, match="non-zero exit status 3") as excinfo:
        builder.build(repo, tmp_path / "out")

    assert excinfo.value.returncode == 3
    assert len(browser_calls) == 1
    assert (repo / MANUALS_DIR / USER_PRINT_NAME).is_file()
    assert not (repo / MANUALS_DIR / ADMIN_PRINT_NAME).exists()


def test_build_handles_utf8_sources_and_metadata_under_non_utf8_locale(tmp_path):
    repo = _write_manual_repo(tmp_path / "repo")
    outdir = tmp_path / "out"
    result_path = tmp_path / "result.json"
    helper = tmp_path / "locale_build_helper.py"
    helper.write_text(
        """import importlib.util
import json
import locale
import subprocess
import sys
from pathlib import Path
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject

builder_path, repo, outdir, result_path = map(Path, sys.argv[1:5])
spec = importlib.util.spec_from_file_location("locale_builder", builder_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

def write_pdf(path):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    page = writer.root_object[NameObject("/Pages")][NameObject("/Kids")][0]
    dest = ArrayObject([page, NameObject("/XYZ"), NumberObject(0), NumberObject(100), NumberObject(0)])
    destinations = DictionaryObject()
    destinations[NameObject("/introduction")] = dest
    writer.root_object[NameObject("/Dests")] = destinations
    with path.open("wb") as output:
        writer.write(output)

def fake_run(call, check):
    assert check is True
    write_pdf(Path(call[-1]))
    return subprocess.CompletedProcess(call, 0)

def fake_pdfinfo(call, text, encoding):
    assert encoding == "utf-8"
    return "Pages: 5\\n"

module.subprocess.run = fake_run
module.subprocess.check_output = fake_pdfinfo
results = module.build(repo, outdir)
payload = {
    "encoding": locale.getpreferredencoding(False),
    "results": [[path.name, pages, outlines] for path, pages, outlines in results],
}
result_path.write_text(json.dumps(payload), encoding="ascii")
""",
        encoding=UTF8,
    )
    env = os.environ.copy()
    env.update({
        "LC_ALL": "C",
        "PYTHONCOERCECLOCALE": "0",
        "PYTHONUTF8": "0",
    })

    completed = subprocess.run(
        [sys.executable, str(helper), str(BUILDER_PATH), str(repo),
         str(outdir), str(result_path)],
        capture_output=True,
        env=env,
        text=True,
        encoding=UTF8,
        timeout=30,
    )

    assert completed.returncode == 0, completed.stderr
    payload = json.loads(result_path.read_text(encoding="ascii"))
    assert payload["encoding"].upper() not in {"UTF-8", "UTF8"}
    assert payload["results"] == [
        [USER_PDF_NAME, 5, 1],
        [ADMIN_PDF_NAME, 5, 1],
    ]
    rendered = (repo / MANUALS_DIR / USER_PRINT_NAME).read_text(
        encoding=UTF8)
    assert "Unicode — “Manual” ☃" in rendered
    assert SNOWMAN_TEXT in rendered
