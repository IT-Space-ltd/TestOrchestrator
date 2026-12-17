"""Delta-2 VER-10..14 version comparison tests."""

import time
from datetime import timedelta
from types import SimpleNamespace

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import (TMCaseVersionKeyword, TMCustomField,
                                        TMCustomFieldProject,
                                        TMCustomFieldValue, TMExecutionType,
                                        TMImportance, TMKeyword, TMPlan,
                                        TMPlanEntry, TMPlanStatus, TMProject,
                                        TMProjectMember, TMRequirement,
                                        TMRequirementKeyword,
                                        TMRequirementType,
                                        TMRequirementVersion, TMStep,
                                        TMTestCase, TMTestCaseVersion, utcnow)
from testorchestrator.tm.version_compare import diff_steps, diff_text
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
        row = TMProject(code="VCMP", name="Version comparison",
                        owner="admin", created_by="admin")
        db.session.add(row)
        db.session.commit()
        return row.id


def _enable_compare_custom_field(project_id, object_id, object_type="case"):
    field = TMCustomField(name="comparison risk", label="Comparison risk",
                          type="text", applies_to="case,requirement",
                          default_value="medium")
    db.session.add(field)
    db.session.flush()
    db.session.add(TMCustomFieldProject(field_id=field.id,
                                        project_id=project_id))
    db.session.add(TMCustomFieldValue(field_id=field.id,
                                      object_type=object_type,
                                      object_id=object_id,
                                      value="high"))
    return field


def _case_versions(app, project_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        case = TMTestCase(project_id=project_id,
                          identifier=project.next_identifier("TC"),
                          created_by="admin")
        db.session.add(case)
        db.session.flush()
        v1 = TMTestCaseVersion(
            case_id=case.id, version=1, title="Login smoke check",
            summary="start safe workflow", preconditions="user exists",
            postconditions="clean browser", execution_type=TMExecutionType.MANUAL,
            importance=TMImportance.MEDIUM, author="admin",
            change_note="initial version")
        db.session.add(v1)
        db.session.flush()
        for order, action, expected in (
                (0, "alpha action", "alpha expected"),
                (1, "move me exactly", "moved expected"),
                (2, "final action", "final expected")):
            db.session.add(TMStep(version_id=v1.id, order=order,
                                  action=action, expected=expected))
        v2 = TMTestCaseVersion(
            case_id=case.id, version=2, title="Login smoke check revised",
            summary="start brave workflow", preconditions="user exists",
            postconditions="clean browser", execution_type=TMExecutionType.AUTOMATED,
            importance=TMImportance.HIGH, author="admin",
            change_note="review rework")
        db.session.add(v2)
        db.session.flush()
        for order, action, expected in (
                (0, "move me exactly", "moved expected"),
                (1, "alpha action revised", "alpha expected"),
                (2, "final action", "final expected"),
                (3, "added action", "added expected")):
            db.session.add(TMStep(version_id=v2.id, order=order,
                                  action=action, expected=expected))
        case.current_version = 2
        keyword = TMKeyword(project_id=project_id, name="smoke")
        db.session.add(keyword)
        db.session.flush()
        db.session.add_all([
            TMCaseVersionKeyword(version_id=v1.id, keyword_id=keyword.id),
            TMCaseVersionKeyword(version_id=v2.id, keyword_id=keyword.id),
        ])
        _enable_compare_custom_field(project_id, case.id)
        db.session.commit()
        return {"case": case.id, "v1": v1.id, "v2": v2.id}


def _requirement_versions(app, project_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        req = TMRequirement(project_id=project_id,
                            identifier=project.next_identifier("REQ"),
                            type=TMRequirementType.FUNCTIONAL,
                            created_by="admin")
        db.session.add(req)
        db.session.flush()
        v1 = TMRequirementVersion(
            requirement_id=req.id, version=1, title="Export report",
            description="users can export safe data", author="admin",
            change_note="initial")
        v2 = TMRequirementVersion(
            requirement_id=req.id, version=2, title="Export report",
            description="users can export filtered data", author="admin",
            change_note="scope clarified")
        db.session.add_all([v1, v2])
        keyword = TMKeyword(project_id=project_id, name="trace")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMRequirementKeyword(
            requirement_id=req.id, keyword_id=keyword.id))
        req.current_version = 2
        db.session.commit()
        return {"requirement": req.id, "v1": v1.id, "v2": v2.id}


def _token(username="admin", read_only=True):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name="version-compare-test",
                     token_hash=TMAPIToken.digest(secret),
                     read_only=read_only,
                     expires_at=utcnow() + timedelta(days=1))
    db.session.add(row)
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def test_word_diff_is_word_level_and_escapes_user_text():
    diff = diff_text("start safe <tag> end", "start brave <tag> end")
    assert diff["state"] == "changed"
    unified = diff["unified_tokens"]
    assert {"type": "removed", "text": "safe"} in unified
    assert {"type": "added", "text": "brave"} in unified
    html = str(diff["unified_html"])
    assert '<del class="diff-removed">safe</del>' in html
    assert '<ins class="diff-added">brave</ins>' in html
    assert "&lt;tag&gt;" in html
    assert "<tag>" not in html


def test_step_matching_detects_exact_move_change_add_and_remove():
    left = [SimpleNamespace(order=0, action="alpha action",
                            expected="alpha expected"),
            SimpleNamespace(order=1, action="move me exactly",
                            expected="moved expected"),
            SimpleNamespace(order=2, action="removed action",
                            expected="removed expected")]
    right = [SimpleNamespace(order=0, action="move me exactly",
                             expected="moved expected"),
             SimpleNamespace(order=1, action="alpha action revised",
                             expected="alpha expected")]
    result = diff_steps(left, right)
    moved = [row for row in result["rows"] if row["state"] == "moved"]
    assert any((row["left_position"], row["right_position"]) == (2, 1)
               for row in moved)
    changed = [row for row in result["rows"] if row["state"] == "changed"]
    assert any((row["left_position"], row["right_position"]) == (1, 2)
               for row in changed)
    assert result["counts"]["removed"] == 1
    assert any(row["action"]["state"] == "changed" for row in changed)


def test_case_compare_ui_fields_steps_switch_and_history_entry(client, app, project):
    ids = _case_versions(app, project)
    login(client, "admin")
    detail = client.get(f"/tm/projects/{project}/cases/{ids['case']}")
    assert detail.status_code == 200
    assert b"Compare versions" in detail.data

    default_response = client.get(
        f"/tm/projects/{project}/cases/{ids['case']}/compare")
    assert default_response.status_code == 200
    assert b"v1 with v2" in default_response.data

    response = client.get(
        f"/tm/projects/{project}/cases/{ids['case']}/compare?from=1&to=2")
    assert response.status_code == 200
    page = response.data
    assert b"Compare" in page
    assert b"VCMP-TC-0001" in page
    assert b"v1 with v2" in page
    assert b"diff-removed" in page
    assert b"diff-added" in page
    assert b"Execution type" in page
    assert b"Importance" in page
    assert b"Keywords" in page
    assert b"smoke" in page
    assert b"Custom field: Comparison risk" in page
    assert b"moved" in page
    assert b"added" in page
    assert b"Unified" in page

    unified = client.get(
        f"/tm/projects/{project}/cases/{ids['case']}/compare?from=1&to=2&view=unified")
    assert unified.status_code == 200
    assert b"Unified comparison" in unified.data

    bad_number = client.get(
        f"/tm/projects/{project}/cases/{ids['case']}/compare?from=abc&to=2")
    assert bad_number.status_code == 400
    missing = client.get(
        f"/tm/projects/{project}/cases/{ids['case']}/compare?from=1&to=99")
    assert missing.status_code == 404
    bad_view = client.get(
        f"/tm/projects/{project}/cases/{ids['case']}/compare?from=1&to=2&view=split")
    assert bad_view.status_code == 400


def test_compare_api_openapi_and_permission_gates(client, app, project):
    ids = _case_versions(app, project)
    with app.app_context():
        admin_headers = _token("admin", read_only=True)
        po = User.query.filter_by(username="po").one()
        tester = User.query.filter_by(username="tester").one()
        po.tm_access = True
        tester.tm_access = True
        db.session.add(TMProjectMember(project_id=project, user_id=po.id,
                                       project_role="viewer", added_by="admin"))
        db.session.commit()
        outsider_headers = _token("tester", read_only=True)

    response = client.get(
        f"/tm/api/v1/cases/{ids['case']}/versions/compare?from=1&to=2",
        headers=admin_headers)
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["kind"] == "case"
    assert body["steps"]["counts"]["moved"] == 1
    assert body["steps"]["counts"]["added"] == 1
    keys = {row["key"] for row in body["fields"]}
    assert {"title", "summary", "preconditions", "postconditions",
            "execution_type", "importance", "keywords",
            "change_note"}.issubset(keys)
    assert any(key.startswith("custom_field:") for key in keys)
    keywords = next(row for row in body["fields"] if row["key"] == "keywords")
    assert keywords["left_text"] == "smoke"
    assert keywords["right_text"] == "smoke"
    summary = next(row for row in body["fields"] if row["key"] == "summary")
    assert {"type": "removed", "text": "safe"} in summary["unified_tokens"]
    assert {"type": "added", "text": "brave"} in summary["unified_tokens"]

    login(client, "po")
    response = client.get(
        f"/tm/projects/{project}/cases/{ids['case']}/compare?from=1&to=2")
    assert response.status_code == 200
    login(client, "tester")
    response = client.get(
        f"/tm/projects/{project}/cases/{ids['case']}/compare?from=1&to=2")
    assert response.status_code == 404

    response = client.get(
        f"/tm/api/v1/cases/{ids['case']}/versions/compare?from=1&to=2",
        headers=outsider_headers)
    assert response.status_code == 404

    openapi = client.get("/tm/api/v1/openapi.json", headers=admin_headers).get_json()
    operation = openapi["paths"]["/cases/{case_id}/versions/compare"]["get"]
    parameter_names = {row["name"] for row in operation.get("parameters", [])}
    assert {"case_id", "from", "to"}.issubset(parameter_names)
    assert "page" not in parameter_names
    req_operation = openapi["paths"][
        "/requirements/{req_id}/versions/compare"]["get"]
    req_parameter_names = {
        row["name"] for row in req_operation.get("parameters", [])}
    assert {"req_id", "from", "to"}.issubset(req_parameter_names)
    assert "page" not in req_parameter_names


def test_requirement_compare_ui_and_api(client, app, project):
    ids = _requirement_versions(app, project)
    login(client, "admin")
    response = client.get(
        f"/tm/projects/{project}/requirements/{ids['requirement']}/compare?from=1&to=2")
    assert response.status_code == 200
    assert b"Compare" in response.data
    assert b"VCMP-REQ-0001" in response.data
    assert b"v1 with v2" in response.data
    assert b"diff-removed" in response.data
    assert b"trace" in response.data
    assert b"@@" not in response.data

    with app.app_context():
        headers = _token("admin", read_only=True)
    response = client.get(
        f"/tm/api/v1/requirements/{ids['requirement']}/versions/compare?from=1&to=2",
        headers=headers)
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["kind"] == "requirement"
    keywords = next(row for row in body["fields"] if row["key"] == "keywords")
    assert keywords["left_text"] == "trace"
    description = next(row for row in body["fields"] if row["key"] == "description")
    assert {"type": "removed", "text": "safe"} in description["unified_tokens"]
    assert {"type": "added", "text": "filtered"} in description["unified_tokens"]


def test_plan_entry_links_pinned_version_to_newest_comparison(client, app, project):
    ids = _case_versions(app, project)
    with app.app_context():
        plan = TMPlan(project_id=project, identifier="VCMP-PLAN-1",
                      name="Comparison plan", status=TMPlanStatus.ACTIVE,
                      owner="admin", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        db.session.add(TMPlanEntry(plan_id=plan.id, case_id=ids["case"],
                                   pinned_version_id=ids["v1"], position=0))
        db.session.commit()
        plan_id = plan.id
    login(client, "admin")
    response = client.get(f"/tm/projects/{project}/plans/{plan_id}")
    assert response.status_code == 200
    assert b"pinned v1" in response.data
    assert b"newest v2" in response.data
    assert b"Compare pinned/newest" in response.data
    assert b"from=1" in response.data
    assert b"to=2" in response.data


def _two_hundred_step_case(app, project_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        case = TMTestCase(project_id=project_id,
                          identifier=project.next_identifier("TC"),
                          created_by="admin")
        db.session.add(case)
        db.session.flush()
        versions = []
        for version_no in (1, 2):
            version = TMTestCaseVersion(
                case_id=case.id, version=version_no,
                title="Two hundred step performance case", summary="",
                preconditions="", postconditions="",
                execution_type=TMExecutionType.MANUAL,
                importance=TMImportance.MEDIUM, author="admin",
                change_note=f"version {version_no}")
            db.session.add(version)
            db.session.flush()
            versions.append(version)
        for index in range(200):
            db.session.add(TMStep(
                version_id=versions[0].id, order=index,
                action=f"shared action {index} perform input",
                expected=f"expected outcome {index} exactly"))
            source = (index + 37) % 200
            action = f"shared action {source} perform input"
            if index % 10 == 0:
                action += " revised"
            db.session.add(TMStep(
                version_id=versions[1].id, order=index, action=action,
                expected=f"expected outcome {source} exactly"))
        case.current_version = 2
        db.session.commit()
        return case.id


def test_two_hundred_step_comparison_completes_within_two_seconds():
    left = [SimpleNamespace(
        order=index, action=f"shared action {index} perform input",
        expected=f"expected outcome {index} exactly")
        for index in range(200)]
    right = []
    for position in range(200):
        source = (position + 37) % 200
        action = f"shared action {source} perform input"
        expected = f"expected outcome {source} exactly"
        if position % 10 == 0:
            action += " revised"
        right.append(SimpleNamespace(order=position, action=action,
                                     expected=expected))
    started = time.perf_counter()
    result = diff_steps(left, right)
    elapsed = time.perf_counter() - started
    print(f"VER-14 200-step comparison measured {elapsed:.4f}s")
    assert len(result["rows"]) == 200
    assert elapsed < 2.0, f"VER-14 comparison took {elapsed:.4f}s"


def test_two_hundred_step_compare_page_opens_within_two_seconds(client, app, project):
    case_id = _two_hundred_step_case(app, project)
    login(client, "admin")
    started = time.perf_counter()
    response = client.get(
        f"/tm/projects/{project}/cases/{case_id}/compare?from=1&to=2")
    elapsed = time.perf_counter() - started
    print(f"VER-14 200-step comparison page measured {elapsed:.4f}s")
    assert response.status_code == 200
    assert b"Step 1" in response.data
    assert b"Step 200" in response.data
    assert elapsed < 2.0, f"VER-14 comparison page took {elapsed:.4f}s"
