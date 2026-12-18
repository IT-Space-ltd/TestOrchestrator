"""Delta D20 phase 2: project navigation and execution interaction UI."""

import re
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import TMBuild, TMPlan, TMProject, TMTestCase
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
def scenario(client, app):
    with app.app_context():
        project = TMProject(code="UIX", name="UI execution", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.commit()
        project_id = project.id
    login(client, "admin")
    for number in (1, 2):
        client.post(f"/tm/projects/{project_id}/cases/new", data={
            "title": f"Keyboard case {number}",
            "summary": f"Summary {number}",
            "preconditions": f"Precondition {number}",
            "importance": "high", "execution_type": "manual",
            "step_action": [f"action {number}"],
            "step_expected": [f"expected {number}"]},
            follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/new",
                data={"name": "Keyboard plan"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project_id).one()
        cases = TMTestCase.query.filter_by(project_id=project_id).order_by(
            TMTestCase.identifier).all()
        ids = {"project": project_id, "plan": plan.id,
               "cases": [case.id for case in cases],
               "identifiers": [case.identifier for case in cases]}
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/entries/add",
                data={"case_ids": ids["cases"]}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/state",
                data={"action": "activate"}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/builds/new",
                data={"name": "build one"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def test_unified_project_header_and_area_indexes(client, scenario):
    project_id = scenario["project"]
    pages = [
        (f"/tm/projects/{project_id}", "Overview"),
        (f"/tm/projects/{project_id}/spec", "Specification"),
        (f"/tm/projects/{project_id}/requirements", "Requirements"),
        (f"/tm/projects/{project_id}/plans", "Plans"),
        (f"/tm/projects/{project_id}/executions", "Executions"),
        (f"/tm/projects/{project_id}/reports", "Reports"),
        (f"/tm/projects/{project_id}/keywords", "Keywords"),
        (f"/tm/projects/{project_id}/platforms", "Platforms"),
        (f"/tm/projects/{project_id}/members", "Members"),
        (f"/tm/projects/{project_id}/settings", "Settings"),
    ]
    for path, active in pages:
        page = client.get(path)
        assert page.status_code == 200, (path, page.status_code)
        text = page.data.decode()
        assert 'class="project-header"' in text
        assert 'aria-label="Project areas"' in text
        assert f'aria-current="page">{active}</a>' in text
        assert "←" not in text


def test_project_header_active_tabs_and_breadcrumbs_on_deeper_pages(client, scenario):
    project_id = scenario["project"]
    plan_id = scenario["plan"]
    case_id = scenario["cases"][0]
    pages = [
        (f"/tm/projects/{project_id}/cases/{case_id}", "Specification"),
        (f"/tm/projects/{project_id}/plans/{plan_id}", "Plans"),
        (f"/tm/projects/{project_id}/plans/{plan_id}/execute?build={scenario['build']}", "Executions"),
        (f"/tm/projects/{project_id}/plans/{plan_id}/reports", "Reports"),
        (f"/tm/projects/{project_id}/edit", "Settings"),
    ]
    for path, active in pages:
        page = client.get(path)
        assert page.status_code == 200, (path, page.status_code)
        text = page.data.decode()
        assert f'aria-current="page">{active}</a>' in text
        assert 'class="project-breadcrumb"' in text
        assert "←" not in text


def test_execute_two_pane_run_panel_and_keyboard_contract(client, scenario):
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}/execute"
        f"?build={scenario['build']}")
    assert page.status_code == 200
    text = page.data.decode()
    assert "data-execution-screen" in text
    assert 'class="execution-layout"' in text
    assert 'class="execution-list"' in text
    assert 'class="execution-run-panel"' in text
    assert 'data-result-shortcut="passed"' in text
    assert 'data-result-shortcut="failed"' in text
    assert 'data-result-shortcut="blocked"' in text
    assert 'data-result-shortcut="skipped"' in text
    assert "data-next-not-run" in text
    assert "data-autosave-notes" in text
    assert "data-keyboard-help" in text
    assert "selection-action-bar" in text
    assert "Precondition 1" in text
    assert "action 1" in text
    first_identifier = scenario["identifiers"][0]
    assert f'data-case-id="{scenario["cases"][0]}"' in text
    assert f'aria-current="true"'.encode() in page.data
    assert first_identifier in text
    assert "Record result</summary>" not in text


def test_run_panel_step_layout_is_two_column_with_aligned_controls(client, scenario):
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}/execute"
        f"?build={scenario['build']}")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert 'class="execution-step-list"' in text
    assert 'class="execution-step-layout"' in text
    assert "execution-step-action" in text
    assert "execution-step-expected" in text
    assert "Expected result" in text
    assert text.index("execution-step-action") < text.index(
        "execution-step-expected") < text.index("execution-step-input")
    assert re.search(r'for="step-status-[^"]+"', text)
    assert re.search(r'for="step-actual-[^"]+"', text)

    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")
    layout = re.search(r"\.execution-step-layout\s*\{(?P<body>.*?)\}",
                       css, re.DOTALL)
    assert layout, "execution step layout rule missing"
    layout_body = layout.group("body")
    assert "display: grid" in layout_body
    assert re.search(
        r"grid-template-columns:\s*minmax\(0,\s*1fr\)\s+minmax\(0,\s*1fr\)",
        layout_body)
    controls = re.search(r"\.execution-step-input\s*\{(?P<body>.*?)\}",
                         css, re.DOTALL)
    assert controls, "execution step controls rule missing"
    assert "grid-column: 1 / -1" in controls.group("body")
    assert "@media(max-width: 44rem)" in css


def test_record_with_next_not_run_selects_following_case(client, scenario):
    response = client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['cases'][0]}/record",
        data={"build_id": scenario["build"], "status": "passed",
              "notes": "keyboard pass", "next_not_run": "1"})
    assert response.status_code in (302, 303)
    location = response.headers.get("Location", "")
    assert f"case={scenario['cases'][1]}" in location

    page = client.get(location)
    assert page.status_code == 200
    text = page.data.decode()
    assert "Precondition 2" in text
    assert "Keyboard case 2" in text


def test_execution_keyboard_behaviour_lives_in_shared_script():
    script = Path("testorchestrator/static/js/ui-inline.js").read_text(
        encoding="utf-8")
    assert "data-execution-screen" in script
    assert "data-result-shortcut" in script
    assert "data-next-not-run" in script
    assert "data-autosave-notes" in script
    assert "data-selection-bar" in script
    assert "ArrowDown" in script
    assert "ArrowUp" in script
    assert "localStorage" in script
