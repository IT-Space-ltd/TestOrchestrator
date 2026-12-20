"""TM reports tests (spec §7.14 subset)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.exec_models import TMExecution
from testorchestrator.tm.models import TMBuild, TMPlan, TMProject, TMTestCase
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
def scenario(client, app):
    with app.app_context():
        p = TMProject(code="REP", name="RepProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    for title in ("Alpha case", "Beta case"):
        client.post(f"/tm/projects/{pid}/cases/new", data={
            "title": title, "execution_type": "manual"},
            follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/new",
                data={"name": "RepPlan"}, follow_redirects=True)
    with app.app_context():
        ids = {"project": pid,
               "plan": TMPlan.query.filter_by(project_id=pid).one().id}
        ids["cases"] = [c.id for c in
                        TMTestCase.query.filter_by(project_id=pid).all()]
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/entries/add",
                data={"case_ids": ids["cases"]}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def _exec(client, ids, case, status, build=None):
    client.post(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
        f"/execute/{case}/record",
        data={"build_id": build or ids["build"], "status": status},
        follow_redirects=True)


def test_plan_status_counts(client, app, scenario):
    _exec(client, scenario, scenario["cases"][0], "passed")
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=plan_status")
    assert page.status_code == 200
    assert b"1 passed" in page.data
    assert b"1 not run" in page.data


def test_failed_blocked_and_not_run_filters(client, app, scenario):
    _exec(client, scenario, scenario["cases"][0], "failed")
    base = (f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
            "/reports")
    page = client.get(base + "?report=failed_blocked&build="
                      + scenario["build"])
    assert b"Alpha case" in page.data
    assert b"Beta case" not in page.data
    page = client.get(base + "?report=not_run&build=" + scenario["build"])
    assert b"Beta case" in page.data
    assert b"Alpha case" not in page.data


def test_build_comparison_highlights_regression(client, app, scenario):
    _exec(client, scenario, scenario["cases"][0], "passed")
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/builds/new", data={"name": "b2"}, follow_redirects=True)
    with app.app_context():
        b2 = TMBuild.query.filter_by(name="b2").one().id
    _exec(client, scenario, scenario["cases"][0], "failed", build=b2)
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/reports?report=build_comparison&build_a={scenario['build']}"
        f"&build_b={b2}")
    assert b"regression" in page.data
    assert b"1 regression" in page.data


def test_csv_export(client, app, scenario):
    _exec(client, scenario, scenario["cases"][0], "passed")
    resp = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=case_overview&format=csv")
    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    assert b"identifier,title,result" in resp.data
    assert b"passed" in resp.data


def test_execution_history_rows(client, app, scenario):
    _exec(client, scenario, scenario["cases"][0], "failed")
    _exec(client, scenario, scenario["cases"][0], "passed")
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=execution_history")
    assert page.data.count(b"badge") >= 2
    assert b"failed" in page.data
    assert b"passed" in page.data
