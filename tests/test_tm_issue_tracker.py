"""Issue tracker integration tests (main spec §7.13)."""

from datetime import timedelta

import pytest
import requests

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLog
from testorchestrator.models import User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.exec_models import TMExecution
from testorchestrator.tm.issue_models import (SYNC_FAILED, SYNC_NOT_REQUIRED,
                                              SYNC_SYNCED, TRACKER_LINK_ONLY,
                                              TRACKER_REST, TMIssueLink,
                                              TMIssueTrackerConnection)
from testorchestrator.tm.models import (TMBuild, TMMemberPlan, TMPlan,
                                        TMPlanEntry, TMProject,
                                        TMProjectMember, TMTestCase, utcnow)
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
    """project + stepped case + active plan entry + one open build."""
    with app.app_context():
        project = TMProject(code="ISS", name="IssueProj", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.commit()
        pid = project.id
    login(client, "admin")
    client.post(f"/tm/projects/{pid}/cases/new", data={
        "title": "Pay by card", "importance": "high",
        "execution_type": "manual",
        "step_action": ["open checkout", "pay"],
        "step_expected": ["form", "success"]}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/new",
                data={"name": "Sprint 40"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=pid).one()
        case = TMTestCase.query.filter_by(project_id=pid).one()
        ids = {"project": pid, "plan": plan.id, "case": case.id}
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/state",
                data={"action": "activate"}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def _record(client, ids, status="failed"):
    return client.post(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
        f"/execute/{ids['case']}/record",
        data={"build_id": ids["build"], "status": status,
              "notes": "actual failure"},
        follow_redirects=True)


def _add_connection(app, project_id=None, tracker_type=TRACKER_LINK_ONLY):
    with app.app_context():
        connection = TMIssueTrackerConnection(
            name="Tracker", tracker_type=tracker_type,
            base_url="https://tracker.example",
            issue_url_template="/browse/{issue_id}",
            lookup_url_template="/rest/api/2/issue/{issue_id}"
            if tracker_type == TRACKER_REST else "",
            create_url_template="/rest/api/2/issue"
            if tracker_type == TRACKER_REST else "",
            field_mapping_json="{}", created_by="admin")
        db.session.add(connection)
        db.session.flush()
        if project_id is not None:
            project = db.session.get(TMProject, project_id)
            project.issue_tracker_connection_id = connection.id
        db.session.commit()
        return connection.id


def _execution_id(app):
    with app.app_context():
        return TMExecution.query.one().id


def _issue_post_url(ids, execution_id):
    return (f"/tm/projects/{ids['project']}/executions/{execution_id}"
            "/issues")


def test_admin_configures_and_assigns_connection(client, app, scenario):
    response = client.post("/tm/settings/issue-trackers", data={
        "action": "create", "name": "Tracker",
        "tracker_type": "link_only",
        "base_url": "https://tracker.example",
        "credential_ref": "",
        "issue_url_template": "/browse/{issue_id}",
        "lookup_url_template": "", "create_url_template": "",
        "field_mapping_json": "{}"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Tracker" in response.data
    assert b"secret values are never shown" in response.data
    with app.app_context():
        connection = TMIssueTrackerConnection.query.one()
        connection_id = connection.id

    response = client.post(
        f"/tm/projects/{scenario['project']}/edit", data={
            "name": "IssueProj", "code": "ISS", "description": "",
            "visibility": "private",
            "issue_tracker_connection_id": connection_id},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        assert project.issue_tracker_connection_id == connection_id

    login(client, "test_manager")
    assert client.get("/tm/settings/issue-trackers").status_code == 403


def test_link_existing_issue_displayed_on_execution_case_and_reports(
        client, app, scenario):
    _add_connection(app, scenario["project"])
    _record(client, scenario, "failed")
    execution_id = _execution_id(app)

    response = client.post(_issue_post_url(scenario, execution_id), data={
        "action": "link", "external_id": "ABC-123",
        "summary": "Payment rejected"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Issue ABC-123 linked" in response.data
    with app.app_context():
        link = TMIssueLink.query.one()
        assert link.execution_id == execution_id
        assert link.case_id == scenario["case"]
        assert link.url == "https://tracker.example/browse/ABC-123"
        assert link.sync_state == SYNC_NOT_REQUIRED

    execute_page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute?build={scenario['build']}").get_data(as_text=True)
    assert "ABC-123" in execute_page
    assert "Payment rejected" in execute_page
    case_page = client.get(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}"
    ).get_data(as_text=True)
    assert "ABC-123" in case_page

    failed_report = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/reports?report=failed_blocked&build={scenario['build']}"
    ).get_data(as_text=True)
    assert "ABC-123" in failed_report
    rep37 = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=issues_per_case").get_data(as_text=True)
    assert "Issues per case" in rep37
    assert "ABC-123" in rep37
    assert "<td>1</td>" in rep37
    full_page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=full_test").get_data(as_text=True)
    assert "Linked issues" in full_page
    assert "ABC-123" in full_page
    full_csv = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=full_test&format=csv").get_data(as_text=True)
    assert "linked issues" in full_csv
    assert "ABC-123" in full_csv
    history_page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=execution_history").get_data(as_text=True)
    assert "Linked issues" in history_page
    assert "ABC-123" in history_page


def test_linking_is_limited_to_failed_or_blocked_results(client, app,
                                                         scenario):
    _add_connection(app, scenario["project"])
    _record(client, scenario, "passed")
    execution_id = _execution_id(app)
    response = client.post(_issue_post_url(scenario, execution_id), data={
        "action": "link", "external_id": "ABC-124"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"Failed or Blocked" in response.data
    with app.app_context():
        assert TMIssueLink.query.count() == 0


def test_option_off_hides_linking_and_rep37(client, app, scenario):
    connection_id = _add_connection(app, scenario["project"])
    _record(client, scenario, "failed")
    execution_id = _execution_id(app)
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        project.opt_issue_tracker = False
        db.session.commit()
        assert project.issue_tracker_connection_id == connection_id

    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute?build={scenario['build']}").get_data(as_text=True)
    assert "Link or create issue" not in page
    response = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=issues_per_case")
    assert response.status_code == 404
    client.post(_issue_post_url(scenario, execution_id), data={
        "action": "link", "external_id": "ABC-125"},
        follow_redirects=True)
    with app.app_context():
        assert TMIssueLink.query.count() == 0


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.content = b"json"

    def json(self):
        return self._payload


def test_rest_create_prefills_execution_context_and_links(
        client, app, scenario, monkeypatch):
    _add_connection(app, scenario["project"], TRACKER_REST)
    _record(client, scenario, "failed")
    execution_id = _execution_id(app)
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("json")))
        if method == "POST":
            return _FakeResponse({
                "key": "REST-7",
                "fields": {"summary": "Remote creation",
                           "status": {"name": "Open"}}})
        return _FakeResponse({
            "key": "REST-7",
            "fields": {"summary": "Remote creation",
                       "status": {"name": "In Progress"}}})

    monkeypatch.setattr(
        "testorchestrator.tm.issue_svc.requests.request", fake_request)
    response = client.post(_issue_post_url(scenario, execution_id), data={
        "action": "create", "summary": "", "description": ""},
        follow_redirects=True)
    assert b"summary is required" in response.data.lower()
    assert not calls

    response = client.post(_issue_post_url(scenario, execution_id), data={
        "action": "create", "summary": "Payment fails at checkout",
        "description": ""}, follow_redirects=True)
    assert response.status_code == 200
    assert b"REST-7 created and linked" in response.data
    assert calls[0][0] == "POST"
    payload = calls[0][2]
    assert payload["summary"] == "Payment fails at checkout"
    assert "Pay by card" in payload["description"]
    assert "open checkout" in payload["description"]
    assert "actual failure" in payload["description"]
    assert "Build: b1" in payload["description"]
    assert "Back-link:" in payload["description"]
    assert calls[1][0] == "GET"
    with app.app_context():
        link = TMIssueLink.query.one()
        assert link.external_id == "REST-7"
        assert link.summary == "Remote creation"
        assert link.status == "In Progress"
        assert link.sync_state == SYNC_SYNCED
        assert link.url == "https://tracker.example/browse/REST-7"


def test_rest_outage_stores_warning_and_retry_syncs(
        client, app, scenario, monkeypatch):
    _add_connection(app, scenario["project"], TRACKER_REST)
    _record(client, scenario, "failed")
    execution_id = _execution_id(app)

    def outage(*_args, **_kwargs):
        raise requests.RequestException("connection refused")

    monkeypatch.setattr(
        "testorchestrator.tm.issue_svc.requests.request", outage)
    response = client.post(_issue_post_url(scenario, execution_id), data={
        "action": "link", "external_id": "REST-8",
        "summary": "Stored locally"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"tracker synchronisation failed" in response.data
    with app.app_context():
        link = TMIssueLink.query.one()
        assert link.external_id == "REST-8"
        assert link.summary == "Stored locally"
        assert link.sync_state == SYNC_FAILED
        assert link.sync_attempts == 1
        assert "RequestException" in link.sync_error
        failure_logs = OperationalLog.query.filter_by(
            component="tm.issue_tracker", severity="warning").count()
        assert failure_logs == 1
        link_id = link.id

    def healthy(method, _url, **_kwargs):
        assert method == "GET"
        return _FakeResponse({
            "key": "REST-8",
            "fields": {"summary": "Recovered summary",
                       "status": {"name": "Open"}}})

    monkeypatch.setattr(
        "testorchestrator.tm.issue_svc.requests.request", healthy)
    response = client.post(
        f"/tm/projects/{scenario['project']}/issues/{link_id}/retry",
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        link = db.session.get(TMIssueLink, link_id)
        assert link.sync_state == SYNC_SYNCED
        assert link.sync_attempts == 2
        assert link.summary == "Recovered summary"
        assert link.status == "Open"
        messages = [row.message for row in OperationalLog.query.filter_by(
            component="tm.issue_tracker").all()]
        assert any("still" not in message and "retry succeeded" in message
                   for message in messages)


def test_viewer_cannot_manage_issue_links(client, app, scenario):
    _add_connection(app, scenario["project"])
    _record(client, scenario, "failed")
    execution_id = _execution_id(app)
    with app.app_context():
        viewer = User.query.filter_by(username="po").one()
        viewer.tm_access = True
        db.session.add(TMProjectMember(
            project_id=scenario["project"], user_id=viewer.id,
            project_role="viewer", added_by="admin"))
        db.session.commit()

    login(client, "po")
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute?build={scenario['build']}")
    assert page.status_code == 200
    assert b"Link or create issue" not in page.data
    response = client.post(_issue_post_url(scenario, execution_id), data={
        "action": "link", "external_id": "ABC-126"})
    assert response.status_code == 403
    with app.app_context():
        assert TMIssueLink.query.count() == 0


def test_plan_role_override_controls_issue_link_permission(client, app,
                                                           scenario):
    """ACC-31: the effective plan role, not only the project role, applies
    to issue-link mutations because executions are plan-scoped objects."""
    _add_connection(app, scenario["project"])
    _record(client, scenario, "failed")
    execution_id = _execution_id(app)
    with app.app_context():
        viewer = User.query.filter_by(username="po").one()
        viewer.tm_access = True
        member = TMProjectMember(
            project_id=scenario["project"], user_id=viewer.id,
            project_role="viewer", added_by="admin")
        db.session.add(member)
        db.session.flush()
        db.session.add(TMMemberPlan(
            member_id=member.id, plan_id=scenario["plan"],
            role_override="tester"))
        db.session.commit()

    login(client, "po")
    response = client.post(_issue_post_url(scenario, execution_id), data={
        "action": "link", "external_id": "ABC-129"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"Issue ABC-129 linked" in response.data
    with app.app_context():
        assert TMIssueLink.query.count() == 1


def test_assigned_only_tester_cannot_manage_unassigned_execution_links(
        client, app, scenario):
    """ACC-32 applies to link mutation endpoints, not only execution pages."""
    _add_connection(app, scenario["project"])
    _record(client, scenario, "failed")
    execution_id = _execution_id(app)
    client.post(_issue_post_url(scenario, execution_id), data={
        "action": "link", "external_id": "ABC-128"},
        follow_redirects=True)
    with app.app_context():
        link = TMIssueLink.query.one()
        link_id = link.id
        entry = TMPlanEntry.query.filter_by(
            plan_id=scenario["plan"], case_id=scenario["case"]).one()
        project = db.session.get(TMProject, scenario["project"])
        project.opt_tester_assigned_only = True
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project.id, user_id=tester.id,
            project_role="tester", added_by="admin"))
        db.session.commit()
        tester_id = tester.id
        entry_id = entry.id

    login(client, "tester")
    assert client.post(
        f"/tm/projects/{scenario['project']}/issues/{link_id}/retry"
    ).status_code == 404
    assert client.post(
        f"/tm/projects/{scenario['project']}/issues/{link_id}/unlink"
    ).status_code == 404
    case_page = client.get(
        f"/tm/projects/{scenario['project']}/cases/{scenario['case']}"
    ).get_data(as_text=True)
    assert "ABC-128" not in case_page
    rep37 = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=issues_per_case").get_data(as_text=True)
    assert "ABC-128" not in rep37
    with app.app_context():
        assert TMIssueLink.query.count() == 1
        db.session.add(TMAssignment(
            entry_id=entry_id, build_id=scenario["build"],
            platform_id=None, user_id=tester_id, assigned_by="admin"))
        db.session.commit()
    rep37 = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=issues_per_case").get_data(as_text=True)
    assert "ABC-128" in rep37
    assert client.post(
        f"/tm/projects/{scenario['project']}/issues/{link_id}/unlink"
    ).status_code == 302
    with app.app_context():
        assert TMIssueLink.query.count() == 0


def test_execution_delete_removes_only_local_issue_links(client, app,
                                                         scenario):
    _add_connection(app, scenario["project"])
    _record(client, scenario, "failed")
    execution_id = _execution_id(app)
    client.post(_issue_post_url(scenario, execution_id), data={
        "action": "link", "external_id": "ABC-127"},
        follow_redirects=True)
    with app.app_context():
        assert TMIssueLink.query.count() == 1
        admin = User.query.filter_by(username="admin").one()
        secret = TMAPIToken.new_secret()
        db.session.add(TMAPIToken(
            user_id=admin.id, name="issue cleanup test",
            token_hash=TMAPIToken.digest(secret),
            expires_at=utcnow() + timedelta(days=1)))
        db.session.commit()

    report = client.get(
        f"/tm/api/v1/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports/issues_per_case",
        headers={"Authorization": f"Bearer {secret}"})
    assert report.status_code == 200
    assert report.get_json()["rows"][0][3] == "ABC-127"
    assert report.get_json()["data"]["issue_rows"][0]["issue_links"][0][
        "external_id"] == "ABC-127"

    response = client.delete(f"/tm/api/v1/executions/{execution_id}",
                             headers={"Authorization": f"Bearer {secret}"})
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(TMExecution, execution_id) is None
        assert TMIssueLink.query.count() == 0
