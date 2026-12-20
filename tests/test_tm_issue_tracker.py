"""Issue tracker integration tests (main spec §7.13)."""

from datetime import timedelta

import pytest
import requests

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLog
from testorchestrator.models import AuditEvent, User
from testorchestrator.secrets_store import store_secret
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.exec_models import TMExecution
from testorchestrator.tm.issue_models import (
    SYNC_FAILED, SYNC_NOT_REQUIRED, SYNC_SYNCED, TRACKER_BUGZILLA,
    TRACKER_GITHUB, TRACKER_GITLAB, TRACKER_JIRA_CLOUD, TRACKER_JIRA_DC,
    TRACKER_LINK_ONLY, TRACKER_MANTIS, TRACKER_REDMINE, TRACKER_REST,
    TRACKER_YOUTRACK, TMIssueLink, TMIssueTrackerConnection,
    TMIssueTrackerProjectMapping)
from testorchestrator.tm.issue_svc import (TrackerConfigError, adapter_for,
                                           process_issue_sync,
                                           validate_mapping_json)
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
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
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
        "reason": "test configuration change",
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
    def __init__(self, payload, status_code=200, headers=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}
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
        "testorchestrator.tm.issue_adapter_base.requests.request", fake_request)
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
        "testorchestrator.tm.issue_adapter_base.requests.request", outage)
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
        assert failure_logs >= 1
        link_id = link.id

    def healthy(method, _url, **_kwargs):
        assert method == "GET"
        return _FakeResponse({
            "key": "REST-8",
            "fields": {"summary": "Recovered summary",
                       "status": {"name": "Open"}}})

    monkeypatch.setattr(
        "testorchestrator.tm.issue_adapter_base.requests.request", healthy)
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
                             headers={"Authorization": f"Bearer {secret}"},
                             json={"reason": "execution cleanup test reason"})
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(TMExecution, execution_id) is None
        assert TMIssueLink.query.count() == 0


def _native_pair(tracker_type, tracker_project="ABC", issue_type="Bug"):
    connection = TMIssueTrackerConnection(
        name="Native", tracker_type=tracker_type,
        base_url="https://tracker.example", issue_url_template="",
        lookup_url_template="", create_url_template="",
        field_mapping_json="{}", created_by="admin")
    mapping = TMIssueTrackerProjectMapping(
        project_id="project", connection_id="connection",
        tracker_project=tracker_project, issue_type=issue_type,
        field_mapping_json="{}", created_by="admin")
    return connection, mapping


def _native_context(mapping):
    return {
        "summary": "Checkout regression",
        "description": "Execution evidence",
        "issue_mapping": mapping,
        "case_identifier": "ISS-TC-0001", "case_version": 1,
        "build_name": "b1", "platform_name": "linux",
        "back_link": "https://orchestrator.example/tm/result",
    }


def _create_response(tracker_type):
    if tracker_type in (TRACKER_JIRA_CLOUD, TRACKER_JIRA_DC):
        return {"key": "ABC-42"}
    if tracker_type == TRACKER_GITHUB:
        return {"number": 42, "title": "Checkout regression",
                "state": "open", "html_url": "https://github.example/acme/widgets/issues/42"}
    if tracker_type == TRACKER_GITLAB:
        return {"iid": 42, "title": "Checkout regression", "state": "opened",
                "web_url": "https://gitlab.example/group/project/-/issues/42"}
    if tracker_type == TRACKER_REDMINE:
        return {"issue": {"id": 42, "subject": "Checkout regression"}}
    if tracker_type == TRACKER_MANTIS:
        return {"issue": {"id": 42, "summary": "Checkout regression"}}
    if tracker_type == TRACKER_BUGZILLA:
        return {"id": 42}
    return {"id": "42-x", "idReadable": "ABC-42", "summary": "Checkout regression"}


def _capture_native_create(app, monkeypatch, tracker_type,
                           tracker_project="ABC", issue_type="Bug"):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("json"), kwargs))
        return _FakeResponse(_create_response(tracker_type))

    monkeypatch.setattr(
        "testorchestrator.tm.issue_adapter_base.requests.request", fake_request)
    with app.app_context():
        connection, mapping = _native_pair(
            tracker_type, tracker_project, issue_type)
        if tracker_type == TRACKER_GITHUB:
            connection.base_url = "https://api.github.com"
        result = adapter_for(connection).create(
            connection, _native_context(mapping))
    return calls[-1], result


def _assert_bounded_create_call(call):
    method, _url, _payload, kwargs = call
    assert method == "POST"
    assert kwargs["timeout"] == (3.0, 8.0)
    assert kwargs["verify"] is True
    assert kwargs["allow_redirects"] is False


def test_jira_cloud_create_uses_v3_adf_shape(app, monkeypatch):
    call, result = _capture_native_create(
        app, monkeypatch, TRACKER_JIRA_CLOUD)
    method_url, url, payload, _kwargs = call
    _assert_bounded_create_call(call)
    assert method_url == "POST"
    assert result["external_id"] == "ABC-42"
    assert url == "https://tracker.example/rest/api/3/issue"
    description = payload["fields"]["description"]
    assert description["type"] == "doc"
    assert description["content"][0]["content"][0]["text"] == "Execution evidence"


def test_jira_datacenter_create_uses_v2_plain_text_shape(app, monkeypatch):
    call, result = _capture_native_create(
        app, monkeypatch, TRACKER_JIRA_DC)
    _assert_bounded_create_call(call)
    assert result["external_id"] == "ABC-42"
    assert call[1] == "https://tracker.example/rest/api/2/issue"
    assert call[2]["fields"]["description"] == "Execution evidence"


def test_github_create_uses_repository_issue_shape(app, monkeypatch):
    call, result = _capture_native_create(
        app, monkeypatch, TRACKER_GITHUB, "acme/widgets", "Bug")
    _assert_bounded_create_call(call)
    assert result["external_id"] == "42"
    assert call[1] == "https://api.github.com/repos/acme/widgets/issues"
    assert call[2]["title"] == "Checkout regression"
    assert call[2]["body"] == "Execution evidence"
    assert call[2]["type"] == "Bug"


def test_gitlab_create_uses_encoded_project_issue_shape(app, monkeypatch):
    call, result = _capture_native_create(
        app, monkeypatch, TRACKER_GITLAB, "group/project", "task")
    _assert_bounded_create_call(call)
    assert result["external_id"] == "42"
    assert call[1] == "https://tracker.example/api/v4/projects/group%2Fproject/issues"
    assert call[2]["issue_type"] == "task"


def test_redmine_create_uses_nested_issue_shape(app, monkeypatch):
    call, result = _capture_native_create(
        app, monkeypatch, TRACKER_REDMINE, "alpha", "2")
    _assert_bounded_create_call(call)
    assert result["external_id"] == "42"
    assert call[1] == "https://tracker.example/issues.json"
    assert call[2]["issue"]["project_id"] == "alpha"
    assert call[2]["issue"]["tracker_id"] == 2


def test_mantis_create_uses_rest_issue_shape(app, monkeypatch):
    call, result = _capture_native_create(
        app, monkeypatch, TRACKER_MANTIS, "alpha", "General")
    _assert_bounded_create_call(call)
    assert result["external_id"] == "42"
    assert call[1] == "https://tracker.example/api/rest/issues"
    assert call[2]["project"] == {"name": "alpha"}
    assert call[2]["category"] == {"name": "General"}


def test_bugzilla_create_uses_product_component_shape(app, monkeypatch):
    call, result = _capture_native_create(
        app, monkeypatch, TRACKER_BUGZILLA, "Product", "Core")
    _assert_bounded_create_call(call)
    assert result["external_id"] == "42"
    assert call[1] == "https://tracker.example/rest/bug"
    assert call[2]["product"] == "Product"
    assert call[2]["component"] == "Core"


def test_youtrack_create_uses_project_entity_shape(app, monkeypatch):
    call, result = _capture_native_create(
        app, monkeypatch, TRACKER_YOUTRACK, "0-1", "")
    _assert_bounded_create_call(call)
    assert result["external_id"] == "ABC-42"
    assert call[1].startswith("https://tracker.example/api/issues")
    assert call[2]["project"] == {"id": "0-1"}


def _lookup_payload(url):
    if "/rest/api/3/issue/" in url or "/rest/api/2/issue/" in url:
        return {"key": "ABC-42", "fields": {
            "summary": "Native summary",
            "status": {"name": "Done"}, "resolution": {"name": "Fixed"}}}
    if "/repos/acme/widgets/issues/" in url:
        return {"number": 42, "title": "Native summary", "state": "closed",
                "html_url": "https://github.example/acme/widgets/issues/42"}
    if "/api/v4/projects/" in url:
        return {"iid": 42, "title": "Native summary", "state": "closed",
                "web_url": "https://gitlab.example/group/project/-/issues/42"}
    if "/issues/42.json" in url:
        return {"issue": {"id": 42, "subject": "Native summary",
                          "status": {"name": "Closed", "is_closed": True}}}
    if "/api/rest/issues/42" in url:
        return {"issue": {"id": 42, "summary": "Native summary",
                          "status": {"name": "resolved"},
                          "resolution": {"name": "fixed"}}}
    if "/rest/bug/42" in url:
        return {"bugs": [{"id": 42, "summary": "Native summary",
                          "status": "RESOLVED", "resolution": "FIXED"}]}
    return {"id": "42-x", "idReadable": "ABC-42", "summary": "Native summary",
            "customFields": [{"name": "State", "value": {
                "name": "Fixed", "isResolved": True}}]}


def test_native_adapters_lookup_summary_status_and_resolved_flag(
        app, monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        return _FakeResponse(_lookup_payload(url))

    monkeypatch.setattr(
        "testorchestrator.tm.issue_adapter_base.requests.request", fake_request)
    specs = [
        (TRACKER_JIRA_CLOUD, "ABC", "ABC-42"),
        (TRACKER_JIRA_DC, "ABC", "ABC-42"),
        (TRACKER_GITHUB, "acme/widgets", "42"),
        (TRACKER_GITLAB, "group/project", "42"),
        (TRACKER_REDMINE, "alpha", "42"),
        (TRACKER_MANTIS, "alpha", "42"),
        (TRACKER_BUGZILLA, "Product", "42"),
        (TRACKER_YOUTRACK, "0-1", "ABC-42"),
    ]
    with app.app_context():
        for tracker_type, tracker_project, external_id in specs:
            connection, mapping = _native_pair(
                tracker_type, tracker_project, "")
            if tracker_type == TRACKER_GITHUB:
                connection.base_url = "https://api.github.com"
            monkeypatch.setattr(
                "testorchestrator.tm.issue_native._mapping_for_project",
                lambda _connection, _project, current=mapping: current)
            result = adapter_for(connection).lookup(
                connection, external_id, project=object())
            assert result["summary"] == "Native summary"
            assert result["status"]
            assert result["resolved"] is True
            assert calls[-1][0] == "GET"


def test_issue_form_prefills_failed_step_expected_and_actual(
        client, app, scenario):
    _add_connection(app, scenario["project"], TRACKER_REST)
    response = client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case']}/record",
        data={"build_id": scenario["build"], "status": "failed",
              "notes": "overall failure",
              "step_status": ["passed", "failed"],
              "step_actual": ["", "checkout total missing"]},
        follow_redirects=True)
    assert response.status_code == 200
    execution_id = _execution_id(app)

    page = client.get(_issue_post_url(scenario, execution_id))
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Failed step:" in html
    assert "2. pay" in html
    assert "Expected: success" in html
    assert "Actual: checkout total missing" in html
    assert "Build: b1" in html
    assert "connection test — link-only" in html


def test_native_mapping_is_saved_only_after_successful_test_call(
        client, app, scenario, monkeypatch):
    with app.app_context():
        connection = TMIssueTrackerConnection(
            name="Jira", tracker_type=TRACKER_JIRA_CLOUD,
            base_url="https://jira.example", created_by="admin")
        db.session.add(connection)
        db.session.commit()
        connection_id = connection.id
    state = {"ok": True}
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        if state["ok"] and url.endswith("/rest/api/3/issuetype"):
            return _FakeResponse([{"name": "Bug", "id": "1"}])
        if state["ok"]:
            return _FakeResponse({"key": "ABC", "name": "Alpha project"})
        return _FakeResponse({"errorMessages": ["missing"]}, status_code=404)

    monkeypatch.setattr(
        "testorchestrator.tm.issue_adapter_base.requests.request", fake_request)
    url = f"/tm/projects/{scenario['project']}/issue-tracker/mapping"
    response = client.post(url, data={
        "action": "save", "connection_id": connection_id,
        "tracker_project": "ABC", "issue_type": "Bug",
        "field_mapping_json": "{}", "reason": "test configuration change"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"mapping saved after a successful test call" in response.data
    assert ("GET", "https://jira.example/rest/api/3/project/ABC") in calls
    assert calls[-1] == (
        "GET", "https://jira.example/rest/api/3/issuetype")
    with app.app_context():
        mapping = TMIssueTrackerProjectMapping.query.one()
        assert mapping.tracker_project == "ABC"
        assert mapping.issue_type == "Bug"
        project = db.session.get(TMProject, scenario["project"])
        assert project.issue_tracker_connection_id == connection_id
        audit_details = [row.detail for row in AuditEvent.query.filter_by(
            event="tm.issue_tracker.adapter_call").all()]
        assert any("mapping-test succeeded" in detail for detail in audit_details)

    state["ok"] = False
    response = client.post(url, data={
        "action": "save", "connection_id": connection_id,
        "tracker_project": "BAD", "issue_type": "Bug",
        "field_mapping_json": "{}", "reason": "test configuration change"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"mapping was not saved because the test call failed" in response.data
    with app.app_context():
        mapping = TMIssueTrackerProjectMapping.query.one()
        assert mapping.tracker_project == "ABC"
        audit_details = [row.detail for row in AuditEvent.query.filter_by(
            event="tm.issue_tracker.adapter_call").all()]
        assert any("mapping-test failed" in detail for detail in audit_details)


def test_mapping_form_loads_remote_project_and_issue_type_choices(
        client, app, scenario, monkeypatch):
    with app.app_context():
        connection = TMIssueTrackerConnection(
            name="Jira choices", tracker_type=TRACKER_JIRA_CLOUD,
            base_url="https://jira.example", created_by="admin")
        db.session.add(connection)
        db.session.commit()
        connection_id = connection.id
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        if url.endswith("/rest/api/3/project"):
            return _FakeResponse([{"key": "ABC", "name": "Alpha project"}])
        if url.endswith("/rest/api/3/issuetype"):
            return _FakeResponse([{"id": "1", "name": "Bug"}])
        return _FakeResponse({}, status_code=404)

    monkeypatch.setattr(
        "testorchestrator.tm.issue_adapter_base.requests.request", fake_request)
    response = client.post(
        f"/tm/projects/{scenario['project']}/issue-tracker/mapping", data={
            "action": "choices", "connection_id": connection_id,
            "tracker_project": "", "issue_type": "",
            "field_mapping_json": "{}"})
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'value="ABC"' in html
    assert "Alpha project" in html
    assert 'value="Bug"' in html
    assert ("GET", "https://jira.example/rest/api/3/project") in calls
    assert ("GET", "https://jira.example/rest/api/3/issuetype") in calls
    with app.app_context():
        assert TMIssueTrackerProjectMapping.query.count() == 0


def test_project_delete_removes_issue_tracker_mapping(client, app, scenario):
    with app.app_context():
        connection = TMIssueTrackerConnection(
            name="Delete mapping tracker", tracker_type=TRACKER_JIRA_DC,
            base_url="https://jira.example", created_by="admin")
        db.session.add(connection)
        db.session.flush()
        project = db.session.get(TMProject, scenario["project"])
        project.issue_tracker_connection_id = connection.id
        db.session.add(TMIssueTrackerProjectMapping(
            project_id=project.id, connection_id=connection.id,
            tracker_project="ABC", issue_type="Bug",
            field_mapping_json="{}", created_by="admin"))
        db.session.commit()

    client.post(f"/tm/projects/{scenario['project']}/status",
                data={"status": "closed", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{scenario['project']}/status",
                data={"status": "archived", "reason": "test lifecycle reason"}, follow_redirects=True)
    response = client.post(f"/tm/projects/{scenario['project']}/delete",
                           data={"confirm_code": "ISS", "reason": "test lifecycle reason"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert TMIssueTrackerProjectMapping.query.count() == 0
        assert db.session.get(TMProject, scenario["project"]) is None


def test_scheduler_sync_honours_rate_limit_backoff_and_lookup_cache(
        client, app, scenario, monkeypatch):
    _add_connection(app, scenario["project"], TRACKER_REST)
    _record(client, scenario, "failed")
    execution_id = _execution_id(app)
    with app.app_context():
        connection = TMIssueTrackerConnection.query.one()
        link = TMIssueLink(
            project_id=scenario["project"], connection_id=connection.id,
            execution_id=execution_id, case_id=scenario["case"],
            external_id="REST-99", summary="", status="",
            created_by="admin")
        db.session.add(link)
        db.session.commit()
        link_id = link.id
    responses = [
        _FakeResponse({}, status_code=429, headers={"Retry-After": "120"}),
        _FakeResponse({"key": "REST-99", "fields": {
            "summary": "Synced", "status": {"name": "Open"}}}),
    ]
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        return responses.pop(0)

    monkeypatch.setattr(
        "testorchestrator.tm.issue_adapter_base.requests.request", fake_request)
    with app.app_context():
        assert process_issue_sync() == 1
        link = db.session.get(TMIssueLink, link_id)
        assert link.sync_state == SYNC_FAILED
        assert (link.next_sync_at - link.last_sync_at).total_seconds() == 120
        assert len(calls) == 1

        link.next_sync_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
        assert process_issue_sync() == 1
        link = db.session.get(TMIssueLink, link_id)
        assert link.sync_state == SYNC_SYNCED
        assert link.summary == "Synced"
        assert (link.next_sync_at - link.last_sync_at).total_seconds() == 300
        assert len(calls) == 2

        assert process_issue_sync() == 0
        assert len(calls) == 2


def test_private_targets_require_explicit_admin_allowance_and_tls_is_default(
        client, app):
    login(client, "admin")
    response = client.post("/tm/settings/issue-trackers", data={
        "reason": "test configuration change",
        "action": "create", "name": "Malformed tracker",
        "tracker_type": "rest", "base_url": "http://[::1",
        "credential_ref": "", "issue_url_template": "/browse/{issue_id}",
        "lookup_url_template": "/rest/api/2/issue/{issue_id}",
        "create_url_template": "", "field_mapping_json": "{}"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"not a valid URL" in response.data

    response = client.post("/tm/settings/issue-trackers", data={
        "reason": "test configuration change",
        "action": "create", "name": "Internal tracker",
        "tracker_type": "rest", "base_url": "http://127.0.0.1:9000",
        "credential_ref": "", "issue_url_template": "/browse/{issue_id}",
        "lookup_url_template": "/rest/api/2/issue/{issue_id}",
        "create_url_template": "", "field_mapping_json": "{}"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"private, loopback or link-local" in response.data
    with app.app_context():
        assert TMIssueTrackerConnection.query.count() == 0

    response = client.post("/tm/settings/issue-trackers", data={
        "reason": "test configuration change",
        "action": "create", "name": "Internal tracker",
        "tracker_type": "rest", "base_url": "http://127.0.0.1:9000",
        "credential_ref": "", "issue_url_template": "/browse/{issue_id}",
        "lookup_url_template": "/rest/api/2/issue/{issue_id}",
        "create_url_template": "", "field_mapping_json": "{}",
        "allow_private_network": "1"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        connection = TMIssueTrackerConnection.query.one()
        assert connection.allow_private_network is True
        assert connection.tls_verify is True

    response = client.post("/tm/settings/issue-trackers", data={
        "reason": "test configuration change",
        "action": "create", "name": "TLS-disabled tracker",
        "tracker_type": "rest", "base_url": "https://tracker.example",
        "credential_ref": "", "issue_url_template": "/browse/{issue_id}",
        "lookup_url_template": "/rest/api/2/issue/{issue_id}",
        "create_url_template": "", "field_mapping_json": "{}",
        "tls_verify": "0"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        connection = TMIssueTrackerConnection.query.filter_by(
            name="TLS-disabled tracker").one()
        assert connection.tls_verify is False


def test_native_credentials_use_vendor_documented_auth_without_exposure(
        app, monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if url.endswith("/myself") or url.endswith("/api/users/me?fields=login"):
            return _FakeResponse({"displayName": "Tracker User", "login": "tracker"})
        if "/rate_limit" in url:
            return _FakeResponse({"resources": {"core": {"limit": 5000}}})
        if "/api/v4/version" in url or "/rest/version" in url:
            return _FakeResponse({"version": "1"})
        return _FakeResponse({"projects": []})

    monkeypatch.setattr(
        "testorchestrator.tm.issue_adapter_base.requests.request", fake_request)
    specs = [
        (TRACKER_JIRA_CLOUD, "user-pass", None, None),
        (TRACKER_GITHUB, "token", "Authorization", "Bearer vendor-token"),
        (TRACKER_GITLAB, "token", "PRIVATE-TOKEN", "vendor-token"),
        (TRACKER_REDMINE, "token", "X-Redmine-API-Key", "vendor-token"),
        (TRACKER_MANTIS, "token", "Authorization", "vendor-token"),
        (TRACKER_BUGZILLA, "token", "X-Bugzilla-API-Key", "vendor-token"),
        (TRACKER_YOUTRACK, "token", "Authorization", "Bearer vendor-token"),
    ]
    with app.app_context():
        store_secret(app, "itg-basic", "runtime", "user:pass")
        store_secret(app, "itg-token", "runtime", "vendor-token")
        for tracker_type, secret_kind, header, expected in specs:
            connection, _mapping = _native_pair(tracker_type)
            connection.credential_ref = (
                "itg-basic" if secret_kind == "user-pass" else "itg-token")
            result = adapter_for(connection).test_connection(connection)
            assert result["ok"] is True
            headers = calls[-1][2]["headers"]
            if header is None:
                assert calls[-1][2]["auth"] == ("user", "pass")
                assert "pass" not in str(headers)
            else:
                assert headers[header] == expected
        log_text = " ".join(
            row.message + " " + (row.details or "") for row in OperationalLog.query.all())
        assert "vendor-token" not in log_text
        assert "user:pass" not in log_text


def test_issue_tracker_mapping_screen_requires_project_manager_role(
        client, app, scenario):
    with app.app_context():
        for username, project_role in (
                ("tester", "tester"), ("test_manager", "test_manager")):
            user = User.query.filter_by(username=username).one()
            user.tm_access = True
            db.session.add(TMProjectMember(
                project_id=scenario["project"], user_id=user.id,
                project_role=project_role, added_by="admin"))
        db.session.commit()

    login(client, "tester")
    assert client.get(
        f"/tm/projects/{scenario['project']}/issue-tracker/mapping"
    ).status_code == 403
    login(client, "test_manager")
    assert client.get(
        f"/tm/projects/{scenario['project']}/issue-tracker/mapping"
    ).status_code == 200


def test_issue_tracker_field_mapping_rejects_credential_keys():
    with pytest.raises(TrackerConfigError):
        validate_mapping_json('{"fields": {"api_token": "plaintext"}}')
    with pytest.raises(TrackerConfigError):
        validate_mapping_json('{"create": {"nested": {"password": "x"}}}')
    assert validate_mapping_json('{"fields": {"priority": "High"}}')
