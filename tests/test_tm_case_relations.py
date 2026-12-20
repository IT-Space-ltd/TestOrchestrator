"""Delta2 REL-01..10 test-case relations."""

from datetime import timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.copy_engine import (build_spec_copy_plan,
                                             execute_spec_copy)
from testorchestrator.tm.exec_models import TMExecution, TMResultStatus
from testorchestrator.tm.import_routes import (apply_import_report,
                                               parse_cases_csv, plan_import)
from testorchestrator.tm.models import (TMBuild, TMCaseRelationType, TMPlan,
                                        TMPlanEntry, TMPlanStatus, TMProject,
                                        TMProjectStatus, TMSuite, TMTestCase,
                                        TMTestCaseRelation, TMTestCaseVersion,
                                        utcnow)
from testorchestrator.tm.relation_svc import (RelationError, create_relation,
                                              validate_new_relation)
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


def _project(code="REL", enforce=False):
    project = TMProject(code=code, name=f"{code} project", owner="admin",
                        created_by="admin", status=TMProjectStatus.ACTIVE,
                        opt_enforce_dependencies=enforce)
    db.session.add(project)
    db.session.flush()
    return project


def _make_case(project, title, status=None):
    case = TMTestCase(project_id=project.id, created_by="admin")
    if status is not None:
        case.status = status
    case.identifier = project.next_identifier("TC")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1, title=title,
                                author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    return case, version


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    row = TMAPIToken(user_id=user.id, name="relation-tests",
                     token_hash=TMAPIToken.digest(secret),
                     expires_at=utcnow() + timedelta(days=1))
    db.session.add(row)
    db.session.commit()
    return secret


def _auth(secret):
    return {"Authorization": f"Bearer {secret}"}


def test_relation_inverse_display_validation_and_case_delete(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project()
        first, _ = _make_case(project, "First case")
        second, _ = _make_case(project, "Second case")
        other_project = _project("OTH")
        outside, _ = _make_case(other_project, "Outside case")
        db.session.commit()
        pid, first_id, second_id, outside_id = (
            project.id, first.id, second.id, outside.id)

    response = client.post(
        f"/tm/projects/{pid}/cases/{first_id}/relations",
        data={"related_case_id": second_id, "relation_type": "depends_on"},
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        relation = TMTestCaseRelation.query.one()
        assert relation.relation_type == TMCaseRelationType.DEPENDS_ON

    page = client.get(f"/tm/projects/{pid}/cases/{first_id}") \
        .get_data(as_text=True)
    assert "depends on" in page
    assert "Second case" in page
    assert "Draft" in page
    page = client.get(f"/tm/projects/{pid}/cases/{second_id}") \
        .get_data(as_text=True)
    assert "required by" in page
    assert "First case" in page

    for target, rel_type in ((first_id, "depends_on"),
                             (second_id, "depends_on")):
        client.post(f"/tm/projects/{pid}/cases/{first_id}/relations",
                    data={"related_case_id": target,
                          "relation_type": rel_type},
                    follow_redirects=True)
    response = client.post(
        f"/tm/projects/{pid}/cases/{first_id}/relations",
        data={"related_case_id": outside_id, "relation_type": "related_to"})
    assert response.status_code == 404
    with app.app_context():
        assert TMTestCaseRelation.query.count() == 1

    client.post(f"/tm/projects/{pid}/cases/{second_id}/delete",
                data={"reason": "test relation cleanup reason"},
                follow_redirects=True)
    with app.app_context():
        assert TMTestCaseRelation.query.count() == 0
        assert AuditEvent.query.filter_by(
            event="tm.case.deleted").first().detail.find("relations removed") >= 0


@pytest.mark.parametrize("cycle_length", range(1, 6))
def test_dependency_cycles_lengths_one_to_five_are_rejected(app, cycle_length):
    with app.app_context():
        project = _project(f"C{cycle_length}")
        cases = []
        for index in range(cycle_length):
            case, _version = _make_case(project, f"Case {index}")
            cases.append(case)
        db.session.flush()
        if cycle_length == 1:
            with pytest.raises(RelationError):
                validate_new_relation(project, cases[0], cases[0],
                                      TMCaseRelationType.DEPENDS_ON)
            return
        for index in range(cycle_length - 1):
            create_relation(project, cases[index], cases[index + 1],
                            TMCaseRelationType.DEPENDS_ON, "test")
        db.session.flush()
        with pytest.raises(RelationError) as caught:
            validate_new_relation(project, cases[-1], cases[0],
                                  TMCaseRelationType.DEPENDS_ON)
        assert caught.value.chain
        assert "cycle" in caught.value.message


def test_blocks_relation_uses_reverse_dependency_direction(app):
    with app.app_context():
        project = _project("BLK")
        first, _ = _make_case(project, "First")
        second, _ = _make_case(project, "Second")
        create_relation(project, first, second,
                        TMCaseRelationType.DEPENDS_ON, "test")
        db.session.flush()
        # First blocks Second normalizes to "Second depends on First", the
        # reverse edge of the existing dependency and therefore a two-edge cycle.
        with pytest.raises(RelationError):
            validate_new_relation(project, first, second,
                                  TMCaseRelationType.BLOCKS)


def test_suite_delete_with_contents_removes_case_relations(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project("SREL")
        suite = TMSuite(project_id=project.id, name="Related suite")
        db.session.add(suite)
        db.session.flush()
        first, _ = _make_case(project, "Suite first")
        second, _ = _make_case(project, "Suite second")
        first.suite_id = suite.id
        second.suite_id = suite.id
        create_relation(project, first, second,
                        TMCaseRelationType.RELATED_TO, "admin")
        db.session.commit()
        pid, suite_id = project.id, suite.id

    client.post(f"/tm/projects/{pid}/suites/{suite_id}/delete",
                data={"with_contents": "1", "reason": "test coverage deletion"}, follow_redirects=True)
    with app.app_context():
        assert TMTestCaseRelation.query.count() == 0
        audit = AuditEvent.query.filter_by(event="tm.suite.deleted").one()
        assert "1 relations removed" in audit.detail


def _execution_setup(app, enforce=True):
    with app.app_context():
        project = _project("DEX", enforce=enforce)
        dependency, dependency_version = _make_case(project, "Dependency")
        main, main_version = _make_case(project, "Main case")
        override_case, override_version = _make_case(project, "Override case")
        create_relation(project, main, dependency,
                        TMCaseRelationType.DEPENDS_ON, "admin")
        create_relation(project, override_case, dependency,
                        TMCaseRelationType.DEPENDS_ON, "admin")
        plan = TMPlan(project_id=project.id, identifier="DEX-PLAN-1",
                      name="Execution plan", status=TMPlanStatus.ACTIVE,
                      owner="admin", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        entries = []
        for position, (case, version) in enumerate((
                (dependency, dependency_version), (main, main_version),
                (override_case, override_version)), start=1):
            entries.append(TMPlanEntry(
                plan_id=plan.id, case_id=case.id,
                pinned_version_id=version.id, position=position))
        build = TMBuild(plan_id=plan.id, name="build 1", created_by="admin")
        db.session.add_all(entries + [build])
        db.session.commit()
        return {"project": project.id, "plan": plan.id, "build": build.id,
                "dependency": dependency.id, "main": main.id,
                "override": override_case.id}


def _record(client, ids, case_key, status="passed", **extra):
    data = {"build_id": ids["build"], "status": status, "notes": "note"}
    data.update(extra)
    return client.post(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
        f"/execute/{ids[case_key]}/record", data=data,
        follow_redirects=True)


def test_execution_warning_enforcement_and_audited_override(client, app):
    login(client, "admin")
    ids = _execution_setup(app)

    page = client.get(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/execute"
        f"?build={ids['build']}&case={ids['main']}").get_data(as_text=True)
    assert "Dependencies" in page
    assert "not run" in page

    _record(client, ids, "main", "passed")
    with app.app_context():
        assert TMExecution.query.count() == 0

    response = _record(client, ids, "override", "passed",
                       dependency_override="1",
                       dependency_override_comment="release emergency")
    assert response.status_code == 200
    with app.app_context():
        assert TMExecution.query.filter_by(case_id=ids["override"]).count() == 1
        audit = AuditEvent.query.filter_by(
            event="tm.execution.dependency_override").one()
        assert "release emergency" in audit.detail

    _record(client, ids, "dependency", "passed")
    _record(client, ids, "main", "passed")
    with app.app_context():
        assert TMExecution.query.filter_by(case_id=ids["main"]).count() == 1
        assert TMExecution.query.filter_by(
            case_id=ids["main"]).one().status == TMResultStatus.PASSED


def test_plan_add_offers_dependencies_once_and_allows_deselection(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project("POF")
        dependency, _ = _make_case(project, "Dependency")
        main, _ = _make_case(project, "Main")
        create_relation(project, main, dependency,
                        TMCaseRelationType.DEPENDS_ON, "admin")
        plan = TMPlan(project_id=project.id, identifier="POF-PLAN-1",
                      name="Plan", status=TMPlanStatus.DRAFT,
                      owner="admin", created_by="admin")
        db.session.add(plan)
        db.session.commit()
        pid, plan_id, dep_id, main_id = project.id, plan.id, dependency.id, main.id

    url = f"/tm/projects/{pid}/plans/{plan_id}/entries/add"
    preview = client.post(url, data={"case_ids": [main_id]})
    assert preview.status_code == 200
    body = preview.get_data(as_text=True)
    assert "Choose which dependencies to add" in body
    assert "dependency_case_ids" in body
    with app.app_context():
        assert TMPlanEntry.query.count() == 0

    client.post(url, data={
        "case_ids": [main_id], "dependencies_confirmed": "1",
        "offered_dependency_case_ids": [dep_id],
        # no dependency_case_ids: the offered dependency is deselected
    }, follow_redirects=True)
    with app.app_context():
        assert {entry.case_id for entry in TMPlanEntry.query.all()} == {main_id}

    # A second addition attempt for the other case can explicitly accept the
    # one confirmation offer.
    with app.app_context():
        db.session.delete(TMPlanEntry.query.one())
        db.session.commit()
    client.post(url, data={
        "case_ids": [main_id], "dependencies_confirmed": "1",
        "offered_dependency_case_ids": [dep_id],
        "dependency_case_ids": [dep_id],
    }, follow_redirects=True)
    with app.app_context():
        assert {entry.case_id for entry in TMPlanEntry.query.all()} == {
            main_id, dep_id}


def test_copy_recreates_only_relations_with_both_endpoints_and_reports_omission(app):
    with app.app_context():
        source = _project("CSRC")
        target = _project("CTGT")
        first, _ = _make_case(source, "First")
        second, _ = _make_case(source, "Second")
        third, _ = _make_case(source, "Third")
        create_relation(source, first, second,
                        TMCaseRelationType.DEPENDS_ON, "admin")
        create_relation(source, first, third,
                        TMCaseRelationType.RELATED_TO, "admin")
        db.session.commit()
        user = User.query.filter_by(username="admin").one()
        plan = build_spec_copy_plan(
            user, source, target, [], [first.id, second.id], {})
        assert not plan["errors"]
        relation_items = {item["relation_type"]: item
                          for item in plan["relation_items"]}
        assert relation_items["depends_on"]["outcome"] == "copied"
        assert relation_items["related_to"]["outcome"] == "dropped"
        assert "outside the copy set" in relation_items["related_to"]["note"]

        run = execute_spec_copy(plan)
        assert run.status == "completed"
        assert TMTestCaseRelation.query.filter_by(project_id=target.id).count() == 1
        copied = TMTestCaseRelation.query.filter_by(project_id=target.id).one()
        assert copied.relation_type == TMCaseRelationType.DEPENDS_ON
        outcomes = {(item.object_type, item.outcome)
                    for item in run.items}
        assert ("case_relation", "copied") in outcomes
        assert ("case_relation", "dropped") in outcomes

        repeat_plan = build_spec_copy_plan(
            user, source, target, [], [first.id, second.id], {})
        repeat_relation = {item["relation_type"]: item
                           for item in repeat_plan["relation_items"]}
        assert repeat_relation["depends_on"]["outcome"] == "reused"
        repeat_run = execute_spec_copy(repeat_plan)
        repeat_outcomes = {(item.object_type, item.outcome)
                           for item in repeat_run.items}
        assert ("case_relation", "reused") in repeat_outcomes
        assert TMTestCaseRelation.query.filter_by(project_id=target.id).count() == 1


def test_csv_export_and_import_carry_relations_with_identifier_mapping(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project("CSVX")
        first, _ = _make_case(project, "Exported dependent")
        second, _ = _make_case(project, "Exported prerequisite")
        create_relation(project, first, second,
                        TMCaseRelationType.DEPENDS_ON, "admin")
        db.session.commit()
        second_identifier = second.identifier
        pid = project.id

    exported = client.get(f"/tm/projects/{pid}/spec/export") \
        .get_data(as_text=True)
    assert "relations" in exported
    assert f"depends_on:{second_identifier}" in exported

    rows, errors = parse_cases_csv(exported)
    assert not errors
    with app.app_context():
        target = _project("CSVI")
        db.session.commit()
        plan = plan_import(target, rows, "create")
        report = apply_import_report(target, plan, "admin")
        db.session.commit()
        assert report["created"] == 2
        assert report["relations"] == 1
        assert report["relation_errors"] == []
        relation = TMTestCaseRelation.query.filter_by(
            project_id=target.id).one()
        assert relation.case.version_row().title == "Exported dependent"
        assert relation.related_case.version_row().title == "Exported prerequisite"


def test_csv_import_relation_error_is_atomic(app):
    rows, errors = parse_cases_csv(
        "title,relations\nDependent,depends_on:MISSING\nOther,\n")
    assert not errors
    with app.app_context():
        project = _project("CSVERR")
        db.session.commit()
        plan = plan_import(project, rows, "create")
        with pytest.raises(RelationError, match="MISSING"):
            apply_import_report(project, plan, "admin")
        db.session.rollback()
        assert TMTestCase.query.filter_by(project_id=project.id).count() == 0
        assert TMTestCaseRelation.query.filter_by(project_id=project.id).count() == 0


def test_search_and_rest_relation_crud_filter_and_validation(client, app):
    login(client, "admin")
    with app.app_context():
        project = _project("APIR")
        first, _ = _make_case(project, "API dependent")
        second, _ = _make_case(project, "API prerequisite")
        db.session.commit()
        secret = _token()
        pid, first_id, second_id = project.id, first.id, second.id

    body = client.get("/tm/search?relation_type=depends_on") \
        .get_data(as_text=True)
    assert "API dependent" not in body
    response = client.post(f"/tm/api/v1/cases/{first_id}/relations",
                           headers=_auth(secret), json={
                               "related_case_id": second_id,
                               "relation_type": "depends_on"})
    assert response.status_code == 201, response.get_json()
    relation = response.get_json()
    assert relation["label"] == "depends on"
    assert relation["inverse_label"] == "required by"

    duplicate = client.post(f"/tm/api/v1/cases/{first_id}/relations",
                            headers=_auth(secret), json={
                                "related_case_id": second_id,
                                "relation_type": "depends_on"})
    assert duplicate.status_code == 409

    body = client.get("/tm/search?relation_type=depends_on") \
        .get_data(as_text=True)
    assert "API dependent" in body
    assert "API prerequisite" in body
    response = client.get(
        f"/tm/api/v1/projects/{pid}/cases?relation_type=depends_on",
        headers=_auth(secret))
    assert {item["id"] for item in response.get_json()["items"]} == {
        first_id, second_id}
    response = client.get(f"/tm/api/v1/cases/{second_id}",
                          headers=_auth(secret))
    detail = response.get_json()["relations"][0]
    assert detail["label"] == "required by"
    assert detail["other_case_identifier"].endswith("0001")

    response = client.delete(
        f"/tm/api/v1/cases/{first_id}/relations/{relation['id']}",
        headers=_auth(secret),
        json={"reason": "test relation cleanup reason"})
    assert response.status_code == 200
    with app.app_context():
        assert TMTestCaseRelation.query.count() == 0


def test_rest_execution_enforces_dependencies_and_audits_override(client, app):
    ids = _execution_setup(app)
    with app.app_context():
        secret = _token()
    payload = {"case_id": ids["main"], "build_id": ids["build"],
               "status": "passed", "notes": "api"}
    response = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                           headers=_auth(secret), json=payload)
    assert response.status_code == 409
    assert response.get_json()["error"]["kind"] == "dependency_blocked"
    assert "not run" in response.get_json()["error"]["message"]

    payload.update({"dependency_override": True,
                    "dependency_override_comment": "api override reason"})
    response = client.post(f"/tm/api/v1/plans/{ids['plan']}/executions",
                           headers=_auth(secret), json=payload)
    assert response.status_code == 201, response.get_json()
    with app.app_context():
        assert TMExecution.query.filter_by(case_id=ids["main"]).count() == 1
        audit = AuditEvent.query.filter_by(
            event="tm.api.execution.dependency_override").one()
        assert "api override reason" in audit.detail
