"""T50: shared Actions dropdowns for secondary specification/plan actions."""

import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import TMProject, TMProjectMember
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
def project_id(app):
    with app.app_context():
        project = TMProject(code="ACTM", name="Actions menu",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.commit()
        return project.id


def _menu_item_count(text, label):
    return len(re.findall(
        r'role="menuitem"[^>]*>\s*' + re.escape(label) + r'\s*</a>', text))


def test_specification_secondary_actions_consolidated_into_accessible_menu(
        client, project_id):
    login(client, "admin")
    page = client.get(f"/tm/projects/{project_id}/spec")
    assert page.status_code == 200
    text = page.get_data(as_text=True)

    assert "spec-toolbar-card" not in text
    assert re.search(
        r'Create suite</button>\s*<div class="actions-menu" data-actions-menu>',
        text)
    assert re.search(
        r'<button[^>]+id="specification-actions-button"[^>]+'
        r'aria-haspopup="menu"[^>]+aria-expanded="false"[^>]+'
        r'aria-controls="specification-actions"', text)
    assert re.search(
        r'<ul class="actions-menu-list" id="specification-actions" '
        r'role="menu"[^>]+hidden', text)

    for label in (
            "Import CSV", "Export CSV", "XML exchange", "Generate document",
            "Generated documents", "Copy to project…",
            "Copy from another project…", "Copy reports"):
        assert _menu_item_count(text, label) == 1, label


def test_plans_secondary_actions_consolidated_next_to_new_plan(
        client, project_id):
    login(client, "admin")
    page = client.get(f"/tm/projects/{project_id}/plans")
    assert page.status_code == 200
    text = page.get_data(as_text=True)

    assert re.search(
        r'New test plan</a>\s*<div class="actions-menu" data-actions-menu>',
        text)
    assert re.search(
        r'<button[^>]+id="plan-actions-button"[^>]+aria-haspopup="menu"[^>]+'
        r'aria-expanded="false"[^>]+aria-controls="plan-actions"', text)
    assert re.search(
        r'<ul class="actions-menu-list" id="plan-actions" role="menu"[^>]+hidden',
        text)
    for label in ("Copy plan to…", "Copy plan from another project…",
                  "Copy reports"):
        assert _menu_item_count(text, label) == 1, label


def test_plans_menu_keeps_existing_permission_gates(client, app, project_id):
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        member = TMProjectMember(project_id=project_id, user_id=tester.id,
                                 project_role="tester", added_by="admin")
        db.session.add(member)
        db.session.commit()
        member_id = member.id

    login(client, "tester")
    tester_page = client.get(f"/tm/projects/{project_id}/plans")
    assert tester_page.status_code == 200
    tester_text = tester_page.get_data(as_text=True)
    assert "data-actions-menu" not in tester_text
    assert "Copy plan to…" not in tester_text
    assert "Copy reports" not in tester_text

    with app.app_context():
        member = db.session.get(TMProjectMember, member_id)
        member.project_role = "test_designer"
        db.session.commit()
    login(client, "tester")
    designer_page = client.get(f"/tm/projects/{project_id}/plans")
    assert designer_page.status_code == 200
    designer_text = designer_page.get_data(as_text=True)
    assert "data-actions-menu" in designer_text
    assert _menu_item_count(designer_text, "Copy reports") == 1
    assert "Copy plan to…" not in designer_text
    assert "Copy plan from another project…" not in designer_text


def test_specification_menu_keeps_existing_permission_gates(
        client, app, project_id):
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        member = TMProjectMember(project_id=project_id, user_id=tester.id,
                                 project_role="tester", added_by="admin")
        db.session.add(member)
        db.session.commit()
        member_id = member.id

    login(client, "tester")
    tester_page = client.get(f"/tm/projects/{project_id}/spec")
    assert tester_page.status_code == 200
    tester_text = tester_page.get_data(as_text=True)
    assert "data-actions-menu" in tester_text
    assert _menu_item_count(tester_text, "Import CSV") == 1
    assert "XML exchange" not in tester_text
    assert "Copy to project…" not in tester_text
    assert "Copy reports" not in tester_text

    with app.app_context():
        member = db.session.get(TMProjectMember, member_id)
        member.project_role = "test_designer"
        db.session.commit()
    login(client, "tester")
    designer_page = client.get(f"/tm/projects/{project_id}/spec")
    assert designer_page.status_code == 200
    designer_text = designer_page.get_data(as_text=True)
    assert _menu_item_count(designer_text, "Copy to project…") == 1
    assert _menu_item_count(
        designer_text, "Copy from another project…") == 1
    assert _menu_item_count(designer_text, "Copy reports") == 1
    assert "XML exchange" not in designer_text


def test_actions_menu_shared_macro_script_and_stylesheet_contract():
    root = Path(__file__).resolve().parents[1]
    macro = (root / "testorchestrator" / "tm" / "templates" / "tm" /
             "_actions_menu.html").read_text(encoding="utf-8")
    assert 'aria-haspopup="menu"' in macro
    assert 'role="menu"' in macro
    assert 'role="menuitem"' in macro
    assert "caller()" in macro

    script = (root / "testorchestrator" / "static" / "js" /
              "ui-inline.js").read_text(encoding="utf-8")
    assert "data-actions-menu" in script
    assert "ArrowDown" in script
    assert "ArrowUp" in script
    assert "Escape" in script
    assert "openActionsMenu(root, true)" in script
    assert "closeActionsMenu(true)" in script
    assert 'e.target.closest("[data-actions-menu]")' in script

    css = (root / "testorchestrator" / "static" / "css" /
           "app.css").read_text(encoding="utf-8")
    assert ".actions-menu" in css
    assert re.search(r"\.actions-menu-list\s*\{[^}]*position:\s*absolute",
                     css, re.DOTALL)
    assert ".actions-menu-item" in css

    for template_name in ("spec_tree.html", "plans.html"):
        template = (root / "testorchestrator" / "tm" / "templates" / "tm" /
                    template_name).read_text(encoding="utf-8")
        assert '_actions_menu.html' in template
        assert "actions_menu(" in template
