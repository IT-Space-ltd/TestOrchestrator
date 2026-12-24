"""Workspace-level cross-project Drumlin reports."""

import re

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.models import (TMMemberPlan, TMPlan, TMProject,
                                        TMProjectMember, TMProjectStatus,
                                        TMTestCase, TMVisibility)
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


def _scenario(client, app, code, name, *, case_count=2,
              planned_case_count=None, visibility=TMVisibility.PRIVATE):
    """Create one project/plan/build scaffold through the real browser routes."""
    with app.app_context():
        project = TMProject(code=code, name=name, owner="admin",
                            created_by="admin", visibility=visibility)
        db.session.add(project)
        db.session.commit()
        pid = project.id
    login(client, "admin")
    for index in range(case_count):
        client.post(f"/tm/projects/{pid}/cases/new", data={
            "title": f"{name} case {index + 1}",
            "execution_type": "manual"}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/new",
                data={"name": f"{name} plan"}, follow_redirects=True)
    with app.app_context():
        ids = {"project": pid,
               "plan": TMPlan.query.filter_by(project_id=pid).one().id}
        ids["cases"] = [case.id for case in TMTestCase.query.filter_by(
            project_id=pid).order_by(TMTestCase.identifier).all()]
    planned = ids["cases"][:planned_case_count or case_count]
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/entries/add",
                data={"case_ids": planned}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/state",
                data={"action": "activate",
                      "reason": "test lifecycle reason"},
                follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/builds/new",
                data={"name": "build 1"}, follow_redirects=True)
    with app.app_context():
        from testorchestrator.tm.models import TMBuild
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def _record(client, ids, case_id, status, *, plan_id=None, build_id=None):
    client.post(
        f"/tm/projects/{ids['project']}/plans/{plan_id or ids['plan']}"
        f"/execute/{case_id}/record",
        data={"build_id": build_id or ids["build"], "status": status},
        follow_redirects=True)


def _metric_value(body, label):
    match = re.search(
        r'<span class="metric-num">(\d+)</span>\s*'
        r'<span class="metric-label">' + re.escape(label) + r'</span>',
        body)
    assert match is not None, label
    return int(match.group(1))


def _grant_tester_membership(app, project_id):
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project_id, user_id=tester.id,
            project_role="tester", added_by="admin"))
        db.session.commit()
        return tester.id


def test_cross_project_overview_aggregates_visible_portfolio(client, app):
    first = _scenario(client, app, "CPO1", "Alpha portfolio")
    second = _scenario(client, app, "CPO2", "Beta portfolio", case_count=1)
    _record(client, first, first["cases"][0], "passed")
    _record(client, second, second["cases"][0], "failed")

    page = client.get("/tm/reports")
    assert page.status_code == 200
    body = page.get_data(as_text=True)
    assert 'href="/tm/reports" aria-current="page"' in body
    assert "tm-status-progress-chart" in body
    assert re.search(r">\s*3 execution units\s*<", body)
    assert "1 passed" in body
    assert "1 failed" in body
    assert "1 not run" in body
    assert "Alpha portfolio" in body
    assert "Beta portfolio" in body
    assert f'href="/tm/projects/{first["project"]}/reports"' in body
    assert f'href="/tm/projects/{second["project"]}/reports"' in body


def test_private_nonmember_projects_are_invisible_to_report_and_export(client, app):
    visible = _scenario(client, app, "VIS", "Member visible")
    hidden = _scenario(client, app, "HID", "Hidden private", case_count=1)
    with app.app_context():
        internal = TMProject(code="INT", name="Internal visible",
                             owner="admin", created_by="admin",
                             visibility=TMVisibility.INTERNAL)
        db.session.add(internal)
        db.session.commit()
    _record(client, visible, visible["cases"][0], "passed")
    _record(client, hidden, hidden["cases"][0], "failed")
    _grant_tester_membership(app, visible["project"])

    login(client, "tester")
    page = client.get("/tm/reports")
    assert page.status_code == 200
    body = page.get_data(as_text=True)
    assert "Member visible" in body
    assert "Internal visible" in body
    assert "Hidden private" not in body
    assert re.search(r">\s*2 execution units\s*<", body)
    assert "1 failed" not in body
    assert _metric_value(body, "visible projects") == 2
    assert _metric_value(body, "test cases") == 2
    assert _metric_value(body, "visible plans") == 1
    assert _metric_value(body, "active plans") == 1
    assert _metric_value(body, "execution records") == 1

    export = client.post("/tm/reports", data={"format": "csv"})
    assert export.status_code == 200
    assert export.mimetype == "text/csv"
    csv_body = export.get_data(as_text=True)
    assert "Member visible" in csv_body
    assert "Internal visible" in csv_body
    assert "Hidden private" not in csv_body
    with app.app_context():
        row = AuditEvent.query.filter_by(
            event="tm.workspace_report.exported").order_by(
            AuditEvent.id.desc()).first()
        assert row is not None
        assert row.event_code == "tm.object_exported"
        assert row.object_type == "report"
        assert row.object_id == "workspace-cross-project"


def test_selected_plan_access_limits_cross_project_distribution(client, app):
    ids = _scenario(client, app, "RES", "Restricted project",
                    case_count=2, planned_case_count=1)
    _record(client, ids, ids["cases"][0], "passed")
    client.post(f"/tm/projects/{ids['project']}/plans/new",
                data={"name": "Hidden plan"}, follow_redirects=True)
    with app.app_context():
        hidden_plan = TMPlan.query.filter_by(
            project_id=ids["project"], name="Hidden plan").one()
        hidden_plan_id = hidden_plan.id
    client.post(
        f"/tm/projects/{ids['project']}/plans/{hidden_plan_id}/entries/add",
        data={"case_ids": [ids["cases"][1]]}, follow_redirects=True)
    client.post(f"/tm/projects/{ids['project']}/plans/{hidden_plan_id}/state",
                data={"action": "activate",
                      "reason": "test lifecycle reason"},
                follow_redirects=True)
    client.post(
        f"/tm/projects/{ids['project']}/plans/{hidden_plan_id}/builds/new",
        data={"name": "hidden build"}, follow_redirects=True)
    with app.app_context():
        from testorchestrator.tm.models import TMBuild
        hidden_build_id = TMBuild.query.filter_by(
            plan_id=hidden_plan_id, name="hidden build").one().id
    _record(client, ids, ids["cases"][1], "failed",
            plan_id=hidden_plan_id, build_id=hidden_build_id)

    tester_id = _grant_tester_membership(app, ids["project"])
    with app.app_context():
        member = TMProjectMember.query.filter_by(
            project_id=ids["project"], user_id=tester_id).one()
        member.plan_access = "selected"
        db.session.add(TMMemberPlan(member_id=member.id, plan_id=ids["plan"]))
        db.session.commit()

    login(client, "tester")
    body = client.get("/tm/reports").get_data(as_text=True)
    assert "Restricted project" in body
    assert re.search(r">\s*1 execution unit\s*<", body)
    assert "1 failed" not in body
    assert _metric_value(body, "visible plans") == 1
    assert _metric_value(body, "active plans") == 1
    assert _metric_value(body, "execution records") == 1


def test_workspace_export_formats_use_existing_document_pipeline(client, app):
    with app.app_context():
        project = TMProject(code="FMT", name="Formats project",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.commit()
    login(client, "admin")
    expected_types = {
        "html": "text/html",
        "pdf": "application/pdf",
        "csv": "text/csv",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "email_html": "text/html",
    }
    for fmt, content_type in expected_types.items():
        response = client.post("/tm/reports", data={"format": fmt})
        assert response.status_code == 200, fmt
        assert response.mimetype == content_type, fmt
        assert response.data, fmt
        assert "attachment;" in response.headers.get("Content-Disposition", "")
    assert client.post("/tm/reports", data={"format": "bad"}).status_code == 400
    assert client.post("/tm/reports").status_code == 400


def test_report_filters_and_filtered_export_follow_project_directory_rules(client, app):
    with app.app_context():
        for code, name, status in (
                ("ACT", "Alpha active", TMProjectStatus.ACTIVE),
                ("CLS", "Closed beta", TMProjectStatus.CLOSED),
                ("ARC", "Archived gamma", TMProjectStatus.ARCHIVED)):
            db.session.add(TMProject(code=code, name=name, owner="admin",
                                     created_by="admin", status=status))
        db.session.commit()
    login(client, "admin")

    default = client.get("/tm/reports").get_data(as_text=True)
    assert "Alpha active" in default
    assert "Closed beta" in default
    assert "Archived gamma" not in default

    included = client.get("/tm/reports?archived=1").get_data(as_text=True)
    assert "Archived gamma" in included
    searched = client.get("/tm/reports?archived=1&q=alpha").get_data(as_text=True)
    assert "Alpha active" in searched
    assert "Closed beta" not in searched
    assert "Archived gamma" not in searched

    export = client.post("/tm/reports", data={"format": "csv", "status": "closed"})
    csv_body = export.get_data(as_text=True)
    assert "Closed beta" in csv_body
    assert "Alpha active" not in csv_body
    assert "Archived gamma" not in csv_body

    get_export = client.get("/tm/reports?format=csv&status=closed")
    assert get_export.status_code == 200
    assert "Closed beta" in get_export.get_data(as_text=True)
    assert client.get("/tm/reports?format=pdf").status_code == 405


def test_empty_states_distinguish_no_projects_and_no_execution_data(client, app):
    login(client, "test_manager")
    empty = client.get("/tm/reports")
    assert empty.status_code == 200
    assert "No projects visible yet" in empty.get_data(as_text=True)

    ids = _scenario(client, app, "EMPTY", "No executions yet", case_count=1)
    assert ids["project"]
    page = client.get("/tm/reports")
    body = page.get_data(as_text=True)
    assert "No execution results recorded yet" in body
    assert "1 not run" in body
