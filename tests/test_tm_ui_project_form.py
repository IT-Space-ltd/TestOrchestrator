"""Project create/edit form layout and round-trip regressions (T73)."""

import re
from datetime import date
from pathlib import Path

import pytest
from werkzeug.datastructures import MultiDict

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.issue_models import TMIssueTrackerConnection
from testorchestrator.tm.models import (PROJECT_OPTIONS, TMProject,
                                        TMVisibility)
from testorchestrator.tm.signatures import SIGNATURE_OPTION_KEYS
from tests.conftest import login


ADMIN = "admin"
EXPECTED_SECTIONS = [
    "Identity", "Description", "Scheduling", "Integration", "Project options",
]


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


@pytest.fixture
def project_form_scenario(client, app):
    with app.app_context():
        project = TMProject(
            code="PRFU", name="Project form UI", owner=ADMIN,
            created_by=ADMIN, description="Existing **project** notes",
            visibility=TMVisibility.PRIVATE,
            start_date=date(2026, 1, 5), end_date=date(2026, 2, 27))
        connection = TMIssueTrackerConnection(
            name="Very descriptive customer-facing tracker connection",
            tracker_type="rest", base_url="https://tracker.example",
            issue_url_template="/browse/{issue_id}",
            lookup_url_template="/rest/api/2/issue/{issue_id}",
            create_url_template="/rest/api/2/issue",
            field_mapping_json="{}", created_by=ADMIN)
        db.session.add_all((project, connection))
        db.session.flush()
        project.issue_tracker_connection_id = connection.id
        db.session.commit()
        ids = {"project": project.id, "connection": connection.id}
    login(client, ADMIN)
    return ids


def _post_form(page):
    html = page.get_data(as_text=True)
    match = re.search(
        r'<form method="post" class="(?P<classes>[^"]+)">(?P<body>.*?)</form>',
        html, re.DOTALL)
    assert match, "project form missing from rendered page"
    return html, match.group("classes").split(), match.group("body")


def _sections(form_html):
    sections = {}
    order = []
    for match in re.finditer(
            r'<section\b(?P<attrs>[^>]*)>(?P<body>.*?)</section>',
            form_html, re.DOTALL):
        heading = re.search(r'<h2[^>]*>(?P<label>[^<]+)</h2>',
                            match.group("body"))
        assert heading, "project form section is missing its visible heading"
        label = heading.group("label").strip()
        sections[label] = match.group("body")
        order.append(label)
    return order, sections


def _project_payload(connection_id="", enabled_options=(), tester_only=False,
                     **scalar_overrides):
    scalars = {
        "name": "Regression project",
        "code": "REGR",
        "description": "Round-trip **Markdown** description",
        "visibility": "internal",
        "issue_tracker_connection_id": connection_id,
        "start_date": "2026-03-02",
        "end_date": "2026-04-30",
    }
    scalars.update(scalar_overrides)
    entries = list(scalars.items())
    enabled = set(enabled_options)
    for key, _label in PROJECT_OPTIONS:
        field = f"optform_{key}"
        entries.append((field, "0"))
        if key in enabled:
            entries.append((field, "1"))
    entries.append(("optform_tester_assigned", "0"))
    if tester_only:
        entries.append(("optform_tester_assigned", "1"))
    return MultiDict(entries)


def test_new_project_form_uses_wide_sectioned_logical_groups(client):
    login(client, ADMIN)
    page = client.get("/tm/projects/new")
    assert page.status_code == 200
    html, classes, form_html = _post_form(page)

    assert 'class="content content-wide"' in html
    assert "sectioned-form" in classes
    assert "form-layout-wide" in classes
    assert "project-form" in classes
    assert "form-grid" not in classes
    assert "field-grid" not in classes

    order, sections = _sections(form_html)
    assert order == EXPECTED_SECTIONS

    identity = sections["Identity"]
    assert identity.index('id="name"') < identity.index('id="code"')
    assert identity.index('id="code"') < identity.index('id="visibility"')
    visibility_wrapper = re.search(
        r'<div class="(?P<classes>[^"]*)">\s*<label for="visibility"',
        identity)
    assert visibility_wrapper, "visibility wrapper missing"
    assert "project-visibility-field" in visibility_wrapper.group(
        "classes").split()
    assert "Private — members only" in identity
    assert "Internal — read-only for all Arktos Drumlin users" in identity

    description = sections["Description"]
    wrapper = re.search(
        r'<div class="(?P<classes>[^"]*project-description-field[^"]*)">',
        description)
    assert wrapper, "full-width description wrapper missing"
    wrapper_classes = wrapper.group("classes").split()
    assert "form-span-2" in wrapper_classes
    assert "data-markdown-editor" in description
    assert 'rows="6"' in description

    scheduling = sections["Scheduling"]
    assert scheduling.index('id="start_date"') < scheduling.index(
        'id="end_date"')

    integration = sections["Integration"]
    assert 'id="issue_tracker_connection_id"' in integration
    integration_wrapper = re.search(
        r'<div class="(?P<classes>[^"]*)">\s*<label for='
        r'"issue_tracker_connection_id"', integration)
    assert integration_wrapper, "integration select wrapper missing"
    assert "form-span-2" in integration_wrapper.group("classes").split()
    assert "Optional. Used when the Issue tracker project option is on." in integration

    options = sections["Project options"]
    assert "checkbox-grid" in options
    visible_project_options = len(PROJECT_OPTIONS) - len(SIGNATURE_OPTION_KEYS)
    assert options.count('type="checkbox"') == visible_project_options + 1
    assert "Testers see only executions assigned to them" in options
    assert form_html.index("Project options") < form_html.index(
        'class="form-actions"')


def test_edit_project_form_shares_layout_and_populates_every_field(
        client, project_form_scenario):
    page = client.get(
        f"/tm/projects/{project_form_scenario['project']}/edit")
    assert page.status_code == 200
    html, classes, form_html = _post_form(page)
    assert 'class="content content-wide"' in html
    assert "sectioned-form" in classes
    assert "form-layout-wide" in classes

    order, sections = _sections(form_html)
    assert order == EXPECTED_SECTIONS
    assert 'value="Project form UI"' in sections["Identity"]
    assert 'value="PRFU"' in sections["Identity"]
    assert "Existing **project** notes" in sections["Description"]
    assert 'value="2026-01-05"' in sections["Scheduling"]
    assert 'value="2026-02-27"' in sections["Scheduling"]
    integration = sections["Integration"]
    assert "Very descriptive customer-facing tracker connection" in integration
    assert re.search(
        r'<option value="' + re.escape(project_form_scenario["connection"])
        + r'"[^>]* selected', integration)


def test_create_project_applies_all_visible_form_fields(
        client, app, project_form_scenario):
    page = client.get("/tm/projects/new")
    assert page.status_code == 200
    enabled = {"opt_requirements", "opt_platforms", "opt_issue_tracker"}
    response = client.post(
        "/tm/projects/new",
        data=_project_payload(
            connection_id=project_form_scenario["connection"],
            enabled_options=enabled,
            tester_only=True),
        follow_redirects=False)
    assert response.status_code == 302

    with app.app_context():
        project = TMProject.query.filter_by(code="REGR").one()
        assert project.name == "Regression project"
        assert project.description == "Round-trip **Markdown** description"
        assert project.visibility == TMVisibility.INTERNAL
        assert project.issue_tracker_connection_id == \
            project_form_scenario["connection"]
        assert project.start_date.isoformat() == "2026-03-02"
        assert project.end_date.isoformat() == "2026-04-30"
        assert project.opt_tester_assigned_only is True
        for key, _label in PROJECT_OPTIONS:
            assert getattr(project, key) == (key in enabled), key


def test_edit_project_round_trip_preserves_all_visible_form_fields(
        client, app, project_form_scenario):
    enabled = {"opt_requirements", "opt_custom_fields", "opt_auto_baselines"}
    response = client.post(
        f"/tm/projects/{project_form_scenario['project']}/edit",
        data=_project_payload(
            connection_id=project_form_scenario["connection"],
            enabled_options=enabled,
            tester_only=True,
            name="Edited regression project",
            description="Edited **round-trip** notes"),
        follow_redirects=False)
    assert response.status_code == 302

    with app.app_context():
        project = db.session.get(TMProject, project_form_scenario["project"])
        assert project.name == "Edited regression project"
        assert project.code == "REGR"
        assert project.description == "Edited **round-trip** notes"
        assert project.visibility == TMVisibility.INTERNAL
        assert project.issue_tracker_connection_id == \
            project_form_scenario["connection"]
        assert project.start_date.isoformat() == "2026-03-02"
        assert project.end_date.isoformat() == "2026-04-30"
        assert project.opt_tester_assigned_only is True
        for key, _label in PROJECT_OPTIONS:
            assert getattr(project, key) == (key in enabled), key


def test_validation_errors_render_inside_sectioned_layout_and_preserve_input(
        client):
    login(client, ADMIN)
    response = client.post(
        "/tm/projects/new",
        data=_project_payload(code="x", name="A" * 260),
        follow_redirects=False)
    assert response.status_code == 400
    html, classes, form_html = _post_form(response)
    assert "sectioned-form" in classes

    order, sections = _sections(form_html)
    assert order == EXPECTED_SECTIONS
    assert "form-error-summary" in form_html
    assert "The project could not be saved" in form_html
    assert "Short code does not match the configured format" in form_html
    assert "Name must be at most 255 characters." in form_html
    assert "error-text" in sections["Identity"]
    assert 'class="invalid"' in sections["Identity"]
    assert 'aria-invalid="true"' in sections["Identity"]
    assert 'value="' + "A" * 260 + '"' in sections["Identity"]
    assert 'value="x"' in sections["Identity"]
    assert 'value="2026-03-02"' in sections["Scheduling"]
    assert 'value="2026-04-30"' in sections["Scheduling"]


def test_edit_validation_errors_use_same_layout_and_keep_submitted_input(
        client, project_form_scenario):
    response = client.post(
        f"/tm/projects/{project_form_scenario['project']}/edit",
        data=_project_payload(
            connection_id=project_form_scenario["connection"],
            enabled_options={"opt_platforms"},
            tester_only=True,
            name="Edited but invalid",
            code="PRFU",
            end_date="not-a-date"),
        follow_redirects=False)
    assert response.status_code == 400
    _html, classes, form_html = _post_form(response)
    assert "sectioned-form" in classes

    order, sections = _sections(form_html)
    assert order == EXPECTED_SECTIONS
    assert "The project could not be saved" in form_html
    assert "End date must be YYYY-MM-DD." in sections["Scheduling"]
    assert "error-text" in sections["Scheduling"]
    assert 'class="invalid"' in sections["Scheduling"]
    assert 'aria-invalid="true"' in sections["Scheduling"]
    assert 'value="Edited but invalid"' in sections["Identity"]
    assert 'value="not-a-date"' in sections["Scheduling"]
    assert re.search(
        r'<option value="' + re.escape(project_form_scenario["connection"])
        + r'"[^>]* selected', sections["Integration"])
    assert 'id="opt_platforms"' in sections["Project options"]
    platform_control = re.search(
        r'<input type="checkbox" id="opt_platforms"[^>]*>',
        sections["Project options"])
    assert platform_control
    assert " checked" in platform_control.group(0)
    tester_control = re.search(
        r'<input type="checkbox" id="opt-tester-assigned"[^>]*>',
        sections["Project options"])
    assert tester_control
    assert " checked" in tester_control.group(0)


def test_project_lifecycle_administration_actions_remain_structured_cards(
        client, project_form_scenario):
    page = client.get(
        f"/tm/projects/{project_form_scenario['project']}/settings")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    administration = html[html.index(
        'id="project-settings-administration-heading"'):]

    assert "form-grid" not in administration
    assert "field-grid" not in administration
    forms = list(re.finditer(
        r'<form method="post"(?P<attrs>[^>]*)>', administration))
    assert len(forms) == 3
    for match in forms:
        class_match = re.search(r'class="(?P<classes>[^"]+)"',
                                match.group("attrs"))
        assert class_match, "lifecycle action form has no card classes"
        classes = class_match.group("classes").split()
        assert "project-settings-tile" in classes
        assert "project-admin-action" in classes
    for action in ("Put on hold", "Close (read-only)", "Archive"):
        assert action in administration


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
        rf'html\[data-theme="{theme}"\]\s*\{{(?P<body>.*?)\}}',
        re.DOTALL)
    for match in pattern.finditer(css):
        if "--panel" in match.group("body"):
            return match.group("body")
    raise AssertionError(f"core tokens missing for explicit {theme} theme")


def _token(block, name):
    match = re.search(
        rf"--{re.escape(name)}:\s*(#[0-9A-Fa-f]{{6}})\s*;", block)
    assert match, f"token --{name} missing"
    return match.group(1)


def test_project_form_css_is_wide_responsive_token_based_and_editor_safe():
    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")

    assert re.search(r"\.content-wide\s*\{\s*max-width:\s*none", css)
    assert ".sectioned-form.form-layout-wide { max-width: none; }" in css
    description_match = re.search(
        r"\.project-description-field textarea\s*\{(?P<body>.*?)\}",
        css, re.DOTALL)
    assert description_match, "project description textarea rule missing"
    description = description_match.group("body")
    assert "min-height:" in description
    assert "resize: vertical" in description
    assert ".project-visibility-field { max-width: 44rem; }" in css
    assert ".rich-editor-shell" in css
    assert ".markdown-live-preview" not in css

    summary = re.search(
        r"\.form-error-summary\s*\{(?P<body>.*?)\}", css, re.DOTALL)
    assert summary, "shared form error summary rule missing"
    body = summary.group("body")
    assert "border: 1px solid var(--danger-text)" in body
    assert "background: var(--danger-bg)" in body
    assert "color: var(--danger-text)" in body
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", body)
    error_text = re.search(
        r"\.field \.error-text\s*\{(?P<body>.*?)\}", css, re.DOTALL)
    assert error_text
    assert "color: var(--danger-text)" in error_text.group("body")
    checkbox_label = re.search(
        r"\.project-form \.checkbox-field \.check\s*\{(?P<body>.*?)\}",
        css, re.DOTALL)
    assert checkbox_label, "project checkbox label layout rule missing"
    checkbox_body = checkbox_label.group("body")
    assert "display: flex" in checkbox_body
    assert "margin-bottom: 0" in checkbox_body

    light_theme = re.search(
        r'html\[data-theme="light"\]\s*\{(?P<body>.*?)\}', css,
        re.DOTALL)
    dark_theme = re.search(
        r'html\[data-theme="dark"\]\s*\{(?P<body>.*?)\}', css,
        re.DOTALL)
    assert light_theme
    assert dark_theme
    assert "--danger-text" in light_theme.group("body")
    assert "--danger-text" in dark_theme.group("body")
    for theme in ("light", "dark"):
        tokens = _explicit_theme_tokens(css, theme)
        ratio = _contrast_ratio(
            _token(tokens, "danger-text"), _token(tokens, "danger-bg"))
        assert ratio >= 4.5, (
            f"{theme} project form error contrast is {ratio:.2f}:1")

    assert re.search(
        r"@media \(max-width: 44rem\).*?\.form-section-grid\s*\{[^}]*"
        r"grid-template-columns:\s*1fr", css, re.DOTALL)
