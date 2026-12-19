"""Search page layout and theme regressions (T67)."""

import json
import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import (
    TMCustomField, TMCustomFieldProject, TMProject, TMSearchFilter)
from tests.conftest import login


ADMIN = "admin"
ACTOR = "test"
STYLESHEET = Path("testorchestrator/static/css/app.css")
SEARCH_URL = "/tm/search"
GET_FORM_RE = re.compile(
    r'<form method="get" class="(?P<classes>[^"]+)"(?P<attrs>[^>]*)>'
    r'(?P<body>.*?)</form>', re.DOTALL)
CRITERIA_NAMES = (
    "q", "identifier", "version", "text", "status", "importance",
    "execution_type", "owner", "keyword", "keyword_mode", "requirement",
    "relation_type", "cf_field", "cf_value", "origin",
)
TEXT_VALUES = {
    "q": "checkout smoke",
    "identifier": "SUI-TC-0001",
    "version": "2",
    "text": "reset workflow",
    "owner": "jane",
    "keyword": "regression,smoke",
    "requirement": "SUI-REQ-0001",
    "cf_value": "ui",
    "origin": "SRC-TC-0042",
}
SELECT_VALUES = {
    "status": "approved",
    "importance": "high",
    "execution_type": "manual",
    "keyword_mode": "all",
    "relation_type": "depends_on",
}


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, ACTOR)
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


@pytest.fixture
def search_ui_scenario(client, app):
    with app.app_context():
        project = TMProject(code="SUI", name="Search UI", owner=ADMIN,
                            created_by=ADMIN)
        db.session.add(project)
        db.session.flush()
        field = TMCustomField(name="search_component", label="Component",
                              type="text", applies_to="case")
        db.session.add(field)
        db.session.flush()
        db.session.add(TMCustomFieldProject(
            field_id=field.id, project_id=project.id))
        db.session.commit()
        ids = {"project": project.id, "field": field.id}
    login(client, ADMIN)
    return ids


def _search_html(client, **query):
    page = client.get(SEARCH_URL, query_string=query or None)
    assert page.status_code == 200
    return page.get_data(as_text=True)


def _get_form(html):
    match = GET_FORM_RE.search(html)
    assert match, "search GET form missing"
    return match


def _rule(css, selector):
    match = re.search(
        rf"{re.escape(selector)}\s*\{{(?P<body>.*?)\}}", css, re.DOTALL)
    assert match, f"{selector} rule missing"
    return match.group("body")


def test_search_page_uses_wide_sectioned_grouped_criteria_panel(
        client, search_ui_scenario):
    html = _search_html(client)
    form = _get_form(html)
    classes = form.group("classes").split()
    body = form.group("body")

    assert 'class="content content-wide"' in html
    assert "sectioned-form" in classes
    assert "form-layout-wide" in classes
    assert "search-form" in classes
    assert "filter-bar" not in classes
    assert "form-grid" not in classes

    assert body.count('class="card form-section-card"') == 3
    for heading in (
            "Text and identifiers", "Case attributes",
            "Classification and associations"):
        assert heading in body
    assert body.index("Text and identifiers") < body.index(
        "Case attributes")
    assert body.index("Case attributes") < body.index(
        "Classification and associations")
    assert body.count("search-criteria-grid") == 3
    assert "filter-bar" not in body
    assert "field-grid" not in body


def test_search_form_keeps_every_filter_control_and_repopulates_criteria(
        client, search_ui_scenario):
    criteria = dict(TEXT_VALUES)
    criteria.update(SELECT_VALUES)
    criteria["cf_field"] = search_ui_scenario["field"]

    html = _search_html(client, **criteria)
    body = _get_form(html).group("body")

    for name in CRITERIA_NAMES:
        assert re.search(rf'\bname="{re.escape(name)}"', body), (
            f"{name} control missing from the GET form")
    for value in TEXT_VALUES.values():
        assert f'value="{value}"' in body
    for name, value in SELECT_VALUES.items():
        assert re.search(
            rf'<select[^>]*\bname="{re.escape(name)}"[^>]*>.*?'
            rf'<option value="{re.escape(value)}"[^>]*\sselected',
            body, re.DOTALL), f"{name} did not repopulate as {value}"
    assert re.search(
        rf'<option value="{re.escape(criteria["cf_field"])}"[^>]*\sselected',
        body, re.DOTALL)


def test_keyword_input_and_match_mode_are_one_accessible_control_pair(
        client, search_ui_scenario):
    html = _search_html(client)
    body = _get_form(html).group("body")
    pair = re.search(
        r'<div class="search-control-pair">(?P<body>.*?)</div>', body,
        re.DOTALL)

    assert pair, "keyword input/mode pairing wrapper missing"
    pair_body = pair.group("body")
    assert pair_body.index('id="keyword"') < pair_body.index(
        'id="keyword_mode"')
    assert 'type="text"' in pair_body
    assert 'aria-label="Keyword matching"' in pair_body
    assert re.search(
        r'id="keyword"[^>]*aria-describedby="keyword-help"', pair_body)
    assert '<small class="hint" id="keyword-help">' in body
    assert "Comma-separated keywords" in body
    assert pair.end() < body.index('<small class="hint" id="keyword-help"')


def test_saved_filters_panel_uses_full_width_rows_and_a_real_empty_state(
        client, search_ui_scenario):
    html = _search_html(client, q="nothing matches")

    assert '<section class="card search-saved-panel"' in html
    assert 'aria-labelledby="saved-filters-heading"' in html
    assert '<ul class="saved-filter-list">' not in html
    assert '<div class="search-empty-state">' in html
    assert '<p class="empty-title">No saved filters yet</p>' in html
    assert "Run a search, then save its criteria" in html
    assert "No saved search filters are visible yet." not in html

    save_form = re.search(
        r'<form method="post" action="/tm/search/filters" '
        r'class="(?P<classes>[^"]+)"(?P<body>.*?)</form>', html, re.DOTALL)
    assert save_form, "save-current-criteria form missing"
    assert "search-save-form" in save_form.group("classes").split()
    assert "filter-bar" not in save_form.group("classes").split()
    for name in ("name", "scope", "project_id"):
        assert f'name="{name}"' in save_form.group("body")


def test_saved_filters_render_as_wide_metadata_rows(client, app,
                                                   search_ui_scenario):
    with app.app_context():
        user = User.query.filter_by(username=ADMIN).one()
        personal = TMSearchFilter(
            name="Personal approved", user_id=user.id, created_by=ADMIN,
            criteria_json=json.dumps({"status": "approved"}))
        shared = TMSearchFilter(
            name="Shared regression", user_id=user.id, created_by=ADMIN,
            project_id=search_ui_scenario["project"], shared=True,
            criteria_json=json.dumps({"keyword": "regression"}))
        db.session.add_all((personal, shared))
        db.session.commit()

    html = _search_html(client)

    assert '<ul class="saved-filter-list">' in html
    assert html.count('class="saved-filter-row"') == 2
    assert 'class="saved-filter-main"' in html
    assert 'class="saved-filter-meta"' in html
    assert "Personal approved" in html
    assert "Shared regression" in html
    assert "shared · SUI" in html
    assert "personal" in html
    assert re.search(
        r'<form method="post" action="/tm/search/filters" '
        r'class="saved-filter-delete">', html)


def test_search_layout_css_is_deliberate_responsive_and_token_based():
    css = STYLESHEET.read_text(encoding="utf-8")

    grid = _rule(css, ".search-criteria-grid")
    assert "grid-template-columns: repeat(4, minmax(0, 1fr))" in grid
    assert "gap: var(--space-3) var(--space-4)" in grid
    assert "align-items: start" in grid
    assert re.search(
        r"@media \(max-width: 80rem\).*?\.search-criteria-grid\s*\{[^}]*"
        r"repeat\(3, minmax\(0, 1fr\)\)", css, re.DOTALL)
    assert re.search(
        r"@media \(max-width: 60rem\).*?\.search-criteria-grid\s*\{[^}]*"
        r"repeat\(2, minmax\(0, 1fr\)\)", css, re.DOTALL)
    assert re.search(
        r"@media \(max-width: 44rem\).*?\.search-criteria-grid\s*\{[^}]*"
        r"grid-template-columns:\s*1fr", css, re.DOTALL)

    pair = _rule(css, ".search-control-pair")
    assert "display: grid" in pair
    assert "grid-template-columns: minmax(0, 1fr) minmax(7rem, max-content)" in pair
    assert "align-items: stretch" in pair

    rows = _rule(css, ".saved-filter-row")
    assert "display: grid" in rows
    assert "grid-template-columns: minmax(0, 1fr) auto" in rows
    assert "background: var(--bg)" in rows
    assert "border: 1px solid var(--border)" in rows

    empty = _rule(css, ".search-empty-state")
    assert "background: var(--bg)" in empty
    assert "border: 1px dashed var(--border)" in empty
    assert "color: var(--muted)" in empty

    search_start = css.index("/* Search page layout")
    search_css = css[search_start:]
    next_component = search_css.find("/*", 10)
    if next_component != -1:
        search_css = search_css[:next_component]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", search_css)


def _hex_luminance(value):
    channels = [int(value[index:index + 2], 16) / 255
                for index in (1, 3, 5)]

    def linear(channel):
        if channel <= 0.04045:
            return channel / 12.92
        return ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = [linear(channel) for channel in channels]
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast_ratio(first, second):
    lighter, darker = sorted(
        (_hex_luminance(first), _hex_luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _explicit_theme_tokens(css, theme):
    pattern = re.compile(
        rf'html\[data-theme="{theme}"\]\s*\{{(?P<body>.*?)\}}', re.DOTALL)
    for match in pattern.finditer(css):
        if "--panel" in match.group("body"):
            return match.group("body")
    raise AssertionError(f"core tokens missing for explicit {theme} theme")


def _token(block, name):
    match = re.search(
        rf"--{re.escape(name)}:\s*(#[0-9A-Fa-f]{{6}})\s*;", block)
    assert match, f"token --{name} missing"
    return match.group(1)


def test_search_components_use_readable_tokens_in_light_and_dark_themes():
    css = STYLESHEET.read_text(encoding="utf-8")
    for selector in (".search-control-pair", ".saved-filter-row",
                     ".search-empty-state", ".search-save-form"):
        body = _rule(css, selector)
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", body), (
            f"{selector} hard-codes a theme colour")

    for theme in ("light", "dark"):
        block = _explicit_theme_tokens(css, theme)
        panel = _token(block, "panel")
        text = _token(block, "text")
        muted = _token(block, "muted")
        border = _token(block, "border")
        assert _contrast_ratio(text, panel) >= 4.5, (
            f"{theme} search text contrast is too low")
        assert _contrast_ratio(muted, panel) >= 4.5, (
            f"{theme} search help text contrast is too low")
        assert _contrast_ratio(border, panel) >= 1.2, (
            f"{theme} search control border disappears")
