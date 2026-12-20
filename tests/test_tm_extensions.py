"""Delta2 PLG extension-system tests.

The tests load the shipped example package from ``examples/`` through a fake
packaging entry point. No network, web upload or third-party extension code is
involved; installation/discovery itself remains administrator-controlled.
"""

import html
import importlib.util
import io
import json
import re
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from jinja2 import DictLoader
from jinja2.sandbox import SandboxedEnvironment

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm import extension_svc
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.extension_models import (STATE_AUTO_DISABLED,
                                                  STATE_DISABLED,
                                                  STATE_ENABLED,
                                                  STATE_INCOMPATIBLE,
                                                  TMExtension)
from testorchestrator.tm.ers_models import TMRequirementSourceConnection
from testorchestrator.tm.ers_svc import fetch_remote_items
from testorchestrator.tm.issue_adapter_base import (BaseIssueTrackerAdapter,
                                                    TrackerSyncError)
from testorchestrator.tm.issue_models import TMIssueTrackerConnection
from testorchestrator.tm.issue_svc import adapter_capabilities, adapter_for
from testorchestrator.tm.models import (TMBuild, TMMemberPlan, TMPlan,
                                        TMProject, TMProjectMember,
                                        TMTestCase, TMTestCaseVersion, utcnow)
from tests.conftest import login

EXAMPLE_ROOT = (Path(__file__).resolve().parent.parent /
                "examples" / "extensions" / "tm_example_extension")
EXAMPLE_PACKAGE = EXAMPLE_ROOT / "tm_example_extension"
REPORT_KIND = "ext_example_inventory"


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _load_example_module():
    """Load the shipped example as a package without pip-installing it."""
    sys.modules.pop("tm_example_extension", None)
    spec = importlib.util.spec_from_file_location(
        "tm_example_extension", EXAMPLE_PACKAGE / "__init__.py",
        submodule_search_locations=[str(EXAMPLE_PACKAGE)])
    module = importlib.util.module_from_spec(spec)
    sys.modules["tm_example_extension"] = module
    spec.loader.exec_module(module)
    return module


class ExampleEntryPoint:
    name = "example"

    def __init__(self, module):
        self.module = module
        self.dist = SimpleNamespace(
            version="1.0.0",
            metadata={"Name": "tm-example-extension",
                      "Author": "Cognition Example"})

    def load(self):
        return self.module


@pytest.fixture
def example_module(app, monkeypatch):
    module = _load_example_module()
    point = ExampleEntryPoint(module)
    monkeypatch.setattr(extension_svc, "_entry_points", lambda: [point])
    extension_svc._discovery_cache = None
    extension_svc.reset_extension_runtime()
    with app.app_context():
        extension_svc.sync_discovered_extensions(force=True)
    yield module
    extension_svc._discovery_cache = None
    extension_svc.reset_extension_runtime()


def _extend_example(module, capabilities, extra_register):
    """Add test-only contributions before the runtime first loads example."""
    for capability in capabilities:
        if capability not in module.EXTENSION["capabilities"]:
            module.EXTENSION["capabilities"].append(capability)
    original_register = module.register

    def register(context):
        original_register(context)
        extra_register(context)

    module.register = register
    extension_svc.reset_extension_runtime()


def _world(app):
    with app.app_context():
        project = TMProject(code="PLG", name="PLG project", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        case = TMTestCase(project_id=project.id,
                          identifier=project.next_identifier("TC"),
                          created_by="admin")
        db.session.add(case)
        db.session.flush()
        db.session.add(TMTestCaseVersion(
            case_id=case.id, version=1, title="Extension visible case",
            author="admin", change_note="created"))
        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Extension plan", created_by="admin")
        db.session.add(plan)
        db.session.commit()
        return {"project_id": project.id, "case_id": case.id,
                "plan_id": plan.id}


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name="plg test",
                     token_hash=TMAPIToken.digest(secret), read_only=False,
                     expires_at=utcnow() + timedelta(days=7))
    db.session.add(row)
    db.session.commit()
    return secret


def test_settings_discovers_example_and_labels_unsigned(client, app,
                                                        example_module):
    login(client, "admin")
    response = client.get("/tm/settings/extensions")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Example case inventory extension" in html
    assert "tm-example-extension" in html
    assert "1.0.0" in html
    assert "Cognition Example" in html
    assert ">=2.9.0,&lt;3.0" in html or "&gt;=2.9.0,&lt;3.0" in html
    assert "unsigned" in html
    assert "report" in html
    assert "panel" in html
    assert "no web upload" in html

    with app.app_context():
        row = db.session.get(TMExtension, "example")
        assert row.state == STATE_ENABLED
        assert row.signature_state == "unsigned"


def test_extension_management_is_admin_only_and_audited(client, app,
                                                        example_module):
    login(client, "test_manager")
    assert client.get("/tm/settings/extensions").status_code == 403

    login(client, "admin")
    response = client.post("/tm/settings/extensions", data={
        "reason": "test configuration change",
        "action": "disable", "extension_key": "example"})
    assert response.status_code == 302
    with app.app_context():
        row = db.session.get(TMExtension, "example")
        assert row.state == STATE_DISABLED
        assert not row.enabled
        assert AuditEvent.query.filter_by(
            event="tm.extension.disabled").count() == 1

    response = client.post("/tm/settings/extensions", data={
        "reason": "test configuration change",
        "action": "enable", "extension_key": "example"})
    assert response.status_code == 302
    with app.app_context():
        row = db.session.get(TMExtension, "example")
        assert row.state == STATE_ENABLED
        assert AuditEvent.query.filter_by(
            event="tm.extension.enabled").count() == 1


def test_example_report_and_case_panel_render_through_service(client, app,
                                                              example_module):
    ids = _world(app)
    login(client, "admin")

    response = client.get(
        f"/tm/projects/{ids['project_id']}/cases/{ids['case_id']}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Example case information" in html
    assert "PLG-TC-0001 is currently" in html
    assert "example.css" in html
    assert "<script>alert" not in html

    response = client.get(
        f"/tm/projects/{ids['project_id']}/plans/{ids['plan_id']}/reports"
        f"?report={REPORT_KIND}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Example case inventory" in html
    assert "Extension visible case" in html
    assert "1 cases visible" in html


def test_extension_configuration_uses_settings_store(client, app,
                                                     example_module):
    ids = _world(app)
    login(client, "admin")
    response = client.post("/tm/settings/extensions", data={
        "reason": "test configuration change",
        "action": "configure", "extension_key": "example",
        "cfg_heading": "Configured example heading"})
    assert response.status_code == 302

    response = client.get(
        f"/tm/projects/{ids['project_id']}/cases/{ids['case_id']}")
    assert response.status_code == 200
    assert "Configured example heading" in response.get_data(as_text=True)

    with app.app_context():
        row = db.session.get(TMExtension, "example")
        config = extension_svc.extension_configuration(row)
        assert config["heading"] == "Configured example heading"


def test_extension_asset_is_same_origin_file_and_traversal_is_refused(
        client, app, example_module):
    login(client, "admin")
    response = client.get("/tm/extensions/assets/example/example.css")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "extension-panel" in response.get_data(as_text=True)
    assert response.mimetype in {"text/css", "text/plain"}

    assert client.get(
        "/tm/extensions/assets/example/..%2F__init__.py").status_code == 404


def test_incompatible_extension_is_refused_with_reason(client, app,
                                                       example_module):
    example_module.EXTENSION["compatible_versions"] = "<2.0"
    with app.app_context():
        extension_svc.reset_extension_runtime()
        extension_svc.sync_discovered_extensions(force=True)
        row = db.session.get(TMExtension, "example")
        assert row.state == STATE_INCOMPATIBLE
        assert "Requires product version" in row.incompatibility_reason

    login(client, "admin")
    response = client.post("/tm/settings/extensions", data={
        "reason": "test configuration change",
        "action": "enable", "extension_key": "example"})
    assert response.status_code == 302
    with app.app_context():
        row = db.session.get(TMExtension, "example")
        assert row.state == STATE_INCOMPATIBLE
        assert not extension_svc.active_extensions()


def test_panel_fault_is_isolated_and_threshold_auto_disables(client, app,
                                                             example_module):
    ids = _world(app)

    def broken_panel(service, context):
        raise RuntimeError("example panel exploded")

    example_module.case_panel = broken_panel
    with app.app_context():
        extension_svc.set_failure_threshold(2)
        db.session.commit()
        extension_svc.reset_extension_runtime()
        extension_svc.sync_discovered_extensions(force=True)

    login(client, "admin")
    url = f"/tm/projects/{ids['project_id']}/cases/{ids['case_id']}"
    first = client.get(url)
    assert first.status_code == 200  # PLG-05: the core page still renders
    assert "Example case information" not in first.get_data(as_text=True)
    second = client.get(url)
    assert second.status_code == 200

    with app.app_context():
        row = db.session.get(TMExtension, "example")
        assert row.failure_count == 2
        assert row.state == STATE_AUTO_DISABLED
        assert not row.enabled
        assert "example panel exploded" in row.last_error
        assert AuditEvent.query.filter_by(
            event="tm.extension.auto_disabled").count() == 1


def test_rest_extension_management_and_threshold_api(client, app,
                                                     example_module):
    with app.app_context():
        secret = _token()
    headers = {"Authorization": f"Bearer {secret}"}

    response = client.get("/tm/api/v1/extensions", headers=headers)
    assert response.status_code == 200
    item = response.get_json()["items"][0]
    assert item["key"] == "example"
    assert item["signature_state"] == "unsigned"

    response = client.put("/tm/api/v1/extensions/example/configuration",
                          json={"values": {"heading": "API heading"}, "reason": "test configuration change"},
                          headers=headers)
    assert response.status_code == 200
    assert response.get_json()["configuration"]["heading"] == "API heading"

    response = client.post("/tm/api/v1/extensions/example/state",
                           json={"enabled": False, "reason": "test configuration change"}, headers=headers)
    assert response.status_code == 200
    assert response.get_json()["state"] == STATE_DISABLED

    response = client.put("/tm/api/v1/extension-management/failure-threshold",
                          json={"failure_threshold": 4, "reason": "test configuration change"}, headers=headers)
    assert response.status_code == 200
    assert response.get_json()["failure_threshold"] == 4

    bad = client.put("/tm/api/v1/extension-management/failure-threshold",
                     json={"failure_threshold": 999}, headers=headers)
    assert bad.status_code == 400

    openapi = client.get("/tm/api/v1/openapi.json", headers=headers)
    assert openapi.status_code == 200
    paths = openapi.get_json()["paths"]
    assert "/extensions" in paths
    assert "/extensions/{key}/state" in paths
    state_schema = paths["/extensions/{key}/state"]["post"]["requestBody"][
        "content"]["application/json"]["schema"]
    assert "enabled" in state_schema["required"]


def test_extension_import_export_formats_use_core_preview_and_atomic_import(
        client, app, example_module):
    ids = _world(app)

    def parser(service, project_id, content):
        assert project_id == ids["project_id"]
        return ([{
            "title": "Imported through extension",
            "steps": [{"action": "Open", "expected": "Shown"}],
            "keywords": ["extension"], "estimated_minutes": 7,
        }], [])

    def exporter(service, project_id, rows):
        return {
            "content": "\n".join(row["identifier"] for row in rows),
            "filename": "extension-cases.txt",
        }

    def extra_register(context):
        context.add_import_format("lines", "Example line import", parser)
        context.add_export_format("lines", "Example line export", exporter,
                                  file_extension=".txt")

    _extend_example(example_module, ["import_format", "export_format"],
                    extra_register)
    login(client, "admin")

    response = client.get(f"/tm/projects/{ids['project_id']}/spec/import")
    assert response.status_code == 200
    assert "Example line import" in response.get_data(as_text=True)
    assert "Example line export" in response.get_data(as_text=True)

    response = client.post(
        f"/tm/projects/{ids['project_id']}/spec/import",
        data={"stage": "preview", "format": "ext_example_lines",
              "policy": "create",
              "csvfile": (io.BytesIO(b"ignored by example"), "cases.lines")},
        content_type="multipart/form-data")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Imported through extension" in body
    match = re.search(r'name="payload" value="([^"]+)"', body)
    assert match
    payload = html.unescape(match.group(1))
    assert json.loads(payload)["rows"][0]["steps"][0]["action"] == "Open"

    response = client.post(
        f"/tm/projects/{ids['project_id']}/spec/import",
        data={"stage": "confirm", "payload": payload})
    assert response.status_code == 302
    with app.app_context():
        imported = TMTestCase.query.filter_by(project_id=ids["project_id"]).order_by(
            TMTestCase.identifier).all()
        assert len(imported) == 2
        assert imported[-1].version_row().title == "Imported through extension"
        assert imported[-1].estimated_minutes == 7
        assert len(imported[-1].version_row().steps) == 1

    response = client.get(
        f"/tm/projects/{ids['project_id']}/spec/export?format=ext_example_lines")
    assert response.status_code == 200
    assert response.headers["Content-Disposition"].endswith(
        "extension-cases.txt")
    assert b"PLG-TC-0001" in response.data
    assert b"PLG-TC-0002" in response.data


def test_after_save_observer_receives_read_only_event(client, app,
                                                      example_module):
    ids = _world(app)
    events = []

    def observer(service, event):
        events.append(dict(event))
        assert service.project(event["project_id"])["code"] == "PLG"

    def extra_register(context):
        context.add_observer("after_save", observer)

    _extend_example(example_module, ["observer"], extra_register)
    with app.app_context():
        extension_svc.active_extensions()

    login(client, "admin")
    response = client.post(
        f"/tm/projects/{ids['project_id']}/cases/new",
        data={"title": "Observed case"}, follow_redirects=False)
    assert response.status_code == 302
    assert events
    assert events[-1]["object_type"] == "case"
    assert events[-1]["project_id"] == ids["project_id"]
    assert events[-1]["object_id"]
    assert "created PLG-TC-" in events[-1]["summary"]


def test_extension_tracker_and_requirement_source_adapters_are_invoked(
        app, example_module):
    calls = []

    class ExampleTracker(BaseIssueTrackerAdapter):
        supports_lookup = True
        capabilities = {"issue_lookup": True}

        def lookup(self, connection, external_id, project=None):
            calls.append(("lookup", connection.tracker_type, external_id))
            if external_id == "BROKEN-REMOTE":
                raise TrackerSyncError("remote system unavailable")
            return {"external_id": external_id, "summary": "remote",
                    "status": "open", "resolved": False, "url": ""}

    class ExampleSource:
        def fetch_items(self, service, connection, binding):
            calls.append(("fetch", connection["source_type"], binding["query"]))
            return [{"identifier": "EXT-1", "title": "Remote requirement",
                     "status": "open"}]

        def test_connection(self, service, connection):
            return {"ok": True, "message": "example source reachable"}

    def extra_register(context):
        context.add_tracker_adapter("tracker", "Example tracker", ExampleTracker)
        context.add_requirement_source_adapter(
            "source", "Example source", ExampleSource())

    _extend_example(example_module, ["issue_tracker", "requirement_source"],
                    extra_register)
    with app.app_context():
        extension_svc.active_extensions()
        tracker = TMIssueTrackerConnection(
            name="Example tracker", tracker_type="ext_example_tracker",
            base_url="https://tracker.example", active=True,
            created_by="admin")
        source = TMRequirementSourceConnection(
            name="Example source", source_type="ext_example_source",
            base_url="https://source.example", active=True,
            created_by="admin")
        db.session.add_all([tracker, source])
        db.session.commit()

        proxied = adapter_for(tracker)
        assert proxied.lookup(tracker, "EX-1")["summary"] == "remote"
        failure_count = db.session.get(TMExtension, "example").failure_count
        try:
            proxied.lookup(tracker, "BROKEN-REMOTE")
        except TrackerSyncError:
            pass
        else:
            raise AssertionError("documented tracker outage should propagate")
        assert db.session.get(TMExtension, "example").failure_count == failure_count
        binding = SimpleNamespace(id="", source_query="release=1",
                                  field_mapping=lambda: {})
        rows = fetch_remote_items(source, binding)
        assert rows[0]["external_id"] == "EXT-1"
        assert rows[0]["title"] == "Remote requirement"
        assert ("lookup", "ext_example_tracker", "EX-1") in calls
        assert ("fetch", "ext_example_source", "release=1") in calls


def test_unsafe_panel_html_is_rejected_without_breaking_case_page(
        client, app, example_module, monkeypatch):
    ids = _world(app)
    monkeypatch.setattr(
        extension_svc, "_panel_environment",
        lambda runtime: SandboxedEnvironment(
            loader=DictLoader({"bad.html": "<script>alert(1)</script><form></form>"}),
            autoescape=True))
    extension_svc.reset_extension_runtime()
    with app.app_context():
        runtime = extension_svc.active_extensions()["example"]
        runtime.panels[0]["renderer"] = lambda service, context: {
            "template": "bad.html", "context": {},
        }

    login(client, "admin")
    response = client.get(
        f"/tm/projects/{ids['project_id']}/cases/{ids['case_id']}")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Example case information" not in body
    assert "alert(1)" not in body
    with app.app_context():
        row = db.session.get(TMExtension, "example")
        assert row.failure_count == 1
        assert "panel HTML contains" in row.last_error


def test_execution_page_has_defined_extension_panel_slot(client, app,
                                                         example_module):
    project_id = _world(app)["project_id"]
    login(client, "admin")
    client.post(f"/tm/projects/{project_id}/plans/new",
                data={"name": "Panel execution plan"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project_id).order_by(
            TMPlan.identifier).all()[-1]
        case = TMTestCase.query.filter_by(project_id=project_id).one()
        ids = {"plan": plan.id, "case": case.id}
    client.post(
        f"/tm/projects/{project_id}/plans/{ids['plan']}/entries/add",
        data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/builds/new",
                data={"name": "panel build"}, follow_redirects=True)

    def execution_panel(service, context):
        return {"template": "case_panel.html",
                "context": {"heading": "Execution slot example",
                            "case": {"identifier": context["identifier"],
                                     "status": "not run"}}}

    def extra_register(context):
        context.add_panel("execution", "Example execution panel",
                          execution_panel)

    _extend_example(example_module, [], extra_register)
    response = client.get(
        f"/tm/projects/{project_id}/plans/{ids['plan']}/execute")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Example execution panel" in body
    assert "Execution slot example" in body


def test_after_result_observer_receives_manual_result_event(client, app,
                                                            example_module):
    project_id = _world(app)["project_id"]
    login(client, "admin")
    client.post(f"/tm/projects/{project_id}/plans/new",
                data={"name": "Observed execution plan"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project_id).order_by(
            TMPlan.identifier).all()[-1]
        case = TMTestCase.query.filter_by(project_id=project_id).one()
        ids = {"plan": plan.id, "case": case.id}
    client.post(
        f"/tm/projects/{project_id}/plans/{ids['plan']}/entries/add",
        data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/builds/new",
                data={"name": "observed build"}, follow_redirects=True)
    with app.app_context():
        build = TMBuild.query.filter_by(plan_id=ids["plan"]).one()

    events = []

    def observer(service, event):
        events.append(dict(event))

    def extra_register(context):
        context.add_observer("after_result", observer)

    _extend_example(example_module, ["observer"], extra_register)
    with app.app_context():
        extension_svc.active_extensions()
    response = client.post(
        f"/tm/projects/{project_id}/plans/{ids['plan']}/execute/"
        f"{ids['case']}/record",
        data={"build_id": build.id, "status": "passed",
              "notes": "observed pass"})
    assert response.status_code == 302
    assert len(events) == 1
    event = events[0]
    assert event["status"] == "passed"
    assert event["origin"] == "manual"
    assert event["case_id"] == ids["case"]
    assert event["case_identifier"] == case.identifier
    assert event["build_name"] == "observed build"
    assert event["executor"] == "admin"

    response = client.post(
        f"/tm/projects/{project_id}/plans/{ids['plan']}/execute/bulk",
        data={"build_id": build.id, "case_ids": [ids["case"]],
              "status": "blocked", "notes": "observed bulk result"})
    assert response.status_code == 302
    assert len(events) == 2
    assert events[-1]["status"] == "blocked"
    assert events[-1]["case_id"] == ids["case"]

    response = client.post(
        f"/tm/projects/{project_id}/plans/{ids['plan']}/execute/"
        f"{ids['case']}/record",
        data={"build_id": build.id, "status": "failed", "correct": "1",
              "notes": "observed correction", "reason": "test correction reason"})
    assert response.status_code == 302
    assert len(events) == 3
    assert events[-1]["status"] == "failed"
    assert events[-1]["case_id"] == ids["case"]

    from testorchestrator.tm.exec_models import TMExecution
    with app.app_context():
        secret = _token()
        execution = TMExecution.query.filter_by(
            plan_id=ids["plan"], case_id=ids["case"]).order_by(
            TMExecution.sequence.desc()).first()
        execution_id = execution.id
    response = client.patch(
        f"/tm/api/v1/executions/{execution_id}",
        json={"status": "skipped", "reason": "test correction reason"},
        headers={"Authorization": f"Bearer {secret}"})
    assert response.status_code == 200
    assert len(events) == 4
    assert events[-1]["status"] == "skipped"
    assert events[-1]["case_id"] == ids["case"]


def test_service_reapplies_selected_plan_visibility(app, example_module):
    ids = _world(app)
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=ids["project_id"], user_id=tester.id,
            project_role="tester", plan_access="selected",
            added_by="admin"))
        db.session.commit()

        service = extension_svc.service_for("example", actor_username="tester")
        assert service.project(ids["project_id"])["code"] == "PLG"
        assert service.get_plan(ids["project_id"], ids["plan_id"]) is None
        assert service.list_plans(ids["project_id"]) == []

        member = TMProjectMember.query.filter_by(
            project_id=ids["project_id"], user_id=tester.id).one()
        db.session.add(TMMemberPlan(member_id=member.id,
                                    plan_id=ids["plan_id"]))
        db.session.commit()
        assert service.get_plan(
            ids["project_id"], ids["plan_id"])["id"] == ids["plan_id"]
        assert [row["id"] for row in service.list_plans(
            ids["project_id"])] == [ids["plan_id"]]


def test_extension_report_rebuilds_background_document_payload(app,
                                                               example_module):
    ids = _world(app)
    from testorchestrator.tm.document_jobs import build_content_for_payload
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        payload = {
            "user_id": user.id,
            "project_id": ids["project_id"],
            "kind": "report",
            "plan_id": ids["plan_id"],
            "report_kind": REPORT_KIND,
            "args": {},
        }
        _project, _plan, content, title = build_content_for_payload(payload)
        assert title.startswith("Example case inventory")
        assert content["export_table"]["rows"][0][1] == "Extension visible case"


def test_tracker_constructor_fault_isolated_from_core_settings(
        client, app, example_module):
    class ExplodingTracker(BaseIssueTrackerAdapter):
        def __init__(self):
            raise RuntimeError("tracker constructor exploded")

    def extra_register(context):
        context.add_tracker_adapter(
            "exploding", "Exploding example tracker", ExplodingTracker)

    _extend_example(example_module, ["issue_tracker"], extra_register)
    with app.app_context():
        extension_svc.active_extensions()
        tracker = TMIssueTrackerConnection(
            name="Exploding example tracker",
            tracker_type="ext_example_exploding",
            base_url="https://tracker.example", active=True,
            created_by="admin")
        db.session.add(tracker)
        db.session.commit()

        capabilities = adapter_capabilities(tracker)
        assert capabilities
        assert all(not row["supported"] for row in capabilities)
        row = db.session.get(TMExtension, "example")
        assert row.failure_count == 1
        assert "tracker constructor exploded" in row.last_error

    login(client, "admin")
    assert client.get("/tm/settings/issue-trackers").status_code == 200


def test_disabled_extension_tracker_connection_degrades_without_core_error(
        client, app, example_module):
    class DisabledExampleTracker(BaseIssueTrackerAdapter):
        pass

    def extra_register(context):
        context.add_tracker_adapter(
            "disabled", "Disabled example tracker", DisabledExampleTracker)

    _extend_example(example_module, ["issue_tracker"], extra_register)
    with app.app_context():
        extension_svc.active_extensions()
        tracker = TMIssueTrackerConnection(
            name="Disabled example tracker",
            tracker_type="ext_example_disabled",
            base_url="https://tracker.example", active=True,
            created_by="admin")
        db.session.add(tracker)
        db.session.commit()

    login(client, "admin")
    assert client.get("/tm/settings/issue-trackers").status_code == 200
    response = client.post("/tm/settings/extensions", data={
        "reason": "test configuration change",
        "action": "disable", "extension_key": "example"})
    assert response.status_code == 302

    response = client.get("/tm/settings/issue-trackers")
    assert response.status_code == 200
    with app.app_context():
        tracker = TMIssueTrackerConnection.query.filter_by(
            tracker_type="ext_example_disabled").one()
        capabilities = adapter_capabilities(tracker)
        assert capabilities
        assert all(not row["supported"] for row in capabilities)
