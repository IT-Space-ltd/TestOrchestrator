"""pytest-bdd journeys for user-visible CSV import/export routes."""

import io

import pytest
from pytest_bdd import given, scenarios, then, when

from testorchestrator import modules
from testorchestrator.models import AuditEvent
from testorchestrator.tm.models import (TMCaseRelationType, TMTestCase,
                                        TMTestCaseRelation)
from tests.conftest import login
from tests.tm_import_route_helpers import (
    add_member, grant_tm_access, make_project, preview_payload)

scenarios("features/tm_import_routes.feature")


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
def import_flow(app, client):
    return {"app": app, "client": client}


@given("a test manager belongs to a project ready for CSV import")
def manager_import_world(import_flow):
    with import_flow["app"].app_context():
        project = make_project("BIMC", "BDD CSV import project")
        add_member(project, "test_manager", "test_manager")
        import_flow["project"] = project
    response = login(import_flow["client"], "test_manager")
    assert response.status_code == 200


@when("the user opens the CSV import form")
def open_import_form(import_flow):
    response = import_flow["client"].get(
        f"/tm/projects/{import_flow['project']}/spec/import")
    assert response.status_code == 200
    assert "Import test cases" in response.get_data(as_text=True)


@when("uploads a two-case CSV for preview")
def upload_two_case_csv(import_flow):
    content = (
        "identifier,suite,title,steps,keywords,relations\n"
        "EXT-TC-0001,Regression,BDD prerequisite,open | shown,regression,\n"
        "EXT-TC-0002,Regression,BDD dependent,run | done,regression,depends_on:EXT-TC-0001\n"
    ).encode()
    response = import_flow["client"].post(
        f"/tm/projects/{import_flow['project']}/spec/import",
        data={"stage": "preview", "policy": "create", "format": "csv",
              "csvfile": (io.BytesIO(content), "cases.csv")},
        content_type="multipart/form-data")
    assert response.status_code == 200
    import_flow["preview_response"] = response


@then("the preview shows both rows for creation")
def preview_shows_two_creates(import_flow):
    page = import_flow["preview_response"].get_data(as_text=True)
    assert "2</strong> to create" in page
    assert "BDD prerequisite" in page
    assert "BDD dependent" in page


@when("the user explicitly confirms the preview")
def confirm_preview(import_flow):
    payload = preview_payload(import_flow["preview_response"])
    response = import_flow["client"].post(
        f"/tm/projects/{import_flow['project']}/spec/import",
        data={"stage": "confirm", "payload": payload},
        follow_redirects=True)
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Import complete: 2 created" in page
    assert "1 relations created" in page


@then("both imported cases exist with generated project identifiers")
def imported_cases_exist(import_flow):
    with import_flow["app"].app_context():
        cases = TMTestCase.query.filter_by(
            project_id=import_flow["project"]).order_by(
            TMTestCase.identifier).all()
        assert [case.identifier for case in cases] == [
            "BIMC-TC-0001", "BIMC-TC-0002"]
        assert [case.version_row().title for case in cases] == [
            "BDD prerequisite", "BDD dependent"]
        relation = TMTestCaseRelation.query.one()
        assert relation.case_id == cases[1].id
        assert relation.related_case_id == cases[0].id
        assert relation.relation_type == TMCaseRelationType.DEPENDS_ON


@then("the CSV export downloads those cases and writes audit evidence")
def export_contains_imported_cases_and_audit(import_flow):
    response = import_flow["client"].get(
        f"/tm/projects/{import_flow['project']}/spec/export")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "BIMC-TC-0001" in body
    assert "BDD prerequisite" in body
    assert "BDD dependent" in body
    with import_flow["app"].app_context():
        assert AuditEvent.query.filter_by(
            event="tm.spec.exported").count() == 1


@given("a tester is a project member but outside another private project")
def member_permission_and_visibility_world(import_flow):
    with import_flow["app"].app_context():
        member_project = make_project("BNOP", "BDD forbidden import project")
        hidden_project = make_project("BHID", "BDD hidden import project")
        add_member(member_project, "tester", "tester")
        grant_tm_access("tester")
        import_flow.update({"member_project": member_project,
                            "hidden_project": hidden_project})
    response = login(import_flow["client"], "tester")
    assert response.status_code == 200


@when("the tester tries the import and export routes in the member project")
def member_tries_member_import_routes(import_flow):
    project = import_flow["member_project"]
    import_flow["member_import"] = import_flow["client"].get(
        f"/tm/projects/{project}/spec/import")
    import_flow["member_export"] = import_flow["client"].get(
        f"/tm/projects/{project}/spec/export")


@then("both member-project exchange routes are forbidden")
def member_exchange_routes_are_forbidden(import_flow):
    assert import_flow["member_import"].status_code == 403
    assert import_flow["member_export"].status_code == 403


@when("the tester tries the exchange routes in the hidden private project")
def member_tries_hidden_import_routes(import_flow):
    project = import_flow["hidden_project"]
    import_flow["hidden_import"] = import_flow["client"].get(
        f"/tm/projects/{project}/spec/import")
    import_flow["hidden_export"] = import_flow["client"].get(
        f"/tm/projects/{project}/spec/export")


@then("both hidden-project exchange routes are indistinguishable from missing")
def hidden_exchange_routes_are_not_found(import_flow):
    assert import_flow["hidden_import"].status_code == 404
    assert import_flow["hidden_export"].status_code == 404
    with import_flow["app"].app_context():
        assert TMTestCase.query.count() == 0
