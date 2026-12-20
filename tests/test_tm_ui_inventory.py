"""Inventory page layout, detail and theme regressions (T71)."""

import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.exec_models import TMExecution
from testorchestrator.tm.models import (
    TMBuild, TMInventoryItem, TMPlan, TMProject, TMProjectMember, TMTestCase)
from tests.conftest import login


ADMIN = "admin"
STYLESHEET = Path("testorchestrator/static/css/app.css")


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
def project(client, app):
    with app.app_context():
        project = TMProject(code="IUI", name="Inventory UI", owner=ADMIN,
                            created_by=ADMIN, opt_inventory=True)
        db.session.add(project)
        db.session.commit()
        project_id = project.id
    login(client, ADMIN)
    return project_id


def _create_item(client, project_id, name="Alpha rig", **extra):
    data = {"action": "create", "name": name, "address": "rack-1",
            "purpose": "nightly regression", "hardware": "x86_64, 16 GB",
            "notes": "primary environment"}
    data.update(extra)
    return client.post(f"/tm/projects/{project_id}/inventory", data=data,
                       follow_redirects=True)


def _inventory_html(client, project_id, suffix=""):
    page = client.get(f"/tm/projects/{project_id}/inventory{suffix}")
    assert page.status_code == 200
    return page.get_data(as_text=True)


def _rule(css, selector):
    match = re.search(
        rf"{re.escape(selector)}\s*\{{(?P<body>.*?)\}}", css, re.DOTALL)
    assert match, f"{selector} rule missing"
    return match.group("body")


def test_inventory_list_uses_modern_table_without_crammed_inline_editors(
        client, app, project):
    long_notes = "line one\n" + ("environment detail " * 20) + "UNIQUE_TAIL"
    owner_id = None
    with app.app_context():
        owner_id = User.query.filter_by(username="tester").one().id
    _create_item(client, project, notes=long_notes,
                 owner_user_id=str(owner_id))
    _create_item(client, project, name="Inactive rig", active="")
    with app.app_context():
        inactive = TMInventoryItem.query.filter_by(name="Inactive rig").one()
        inactive.active = False
        db.session.commit()

    html = _inventory_html(client, project)

    assert 'class="content content-wide"' in html
    assert 'class="inventory-page"' in html
    assert 'class="card inventory-list-card"' in html
    assert 'class="inventory-table-wrap"' in html
    assert 'class="data-table inventory-table"' in html
    assert f'href="/tm/projects/{project}/inventory/new"' in html
    assert "inline-details" not in html
    assert 'name="action" value="edit"' not in html
    assert 'id="inv-name"' not in html

    for field in ("name", "address", "purpose", "hardware", "owner", "state"):
        assert f"sort={field}" in html
    assert 'class="badge success">active</span>' in html
    assert 'class="badge warning">inactive</span>' in html
    assert "UNIQUE_TAIL" not in html
    assert "Notes" in html
    assert 'class="inventory-notes-preview"' in html

    with app.app_context():
        item = TMInventoryItem.query.filter_by(name="Alpha rig").one()
        detail_url = f"/tm/projects/{project}/inventory/{item.id}"
    assert f'href="{detail_url}"' in html


def test_inventory_empty_state_is_a_design_system_panel(client, project):
    html = _inventory_html(client, project)

    assert 'class="inventory-empty-state"' in html
    assert '<p class="empty-title">No inventory items yet</p>' in html
    assert "Create the first inventory item" in html
    assert "No inventory items defined." not in html
    assert '<table class="data-table inventory-table">' not in html


def test_create_and_edit_use_dedicated_sectioned_forms(client, app, project):
    new_page = client.get(f"/tm/projects/{project}/inventory/new")
    assert new_page.status_code == 200
    html = new_page.get_data(as_text=True)
    assert '<form method="post" class="sectioned-form form-layout-wide inventory-form">' in html
    assert html.count('class="card form-section-card"') == 3
    assert "Identity and connectivity" in html
    assert "Ownership" in html
    assert "Notes" in html
    assert 'class="field form-span-2 inventory-notes-field"' in html
    assert 'maxlength="2000"' in html
    assert 'rows="10"' in html
    assert "Line breaks are preserved" in html

    invalid = client.post(f"/tm/projects/{project}/inventory/new", data={
        "name": "", "address": "kept-location", "notes": "x" * 2001})
    assert invalid.status_code == 400
    invalid_html = invalid.get_data(as_text=True)
    assert "Name is required." in invalid_html
    assert "Notes must be at most 2,000 characters." in invalid_html
    assert 'value="kept-location"' in invalid_html

    response = client.post(f"/tm/projects/{project}/inventory/new", data={
        "name": "Dedicated form rig", "address": "lab-7",
        "purpose": "compatibility", "hardware": "ARM64",
        "notes": "first line\nsecond line"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        item = TMInventoryItem.query.filter_by(
            name="Dedicated form rig").one()
        edit_url = f"/tm/projects/{project}/inventory/{item.id}/edit"

    edit_page = client.get(edit_url)
    assert edit_page.status_code == 200
    edit_html = edit_page.get_data(as_text=True)
    assert '<form method="post" class="sectioned-form form-layout-wide inventory-form">' in edit_html
    assert 'value="Dedicated form rig"' in edit_html
    assert "first line\nsecond line" in edit_html

    response = client.post(edit_url, data={
        "name": "Dedicated form rig", "address": "lab-8",
        "purpose": "compatibility", "hardware": "ARM64",
        "notes": "updated notes"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        item = TMInventoryItem.query.filter_by(
            name="Dedicated form rig").one()
        assert item.address == "lab-8"
        assert item.notes == "updated notes"


@pytest.fixture
def execution_scenario(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Inventory execution", "importance": "high",
        "execution_type": "manual"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/new",
                data={"name": "Inventory plan"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project).one()
        case = TMTestCase.query.filter_by(project_id=project).one()
        ids = {"project": project, "plan": plan.id, "case": case.id}
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{ids['plan']}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def test_detail_shows_full_multiline_notes_and_execution_history(
        client, app, project, execution_scenario):
    long_tail = "END_OF_TWO_THOUSAND_CHARACTER_NOTE"
    notes = "first line\nsecond line\n" + ("hardware detail " * 80) + long_tail
    assert len(notes) <= 2000
    _create_item(client, project, name="History rig", notes=notes)
    with app.app_context():
        item = TMInventoryItem.query.filter_by(name="History rig").one()
        item_id = item.id

    client.post(
        f"/tm/projects/{project}/plans/{execution_scenario['plan']}"
        f"/execute/{execution_scenario['case']}/record",
        data={"build_id": execution_scenario["build"], "status": "passed",
              "notes": "run", "inventory_item_id": item_id},
        follow_redirects=True)

    detail = client.get(f"/tm/projects/{project}/inventory/{item_id}")
    assert detail.status_code == 200
    html = detail.get_data(as_text=True)
    assert 'class="inventory-detail-grid"' in html
    assert f'href="/tm/projects/{project}/inventory"' in html
    assert 'class="inventory-notes-full"' in html
    assert "first line\nsecond line" in html
    assert long_tail in html
    assert 'class="inventory-history-table-wrap"' in html
    assert "Inventory plan" in html
    assert "Inventory execution" in html
    assert "b1" in html
    assert 'class="badge result-passed"' in html
    assert "tester" not in html  # executor is admin in this scenario
    assert "admin" in html
    assert 'class="inventory-history-empty"' not in html

    with app.app_context():
        assert TMExecution.query.filter_by(inventory_item_id=item_id).count() == 1


def test_detail_empty_execution_history_and_readonly_actions(client, app,
                                                             project):
    _create_item(client, project, name="Browse rig")
    _create_item(client, project, name="Action rig")
    with app.app_context():
        action_item = TMInventoryItem.query.filter_by(name="Action rig").one()
        action_id = action_item.id
    response = client.post(
        f"/tm/projects/{project}/inventory/{action_id}/toggle",
        data={"reason": "equipment temporarily retired"},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(TMInventoryItem, action_id).active is False
    response = client.post(
        f"/tm/projects/{project}/inventory/{action_id}/delete",
        data={"reason": "test coverage deletion"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(TMInventoryItem, action_id) is None

    with app.app_context():
        item = TMInventoryItem.query.filter_by(name="Browse rig").one()
        item_id = item.id
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project, user_id=tester.id,
            project_role="test_designer", added_by=ADMIN))
        db.session.commit()

    login(client, "tester")
    detail = client.get(f"/tm/projects/{project}/inventory/{item_id}")
    assert detail.status_code == 200
    html = detail.get_data(as_text=True)
    assert 'class="inventory-history-empty"' in html
    assert "No executions reference this item yet." in html
    assert f'href="/tm/projects/{project}/inventory/{item_id}/edit"' not in html
    assert client.get(
        f"/tm/projects/{project}/inventory/{item_id}/edit").status_code == 403
    assert client.get(
        f"/tm/projects/{project}/inventory/new").status_code == 403


def test_execution_history_respects_selected_plan_visibility(
        client, app, project, execution_scenario):
    _create_item(client, project, name="Restricted history rig")
    with app.app_context():
        item = TMInventoryItem.query.filter_by(
            name="Restricted history rig").one()
        item_id = item.id
    client.post(
        f"/tm/projects/{project}/plans/{execution_scenario['plan']}"
        f"/execute/{execution_scenario['case']}/record",
        data={"build_id": execution_scenario["build"], "status": "passed",
              "notes": "run", "inventory_item_id": item_id},
        follow_redirects=True)

    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        member = TMProjectMember(
            project_id=project, user_id=tester.id,
            project_role="viewer", plan_access="selected", added_by=ADMIN)
        db.session.add(member)
        db.session.commit()

    login(client, "tester")
    detail = client.get(f"/tm/projects/{project}/inventory/{item_id}")
    assert detail.status_code == 200
    html = detail.get_data(as_text=True)
    assert "Inventory plan" not in html
    assert "Inventory execution" not in html
    assert 'class="badge result-passed"' not in html
    assert 'class="inventory-history-empty"' in html

    list_html = _inventory_html(client, project)
    assert 'class="inventory-use-count" href="' in list_html
    assert ">0</a>" in list_html


def test_inventory_layout_css_is_deliberate_responsive_and_token_based():
    css = STYLESHEET.read_text(encoding="utf-8")

    table = _rule(css, ".inventory-table")
    assert "table-layout: fixed" in table
    assert "width: 100%" in table
    for column in range(1, 9):
        selector = f".inventory-table th:nth-child({column})"
        assert re.search(rf"{re.escape(selector)}\s*,?", css), selector

    notes = _rule(css, ".inventory-notes-full")
    assert "white-space: pre-wrap" in notes
    assert "overflow-wrap: anywhere" in notes
    assert "background: var(--bg)" in notes
    assert "border: 1px solid var(--border)" in notes

    detail = _rule(css, ".inventory-detail-grid")
    assert "display: grid" in detail
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in detail
    assert re.search(
        r"@media \(max-width: 60rem\).*?\.inventory-detail-grid\s*\{[^}]*"
        r"grid-template-columns:\s*1fr", css, re.DOTALL)

    inventory_start = css.index("/* Inventory page layout")
    inventory_css = css[inventory_start:]
    next_component = inventory_css.find("/*", 10)
    if next_component != -1:
        inventory_css = inventory_css[:next_component]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", inventory_css)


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


def test_inventory_components_use_readable_tokens_in_light_and_dark_themes():
    css = STYLESHEET.read_text(encoding="utf-8")
    for theme in ("light", "dark"):
        block = _explicit_theme_tokens(css, theme)
        panel = _token(block, "panel")
        text = _token(block, "text")
        muted = _token(block, "muted")
        border = _token(block, "border")
        assert _contrast_ratio(text, panel) >= 4.5, (
            f"{theme} inventory text contrast is too low")
        assert _contrast_ratio(muted, panel) >= 4.5, (
            f"{theme} inventory secondary-text contrast is too low")
        assert _contrast_ratio(border, panel) >= 1.2, (
            f"{theme} inventory border disappears")
