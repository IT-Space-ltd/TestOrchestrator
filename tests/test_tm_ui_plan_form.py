"""D20/UIX-14 regression contracts for the test-plan form layout."""

import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import TMPlan, TMPlatform, TMProject
from tests.conftest import login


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
def plan_form_scenario(client, app):
    with app.app_context():
        project = TMProject(code="PLFM", name="Plan form UI", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        active = TMPlatform(project_id=project.id, name="Chromium/Linux")
        inactive = TMPlatform(project_id=project.id, name="Legacy IE",
                              active=False)
        db.session.add_all((active, inactive))
        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Existing regression",
                      description="Existing **markdown** description",
                      planned_start="2026-01-05",
                      planned_end="2026-01-30",
                      owner="admin",
                      created_by="admin")
        db.session.add(plan)
        db.session.commit()
        ids = {"project": project.id, "plan": plan.id,
               "active_platform": active.id,
               "inactive_platform": inactive.id}
    login(client, "admin")
    return ids


def _post_form(page):
    text = page.get_data(as_text=True)
    match = re.search(
        r'<form method="post" class="(?P<classes>[^"]+)">(?P<body>.*?)</form>',
        text, re.DOTALL)
    assert match, "plan form missing from rendered page"
    return match.group("classes").split(), match.group("body")


def _sections(form_html):
    sections = {}
    order = []
    for match in re.finditer(
            r'<section\b(?P<attrs>[^>]*)>(?P<body>.*?)</section>',
            form_html, re.DOTALL):
        heading = re.search(r'<h2[^>]*>(?P<label>[^<]+)</h2>',
                            match.group("body"))
        assert heading, "form section is missing its visible heading"
        label = heading.group("label").strip()
        sections[label] = match.group("body")
        order.append(label)
    return order, sections


def test_new_plan_form_uses_sectioned_design_system_groups(
        client, plan_form_scenario):
    page = client.get(
        f"/tm/projects/{plan_form_scenario['project']}/plans/new")
    assert page.status_code == 200
    assert 'class="content content-wide"' in page.get_data(as_text=True)
    classes, form_html = _post_form(page)

    assert "sectioned-form" in classes
    assert "form-layout-wide" in classes
    assert "form-grid" not in classes
    assert "form-wide" not in classes

    order, sections = _sections(form_html)
    assert order == ["Identity", "Schedule", "Options", "Platforms"]

    identity = sections["Identity"]
    assert identity.index('id="name"') < identity.index('id="owner"')
    assert identity.index('id="owner"') < identity.index('id="description"')
    description = re.search(
        r'<div class="(?P<classes>[^"]*plan-description-field[^"]*)">'
        r'(?P<body>.*?)</div>\s*</div>',
        identity, re.DOTALL)
    assert description, "description field wrapper missing"
    assert "form-span-2" in description.group("classes").split()
    description_body = description.group("body")
    assert 'rows="5"' in description_body
    assert "data-markdown-editor" in description_body
    assert 'data-template-target="plan_description"' in description_body
    assert "editor toolbar" in description_body
    assert "plain Markdown text area" in description_body

    schedule = sections["Schedule"]
    assert schedule.index('id="planned_start"') < schedule.index(
        'id="planned_end"')

    options = sections["Options"]
    assert 'name="auto_adopt_newer_versions"' in options
    assert "closed builds and recorded results stay unchanged" in options

    platforms = sections["Platforms"]
    assert "platform-choice-grid" in platforms
    assert "Chromium/Linux" in platforms
    assert "Legacy IE" not in platforms

    assert form_html.index("Platforms") < form_html.index(
        'class="form-actions"')


def test_edit_plan_form_shares_sectioned_layout_and_platform_choices(
        client, plan_form_scenario):
    page = client.get(
        f"/tm/projects/{plan_form_scenario['project']}"
        f"/plans/{plan_form_scenario['plan']}/edit")
    assert page.status_code == 200
    assert 'class="content content-wide"' in page.get_data(as_text=True)
    classes, form_html = _post_form(page)
    assert "sectioned-form" in classes
    assert "form-layout-wide" in classes

    order, sections = _sections(form_html)
    assert order == ["Identity", "Schedule", "Options", "Platforms"]
    assert 'value="Existing regression"' in sections["Identity"]
    assert "Existing **markdown** description" in sections["Identity"]
    assert 'value="2026-01-05"' in sections["Schedule"]
    assert 'value="2026-01-30"' in sections["Schedule"]
    assert 'value="admin"' in sections["Identity"]
    platforms = sections["Platforms"]
    assert "Chromium/Linux" in platforms
    assert "Legacy IE" in platforms
    assert "Save" in form_html


def test_sectioned_plan_form_css_is_two_column_responsive_and_token_based():
    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")

    form_match = re.search(r"\.sectioned-form\s*\{(?P<body>.*?)\}", css,
                           re.DOTALL)
    assert form_match, "sectioned-form component missing"
    assert "max-width: 56rem" in form_match.group("body")

    grid_match = re.search(r"\.form-section-grid\s*\{(?P<body>.*?)\}", css,
                           re.DOTALL)
    assert grid_match, "form-section-grid component missing"
    grid = grid_match.group("body")
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in grid
    assert "align-items: start" in grid

    assert re.search(r"\.form-span-2\s*\{[^}]*grid-column:\s*1 / -1", css,
                     re.DOTALL)
    assert re.search(
        r"@media \(max-width: 44rem\).*?\.form-section-grid\s*\{[^}]*"
        r"grid-template-columns:\s*1fr", css, re.DOTALL)

    actions_match = re.search(
        r"\.sectioned-form > \.form-actions\s*\{(?P<body>.*?)\}", css,
        re.DOTALL)
    assert actions_match, "sticky sectioned-form action row missing"
    actions = actions_match.group("body")
    assert "position: sticky" in actions
    assert "bottom: 0" in actions
    assert "background: var(--panel)" in actions
    assert "border: 1px solid var(--border)" in actions

    assert re.search(
        r"\.plan-description-field textarea\s*\{[^}]*resize:\s*vertical",
        css, re.DOTALL)
    assert ".rich-editor-shell" in css
    assert ".markdown-live-preview" not in css
    assert "platform-choice-grid" in css
