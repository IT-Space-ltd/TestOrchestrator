"""Delta2 ERS external requirement source tests.

All remote systems are in-process HTTP fakes. These tests intentionally do
not claim live Jira/GitHub/GitLab/Redmine integration behaviour.
"""

from datetime import timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.ers_models import (
    OUTCOME_CHANGE, OUTCOME_CREATE, OUTCOME_ERROR, OUTCOME_OBSOLETE,
    OUTCOME_UNCHANGED, RUN_COMPLETED, RUN_FAILED, RUN_PREVIEW,
    SOURCE_GENERIC_REST, SOURCE_GITHUB, SOURCE_GITLAB, SOURCE_JIRA,
    SOURCE_REDMINE,
    TMRequirementSourceBinding, TMRequirementSourceConnection,
    TMRequirementSourceItem, TMRequirementSyncRun)
from testorchestrator.tm.ers_svc import (aware, fetch_remote_items,
                                           process_requirement_source_sync)
from testorchestrator.tm.kw_routes import keywords_of_requirement
from testorchestrator.tm.models import (TMKeyword, TMProject, TMProjectMember,
                                        TMReqCaseLink, TMRequirement,
                                        TMRequirementKeyword,
                                        TMRequirementSpecification,
                                        TMRequirementStatus,
                                        TMRequirementType, TMTestCase,
                                        TMTestCaseVersion, utcnow)
from testorchestrator.models import User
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


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status
        self.headers = {}
        self.content = b"json"

    def json(self):
        return self._payload


def fake_items(monkeypatch, pages):
    """Queue in-process JSON responses for requests.request."""
    calls = []
    remaining = list(pages)

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        payload = remaining.pop(0) if remaining else {"items": []}
        return payload if isinstance(payload, FakeResponse) else FakeResponse(payload)

    monkeypatch.setattr(
        "testorchestrator.tm.issue_adapter_base.requests.request", fake_request)
    return calls


def item(key, title, description="desc", status="open", priority="high",
         kind="story", closed=False):
    return {
        "key": key, "summary": title, "description": description,
        "state": status, "priority": priority, "kind": kind,
        "url": f"https://ers.example/items/{key}", "closed": closed,
    }


def generic_payload(rows):
    return {"items": rows}


def make_world(app):
    with app.app_context():
        project = TMProject(code="ERS", name="ERS project", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        manager = User.query.filter_by(username="test_manager").one()
        db.session.add(TMProjectMember(project_id=project.id, user_id=manager.id))
        spec = TMRequirementSpecification(
            project_id=project.id, title="Product requirements",
            created_by="admin")
        db.session.add(spec)
        db.session.flush()
        connection = TMRequirementSourceConnection(
            name="Requirements service", source_type=SOURCE_GENERIC_REST,
            base_url="https://ers.example",
            list_url_template="/requirements?query={query}",
            field_mapping_json=(
                '{"items_path":"items","fields":{"identifier":"key",'
                '"title":"summary","description":"description","status":"state",'
                '"priority":"priority","type":"kind","url":"url","closed":"closed"}}'
            ),
            created_by="admin")
        db.session.add(connection)
        db.session.commit()
        return {"project": project.id, "spec": spec.id,
                "connection": connection.id}


def make_binding(app, ids, interval=0):
    with app.app_context():
        binding = TMRequirementSourceBinding(
            project_id=ids["project"], specification_id=ids["spec"],
            connection_id=ids["connection"], source_query="requirements",
            field_mapping_json="{}", schedule_interval_minutes=interval,
            created_by="test_manager")
        db.session.add(binding)
        db.session.commit()
        return binding.id


def sync_and_confirm(client, app, ids, binding_id, unattended=False):
    client.post(
        f"/tm/projects/{ids['project']}/requirements/source-bindings/{binding_id}/sync",
        follow_redirects=False)
    with app.app_context():
        run = TMRequirementSyncRun.query.order_by(
            TMRequirementSyncRun.created_at.desc()).first()
        run_id = run.id
    data = {"reason": "test synchronization reason"}
    if unattended:
        data["unattended"] = "1"
    return client.post(
        f"/tm/projects/{ids['project']}/requirements/source-runs/{run_id}/confirm",
        data=data, follow_redirects=True), run_id


def test_admin_connection_settings_and_manager_binding_permissions(client, app):
    ids = make_world(app)
    login(client, "test_manager")
    assert client.get("/tm/settings/requirement-sources").status_code == 403

    login(client, "admin")
    response = client.post("/tm/settings/requirement-sources", data={
        "reason": "test configuration change",
        "action": "create", "name": "External requirements",
        "source_type": "generic_rest", "base_url": "https://ers.example",
        "credential_ref": "", "list_url_template": "/requirements?query={query}",
        "field_mapping_json": "{}", "tls_verify": "1", "active": "1"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"External requirements" in response.data
    assert b"secret values are never shown" in response.data

    login(client, "test_manager")
    response = client.post(
        f"/tm/projects/{ids['project']}/requirements/specifications/{ids['spec']}/sources",
        data={"action": "create", "connection_id": ids["connection"],
              "query": "requirements", "field_mapping_json": "{}",
              "schedule_interval_minutes": "0", "active": "1"},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"first synchronization requires preview confirmation" in response.data
    with app.app_context():
        binding = TMRequirementSourceBinding.query.filter_by(
            specification_id=ids["spec"]).one()
        assert binding.preview_required is True
        assert binding.unattended is False


def test_first_sync_requires_preview_then_creates_backlinked_mastered_requirement(
        client, app, monkeypatch):
    ids = make_world(app)
    binding_id = make_binding(app, ids)
    fake_items(monkeypatch, [generic_payload([
        item("EXT-1", "External login", "User can log in")])])
    login(client, "test_manager")

    response = client.post(
        f"/tm/projects/{ids['project']}/requirements/source-bindings/{binding_id}/sync",
        follow_redirects=True)
    assert response.status_code == 200
    assert b"Preview confirmation required" in response.data
    with app.app_context():
        assert TMRequirement.query.count() == 0
        run = TMRequirementSyncRun.query.one()
        assert run.status == RUN_PREVIEW
        assert run.counts()[OUTCOME_CREATE] == 1
        run_id = run.id

    response = client.post(
        f"/tm/projects/{ids['project']}/requirements/source-runs/{run_id}/confirm",
        data={"unattended": "1", "reason": "test synchronization reason"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        req = TMRequirement.query.one()
        version = req.version_row()
        link = TMRequirementSourceItem.query.one()
        binding = db.session.get(TMRequirementSourceBinding, binding_id)
        assert version.title == "External login"
        assert version.description == "User can log in"
        assert version.change_note.startswith("created from external source")
        assert req.type == TMRequirementType.FUNCTIONAL
        assert req.priority == "high"
        assert req.status == TMRequirementStatus.VALID
        assert link.external_id == "EXT-1"
        assert link.external_url == "https://ers.example/items/EXT-1"
        assert binding.preview_required is False
        assert binding.unattended is True
        req_id = req.id

    response = client.get(
        f"/tm/projects/{ids['project']}/requirements/{req_id}")
    assert b"External source master" in response.data
    assert b"https://ers.example/items/EXT-1" in response.data
    response = client.post(
        f"/tm/projects/{ids['project']}/requirements/{req_id}/edit", data={
            "title": "Local overwrite", "description": "local",
            "type": "interface", "status": "draft", "priority": "low",
            "owner": "local-owner", "external_ref": "local-ref"},
        follow_redirects=True)
    assert b"mastered by the external requirement source" in response.data
    with app.app_context():
        db.session.expire_all()
        req = TMRequirement.query.one()
        assert req.version_row().title == "External login"
        assert req.priority == "high"
        assert req.owner == ""

    response = client.post(
        f"/tm/projects/{ids['project']}/requirements/{req_id}/edit", data={
            "owner": "browser-owner", "external_ref": "local-reference"},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        db.session.expire_all()
        req = TMRequirement.query.one()
        assert req.owner == "browser-owner"
        assert req.external_ref == "local-reference"
        assert req.version_row().title == "External login"
        assert req.priority == "high"


def test_configuration_change_invalidates_unconfirmed_preview(client, app, monkeypatch):
    ids = make_world(app)
    binding_id = make_binding(app, ids)
    fake_items(monkeypatch, [generic_payload([
        item("STALE-1", "Stale preview", "before configuration change")])])
    login(client, "test_manager")
    client.post(
        f"/tm/projects/{ids['project']}/requirements/source-bindings/{binding_id}/sync")
    with app.app_context():
        run = TMRequirementSyncRun.query.one()
        run_id = run.id

    response = client.post(
        f"/tm/projects/{ids['project']}/requirements/specifications/{ids['spec']}/sources",
        data={"action": "update", "binding_id": binding_id,
              "connection_id": ids["connection"], "query": "changed query",
              "field_mapping_json": "{}", "schedule_interval_minutes": "0",
              "active": "1"}, follow_redirects=True)
    assert response.status_code == 200

    response = client.post(
        f"/tm/projects/{ids['project']}/requirements/source-runs/{run_id}/confirm",
        data={"reason": "test synchronization reason"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"changed after this preview" in response.data
    assert b"Run synchronization again" in response.data
    with app.app_context():
        assert TMRequirement.query.count() == 0
        assert db.session.get(TMRequirementSyncRun, run_id).status == RUN_PREVIEW


def test_changed_items_version_without_touching_local_links_and_removed_items_obsolete(
        client, app, monkeypatch):
    ids = make_world(app)
    binding_id = make_binding(app, ids)
    fake_items(monkeypatch, [generic_payload([
        item("EXT-1", "External login", "User can log in")])])
    login(client, "test_manager")
    response, _run_id = sync_and_confirm(client, app, ids, binding_id)
    assert response.status_code == 200

    with app.app_context():
        req = TMRequirement.query.one()
        keyword = TMKeyword(project_id=ids["project"], name="local-keyword")
        case = TMTestCase(project_id=ids["project"],
                          identifier="ERS-TC-0001", created_by="admin")
        db.session.add_all([keyword, case])
        db.session.flush()
        db.session.add(TMTestCaseVersion(case_id=case.id, version=1,
                                         title="case", author="admin"))
        db.session.add(TMRequirementKeyword(keyword_id=keyword.id,
                                            requirement_id=req.id))
        db.session.add(TMReqCaseLink(requirement_id=req.id, case_id=case.id,
                                     requirement_version=1))
        req.owner = "local owner"
        db.session.commit()
        req_id = req.id

    fake_items(monkeypatch, [generic_payload([
        item("EXT-1", "External login changed", "New text", priority="critical",
             kind="interface requirement")])])
    response, change_run_id = sync_and_confirm(client, app, ids, binding_id)
    assert response.status_code == 200
    with app.app_context():
        run = db.session.get(TMRequirementSyncRun, change_run_id)
        assert run.status == RUN_COMPLETED
        assert run.counts()[OUTCOME_CHANGE] == 1
        req = db.session.get(TMRequirement, req_id)
        assert req.current_version == 2
        assert req.version_row().title == "External login changed"
        assert "synchronized from Requirements service" in req.version_row().change_note
        assert req.priority == "critical"
        assert req.type == TMRequirementType.INTERFACE
        assert req.owner == "local owner"
        assert [row.name for row in keywords_of_requirement(req.id)] == ["local-keyword"]
        assert TMReqCaseLink.query.filter_by(requirement_id=req.id).count() == 1

    response = client.post(
        f"/tm/projects/{ids['project']}/requirements/{req_id}/versions/2/delete",
        follow_redirects=True)
    assert response.status_code == 200
    assert b"external requirement source is the master" in response.data
    with app.app_context():
        assert db.session.get(TMRequirement, req_id).version_row(2) is not None

    fake_items(monkeypatch, [generic_payload([])])
    response, obsolete_run_id = sync_and_confirm(client, app, ids, binding_id)
    assert response.status_code == 200
    with app.app_context():
        run = db.session.get(TMRequirementSyncRun, obsolete_run_id)
        assert run.counts()[OUTCOME_OBSOLETE] == 1
        req = db.session.get(TMRequirement, req_id)
        assert req is not None  # obsolete-never-delete
        assert req.status == TMRequirementStatus.OBSOLETE
        assert req.current_version == 2  # closure is a status transition, not content rewriting
        assert TMReqCaseLink.query.filter_by(requirement_id=req.id).count() == 1


def test_removed_item_reappearing_synchronizes_back_to_source_state(
        client, app, monkeypatch):
    ids = make_world(app)
    binding_id = make_binding(app, ids)
    original = item("EXT-RETURN", "Returning requirement", "source text")
    fake_items(monkeypatch, [generic_payload([original])])
    login(client, "test_manager")
    response, _ = sync_and_confirm(client, app, ids, binding_id)
    assert response.status_code == 200

    fake_items(monkeypatch, [generic_payload([])])
    response, _ = sync_and_confirm(client, app, ids, binding_id)
    assert response.status_code == 200
    with app.app_context():
        req = TMRequirement.query.one()
        assert req.status == TMRequirementStatus.OBSOLETE
        assert req.current_version == 1

    fake_items(monkeypatch, [generic_payload([original])])
    response, return_run_id = sync_and_confirm(client, app, ids, binding_id)
    assert response.status_code == 200
    with app.app_context():
        run = db.session.get(TMRequirementSyncRun, return_run_id)
        assert run.counts()[OUTCOME_CHANGE] == 1
        req = TMRequirement.query.one()
        assert req.status == TMRequirementStatus.VALID
        assert req.current_version == 2
        assert req.version_row().title == "Returning requirement"
        assert req.version_row().change_note.startswith("synchronized from")


def test_closed_source_item_versions_final_state_then_marks_obsolete(
        client, app, monkeypatch):
    ids = make_world(app)
    binding_id = make_binding(app, ids)
    fake_items(monkeypatch, [generic_payload([
        item("EXT-CLOSE", "Closable requirement", "open text")])])
    login(client, "test_manager")
    response, _ = sync_and_confirm(client, app, ids, binding_id)
    assert response.status_code == 200

    fake_items(monkeypatch, [generic_payload([
        item("EXT-CLOSE", "Closable requirement", "closed final text",
             status="Closed", closed=True)])])
    response, close_run_id = sync_and_confirm(client, app, ids, binding_id)
    assert response.status_code == 200
    with app.app_context():
        run = db.session.get(TMRequirementSyncRun, close_run_id)
        assert run.counts()[OUTCOME_OBSOLETE] == 1
        req = TMRequirement.query.one()
        assert req.status == TMRequirementStatus.OBSOLETE
        assert req.current_version == 2
        assert req.version_row().description == "closed final text"
        assert req.version_row().change_note.startswith("closed from")


def test_unattended_scheduled_sync_and_unchanged_log(client, app, monkeypatch):
    ids = make_world(app)
    binding_id = make_binding(app, ids, interval=60)
    fake_items(monkeypatch, [generic_payload([
        item("EXT-1", "External login", "User can log in")])])
    login(client, "test_manager")
    response, _ = sync_and_confirm(client, app, ids, binding_id, unattended=True)
    assert response.status_code == 200

    with app.app_context():
        binding = db.session.get(TMRequirementSourceBinding, binding_id)
        binding.next_sync_at = utcnow() - timedelta(minutes=1)
        db.session.commit()
    fake_items(monkeypatch, [generic_payload([
        item("EXT-1", "External login", "User can log in")])])
    with app.app_context():
        assert process_requirement_source_sync() == 1
        run = TMRequirementSyncRun.query.order_by(
            TMRequirementSyncRun.created_at.desc()).first()
        assert run.trigger == "schedule"
        assert run.status == RUN_COMPLETED
        assert run.confirmed_by == "system"
        assert run.counts()[OUTCOME_UNCHANGED] == 1
        binding = db.session.get(TMRequirementSourceBinding, binding_id)
        assert binding.next_sync_at is not None


def test_native_source_adapters_normalize_fake_vendor_payloads(app, monkeypatch):
    """Exercise all four native adapter wire shapes against in-process fakes."""
    payload_by_marker = {
        "/rest/api/2/search": {
            "issues": [{"key": "REQ-7", "fields": {
                "summary": "Jira requirement",
                "description": {"content": [{"content": [{"text": "ADF text"}]}]},
                "status": {"name": "Open"}, "priority": {"name": "High"},
                "issuetype": {"name": "Story"}}}], "total": 1},
        "/repos/acme/product/issues": [{
            "number": 12, "title": "GitHub requirement", "body": "Issue body",
            "state": "open", "html_url": "https://github.example/acme/product/issues/12",
            "labels": [{"name": "priority:high"}, {"name": "type:functional"}]}],
        "/api/v4/projects/acme%2Fproduct/issues": [{
            "iid": 8, "title": "GitLab requirement", "description": "Issue text",
            "state": "opened", "web_url": "https://gitlab.example/acme/product/-/issues/8",
            "labels": ["priority:critical", "type:interface"]}],
        "/issues.json": {"issues": [{
            "id": 44, "subject": "Redmine requirement", "description": "Tracker text",
            "status": {"name": "New", "is_closed": False},
            "priority": {"name": "High"}, "tracker": {"name": "Requirement"}}]},
    }

    def fake_request(_method, url, **_kwargs):
        for marker, payload in payload_by_marker.items():
            if marker in url:
                return FakeResponse(payload)
        raise AssertionError(f"unexpected fake source URL: {url}")

    monkeypatch.setattr(
        "testorchestrator.tm.issue_adapter_base.requests.request", fake_request)
    with app.app_context():
        project = TMProject(code="ERSN", name="native", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        spec = TMRequirementSpecification(
            project_id=project.id, title="Native sources", created_by="admin")
        db.session.add(spec)
        db.session.flush()
        configs = [
            (SOURCE_JIRA, "https://jira.example", "REQ"),
            (SOURCE_GITHUB, "https://github.example", "acme/product"),
            (SOURCE_GITLAB, "https://gitlab.example", "acme/product"),
            (SOURCE_REDMINE, "https://redmine.example", "product"),
        ]
        rows = []
        for source_type, base_url, query in configs:
            connection = TMRequirementSourceConnection(
                name=f"native-{source_type}", source_type=source_type,
                base_url=base_url, created_by="admin")
            db.session.add(connection)
            db.session.flush()
            binding = TMRequirementSourceBinding(
                project_id=project.id, specification_id=spec.id,
                connection_id=connection.id, source_query=query,
                created_by="admin")
            rows.append((source_type, fetch_remote_items(connection, binding)[0]))
        by_type = dict(rows)
        assert by_type[SOURCE_JIRA]["external_id"] == "REQ-7"
        assert by_type[SOURCE_JIRA]["description"] == "ADF text"
        assert by_type[SOURCE_GITHUB]["external_id"] == "#12"
        assert by_type[SOURCE_GITHUB]["priority"] == "high"
        assert by_type[SOURCE_GITLAB]["external_id"] == "#8"
        assert by_type[SOURCE_GITLAB]["type"] == "interface"
        assert by_type[SOURCE_REDMINE]["external_id"] == "44"
        assert by_type[SOURCE_REDMINE]["url"].endswith("/issues/44")


def test_fetch_failure_is_durable_run_log_and_scheduler_backs_off(
        client, app, monkeypatch):
    ids = make_world(app)
    binding_id = make_binding(app, ids, interval=60)
    fake_items(monkeypatch, [FakeResponse({"error": "broken"}, status=500)])
    login(client, "test_manager")
    response = client.post(
        f"/tm/projects/{ids['project']}/requirements/source-bindings/{binding_id}/sync",
        follow_redirects=True)
    assert response.status_code == 200
    assert b"failed before preview" in response.data
    with app.app_context():
        run = TMRequirementSyncRun.query.one()
        assert run.status == RUN_FAILED
        assert run.counts()[OUTCOME_ERROR] == 1
        assert "HTTP 500" in run.error

        # First preview confirmation normally clears preview_required. Seed
        # the post-confirmation scheduler state directly so this test isolates
        # outage handling rather than repeating the full confirmation flow.
        binding = db.session.get(TMRequirementSourceBinding, binding_id)
        binding.preview_required = False
        binding.unattended = True
        binding.next_sync_at = utcnow() - timedelta(minutes=1)
        db.session.commit()
    fake_items(monkeypatch, [FakeResponse({"error": "broken"}, status=500)])
    with app.app_context():
        assert process_requirement_source_sync() == 1
        binding = db.session.get(TMRequirementSourceBinding, binding_id)
        assert aware(binding.next_sync_at) > utcnow() + timedelta(minutes=50)
        assert TMRequirementSyncRun.query.filter_by(status=RUN_FAILED).count() == 2


def _token(username="admin", read_only=False):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name="ers test",
                     token_hash=TMAPIToken.digest(secret), read_only=read_only,
                     expires_at=utcnow() + timedelta(days=7))
    db.session.add(row)
    db.session.commit()
    return secret


def test_rest_api_connection_binding_sync_and_openapi(client, app, monkeypatch):
    ids = make_world(app)
    with app.app_context():
        secret = _token()
    headers = {"Authorization": f"Bearer {secret}"}
    response = client.post("/tm/api/v1/requirement-source-connections", json={
        "reason": "test configuration change",
        "name": "API source", "source_type": "generic_rest",
        "base_url": "https://api-ers.example",
        "list_url_template": "/requirements?query={query}",
        "field_mapping_json": (
            '{"items_path":"items","fields":{"identifier":"key","title":"summary",'
            '"description":"description","status":"state","priority":"priority",'
            '"type":"kind","url":"url","closed":"closed"}}')}, headers=headers)
    assert response.status_code == 201
    connection_id = response.get_json()["id"]
    assert "credential_ref" in response.get_json()

    bindings_path = (
        f"/tm/api/v1/projects/{ids['project']}/requirement-specifications/"
        f"{ids['spec']}/requirement-sources")
    response = client.post(
        bindings_path,
        json={"connection_id": connection_id, "query": "requirements",
              "field_mapping_json": "{}", "schedule_interval_minutes": 0},
        headers=headers)
    assert response.status_code == 201
    binding_id = response.get_json()["id"]
    assert response.get_json()["preview_required"] is True

    fake_items(monkeypatch, [generic_payload([
        item("API-1", "API requirement", "created through API")])])
    response = client.post(
        f"/tm/api/v1/projects/{ids['project']}/requirement-source-bindings/{binding_id}/sync",
        headers=headers)
    assert response.status_code == 202
    payload = response.get_json()
    assert payload["status"] == RUN_PREVIEW
    assert payload["counts"][OUTCOME_CREATE] == 1
    response = client.post(
        f"/tm/api/v1/projects/{ids['project']}/requirement-source-runs/{payload['id']}/confirm",
        json={"unattended": True, "reason": "test synchronization reason"}, headers=headers)
    assert response.status_code == 200
    assert response.get_json()["status"] == RUN_COMPLETED
    with app.app_context():
        req = TMRequirement.query.filter_by(project_id=ids["project"]).one()
        req_id = req.id
        other_spec = TMRequirementSpecification(
            project_id=ids["project"], title="Other specification",
            created_by="admin")
        db.session.add(other_spec)
        db.session.commit()
        other_spec_id = other_spec.id

    response = client.get(f"/tm/api/v1/requirements/{req_id}", headers=headers)
    assert response.status_code == 200
    external_source = response.get_json()["external_source"]
    assert external_source["external_id"] == "API-1"
    assert external_source["external_url"] == "https://ers.example/items/API-1"
    assert external_source["binding_id"] == binding_id

    response = client.patch(f"/tm/api/v1/requirements/{req_id}",
                            json={"specification_id": other_spec_id},
                            headers=headers)
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "source_mastered"

    response = client.patch(f"/tm/api/v1/requirements/{req_id}",
                            json={"title": "local API overwrite"},
                            headers=headers)
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "source_mastered"
    response = client.patch(f"/tm/api/v1/requirements/{req_id}",
                            json={"owner": "local-owner"}, headers=headers)
    assert response.status_code == 200
    assert response.get_json()["owner"] == "local-owner"
    response = client.delete(f"/tm/api/v1/requirements/{req_id}",
                             headers=headers)
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "source_mastered"
    response = client.delete(f"/tm/api/v1/requirements/{req_id}/versions/1",
                             headers=headers)
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "source_mastered"

    response = client.patch(
        f"/tm/api/v1/projects/{ids['project']}/requirement-source-bindings/{binding_id}",
        json={"unattended": False}, headers=headers)
    assert response.status_code == 200
    assert response.get_json()["unattended"] is False
    assert response.get_json()["preview_required"] is False
    response = client.patch(
        f"/tm/api/v1/projects/{ids['project']}/requirement-source-bindings/{binding_id}",
        json={"unattended": True}, headers=headers)
    assert response.status_code == 200
    assert response.get_json()["unattended"] is True
    assert response.get_json()["preview_required"] is False

    response = client.patch(
        f"/tm/api/v1/requirement-source-connections/{connection_id}",
        json={"base_url": "https://api-ers-v2.example", "reason": "test configuration change"}, headers=headers)
    assert response.status_code == 200
    with app.app_context():
        binding = db.session.get(TMRequirementSourceBinding, binding_id)
        assert binding.preview_required is True
        assert binding.unattended is False

    response = client.get("/tm/api/v1/openapi.json", headers=headers)
    assert response.status_code == 200
    paths = response.get_json()["paths"]
    assert "/requirement-source-connections" in paths
    assert "/projects/{project_id}/requirement-source-runs/{run_id}/confirm" in paths


def test_private_target_refused_without_explicit_admin_allowance(client, app):
    login(client, "admin")
    response = client.post("/tm/settings/requirement-sources", data={
        "reason": "test configuration change",
        "action": "create", "name": "Loopback", "source_type": "generic_rest",
        "base_url": "http://127.0.0.1:9", "credential_ref": "",
        "list_url_template": "/items", "field_mapping_json": "{}",
        "tls_verify": "1", "active": "1"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"private, loopback or link-local" in response.data
    with app.app_context():
        assert TMRequirementSourceConnection.query.filter_by(name="Loopback").first() is None

    response = client.post("/tm/settings/requirement-sources", data={
        "reason": "test configuration change",
        "action": "create", "name": "Secret in URL", "source_type": "generic_rest",
        "base_url": "https://ers.example", "credential_ref": "",
        "list_url_template": "/items?access_token=abc", "field_mapping_json": "{}",
        "tls_verify": "1", "active": "1"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"URLs must not contain credential, token or password" in response.data
    with app.app_context():
        assert TMRequirementSourceConnection.query.filter_by(
            name="Secret in URL").first() is None


def test_project_requirements_switch_hides_source_routes(client, app):
    ids = make_world(app)
    binding_id = make_binding(app, ids)
    login(client, "test_manager")
    assert client.get(
        f"/tm/projects/{ids['project']}/requirements/specifications/{ids['spec']}/sources"
    ).status_code == 200
    with app.app_context():
        secret = _token()
        project = db.session.get(TMProject, ids["project"])
        project.opt_requirements = False
        db.session.commit()
    assert client.get(
        f"/tm/projects/{ids['project']}/requirements/specifications/{ids['spec']}/sources"
    ).status_code == 404
    assert client.post(
        f"/tm/projects/{ids['project']}/requirements/source-bindings/{binding_id}/sync"
    ).status_code == 404
    response = client.get(
        f"/tm/api/v1/projects/{ids['project']}/requirement-specifications/{ids['spec']}/requirement-sources",
        headers={"Authorization": f"Bearer {secret}"})
    assert response.status_code == 404


def test_specification_delete_removes_source_bindings_and_run_logs(client, app, monkeypatch):
    ids = make_world(app)
    binding_id = make_binding(app, ids)
    fake_items(monkeypatch, [generic_payload([])])
    with app.app_context():
        secret = _token()
    headers = {"Authorization": f"Bearer {secret}"}
    response = client.post(
        f"/tm/api/v1/projects/{ids['project']}/requirement-source-bindings/{binding_id}/sync",
        headers=headers)
    assert response.status_code == 202
    with app.app_context():
        assert TMRequirementSyncRun.query.count() == 1

    response = client.delete(
        f"/tm/api/v1/requirement-specifications/{ids['spec']}?reason=test%20deletion%20reason",
        headers=headers)
    assert response.status_code == 200
    with app.app_context():
        assert TMRequirementSourceBinding.query.count() == 0
        assert TMRequirementSyncRun.query.count() == 0


def test_remote_result_ceiling_fails_closed_without_partial_import(client, app, monkeypatch):
    ids = make_world(app)
    binding_id = make_binding(app, ids)
    rows = [item(f"EXT-{index}", f"Requirement {index}") for index in range(500)]
    fake_items(monkeypatch, [generic_payload(rows)])
    login(client, "test_manager")
    response = client.post(
        f"/tm/projects/{ids['project']}/requirements/source-bindings/{binding_id}/sync",
        follow_redirects=True)
    assert response.status_code == 200
    assert b"failed before preview" in response.data
    with app.app_context():
        run = TMRequirementSyncRun.query.one()
        assert run.status == RUN_FAILED
        assert "at least 500 items" in run.error
        assert TMRequirement.query.count() == 0
