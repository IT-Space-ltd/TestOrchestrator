"""pytest-bdd journeys for user-visible TM copy routes."""

from urllib.parse import urlsplit

import pytest
from pytest_bdd import given, scenarios, then, when

from testorchestrator import modules
from testorchestrator.models import User
from testorchestrator.tm.copy_models import TMCopyRun
from testorchestrator.tm.models import TMTestCase, TMVisibility
from tests.conftest import login
from tests.tm_copy_route_helpers import (
    add_member, form_payload, make_case, make_project, make_suite_tree,
    spec_options)

scenarios("features/tm_copy_routes.feature")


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
def copy_flow(app, client):
    return {"app": app, "client": client}


@given("a test manager has source and target projects with a copyable case")
def manager_copy_world(copy_flow):
    app = copy_flow["app"]
    with app.app_context():
        source = make_project("BDS", "BDD copy source")
        target = make_project("BDT", "BDD copy target")
        add_member(source, "test_manager", "test_manager")
        add_member(target, "test_manager", "test_manager")
        suites = make_suite_tree(source)
        case = make_case(source, title="BDD portable case",
                         suite_id=suites["child_id"])
        copy_flow.update({
            "source": source, "target": target, "case_id": case["id"],
            "case_identifier": case["identifier"]
        })
    response = login(copy_flow["client"], "test_manager")
    assert response.status_code == 200


@when("the user opens the specification pull entry in the target project")
def open_pull_entry(copy_flow):
    response = copy_flow["client"].get(
        f"/tm/projects/{copy_flow['target']}/copy/pull/specification")
    assert response.status_code == 200
    assert "BDD copy source" in response.get_data(as_text=True)


@when("chooses the source project for the pull copy")
def choose_pull_source(copy_flow):
    response = copy_flow["client"].post(
        f"/tm/projects/{copy_flow['target']}/copy/pull/specification",
        data={"source_project_id": copy_flow["source"]})
    assert response.status_code == 302
    copy_flow["wizard_location"] = response.headers["Location"]


@when("opens the preselected specification copy wizard")
def open_preselected_wizard(copy_flow):
    location = copy_flow["wizard_location"]
    assert f"/tm/projects/{copy_flow['source']}/copy/specification" in location
    assert f"target_project_id={copy_flow['target']}" in location
    parsed = urlsplit(location)
    path = parsed.path + ("?" + parsed.query if parsed.query else "")
    response = copy_flow["client"].get(path)
    assert response.status_code == 200
    assert "Copy suites and test cases" in response.get_data(as_text=True)


@when("continues to the target and options step")
def continue_to_options(copy_flow):
    response = copy_flow["client"].post(
        f"/tm/projects/{copy_flow['source']}/copy/specification",
        data={"step": "options", "case_ids": [copy_flow["case_id"]],
              "target_project_id": copy_flow["target"],
              "copy_attachments": "0"})
    assert response.status_code == 200
    assert "Current target:" in response.get_data(as_text=True)
    assert "BDD copy target" in response.get_data(as_text=True)


def _spec_payload(copy_flow, step):
    options = spec_options(copy_flow["target"], copy_attachments="0")
    return form_payload(step, options, case_ids=[copy_flow["case_id"]])


@when("reviews the mandatory specification dry run")
def review_specification_dry_run(copy_flow):
    response = copy_flow["client"].post(
        f"/tm/projects/{copy_flow['source']}/copy/specification",
        data=_spec_payload(copy_flow, "preview"))
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Dry run only" in page
    assert copy_flow["case_identifier"] in page


@when("confirms the specification copy")
def confirm_specification_copy(copy_flow):
    response = copy_flow["client"].post(
        f"/tm/projects/{copy_flow['source']}/copy/specification",
        data=_spec_payload(copy_flow, "confirm"), follow_redirects=True)
    assert response.status_code == 200
    copy_flow["final_page"] = response.get_data(as_text=True)


@then("the copied case exists in the target project")
def copied_case_exists(copy_flow):
    with copy_flow["app"].app_context():
        copied = TMTestCase.query.filter_by(
            project_id=copy_flow["target"]).one()
        assert copied.origin_project_code == "BDS"
        assert copied.origin_identifier == copy_flow["case_identifier"]
        copy_flow["copied_identifier"] = copied.identifier


@then("the copy report shows the source mapping")
def copy_report_shows_mapping(copy_flow):
    page = copy_flow["final_page"]
    assert "Copy report" in page
    assert copy_flow["case_identifier"] in page
    assert copy_flow["copied_identifier"] in page


@given("a designer can read the source project but only view the target project")
def designer_without_target_rights(copy_flow):
    app = copy_flow["app"]
    with app.app_context():
        source = make_project("BPS", "BDD permission source")
        target = make_project("BPT", "BDD permission target",
                              visibility=TMVisibility.INTERNAL)
        add_member(source, "tester", "test_designer")
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        case = make_case(source, title="Forbidden copy case")
        copy_flow.update({"source": source, "target": target,
                          "case_id": case["id"]})
    response = login(copy_flow["client"], "tester")
    assert response.status_code == 200


@when("the designer tries to preview a copy into the target project")
def designer_previews_forbidden_copy(copy_flow):
    response = copy_flow["client"].post(
        f"/tm/projects/{copy_flow['source']}/copy/specification",
        data=_spec_payload(copy_flow, "preview"))
    copy_flow["response"] = response


@then("the copy is refused with forbidden access")
def copy_is_forbidden(copy_flow):
    assert copy_flow["response"].status_code == 403


@then("no copy run or target case is created")
def no_copy_side_effects(copy_flow):
    with copy_flow["app"].app_context():
        assert TMCopyRun.query.count() == 0
        assert TMTestCase.query.filter_by(
            project_id=copy_flow["target"]).count() == 0
