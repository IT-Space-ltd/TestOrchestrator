"""Focused Delta2 BSL baseline tests."""

from datetime import timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.baseline_models import (BASELINE_KIND_PLAN,
                                                 BASELINE_KIND_SPECIFICATION,
                                                 BASELINE_STORAGE_DATABASE,
                                                 BASELINE_STORAGE_OBJECT,
                                                 TMBaseline,
                                                 TMBaselineVersion)
from testorchestrator.tm.baseline_svc import (BaselineError,
                                              build_plan_snapshot,
                                              build_specification_snapshot,
                                              compare_plan_snapshots,
                                              compare_specification_snapshots,
                                              create_baseline,
                                              load_baseline_snapshot)
from testorchestrator.tm.exec_models import TMExecution, TMResultStatus
from testorchestrator.tm.models import (TMBuild, TMPlan, TMPlanEntry,
                                        TMPlanStatus, TMPlatform, TMProject,
                                        TMProjectMember, TMReqCaseLink,
                                        TMRequirement, TMRequirementVersion,
                                        TMStep, TMTestCase, TMTestCaseVersion,
                                        TMVisibility, tm_set_setting, utcnow)
from testorchestrator.tm.storage_jobs import (process_storage_migrations,
                                              queue_storage_migration)
from testorchestrator.tm.versioning import (case_version_locked,
                                            requirement_version_locked)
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


def _project(code="BSLP", visibility=TMVisibility.PRIVATE):
    project = TMProject(code=code, name="Baseline project", owner="admin",
                        created_by="admin", visibility=visibility)
    db.session.add(project)
    db.session.flush()
    return project


def _case(project, title="Baseline case"):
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
                          action="open", expected="opens"))
    return case, version


def _requirement(project, title="Baseline requirement"):
    requirement = TMRequirement(
        project_id=project.id, identifier=project.next_identifier("REQ"),
        created_by="admin")
    db.session.add(requirement)
    db.session.flush()
    version = TMRequirementVersion(requirement_id=requirement.id, version=1,
                                   title=title, description="covered",
                                   author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    return requirement, version


def _plan_scenario():
    project = _project()
    case, version = _case(project)
    requirement, requirement_version = _requirement(project)
    db.session.add(TMReqCaseLink(
        requirement_id=requirement.id, case_id=case.id,
        requirement_version=1))
    plan = TMPlan(project_id=project.id,
                  identifier=project.next_identifier("PLAN"),
                  name="Baseline plan", status=TMPlanStatus.ACTIVE,
                  owner="admin", created_by="admin")
    platform = TMPlatform(project_id=project.id, name="linux")
    db.session.add_all([plan, platform])
    db.session.flush()
    plan.platforms.append(platform)
    entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                        pinned_version_id=version.id, position=0)
    build = TMBuild(plan_id=plan.id, name="build 1", created_by="admin")
    db.session.add_all([entry, build])
    db.session.flush()
    admin = User.query.filter_by(username="admin").one()
    db.session.add(TMAssignment(entry_id=entry.id, build_id=build.id,
                                platform_id=platform.id, user_id=admin.id,
                                assigned_by="admin"))
    db.session.add(TMExecution(
        plan_id=plan.id, case_id=case.id, build_id=build.id,
        platform_id=platform.id, case_version_id=version.id,
        status=TMResultStatus.PASSED, executor="admin"))
    db.session.commit()
    return {"project": project, "case": case, "version": version,
            "requirement": requirement,
            "requirement_version": requirement_version,
            "plan": plan, "entry": entry, "build": build,
            "platform": platform}


def _token(username="admin", read_only=False):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name="baseline tests",
                     token_hash=TMAPIToken.digest(secret),
                     read_only=read_only,
                     expires_at=utcnow() + timedelta(days=7))
    db.session.add(row)
    db.session.commit()
    return secret


def _auth(secret):
    return {"Authorization": f"Bearer {secret}"}


def test_specification_baseline_checksum_locks_and_compares_versions(app):
    with app.app_context():
        project = _project()
        case, version = _case(project)
        requirement, requirement_version = _requirement(project)
        admin = User.query.filter_by(username="admin").one()
        baseline = create_baseline(
            admin, project, BASELINE_KIND_SPECIFICATION,
            name="Specification freeze", description="release scope")
        db.session.commit()

        assert baseline.storage_mode == BASELINE_STORAGE_DATABASE
        assert len(baseline.checksum_sha256) == 64
        assert baseline.size_bytes > 0
        snapshot = load_baseline_snapshot(baseline)
        assert snapshot["cases"][0]["identifier"] == case.identifier
        assert snapshot["requirements"][0]["identifier"] == requirement.identifier
        assert {row["object_id"] for row in snapshot["exact_versions"]} == {
            version.id, requirement_version.id}
        assert TMBaselineVersion.query.filter_by(
            baseline_id=baseline.id).count() == 2
        assert case_version_locked(version)
        assert requirement_version_locked(requirement_version)

        new_version = TMTestCaseVersion(
            case_id=case.id, version=2, title="Changed title",
            author="admin", change_note="scope update")
        db.session.add(new_version)
        case.current_version = 2
        db.session.commit()
        current = build_specification_snapshot(project)
        comparison = compare_specification_snapshots(snapshot, current)
        version_rows = [row for row in comparison["rows"]
                        if row["object"] == case.identifier
                        and row["field"] == "current_version"]
        assert len(version_rows) == 1
        assert version_rows[0]["left"] == "v1"
        assert version_rows[0]["right"] == "v2"
        link = version_rows[0]["metadata"]["version_compare"]
        assert link["object_id"] == case.id
        assert link["left_version"] == 1
        assert link["right_version"] == 2

        baseline.payload_blob = b"tampered"
        try:
            load_baseline_snapshot(baseline)
            raise AssertionError("tampered payload must not verify")
        except BaselineError as exc:
            message = str(exc)
            assert any(text in message for text in ("size", "checksum"))
        db.session.rollback()


def test_plan_baseline_captures_results_assignments_coverage_and_result_change(app):
    with app.app_context():
        rows = _plan_scenario()
        admin = User.query.filter_by(username="admin").one()
        baseline = create_baseline(
            admin, rows["project"], BASELINE_KIND_PLAN, name="Plan freeze",
            plan=rows["plan"])
        db.session.commit()
        snapshot = load_baseline_snapshot(baseline)

        assert snapshot["entries"][0]["pinned_version_number"] == 1
        assert snapshot["builds"][0]["state"] == "open"
        assert snapshot["builds"][0]["result_summary"]["passed"] == 1
        assert snapshot["results"][0]["status"] == "passed"
        assert snapshot["assignments"][0]["assignee_username"] == "admin"
        assert snapshot["coverage"][0]["covered"] is True
        assert snapshot["coverage"][0]["covering_cases"] == [
            rows["case"].identifier]

        db.session.add(TMExecution(
            plan_id=rows["plan"].id, case_id=rows["case"].id,
            build_id=rows["build"].id, platform_id=rows["platform"].id,
            case_version_id=rows["version"].id,
            status=TMResultStatus.FAILED, executor="admin"))
        db.session.commit()
        current = build_plan_snapshot(rows["project"], rows["plan"])
        comparison = compare_plan_snapshots(snapshot, current)
        result_rows = [row for row in comparison["rows"]
                       if row["area"] == "Results" and row["field"] == "status"]
        assert len(result_rows) == 1
        assert result_rows[0]["left"] == "passed"
        assert result_rows[0]["right"] == "failed"
        summary_rows = [row for row in comparison["rows"]
                        if row["area"] == "Builds"
                        and row["field"] == "result_summary"]
        assert len(summary_rows) == 1


def test_baseline_can_be_written_directly_to_configured_object_storage(app):
    with app.app_context():
        project = _project()
        _case(project)
        admin = User.query.filter_by(username="admin").one()
        tm_set_setting("baseline.storage_destination", "local")
        baseline = create_baseline(
            admin, project, BASELINE_KIND_SPECIFICATION,
            name="Object freeze")
        db.session.commit()

        assert baseline.storage_mode == BASELINE_STORAGE_OBJECT
        assert baseline.storage_destination == "local"
        assert baseline.payload_blob is None
        assert baseline.storage_path
        snapshot = load_baseline_snapshot(baseline)
        assert snapshot["kind"] == BASELINE_KIND_SPECIFICATION
        assert snapshot["cases"]


def test_browser_permissions_creation_delete_reason_and_audit(client, app):
    with app.app_context():
        project = _project(visibility=TMVisibility.INTERNAL)
        for username in ("test_manager", "tester"):
            user = User.query.filter_by(username=username).one()
            db.session.add(TMProjectMember(
                project_id=project.id, user_id=user.id, added_by="admin"))
        db.session.commit()
        project_id = project.id

    login(client, "tester")
    response = client.post(f"/tm/projects/{project_id}/baselines/new", data={
        "kind": "specification", "name": "Forbidden"})
    assert response.status_code == 403

    login(client, "test_manager")
    response = client.post(f"/tm/projects/{project_id}/baselines/new", data={
        "kind": "specification", "name": "Manager freeze",
        "description": "manual"})
    assert response.status_code == 302
    with app.app_context():
        baseline = TMBaseline.query.filter_by(name="Manager freeze").one()
        baseline_id = baseline.id

    response = client.post(
        f"/tm/projects/{project_id}/baselines/{baseline_id}/delete",
        data={"reason": "manager cannot"})
    assert response.status_code == 403

    response = client.get(f"/tm/projects/{project_id}/baselines")
    assert response.status_code == 200
    assert b"Manager freeze" in response.data
    response = client.get(
        f"/tm/projects/{project_id}/baselines/{baseline_id}")
    assert response.status_code == 200
    assert b"checksum verified" in response.data
    response = client.get(
        f"/tm/projects/{project_id}/baselines/compare",
        query_string={"kind": "specification", "left": baseline_id,
                      "right": "current"})
    assert response.status_code == 200, response.data[:500]
    assert b"No differences in the snapshot scope" in response.data
    response = client.post(
        f"/tm/projects/{project_id}/baselines/compare/export", data={
            "kind": "specification", "left": baseline_id,
            "right": "current", "format": "csv"})
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/csv")
    assert b"area,action,object type" in response.data

    login(client, "admin")
    response = client.post(
        f"/tm/projects/{project_id}/baselines/{baseline_id}/delete",
        data={"reason": ""})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMBaseline, baseline_id) is not None
    response = client.post(
        f"/tm/projects/{project_id}/baselines/{baseline_id}/delete",
        data={"reason": "incorrect milestone snapshot"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMBaseline, baseline_id) is None
        audit = AuditEvent.query.filter_by(
            event="tm.baseline.deleted").order_by(AuditEvent.id.desc()).first()
        assert audit is not None
        assert "incorrect milestone snapshot" in audit.detail


def test_rest_baseline_crud_and_comparison(client, app):
    with app.app_context():
        project = _project()
        case, _version = _case(project)
        requirement, _requirement_version = _requirement(project)
        db.session.commit()
        project_id = project.id
        case_id = case.id
        requirement_id = requirement.id
        secret = _token()
        read_only_secret = _token(read_only=True)

    response = client.post(f"/tm/api/v1/projects/{project_id}/baselines",
                           headers=_auth(read_only_secret), json={
                               "kind": "specification", "name": "Forbidden"})
    assert response.status_code == 403
    assert response.get_json()["error"]["kind"] == "read_only"

    response = client.post(f"/tm/api/v1/projects/{project_id}/baselines",
                           headers=_auth(secret), json={
                               "kind": "specification", "name": "API freeze"})
    assert response.status_code == 201, response.get_json()
    created = response.get_json()
    assert created["checksum_sha256"]
    assert created["version_count"] == 2

    response = client.delete(f"/tm/api/v1/cases/{case_id}",
                             headers=_auth(secret))
    assert response.status_code == 409
    response = client.delete(f"/tm/api/v1/requirements/{requirement_id}",
                             headers=_auth(secret))
    assert response.status_code == 409

    response = client.get(f"/tm/api/v1/projects/{project_id}/baselines",
                          headers=_auth(secret))
    assert response.status_code == 200
    assert [item["id"] for item in response.get_json()["items"]] == [created["id"]]

    response = client.get(
        f"/tm/api/v1/projects/{project_id}/baseline-comparisons",
        headers=_auth(secret), query_string={
            "kind": "specification", "left": created["id"], "right": "current"})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["summary"]["total"] == 0

    response = client.get("/tm/api/v1/openapi.json", headers=_auth(secret))
    assert response.status_code == 200
    document = response.get_json()
    assert "/projects/{project_id}/baselines" in document["paths"]
    create_schema = document["paths"]["/projects/{project_id}/baselines"][
        "post"]["requestBody"]["content"]["application/json"]["schema"]
    assert create_schema == {"$ref": "#/components/schemas/BaselineCreate"}
    compare_parameters = document["paths"][
        "/projects/{project_id}/baseline-comparisons"]["get"]["parameters"]
    parameter_names = {row["name"] for row in compare_parameters}
    assert {"left", "right", "kind"}.issubset(parameter_names)
    assert "page" not in parameter_names

    response = client.delete(f"/tm/api/v1/baselines/{created['id']}",
                             headers=_auth(secret), json={})
    assert response.status_code == 400
    response = client.delete(f"/tm/api/v1/baselines/{created['id']}",
                             headers=_auth(secret),
                             json={"reason": "created for API verification"})
    assert response.status_code == 200
    assert response.get_json()["deleted"] is True


def test_database_baseline_is_included_in_storage_migration(app):
    with app.app_context():
        rows = _plan_scenario()
        admin = User.query.filter_by(username="admin").one()
        baseline = create_baseline(
            admin, rows["project"], BASELINE_KIND_PLAN, name="Migratable",
            plan=rows["plan"])
        db.session.commit()
        baseline_id = baseline.id
        migration = queue_storage_migration(
            admin, "local", include_attachments=False,
            include_documents=False, include_baselines=True,
            remove_after_verification=True)
        processed = process_storage_migrations(limit=1, batch_size=10)
        assert processed >= 1
        db.session.expire_all()
        migrated = db.session.get(TMBaseline, baseline_id)
        migration = db.session.get(type(migration), migration.id)
        assert migration.status == "completed"
        assert migrated.storage_mode == BASELINE_STORAGE_OBJECT
        assert migrated.storage_destination == "local"
        assert migrated.payload_blob is None
        assert migrated.storage_path
        snapshot = load_baseline_snapshot(migrated)
        assert snapshot["plan"]["identifier"] == rows["plan"].identifier


def test_automatic_baselines_on_build_close_and_plan_completion(client, app):
    with app.app_context():
        rows = _plan_scenario()
        rows["project"].opt_auto_baselines = True
        db.session.commit()
        project_id = rows["project"].id
        plan_id = rows["plan"].id
        build_id = rows["build"].id

    login(client, "admin")
    response = client.post(
        f"/tm/projects/{project_id}/plans/{plan_id}/builds/{build_id}/state",
        data={"action": "close", "reason": "test lifecycle reason"})
    assert response.status_code == 302
    response = client.post(
        f"/tm/projects/{project_id}/plans/{plan_id}/state",
        data={"action": "complete", "reason": "test lifecycle reason"})
    assert response.status_code == 302
    with app.app_context():
        rows = TMBaseline.query.filter_by(plan_id=plan_id).order_by(
            TMBaseline.created_at, TMBaseline.id).all()
        assert len(rows) == 2
        assert {row.auto_trigger for row in rows} == {
            "build_close", "plan_completion"}
        assert all(row.automatic for row in rows)
        assert all(load_baseline_snapshot(row)["plan"]["identifier"]
                   for row in rows)
        by_trigger = {row.auto_trigger: row for row in rows}
        close_snapshot = load_baseline_snapshot(by_trigger["build_close"])
        completion_snapshot = load_baseline_snapshot(
            by_trigger["plan_completion"])
        assert close_snapshot["builds"][0]["state"] == "closed"
        assert completion_snapshot["plan"]["status"] == "completed"
        protected_id = rows[0].id

    response = client.post(
        f"/tm/projects/{project_id}/baselines/{protected_id}/delete",
        data={"reason": "cleanup attempt"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMBaseline, protected_id) is not None
        project = db.session.get(TMProject, project_id)
        project.opt_auto_baselines = False
        db.session.commit()
    response = client.post(
        f"/tm/projects/{project_id}/baselines/{protected_id}/delete",
        data={"reason": "automatic rule disabled"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(TMBaseline, protected_id) is None
