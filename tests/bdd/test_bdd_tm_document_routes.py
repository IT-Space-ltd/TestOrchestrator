"""pytest-bdd journeys for user-visible generated-document routes."""

import pytest
from pytest_bdd import given, scenarios, then, when

from testorchestrator import modules
from tests.conftest import login
from tests.tm_document_route_helpers import (
    add_member, grant_plan, make_case, make_generated_document, make_plan,
    make_project, make_suite, specification_post_payload)

scenarios("features/tm_document_routes.feature")


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "bdd")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


@pytest.fixture
def document_flow(app, client):
    return {"app": app, "client": client}


@given("a test manager belongs to a project with documented cases")
def manager_document_world(document_flow):
    app = document_flow["app"]
    with app.app_context():
        project = make_project("BDDG", "BDD document project")
        add_member(project, "test_manager", "test_manager")
        suite = make_suite(project, "BDD included suite")
        excluded_suite = make_suite(project, "BDD excluded suite", order=2)
        included = make_case(project, title="BDD included case",
                             suite_id=suite)
        excluded = make_case(project, title="BDD excluded case",
                             suite_id=excluded_suite)
        document_flow.update({
            "project": project, "suite": suite,
            "included_identifier": included["identifier"],
            "excluded_identifier": excluded["identifier"],
        })
    response = login(document_flow["client"], "test_manager")
    assert response.status_code == 200


@when("the user opens the specification document form")
def open_specification_document_form(document_flow):
    response = document_flow["client"].get(
        f"/tm/projects/{document_flow['project']}/specification-document")
    assert response.status_code == 200
    assert "Generate test case document" in response.get_data(as_text=True)


@when("requests an HTML document for the selected suite")
def request_selected_html_document(document_flow):
    response = document_flow["client"].post(
        f"/tm/projects/{document_flow['project']}/specification-document",
        data=specification_post_payload(document_flow["suite"], fmt="html"))
    document_flow["document_response"] = response


@then("the document is delivered as a safe attachment")
def document_is_safe_attachment(document_flow):
    response = document_flow["document_response"]
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert "attachment" in response.headers.get("Content-Disposition", "")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]


@then("the document contains the selected case but not the excluded case")
def document_contains_only_selected_case(document_flow):
    body = document_flow["document_response"].get_data(as_text=True)
    assert document_flow["included_identifier"] in body
    assert "BDD included case" in body
    assert document_flow["excluded_identifier"] not in body
    assert "BDD excluded case" not in body


@given("a plan-restricted member has visible and hidden generated documents")
def restricted_member_document_world(document_flow):
    app = document_flow["app"]
    with app.app_context():
        project = make_project("BDDP", "BDD plan documents")
        member_id = add_member(project, "test_manager", "test_manager",
                               plan_access="selected")
        visible_plan = make_plan(project, "BDD visible plan")
        hidden_plan = make_plan(project, "BDD hidden plan")
        grant_plan(member_id, visible_plan)
        visible = make_generated_document(
            project, "BDD visible generated document", plan_id=visible_plan)
        hidden = make_generated_document(
            project, "BDD hidden generated document", plan_id=hidden_plan)
        document_flow.update({
            "project": project, "visible_document": visible,
            "hidden_document": hidden,
        })
    response = login(document_flow["client"], "test_manager")
    assert response.status_code == 200


@when("the member opens the generated document list")
def open_generated_document_list(document_flow):
    response = document_flow["client"].get(
        f"/tm/projects/{document_flow['project']}/generated-documents")
    assert response.status_code == 200
    document_flow["listing"] = response.get_data(as_text=True)


@then("the visible document is shown and the hidden document is not")
def listing_filters_hidden_plan_document(document_flow):
    assert "BDD visible generated document" in document_flow["listing"]
    assert "BDD hidden generated document" not in document_flow["listing"]


@then("direct access to the hidden generated document is not found")
def hidden_document_direct_access_is_not_found(document_flow):
    project = document_flow["project"]
    hidden = document_flow["hidden_document"]
    detail = document_flow["client"].get(
        f"/tm/projects/{project}/generated-documents/{hidden}")
    download = document_flow["client"].get(
        f"/tm/projects/{project}/generated-documents/{hidden}/download")
    assert detail.status_code == 404
    assert download.status_code == 404
