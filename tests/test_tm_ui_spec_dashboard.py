"""Delta D20 phase 3: specification tree, dashboard and copy-wizard UI."""

from datetime import datetime
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.models import (TMBuild, TMMilestone, TMPlan,
                                        TMPlanEntry, TMPlanStatus, TMProject,
                                        TMSuite, TMTestCase,
                                        TMTestCaseVersion)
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
def spec_scenario(client, app):
    with app.app_context():
        project = TMProject(code="UIX3", name="UI phase three", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        project_id = project.id
        root = TMSuite(project_id=project.id, name="Regression",
                       description="root suite description",
                       details="root suite details", order=1)
        db.session.add(root)
        db.session.flush()
        child = TMSuite(project_id=project.id, parent_id=root.id,
                        name="Billing", description="child suite description",
                        order=2)
        db.session.add(child)
        db.session.flush()
        made = {}
        for key, title, suite_id in (
                ("alpha", "Alpha payment", child.id),
                ("beta", "Beta refund", child.id),
                ("rootcase", "Root smoke", None)):
            case = TMTestCase(project_id=project.id, suite_id=suite_id,
                              created_by="admin")
            case.identifier = project.next_identifier("TC")
            db.session.add(case)
            db.session.flush()
            version = TMTestCaseVersion(
                case_id=case.id, version=1, title=title,
                summary=f"{title} summary", preconditions=f"{title} precondition",
                author="admin")
            db.session.add(version)
            db.session.flush()
            made[key] = {"id": case.id, "identifier": case.identifier,
                         "version": version.id}
        db.session.commit()
        ids = {"project": project_id, "root_suite": root.id,
               "child_suite": child.id, **made}
    login(client, "admin")
    return ids


def test_specification_two_pane_tree_counts_and_dialog_contract(client, spec_scenario):
    page = client.get(f"/tm/projects/{spec_scenario['project']}/spec")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "specification-layout" in text
    assert "spec-tree-panel" in text
    assert "spec-detail-panel" in text
    assert 'role="tree"' in text
    assert "data-test-tree" in text
    assert "data-spec-tree-filter" in text
    assert "Regression" in text
    assert "Billing" in text
    assert "2 cases" in text
    assert "root suite details" in text
    assert 'data-dialog-open="create-suite-dialog"' in text
    assert 'id="create-suite-dialog"' in text
    assert "dialog-backdrop" in text
    assert "Create test case" in text
    assert "Copy to project" in text

    child_page = client.get(
        f"/tm/projects/{spec_scenario['project']}/spec?suite={spec_scenario['child_suite']}")
    assert child_page.status_code == 200
    child_text = child_page.get_data(as_text=True)
    assert '<dt>Cases in subtree</dt><dd>2</dd>' in child_text


def test_specification_selects_case_in_detail_pane(client, spec_scenario):
    case_id = spec_scenario["alpha"]["id"]
    page = client.get(
        f"/tm/projects/{spec_scenario['project']}/spec?case={case_id}")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "spec-case-detail" in text
    assert "Alpha payment" in text
    assert "Alpha payment precondition" in text
    assert 'aria-current="true"' in text
    assert "Edit test case" in text
    assert "Open full detail" in text


def test_specification_filter_keeps_matching_tree_rows(client, spec_scenario):
    page = client.get(f"/tm/projects/{spec_scenario['project']}/spec?q=alpha")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "Alpha payment" in text
    assert "Beta refund" not in text
    assert "Root smoke" not in text
    assert "data-spec-tree-filter" in text


def _make_dashboard_rows(app, project_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        plan = TMPlan(project_id=project_id,
                      identifier=project.next_identifier("PLAN"),
                      name="Dashboard plan", status=TMPlanStatus.ACTIVE,
                      created_by="admin", created_at=datetime(2026, 1, 1, 8))
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="dashboard build",
                        created_by="admin", created_at=datetime(2026, 1, 2, 9))
        db.session.add(build)
        db.session.flush()
        rows = []
        for pos, title in enumerate(("Dash pass", "Dash blocked"), start=1):
            case = TMTestCase(project_id=project_id, created_by="admin")
            case.identifier = project.next_identifier("TC")
            db.session.add(case)
            db.session.flush()
            version = TMTestCaseVersion(case_id=case.id, version=1,
                                        title=title, author="admin")
            db.session.add(version)
            db.session.flush()
            entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                                pinned_version_id=version.id, position=pos)
            db.session.add(entry)
            rows.append((case, version))
        db.session.add(TMMilestone(
            plan_id=plan.id, name="Dashboard checkpoint",
            target_date="2099-01-01", goal_basis="executed",
            goal_overall=50, position=1))
        db.session.flush()
        for index, status in enumerate((TMResultStatus.PASSED,
                                        TMResultStatus.BLOCKED)):
            case, version = rows[index]
            db.session.add(TMExecution(
                plan_id=plan.id, case_id=case.id, build_id=build.id,
                case_version_id=version.id, status=status,
                origin=TMResultOrigin.MANUAL, executor="admin",
                executed_at=datetime(2026, 1, 3, 10 + index)))
        db.session.commit()
        return {"plan": plan.id, "build": build.id,
                "cases": [case.id for case, _version in rows]}


def test_project_dashboard_metrics_and_milestone_chips(client, app, spec_scenario):
    project_id = spec_scenario["project"]
    ids = _make_dashboard_rows(app, project_id)
    page = client.get(f"/tm/projects/{project_id}")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "content-wide" in text
    assert "metric-grid" in text
    assert "Cases" in text
    assert "Approved cases" in text
    assert "Active plans" in text
    assert "Latest build pass rate" in text
    assert "Open blockers" in text
    assert "50%" in text
    assert "milestone-chip-list" in text
    assert "Dashboard checkpoint" in text
    assert "On track" in text
    assert "Latest executions" in text
    assert "Dash blocked" in text
    assert ids["cases"][0] in text or "UIX3-TC-" in text


def test_copy_wizard_step_indicator_preview_and_report(client, app, spec_scenario):
    project_id = spec_scenario["project"]
    root_id = spec_scenario["root_suite"]
    start = client.get(f"/tm/projects/{project_id}/copy/specification")
    assert start.status_code == 200
    start_text = start.get_data(as_text=True)
    assert "copy-step-indicator" in start_text
    assert start_text.count("copy-step-label") == 6
    assert 'aria-current="step"' in start_text

    payload = {
        "step": "preview", "suite_ids": [root_id],
        "target_project_id": project_id, "target_suite_id": "",
        "include_cases": "1", "status_filter": "", "keyword_filter": "",
        "wrapper_suite": "0", "keep_origin": "1", "version_mode": "latest",
        "status_mode": "keep", "keep_original_author": "0",
        "copy_attachments": "1", "keyword_missing": "create",
        "enable_custom_fields": "0", "already_copied": "reuse",
        "name_conflict": "suffix", "invalid_policy": "atomic",
        "match_links_by_title": "0",
    }
    preview = client.post(f"/tm/projects/{project_id}/copy/specification",
                          data=payload)
    assert preview.status_code == 200
    preview_text = preview.get_data(as_text=True)
    assert "copy-step-indicator" in preview_text
    assert "Nothing will change yet" in preview_text
    assert "badge warning" in preview_text
    assert "copy-step-label" in preview_text

    payload["step"] = "confirm"
    confirm = client.post(f"/tm/projects/{project_id}/copy/specification",
                          data=payload, follow_redirects=False)
    assert confirm.status_code == 302
    report = client.get(confirm.headers["Location"])
    assert report.status_code == 200
    report_text = report.get_data(as_text=True)
    assert "copy-step-indicator" in report_text
    assert "job-progress" in report_text
    assert "Download CSV" in report_text
    history = client.get(f"/tm/projects/{project_id}/copy-runs")
    assert history.status_code == 200
    assert "job-progress-inline" in history.get_data(as_text=True)


def test_tree_dialog_and_filter_behaviour_live_in_shared_scripts():
    tree_script = Path("testorchestrator/static/js/test-tree.js").read_text(
        encoding="utf-8")
    assert "data-test-tree" in tree_script
    assert "ArrowDown" in tree_script
    assert "aria-expanded" in tree_script
    inline_script = Path("testorchestrator/static/js/ui-inline.js").read_text(
        encoding="utf-8")
    assert "data-dialog-open" in inline_script
    assert "data-dialog-close" in inline_script
    assert "data-spec-tree-filter" in inline_script
    assert "Escape" in inline_script
    assert "Tab" in inline_script
