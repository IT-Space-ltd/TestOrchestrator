"""Delta completion tests for SRC-03 advanced search and CF-07 filters."""

import json

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import (
    TMBuild, TMCaseVersionKeyword, TMCustomField, TMCustomFieldProject,
    TMCustomFieldValue, TMKeyword, TMPlan, TMPlanEntry, TMProject,
    TMProjectMember, TMReqCaseLink, TMRequirement, TMSearchFilter,
    TMSuite, TMTestCase, TMTestCaseVersion)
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


def _make_case(project_id, identifier, title, *, version=1, owner="",
               importance="medium", execution_type="manual",
               status="draft", summary="", postconditions="",
               origin=False):
    case = TMTestCase(
        project_id=project_id, identifier=identifier, owner=owner,
        importance=importance, execution_type=execution_type,
        status=status, current_version=version)
    if origin:
        case.origin_project_code = "SRC"
        case.origin_identifier = "SRC-TC-0042"
        case.origin_version = 5
        case.origin_copied_by = "copier"
    db.session.add(case)
    db.session.flush()
    db.session.add(TMTestCaseVersion(
        case_id=case.id, version=version, title=title, summary=summary,
        postconditions=postconditions, author="admin"))
    db.session.flush()
    return case


@pytest.fixture
def scenario(client, app):
    with app.app_context():
        project = TMProject(code="SFL", name="Search filters",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        field = TMCustomField(name="component", label="Component",
                              type="text", applies_to="case")
        db.session.add(field)
        db.session.flush()
        db.session.add(TMCustomFieldProject(field_id=field.id,
                                            project_id=project.id))
        alpha = _make_case(
            project.id, "SFL-TC-0001", "Alpha checkout", version=2,
            owner="jane", importance="high", status="approved",
            summary="reset workflow before payment",
            postconditions="reset workflow cleanup", origin=True)
        beta = _make_case(
            project.id, "SFL-TC-0002", "Beta import", owner="bob",
            importance="low", execution_type="automated",
            summary="slow backend import")
        for case, value in ((alpha, "ui"), (beta, "backend")):
            db.session.add(TMCustomFieldValue(
                field_id=field.id, object_type="case", object_id=case.id,
                value=value))
        keyword = TMKeyword(project_id=project.id, name="regression")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMCaseVersionKeyword(
            keyword_id=keyword.id, version_id=alpha.version_row().id))
        requirement = TMRequirement(project_id=project.id,
                                    identifier="SFL-REQ-0001")
        db.session.add(requirement)
        db.session.flush()
        db.session.add(TMReqCaseLink(requirement_id=requirement.id,
                                     case_id=alpha.id,
                                     requirement_version=1))
        suite = TMSuite(project_id=project.id, name="All cases")
        db.session.add(suite)
        db.session.flush()
        alpha.suite_id = suite.id
        beta.suite_id = suite.id
        plan = TMPlan(project_id=project.id, identifier="SFL-PLAN-0001",
                      name="Release plan", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="build one",
                        created_by="admin")
        db.session.add(build)
        db.session.commit()
        ids = {
            "project": project.id, "field": field.id, "alpha": alpha.id,
            "beta": beta.id, "suite": suite.id, "plan": plan.id,
            "build": build.id, "keyword": keyword.id,
            "requirement": requirement.id,
        }
    login(client, "admin")
    return ids


def test_search_identifier_version_text_origin_and_custom_field(client,
                                                                scenario):
    def titles(url):
        body = client.get(url).get_data(as_text=True)
        return ("Alpha checkout" in body, "Beta import" in body)

    assert titles("/tm/search?identifier=SFL-TC-0001") == (True, False)
    assert titles("/tm/search?version=2") == (True, False)
    assert titles("/tm/search?text=reset+workflow") == (True, False)
    assert titles("/tm/search?origin=SRC-TC-0042") == (True, False)
    assert titles(
        f"/tm/search?cf_field={scenario['field']}&cf_value=ui") == (True, False)
    # Leaving the field selector empty searches the value across enabled
    # case fields (the same CF-07 semantics used in tree/plan/report filters).
    assert titles("/tm/search?cf_value=ui") == (True, False)


def test_saved_search_filter_stores_all_criteria_and_reloads(client, app,
                                                             scenario):
    payload = {
        "action": "save_filter", "name": "alpha full criteria",
        "scope": "personal", "q": "Alpha",
        "identifier": "SFL-TC-0001", "version": "2",
        "text": "reset workflow", "status": "approved",
        "importance": "high", "execution_type": "manual", "owner": "jane",
        "keyword": "regression", "keyword_mode": "any",
        "requirement": "SFL-REQ-0001", "cf_field": scenario["field"],
        "cf_value": "ui", "origin": "SRC-TC-0042",
    }
    response = client.post("/tm/search/filters", data=payload,
                           follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        saved = TMSearchFilter.query.filter_by(
            name="alpha full criteria").one()
        criteria = json.loads(saved.criteria_json)
        filter_id = saved.id
    expected = {key for key in payload
                if key not in {"action", "name", "scope"}}
    assert expected <= set(criteria)
    assert criteria["origin"] == "SRC-TC-0042"
    assert criteria["cf_field"] == scenario["field"]
    assert criteria["cf_value"] == "ui"

    body = client.get(f"/tm/search?filter_id={filter_id}").get_data(
        as_text=True)
    assert "Alpha checkout" in body
    assert "Beta import" not in body
    assert 'value="SRC-TC-0042"' in body
    assert 'value="ui"' in body


def test_custom_field_filters_in_spec_tree_and_plan_building(client, app,
                                                             scenario):
    query = f"cf_field={scenario['field']}&cf_value=ui"
    body = client.get(
        f"/tm/projects/{scenario['project']}/spec?{query}").get_data(
        as_text=True)
    assert "Alpha checkout" in body
    assert "Beta import" not in body

    add_url = (f"/tm/projects/{scenario['project']}/plans/"
               f"{scenario['plan']}/entries/add")
    body = client.get(f"{add_url}?{query}").get_data(as_text=True)
    assert "Alpha checkout" in body
    assert "Beta import" not in body

    response = client.post(add_url, data={
        "suite_ids": [scenario["suite"]], "cf_field": scenario["field"],
        "cf_value": "ui"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        entries = TMPlanEntry.query.filter_by(plan_id=scenario["plan"]).all()
        assert {entry.case_id for entry in entries} == {scenario["alpha"]}

    # Direct case submissions are constrained by the active filter as well;
    # the criteria are not merely cosmetic form state.
    client.post(add_url, data={
        "case_ids": [scenario["beta"]], "cf_field": scenario["field"],
        "cf_value": "ui"}, follow_redirects=True)
    with app.app_context():
        entries = TMPlanEntry.query.filter_by(plan_id=scenario["plan"]).all()
        assert {entry.case_id for entry in entries} == {scenario["alpha"]}


def test_custom_field_value_filters_query_report_without_field_selection(
        client, app, scenario):
    # Put both cases into the plan; the report filter must be the only thing
    # narrowing the result list.
    with app.app_context():
        for position, case_id in enumerate(
                (scenario["alpha"], scenario["beta"]), start=1):
            case = db.session.get(TMTestCase, case_id)
            db.session.add(TMPlanEntry(
                plan_id=scenario["plan"], case_id=case_id,
                pinned_version_id=case.version_row().id, position=position))
        db.session.commit()
    body = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=query_metrics&cf_value=ui").get_data(as_text=True)
    assert "Alpha checkout" in body
    assert "Beta import" not in body


def test_shared_search_filter_visibility_is_project_scoped(client, app,
                                                           scenario):
    client.post("/tm/search/filters", data={
        "action": "save_filter", "name": "shared approved",
        "scope": "shared", "project_id": scenario["project"],
        "status": "approved"}, follow_redirects=True)
    client.post("/tm/search/filters", data={
        "action": "save_filter", "name": "admin personal",
        "scope": "personal", "status": "approved"}, follow_redirects=True)
    with app.app_context():
        shared = TMSearchFilter.query.filter_by(name="shared approved").one()
        personal = TMSearchFilter.query.filter_by(name="admin personal").one()
        user = User.query.filter_by(username="test_manager").one()
        db.session.add(TMProjectMember(project_id=scenario["project"],
                                       user_id=user.id))
        db.session.commit()
        shared_id, personal_id = shared.id, personal.id

    login(client, "test_manager")
    body = client.get(f"/tm/search?filter_id={shared_id}").get_data(
        as_text=True)
    assert "shared approved" in body
    assert "Alpha checkout" in body
    assert client.get(f"/tm/search?filter_id={personal_id}").status_code == 404


def test_custom_field_filters_use_field_defaults(client, app, scenario):
    with app.app_context():
        field = db.session.get(TMCustomField, scenario["field"])
        field.default_value = "ui"
        gamma = _make_case(scenario["project"], "SFL-TC-0003",
                           "Gamma default", status="draft")
        db.session.commit()
        assert gamma.id
    body = client.get(
        f"/tm/search?cf_field={scenario['field']}&cf_value=ui").get_data(
        as_text=True)
    assert "Alpha checkout" in body
    assert "Gamma default" in body
    assert "Beta import" not in body


def test_multiselect_filter_matches_discrete_values(client, app, scenario):
    with app.app_context():
        field = TMCustomField(name="components", label="Components",
                              type="multiselect", applies_to="case",
                              options=json.dumps(["ui", "backend", "backend2"]))
        db.session.add(field)
        db.session.flush()
        db.session.add(TMCustomFieldProject(field_id=field.id,
                                            project_id=scenario["project"]))
        db.session.add(TMCustomFieldValue(
            field_id=field.id, object_type="case",
            object_id=scenario["alpha"], value="ui,backend"))
        db.session.add(TMCustomFieldValue(
            field_id=field.id, object_type="case",
            object_id=scenario["beta"], value="backend2"))
        db.session.commit()
        field_id = field.id
    body = client.get(
        f"/tm/search?cf_field={field_id}&cf_value=backend").get_data(
        as_text=True)
    assert "Alpha checkout" in body
    assert "Beta import" not in body


def test_disabled_custom_field_option_never_matches_values(client, app,
                                                           scenario):
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        project.opt_custom_fields = False
        db.session.commit()
    body = client.get("/tm/search?cf_value=ui").get_data(as_text=True)
    assert "Alpha checkout" not in body
    assert "Beta import" not in body
