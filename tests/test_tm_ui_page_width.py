"""Structural regression contracts for workspace page-width consistency."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = ROOT / "testorchestrator"
TM_TEMPLATE_DIR = PACKAGE_DIR / "tm" / "templates" / "tm"
PORTAL_TEMPLATE_DIR = PACKAGE_DIR / "templates" / "portal"
STYLESHEET = PACKAGE_DIR / "static" / "css" / "app.css"
CONTENT_WIDE = "content-wide"

EXTENDS_RE = re.compile(r"\{%\s*extends\s+[\"']([^\"']+)[\"']\s*%\}")
CONTENT_CLASS_RE = re.compile(
    r"\{%\s*block\s+content_class\s*%\}(.*?)\{%\s*endblock\s*%\}",
    re.DOTALL)

# Deliberate narrow exceptions. These are small handoff/status screens, not
# object editors or data tables. Every other shell page in the TM workspace is
# a working data screen and must use the uncapped content-wide layout.
NARROW_TM_PAGES = {
    "copy_pull.html": "single-source-project handoff chooser",
    "generated_document_detail.html": "simple generation status/download panel",
}

# Representative agreed data-heavy pages from the width audit. The exhaustive
# scanner below is the invariant; this list pins the pages users explicitly
# complained about plus the main list/tree/detail/report/form families.
KEY_TM_DATA_PAGES = {
    "plans.html",
    "plan_detail.html",
    "plan_entries_add.html",
    "plan_form.html",
    "my_executions.html",
    "project_executions.html",
    "reports.html",
    "coverage.html",
    "workload.html",
    "spec_tree.html",
    "req_tree.html",
    "req_form.html",
    "req_spec_form.html",
    "case_form.html",
    "project_form.html",
    "inventory_form.html",
    "baseline_form.html",
    "version_compare.html",
    "watched_changes.html",
    "xml_mapping_profiles.html",
}

# Every automation-portal shell page is deliberately classified. Data-heavy
# list/table/detail/matrix/inventory pages and complex object editors use the
# uncapped width; only small confirmation or single-purpose handoff screens
# remain narrow.
PORTAL_WIDE_PAGES = {
    "author_edit.html",
    "collection_detail.html",
    "discovered_detail.html",
    "execution_detail.html",
    "executions.html",
    "framework_project.html",
    "import_preview.html",
    "partition_preview.html",
    "project_access.html",
    "project_ci.html",
    "project_dashboard.html",
    "project_detail.html",
    "projects.html",
    "reconciliation.html",
    "release_detail.html",
    "report_definition_edit.html",
    "reports.html",
    "suite_detail.html",
    "suite_edit.html",
    "suite_matrix.html",
}
PORTAL_NARROW_PAGES = {
    "fp_collect.html": "single approval/target chooser",
    "import_new.html": "small import handoff form",
    "import_summary.html": "import outcome confirmation",
    "release_sync.html": "publish confirmation",
}


def _text(path):
    return path.read_text(encoding="utf-8")


def _extends_template(path):
    match = EXTENDS_RE.search(_text(path))
    return match.group(1) if match else None


def _content_width(path, seen=None):
    """Resolve the nearest content_class override through TM template inheritance."""
    seen = set() if seen is None else seen
    if path in seen:
        raise AssertionError(f"cyclic template inheritance at {path}")
    seen.add(path)
    text = _text(path)
    override = CONTENT_CLASS_RE.search(text)
    if override:
        return " ".join(override.group(1).split())
    parent_name = _extends_template(path)
    if parent_name and parent_name.startswith("tm/"):
        parent = TM_TEMPLATE_DIR / parent_name.removeprefix("tm/")
        if parent.exists():
            return _content_width(parent, seen)
    return ""


def _tm_shell_pages():
    pages = []
    for path in sorted(TM_TEMPLATE_DIR.glob("*.html")):
        if path.name.startswith("_") or not _extends_template(path):
            continue
        pages.append(path)
    return pages


def test_tm_shell_pages_use_full_width_unless_deliberately_narrow():
    pages = _tm_shell_pages()
    assert len(pages) > 70, "TM shell-page inventory unexpectedly small"
    failures = []
    for path in pages:
        width = _content_width(path)
        if path.name in NARROW_TM_PAGES:
            if width:
                failures.append(
                    f"{path.name} is classified narrow but overrides width to {width!r}")
        elif width != CONTENT_WIDE:
            failures.append(
                f"{path.name} renders in the narrow/default or capped layout "
                f"(content_class={width or '(none)'!r})")
    assert not failures, "TM page-width audit failures:\n" + "\n".join(failures)


def test_key_tm_data_pages_and_object_forms_are_full_width():
    missing = []
    for name in sorted(KEY_TM_DATA_PAGES):
        path = TM_TEMPLATE_DIR / name
        assert path.exists(), f"expected audited TM page missing: {name}"
        if _content_width(path) != CONTENT_WIDE:
            missing.append(name)
    assert not missing, (
        "key TM data/form pages lost the full-width layout: " + ", ".join(missing))


def test_tm_object_form_layouts_do_not_reimpose_a_narrow_measure():
    wide_sectioned = {
        "case_form.html",
        "inventory_form.html",
        "issue_tracker_mapping.html",
        "plan_form.html",
        "project_form.html",
        "req_form.html",
        "req_spec_form.html",
    }
    failures = []
    for name in sorted(wide_sectioned):
        text = _text(TM_TEMPLATE_DIR / name)
        if "sectioned-form form-layout-wide" not in text:
            failures.append(f"{name} keeps sectioned-form capped at 56rem")
    baseline = _text(TM_TEMPLATE_DIR / "baseline_form.html")
    if 'class="form-grid"' not in baseline:
        failures.append("baseline_form.html no longer uses the responsive form grid")
    plan_detail = _text(TM_TEMPLATE_DIR / "plan_detail.html")
    if "form-medium" in plan_detail:
        failures.append("plan_detail.html re-caps an embedded object editor")
    assert not failures, "\n".join(failures)


def _portal_shell_pages():
    return [path for path in sorted(PORTAL_TEMPLATE_DIR.glob("*.html"))
            if _extends_template(path) == "base.html"]


def test_orchestration_shell_pages_are_deliberately_width_classified():
    pages = _portal_shell_pages()
    names = {path.name for path in pages}
    classified = PORTAL_WIDE_PAGES | set(PORTAL_NARROW_PAGES)
    assert names == classified, (
        "automation-portal width inventory drifted; classify every shell page: "
        f"unclassified={sorted(names - classified)}, stale={sorted(classified - names)}")

    failures = []
    for path in pages:
        width = _content_width(path)
        if path.name in PORTAL_WIDE_PAGES and width != CONTENT_WIDE:
            failures.append(
                f"{path.name} is data-heavy but has content_class={width or '(none)'!r}")
        if path.name in PORTAL_NARROW_PAGES and width:
            failures.append(
                f"{path.name} is deliberately narrow but overrides width to {width!r}")
    assert not failures, "Orchestration page-width audit failures:\n" + "\n".join(failures)


def test_narrow_pages_are_not_hidden_data_tables_or_lists():
    narrow_templates = [
        TM_TEMPLATE_DIR / name for name in NARROW_TM_PAGES]
    narrow_templates.extend(
        PORTAL_TEMPLATE_DIR / name for name in PORTAL_NARROW_PAGES)
    violations = []
    for path in narrow_templates:
        template = _text(path)
        if "<table" in template:
            violations.append(f"{path.name} contains a data table")
        if "data-table" in template or "audit-table" in template:
            violations.append(f"{path.name} uses a data-table component")
    assert not violations, (
        "narrow page classification is only for small handoff/status screens: "
        + "; ".join(violations))


def test_width_css_and_table_components_actually_expand():
    css = STYLESHEET.read_text(encoding="utf-8")
    base_position = css.index(".content { flex: 1; padding: 2rem; max-width: 60rem; }")
    wide_position = css.index(".content-wide{max-width:none}")
    assert wide_position > base_position
    assert ".data-table { border-collapse: collapse; width: 100%; }" in css
    assert re.search(r"\.audit-table\s*\{[^}]*width:\s*100%", css, re.DOTALL)
    assert ".sectioned-form.form-layout-wide { max-width: none; }" in css


def test_generation_options_use_the_wide_page_as_columns_not_a_stretched_stack():
    template = _text(TM_TEMPLATE_DIR / "spec_document_form.html")
    assert 'class="dash-2col document-options-grid"' in template
    assert template.index("<h2>Content</h2>") < template.index("<h2>Suites</h2>")
    output_section = template.index(
        "</div>\n  <section>\n    <h2>Output format</h2>")
    assert output_section > template.index("<h2>Suites</h2>")
    css = STYLESHEET.read_text(encoding="utf-8")
    assert ".document-options-grid" in css
    assert "align-items: start" in css
