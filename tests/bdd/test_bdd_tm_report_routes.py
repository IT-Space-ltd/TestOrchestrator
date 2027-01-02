"""pytest-bdd journeys for user-visible TM report routes."""

import pytest
from pytest_bdd import given, scenarios, then, when

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import TMProjectMember
from tests.conftest import login
from tests.tm_report_helpers import build_report_world

scenarios("features/tm_report_routes.feature")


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
def report_flow(app, client):
    return {"app": app, "client": client}


@given("a test manager is signed in to a project with report data")
def manager_with_report_data(report_flow):
    app = report_flow["app"]
    with app.app_context():
        world = build_report_world()
        manager = User.query.filter_by(username="test_manager").one()
        db.session.add(TMProjectMember(
            project_id=world.project.id, user_id=manager.id,
            project_role="test_manager", added_by="admin"))
        db.session.commit()
        report_flow["project_id"] = world.project.id
        report_flow["plan_id"] = world.plan.id
        report_flow["build_id"] = world.build.id
    response = login(report_flow["client"], "test_manager")
    assert response.status_code == 200


def _reports_url(state, extra=""):
    return (f"/tm/projects/{state['project_id']}/plans/{state['plan_id']}"
            f"/reports?report=query_metrics&build={state['build_id']}" + extra)


@when('the user opens query metrics filtered to executions by "tester"')
def open_filtered_query_metrics(report_flow):
    response = report_flow["client"].get(
        _reports_url(report_flow, "&tester=tester"))
    assert response.status_code == 200
    report_flow["page"] = response.get_data(as_text=True)


@then("the report lists the beta case but not the alpha case")
def report_lists_only_beta(report_flow):
    assert "Beta report case" in report_flow["page"]
    assert "Alpha report case" not in report_flow["page"]
    assert "Gamma report case" not in report_flow["page"]


@when("the user exports the filtered query metrics report as CSV")
def export_filtered_query_metrics(report_flow):
    response = report_flow["client"].get(
        _reports_url(report_flow, "&tester=tester&format=csv"))
    assert response.status_code == 200
    report_flow["csv"] = response.get_data(as_text=True)
    report_flow["csv_response"] = response


@then("the CSV lists the beta case but not the alpha case")
def csv_lists_only_beta(report_flow):
    assert report_flow["csv_response"].mimetype == "text/csv"
    assert "Beta report case" in report_flow["csv"]
    assert "Alpha report case" not in report_flow["csv"]
    assert "Gamma report case" not in report_flow["csv"]


@when("the user downloads the milestone chart PNG")
def download_milestone_chart(report_flow):
    response = report_flow["client"].get(
        f"/tm/projects/{report_flow['project_id']}/plans/"
        f"{report_flow['plan_id']}/charts/milestones.png")
    report_flow["chart_response"] = response


@then("a PNG chart download is returned")
def png_chart_downloaded(report_flow):
    response = report_flow["chart_response"]
    assert response.status_code == 200
    assert response.mimetype == "image/png"
    assert response.data.startswith(b"\x89PNG\r\n\x1a\n")
    assert "attachment" in response.headers["Content-Disposition"]
