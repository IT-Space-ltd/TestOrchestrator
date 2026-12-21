"""Focused Test Management REST API tests (main spec §7.17 + CPY-13)."""

import re
from datetime import timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.exec_models import TMExecution, TMResultStatus
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.models import (TMBuild, TMPlan, TMPlanEntry,
                                        TMPlanStatus, TMProject,
                                        TMProjectMember, TMProjectStatus,
                                        TMStep,
                                        TMSuite, TMTestCase,
                                        TMTestCaseVersion, tm_set_setting,
                                        utcnow)
from tests.conftest import login
from tests.spec_ids import SPEC_REQUIREMENT_ID_RE


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _token(username="admin", read_only=False, name="tests"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name=name,
                     token_hash=TMAPIToken.digest(secret),
                     read_only=read_only,
                     expires_at=utcnow() + timedelta(days=7))
    db.session.add(row)
    db.session.commit()
    return secret, row.id


def _auth(secret):
    return {"Authorization": f"Bearer {secret}"}


def _project(code="APIP", name="API Project"):
    project = TMProject(code=code, name=name, owner="admin",
                        created_by="admin")
    db.session.add(project)
    db.session.flush()
    return project


def _case(project, title="API case"):
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      created_by="admin")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1, title=title,
                                author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    db.session.add(TMStep(version_id=version.id, order=0,
                          action="do", expected="done"))
    return case, version


def _execution_scenario():
    project = _project()
    case, version = _case(project)
    plan = TMPlan(project_id=project.id, identifier="APIP-PLAN-1",
                  name="API plan", status=TMPlanStatus.ACTIVE,
                  owner="admin", created_by="admin")
    db.session.add(plan)
    db.session.flush()
    entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                        pinned_version_id=version.id, position=0)
    build = TMBuild(plan_id=plan.id, name="build 1", created_by="admin")
    db.session.add_all([entry, build])
    db.session.commit()
    return {"project": project.id, "case": case.id, "plan": plan.id,
            "entry": entry.id, "build": build.id, "version": version.id}


def test_token_self_service_hash_last_use_and_revocation(client, app):
    """API-02: users create their own expiring tokens, the bearer is shown
    once, only a digest persists, use metadata is listed and revocation is
    immediate."""
    login(client, "admin")
    resp = client.post("/tm/api-tokens", data={
        "name": "manual runner", "expires_in_days": "5", "read_only": "1",
    })
    assert resp.status_code == 200
    match = re.search(rb"tmak_[A-Za-z0-9_\-]+", resp.data)
    assert match, resp.data[:500]
    secret = match.group(0).decode()
    with app.app_context():
        row = TMAPIToken.query.filter_by(name="manual runner").one()
        assert row.token_hash != secret
        assert row.token_hash == TMAPIToken.digest(secret)
        assert row.read_only is True
        assert row.last_used_at is None
    resp = client.get("/tm/api/v1/projects", headers=_auth(secret))
    assert resp.status_code == 200
    with app.app_context():
        row = TMAPIToken.query.filter_by(name="manual runner").one()
        assert row.last_used_at is not None
    resp = client.post("/tm/api/v1/projects", headers=_auth(secret), json={
        "name": "Forbidden", "code": "NOPE"})
    assert resp.status_code == 403
    assert resp.get_json()["error"]["kind"] == "read_only"
    client.post(f"/tm/api-tokens/{row.id}/revoke")
    resp = client.get("/tm/api/v1/projects", headers=_auth(secret))
    assert resp.status_code == 401


def test_project_and_specification_crud_visibility_and_pagination(client, app):
    """API-01/03: project/specification JSON writes honour validation,
    filtering and object visibility; private-project non-members see 404."""
    with app.app_context():
        secret, _ = _token()
        project = _project()
        db.session.commit()
        pid = project.id
    resp = client.get(f"/tm/api/v1/projects/{pid}", headers=_auth(secret))
    assert resp.status_code == 200
    assert resp.get_json()["code"] == "APIP"

    resp = client.post("/tm/api/v1/projects", headers=_auth(secret), json={
        "name": "Created through API", "code": "API2",
        "description": "created", "visibility": "private"})
    assert resp.status_code == 201, resp.get_json()
    created = resp.get_json()
    assert created["identifier_sequences"]["test_case"] == 0

    resp = client.get("/tm/api/v1/projects?q=API%20Project&per_page=1",
                      headers=_auth(secret))
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["pagination"]["per_page"] == 1
    assert [item["id"] for item in body["items"]] == [pid]

    resp = client.post(f"/tm/api/v1/projects/{pid}/cases",
                       headers=_auth(secret), json={
                           "title": "Case through API", "summary": "s",
                           "steps": [{"action": "open", "expected": "opens"}]})
    assert resp.status_code == 201, resp.get_json()
    case = resp.get_json()
    assert case["identifier"] == "APIP-TC-0001"
    assert case["version"]["steps"][0]["action"] == "open"

    resp = client.patch(f"/tm/api/v1/cases/{case['id']}",
                        headers=_auth(secret), json={"title": "Renamed"})
    assert resp.status_code == 200
    assert resp.get_json()["title"] == "Renamed"
    resp = client.patch(f"/tm/api/v1/cases/{case['id']}",
                        headers=_auth(secret), json={"importance": "urgent"})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["kind"] == "validation"

    with app.app_context():
        # The pre-spec test_manager maps into TM but is not a member of
        # this private project, so object identity must not leak (ACC-05).
        other, _ = _token("test_manager", name="other")
    resp = client.get(f"/tm/api/v1/projects/{pid}", headers=_auth(other))
    assert resp.status_code == 404
    resp = client.get("/tm/api/v1/projects", headers=_auth(other))
    assert all(item["id"] != pid for item in resp.get_json()["items"])


def test_requirement_plan_and_build_writes(client, app):
    """API-01 requirements/plans/builds: object writes allocate durable
    identifiers, validate cross-project containers and expose the same
    state as subsequent reads."""
    with app.app_context():
        secret, _ = _token()
    resp = client.post("/tm/api/v1/projects", headers=_auth(secret), json={
        "name": "Requirement API", "code": "RAP"})
    assert resp.status_code == 201
    pid = resp.get_json()["id"]

    resp = client.get(f"/tm/api/v1/projects/{pid}/requirement-specifications",
                      headers=_auth(secret))
    assert resp.status_code == 200
    spec_id = resp.get_json()["items"][0]["id"]
    resp = client.post(f"/tm/api/v1/projects/{pid}/requirement-groups",
                       headers=_auth(secret), json={
                           "specification_id": spec_id, "name": "Payments"})
    assert resp.status_code == 201, resp.get_json()
    group_id = resp.get_json()["id"]
    assert client.get(f"/tm/api/v1/requirement-groups/{group_id}",
                      headers=_auth(secret)).status_code == 200

    resp = client.post(f"/tm/api/v1/projects/{pid}/requirements",
                       headers=_auth(secret), json={
                           "title": "Pay by card", "group_id": group_id,
                           "description": "card payment works"})
    assert resp.status_code == 201, resp.get_json()
    req = resp.get_json()
    assert req["identifier"] == "RAP-REQ-0001"
    assert req["specification_id"] == spec_id
    resp = client.patch(f"/tm/api/v1/requirements/{req['id']}",
                        headers=_auth(secret), json={
                            "title": "Pay by card or account"})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["title"] == "Pay by card or account"

    resp = client.post(f"/tm/api/v1/projects/{pid}/plans",
                       headers=_auth(secret), json={
                           "name": "Release checks", "status": "active"})
    assert resp.status_code == 201, resp.get_json()
    plan = resp.get_json()
    assert plan["identifier"] == "RAP-PLAN-0001"
    resp = client.patch(f"/tm/api/v1/plans/{plan['id']}",
                        headers=_auth(secret), json={"status": "completed",
                                      "reason": "release testing complete"})
    assert resp.status_code == 200
    locked = client.patch(f"/tm/api/v1/plans/{plan['id']}",
                          headers=_auth(secret), json={"name": "locked"})
    assert locked.status_code == 409
    assert locked.get_json()["error"]["kind"] == "read_only_plan"
    resp = client.patch(f"/tm/api/v1/plans/{plan['id']}",
                        headers=_auth(secret), json={"status": "active",
                                      "reason": "reopen release testing"})
    assert resp.status_code == 200
    resp = client.post(f"/tm/api/v1/plans/{plan['id']}/builds",
                       headers=_auth(secret), json={"name": "rc1"})
    assert resp.status_code == 201, resp.get_json()
    build = resp.get_json()
    assert build["state"] == "open"
    duplicate = client.post(f"/tm/api/v1/plans/{plan['id']}/builds",
                            headers=_auth(secret), json={"name": "rc1"})
    assert duplicate.status_code == 409
    resp = client.get(f"/tm/api/v1/plans/{plan['id']}/builds?state=open",
                      headers=_auth(secret))
    assert [item["id"] for item in resp.get_json()["items"]] == [build["id"]]


def test_execution_intake_contract_correction_and_reports(client, app):
    """API-05/06-adjacent: the stable result-intake endpoint appends an
    immutable execution with steps, while PATCH is only the audited EXE-08
    correction path; reports expose server-computed rows."""
    with app.app_context():
        ids = _execution_scenario()
        secret, _ = _token()
        ro_secret, _ = _token(read_only=True, name="reader")
    payload = {
        "case_id": ids["case"], "build_id": ids["build"],
        "status": "failed", "origin": "automated",
        "executed_at": "2026-12-01T10:11:12Z", "duration_seconds": 42,
        "notes": "external runner",
        "steps": [{"position": 0, "status": "passed", "actual": "ok"},
                  {"position": 1, "status": "failed", "actual": "boom"}],
    }
    resp = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                       headers=_auth(ro_secret), json=payload)
    assert resp.status_code == 403
    resp = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                       headers=_auth(secret), json=payload)
    assert resp.status_code == 201, resp.get_json()
    execution = resp.get_json()
    assert execution["origin"] == "automated"
    assert execution["duration_seconds"] == 42
    assert len(execution["steps"]) == 2
    with app.app_context():
        row = db.session.get(TMExecution, execution["id"])
        assert row.status == TMResultStatus.FAILED
        assert row.case_version_id == ids["version"]

    resp = client.patch(f"/tm/api/v1/executions/{execution['id']}",
                        headers=_auth(secret), json={"status": "passed", "reason": "automated result correction"})
    assert resp.status_code == 200
    assert resp.get_json()["corrections"] == 1
    with app.app_context():
        assert TMExecution.query.count() == 1  # correction, not a rewrite

    resp = client.get(f"/tm/api/v1/projects/{ids['project']}/executions"
                      f"?status=passed", headers=_auth(secret))
    assert resp.status_code == 200
    assert [item["id"] for item in resp.get_json()["items"]] == [execution["id"]]

    resp = client.get(
        f"/tm/api/v1/projects/{ids['project']}/plans/{ids['plan']}/reports/plan_status",
        headers=_auth(secret))
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["headers"][0] == "suite"
    assert body["data"]["counts"]["passed"] == 1


def test_assigned_only_tester_cannot_execute_unassigned_entry(client, app):
    """ACC-32 is part of the API permission surface: restricted testers do
    not even see unassigned execution units, while their assigned unit is
    writable with the same immutable execution record semantics."""
    with app.app_context():
        ids = _execution_scenario()
        project = db.session.get(TMProject, ids["project"])
        project.opt_tester_assigned_only = True
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project.id, user_id=tester.id,
            project_role="tester", added_by="admin"))
        tester_secret, _ = _token("tester", name="tester token")
        db.session.commit()
    payload = {"case_id": ids["case"], "build_id": ids["build"],
               "status": "passed"}
    resp = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                       headers=_auth(tester_secret), json=payload)
    assert resp.status_code == 404
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        db.session.add(TMAssignment(
            entry_id=ids["entry"], build_id=ids["build"],
            platform_id=None, user_id=tester.id, assigned_by="admin"))
        db.session.commit()
    resp = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                       headers=_auth(tester_secret), json=payload)
    assert resp.status_code == 201, resp.get_json()
    assert resp.get_json()["executor"] == "tester"


def test_copy_requires_identical_dry_run_token_then_executes(client, app):
    """CPY-13/20: the REST copy endpoint has a non-mutating dry-run flag;
    confirmation must carry the matching stateless token, then uses the
    same atomic copy engine and persistent copy report."""
    with app.app_context():
        project = _project()
        db.session.flush()
        suite = TMSuite(project_id=project.id, name="Copy suite")
        db.session.add(suite)
        db.session.flush()
        case, _version = _case(project, "Copy me")
        case.suite_id = suite.id
        secret, _ = _token()
        db.session.commit()
        pid, case_id = project.id, case.id
        original_count = TMTestCase.query.filter_by(project_id=pid).count()

    payload = {
        "kind": "specification", "dry_run": True,
        "selection": {"case_ids": [case_id]},
        "options": {"target_project_id": pid},
    }
    with app.app_context():
        target = db.session.get(TMProject, pid)
        target.status = TMProjectStatus.ON_HOLD
        db.session.commit()
    resp = client.post(f"/tm/api/v1/projects/{pid}/copy",
                       headers=_auth(secret), json=payload)
    assert resp.status_code == 409
    assert resp.get_json()["error"]["kind"] == "read_only_project"
    with app.app_context():
        target = db.session.get(TMProject, pid)
        target.status = TMProjectStatus.ACTIVE
        db.session.commit()
    resp = client.post(f"/tm/api/v1/projects/{pid}/copy",
                       headers=_auth(secret), json=payload)
    assert resp.status_code == 200, resp.get_json()
    preview = resp.get_json()["preview"]
    assert preview["valid"] is True
    assert preview["case_items"][0]["source_id"] == case_id
    token = preview["confirm_token"]
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=pid).count() == original_count

    confirm = dict(payload)
    confirm["dry_run"] = False
    resp = client.post(f"/tm/api/v1/projects/{pid}/copy",
                       headers=_auth(secret), json=confirm)
    assert resp.status_code == 409
    assert resp.get_json()["error"]["kind"] == "preview_required"

    confirm["confirm_token"] = token
    resp = client.post(f"/tm/api/v1/projects/{pid}/copy",
                       headers=_auth(secret), json=confirm)
    assert resp.status_code == 201, resp.get_json()
    run = resp.get_json()["copy_run"]
    assert run["status"] == "completed"
    with app.app_context():
        assert TMTestCase.query.filter_by(project_id=pid).count() == original_count + 1
    resp = client.get(f"/tm/api/v1/copy-runs/{run['id']}", headers=_auth(secret))
    assert resp.status_code == 200
    assert any(item["object_type"] == "case"
               for item in resp.get_json()["items"])


def test_openapi_rate_limit_and_module_disabled_shape(client, app):
    """API-03/04/06: generated OpenAPI is downloadable, per-token rate
    limiting uses the common error object, and a switched-off TM module
    returns JSON module-disabled rather than HTML."""
    with app.app_context():
        secret, _ = _token()
    resp = client.get("/tm/api/v1/openapi.json?download=1",
                      headers=_auth(secret))
    assert resp.status_code == 200
    assert "attachment" in resp.headers.get("Content-Disposition", "")
    document = resp.get_json()
    assert document["openapi"].startswith("3.")
    assert "/projects" in document["paths"]
    assert "/plans/{plan_id}/executions" in document["paths"]
    assert not SPEC_REQUIREMENT_ID_RE.search(repr(document))

    with app.app_context():
        limited, _ = _token(name="limited")
        tm_set_setting("api.rate_limit_per_minute", "1")
        db.session.commit()
    assert client.get("/tm/api/v1/projects", headers=_auth(limited)).status_code == 200
    resp = client.get("/tm/api/v1/projects", headers=_auth(limited))
    assert resp.status_code == 429
    assert resp.get_json()["error"]["kind"] == "rate_limited"

    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "test")
        modules.invalidate_cache()
    resp = client.get("/tm/api/v1/projects", headers=_auth(secret))
    assert resp.status_code == 403
    body = resp.get_json()
    assert body["error"]["kind"] == "module_disabled"
    assert "switched off" in body["error"]["message"]
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
