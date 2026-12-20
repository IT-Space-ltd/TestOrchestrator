"""Delta-2 VER core: execution-result locks, copy-on-edit and deletion."""

from datetime import timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.models import (TMBuild, TMExecutionType, TMImportance,
                                        TMMainStatus,
                                        TMPlan, TMPlanEntry, TMPlanStatus,
                                        TMProject, TMReqCaseLink,
                                        TMRequirement, TMRequirementType,
                                        TMRequirementVersion, TMReviewComment,
                                        TMStep,
                                        TMTestCase, TMTestCaseVersion,
                                        utcnow)
from testorchestrator.tm.versioning import (allocate_next_case_version,
                                            allocate_next_requirement_version,
                                            case_version_locked,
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


@pytest.fixture
def project(app):
    with app.app_context():
        row = TMProject(code="VER2", name="Version integrity",
                        owner="admin", created_by="admin")
        db.session.add(row)
        db.session.commit()
        return row.id


def _case(app, project_id, title="Executed case"):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        case = TMTestCase(project_id=project_id,
                          identifier=project.next_identifier("TC"),
                          execution_type=TMExecutionType.MANUAL,
                          importance=TMImportance.HIGH,
                          created_by="admin")
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(
            case_id=case.id, version=1, title=title, summary="original summary",
            preconditions="original pre", postconditions="original post",
            execution_type=TMExecutionType.MANUAL,
            importance=TMImportance.HIGH, author="admin",
            change_note="initial")
        db.session.add(version)
        db.session.flush()
        db.session.add(TMStep(version_id=version.id, order=0,
                              action="original action",
                              expected="original expected"))
        db.session.commit()
        return case.id, version.id


def _executed_case(app, project_id):
    case_id, version_id = _case(app, project_id)
    with app.app_context():
        case = db.session.get(TMTestCase, case_id)
        version = db.session.get(TMTestCaseVersion, version_id)
        plan = TMPlan(project_id=project_id, identifier="VER2-PLAN-1",
                      name="Version plan", status=TMPlanStatus.ACTIVE,
                      owner="admin", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                            pinned_version_id=version.id, position=0)
        build = TMBuild(plan_id=plan.id, name="build 1", created_by="admin")
        db.session.add_all([entry, build])
        db.session.flush()
        execution = TMExecution(
            plan_id=plan.id, case_id=case.id, build_id=build.id,
            case_version_id=version.id, status=TMResultStatus.PASSED,
            origin=TMResultOrigin.MANUAL, executor="admin")
        db.session.add(execution)
        db.session.commit()
        return {"case": case.id, "version": version.id, "plan": plan.id,
                "entry": entry.id, "build": build.id,
                "execution": execution.id}


def _add_case_version(app, case_id, number, title):
    with app.app_context():
        case = db.session.get(TMTestCase, case_id)
        version = TMTestCaseVersion(
            case_id=case_id, version=number, title=title,
            author="admin", change_note=f"v{number}")
        db.session.add(version)
        db.session.flush()
        case.current_version = number
        db.session.commit()
        return version.id


def test_locked_case_edit_copies_and_never_rewrites_executed_version(
        client, app, project):
    ids = _executed_case(app, project)
    login(client, "admin")

    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/edit",
        data={"title": "Changed without note", "execution_type": "manual",
              "importance": "high", "status": "draft"},
        follow_redirects=True)
    assert b"change note is required" in response.data
    with app.app_context():
        assert db.session.get(TMTestCase, ids["case"]).current_version == 1

    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/edit",
        data={"title": "Changed after execution", "summary": "new summary",
              "preconditions": "new pre", "postconditions": "new post",
              "execution_type": "automated", "importance": "low",
              "status": "approved", "change_note": "clarified after run",
              "step_action": ["new action"],
              "step_expected": ["new expected"]},
        follow_redirects=True)
    assert response.status_code == 200
    assert b"created as a copy" in response.data
    assert response.request.path.endswith("/edit")
    assert b"Edit VER2-TC-0001" in response.data

    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        old = case.version_row(1)
        new = case.version_row(2)
        assert case.current_version == 2
        assert case.version_seq == 2
        assert case.status == TMMainStatus.DRAFT
        assert case_version_locked(old)
        assert not case_version_locked(new)
        assert old.title == "Executed case"
        assert old.summary == "original summary"
        assert old.preconditions == "original pre"
        assert old.postconditions == "original post"
        assert old.execution_type.value == "manual"
        assert old.importance.value == "high"
        assert [(s.action, s.expected) for s in old.steps] == [
            ("original action", "original expected")]
        assert new.title == "Changed after execution"
        assert new.summary == "new summary"
        assert new.execution_type.value == "automated"
        assert new.importance.value == "low"
        assert [(s.action, s.expected) for s in new.steps] == [
            ("new action", "new expected")]
        execution = db.session.get(TMExecution, ids["execution"])
        assert execution.case_version_id == old.id


def test_case_version_deletion_rules_and_numbers_are_never_reused(
        client, app, project):
    ids = _executed_case(app, project)
    v2_id = _add_case_version(app, ids["case"], 2, "Unexecuted copy")
    with app.app_context():
        entry = db.session.get(TMPlanEntry, ids["entry"])
        entry.pinned_version_id = v2_id
        db.session.add(TMReviewComment(
            case_id=ids["case"], version_id=v2_id, author="admin",
            text="review note on the disposable copy"))
        db.session.commit()
    login(client, "admin")

    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/versions/2/delete",
        data={"reason": "test coverage deletion"}, follow_redirects=True)
    assert b"plan entry reference" in response.data
    with app.app_context():
        assert db.session.get(TMTestCaseVersion, v2_id) is not None
        entry = db.session.get(TMPlanEntry, ids["entry"])
        db.session.delete(entry)
        db.session.commit()

    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/versions/2/delete",
        data={"reason": "test coverage deletion"}, follow_redirects=True)
    assert b"number is never reused" in response.data
    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        assert db.session.get(TMTestCaseVersion, v2_id) is None
        assert TMReviewComment.query.filter_by(version_id=v2_id).count() == 0
        assert case.current_version == 1
        assert case.version_seq == 2
        assert allocate_next_case_version(case) == 3
        db.session.rollback()

    response = client.post(
        f"/tm/projects/{project}/cases/{ids['case']}/versions/1/delete",
        follow_redirects=True)
    assert b"execution results" in response.data
    with app.app_context():
        assert db.session.get(TMTestCaseVersion, ids["version"]) is not None


def _requirement(app, project_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        req = TMRequirement(project_id=project_id,
                            identifier=project.next_identifier("REQ"),
                            type=TMRequirementType.FUNCTIONAL,
                            created_by="admin")
        db.session.add(req)
        db.session.flush()
        version = TMRequirementVersion(
            requirement_id=req.id, version=1, title="Covered requirement",
            description="covered description", author="admin",
            change_note="initial")
        db.session.add(version)
        db.session.commit()
        return req.id, version.id


def test_requirement_coverage_locks_exact_version_and_delete_never_reuses(
        client, app, project):
    req_id, version_id = _requirement(app, project)
    case_id, _case_version_id = _case(app, project, "Covering case")
    with app.app_context():
        db.session.add(TMReqCaseLink(
            requirement_id=req_id, case_id=case_id, requirement_version=1))
        db.session.commit()
        req = db.session.get(TMRequirement, req_id)
        assert requirement_version_locked(req.version_row(1))

    login(client, "admin")
    response = client.post(
        f"/tm/projects/{project}/requirements/{req_id}/edit",
        data={"title": "Requirement changed", "type": "functional",
              "status": "draft", "description": "new description",
              "change_note": "coverage clarification"},
        follow_redirects=True)
    assert response.status_code == 200
    assert response.request.path.endswith("/edit")
    assert b"Edit VER2-REQ-0001" in response.data
    with app.app_context():
        req = db.session.get(TMRequirement, req_id)
        old = req.version_row(1)
        new = req.version_row(2)
        assert req.current_version == 2
        assert requirement_version_locked(old)
        assert not requirement_version_locked(new)
        assert old.title == "Covered requirement"
        assert old.description == "covered description"
        assert new.title == "Requirement changed"
        assert new.description == "new description"

    response = client.post(
        f"/tm/projects/{project}/requirements/{req_id}/versions/1/delete",
        follow_redirects=True)
    assert b"coverage links" in response.data
    response = client.post(
        f"/tm/projects/{project}/requirements/{req_id}/versions/2/delete",
        data={"reason": "test coverage deletion"}, follow_redirects=True)
    assert b"number is never reused" in response.data
    with app.app_context():
        req = db.session.get(TMRequirement, req_id)
        assert req.current_version == 1
        assert req.version_seq == 2
        assert allocate_next_requirement_version(req) == 3
        db.session.rollback()
        assert db.session.get(TMRequirementVersion, version_id) is not None


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name="delta2-versioning",
                     token_hash=TMAPIToken.digest(secret),
                     expires_at=utcnow() + timedelta(days=1))
    db.session.add(row)
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def test_api_locked_copy_unlocked_metadata_and_version_delete_parity(
        client, app, project):
    ids = _executed_case(app, project)
    with app.app_context():
        headers = _token()

    response = client.patch(f"/tm/api/v1/cases/{ids['case']}",
                            headers=headers, json={"title": "API changed"})
    assert response.status_code == 400
    assert "change_note" in response.get_json()["error"]["message"]

    response = client.patch(
        f"/tm/api/v1/cases/{ids['case']}", headers=headers,
        json={"title": "API changed", "importance": "low",
              "change_note": "api clarification"})
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["current_version"] == 2
    assert body["version_seq"] == 2
    assert body["status"] == "draft"
    assert body["version"]["title"] == "API changed"
    assert body["version"]["importance"] == "low"
    assert body["version"]["content_locked"] is False
    locked_states = {row["version"]: row["content_locked"]
                     for row in body["versions"]}
    assert locked_states[1] is True
    assert locked_states[2] is False

    for action in ("submit", "start_review", "approve"):
        response = client.post(
            f"/tm/api/v1/cases/{ids['case']}/transition",
            headers=headers, json={"action": action,
                                   "reason": "api workflow test reason"})
        assert response.status_code == 200, response.get_json()
    response = client.get(f"/tm/api/v1/cases/{ids['case']}",
                          headers=headers)
    assert response.status_code == 200
    assert response.get_json()["current_version"] == 2
    assert response.get_json()["status"] == "approved"

    with app.app_context():
        entry = db.session.get(TMPlanEntry, ids["entry"])
        entry.pinned_version_id = db.session.get(
            TMTestCase, ids["case"]).version_row(2).id
        db.session.commit()
    response = client.delete(
        f"/tm/api/v1/cases/{ids['case']}/versions/2", headers=headers)
    assert response.status_code == 409
    assert "plan entry reference" in response.get_json()["error"]["message"]

    with app.app_context():
        entry = db.session.get(TMPlanEntry, ids["entry"])
        db.session.delete(entry)
        db.session.commit()
    response = client.delete(
        f"/tm/api/v1/cases/{ids['case']}/versions/2", headers=headers,
        json={"reason": "test coverage deletion"})
    assert response.status_code == 200
    assert response.get_json()["version_seq"] == 2

    response = client.patch(
        f"/tm/api/v1/cases/{ids['case']}", headers=headers,
        json={"title": "API changed again", "change_note": "next copy"})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["current_version"] == 3


def test_api_requirement_lock_copy_and_version_delete_parity(
        client, app, project):
    req_id, _version_id = _requirement(app, project)
    case_id, _case_version_id = _case(app, project, "API covering case")
    with app.app_context():
        db.session.add(TMReqCaseLink(
            requirement_id=req_id, case_id=case_id, requirement_version=1))
        db.session.commit()
        headers = _token()

    response = client.patch(f"/tm/api/v1/requirements/{req_id}",
                            headers=headers,
                            json={"title": "API requirement changed"})
    assert response.status_code == 400
    response = client.patch(
        f"/tm/api/v1/requirements/{req_id}", headers=headers,
        json={"title": "API requirement changed",
              "description": "api description", "change_note": "covered edit"})
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["current_version"] == 2
    assert body["version_seq"] == 2
    assert body["version"]["content_locked"] is False
    assert body["version"]["delete_blocker"] == ""
    requirement_states = {row["version"]: row["content_locked"]
                          for row in body["versions"]}
    assert requirement_states[1] is True
    assert requirement_states[2] is False

    response = client.delete(
        f"/tm/api/v1/requirements/{req_id}/versions/1", headers=headers)
    assert response.status_code == 409
    assert "coverage links" in response.get_json()["error"]["message"]
    response = client.delete(
        f"/tm/api/v1/requirements/{req_id}/versions/2", headers=headers,
        json={"reason": "test coverage deletion"})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["current_version"] == 1
    assert response.get_json()["version_seq"] == 2

    response = client.get("/tm/api/v1/openapi.json", headers=headers)
    assert response.status_code == 200
    paths = response.get_json()["paths"]
    case_versions = paths["/cases/{case_id}/versions/{version_number}"]
    requirement_versions = paths["/requirements/{req_id}/versions/{version_number}"]
    assert "delete" in case_versions
    assert "delete" in requirement_versions
    parameter = case_versions["delete"]["parameters"][-1]
    assert parameter["name"] == "version_number"
    assert parameter["schema"]["type"] == "integer"


def test_bulk_content_change_copies_locked_version_instead_of_rewriting(
        client, app, project):
    ids = _executed_case(app, project)
    login(client, "admin")

    response = client.post(f"/tm/projects/{project}/spec/bulk", data={
        "operation": "importance", "importance": "low",
        "case_ids": [ids["case"]],
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"1 locked or approved cases moved to new copy versions" in response.data

    with app.app_context():
        case = db.session.get(TMTestCase, ids["case"])
        old = case.version_row(1)
        new = case.version_row(2)
        assert case.current_version == 2
        assert case.status == TMMainStatus.DRAFT
        assert case.importance == TMImportance.LOW
        assert old.importance == TMImportance.HIGH
        assert old.title == "Executed case"
        assert new.importance == TMImportance.LOW
        assert new.title == old.title
        assert new.change_note == "Bulk importance change to Low"
        assert [(step.action, step.expected) for step in new.steps] == [
            ("original action", "original expected")]
        execution = db.session.get(TMExecution, ids["execution"])
        assert execution.case_version_id == old.id


def test_partial_approved_edit_preserves_unmentioned_copied_content(
        client, app, project):
    case_id, _version_id = _case(app, project, "Automated approved case")
    with app.app_context():
        project_row = db.session.get(TMProject, project)
        project_row.opt_review_required = True
        case = db.session.get(TMTestCase, case_id)
        case.status = TMMainStatus.APPROVED
        case.execution_type = TMExecutionType.AUTOMATED
        version = case.version_row()
        version.execution_type = TMExecutionType.AUTOMATED
        db.session.commit()
    login(client, "admin")

    response = client.post(
        f"/tm/projects/{project}/cases/{case_id}/edit",
        data={"title": "Only the title changed",
              "change_note": "partial form edit"},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        case = db.session.get(TMTestCase, case_id)
        old = case.version_row(1)
        new = case.version_row(2)
        assert case.current_version == 2
        assert new.title == "Only the title changed"
        assert new.execution_type == TMExecutionType.AUTOMATED
        assert new.importance == TMImportance.HIGH
        assert new.summary == old.summary
        assert [(step.action, step.expected) for step in new.steps] == [
            ("original action", "original expected")]
