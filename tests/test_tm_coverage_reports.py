"""Coverage report kinds (REP-06/07)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMPlan, TMProject, TMReqCaseLink,
                                        TMRequirement,
                                        TMRequirementVersion, TMTestCase)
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
        p = TMProject(code="COV", name="CovProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    client.post(f"/tm/projects/{pid}/cases/new", data={
        "title": "Coverage case", "execution_type": "manual"},
        follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/new",
                data={"name": "CovPlan"}, follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=pid).one()
        plan = TMPlan.query.filter_by(project_id=pid).one()
        req = TMRequirement(
            project_id=pid, identifier="COV-REQ-0001", created_by="admin")
        db.session.add(req)
        db.session.flush()
        db.session.add(TMRequirementVersion(
            requirement_id=req.id, version=1, title="Covered requirement",
            author="admin", change_note="created"))
        db.session.flush()
        db.session.add(TMReqCaseLink(requirement_id=req.id,
                                     case_id=case.id))
        db.session.commit()
        ids = {"project": pid, "plan": plan.id, "case": case.id,
               "req": req.id}
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    return ids


def test_req_coverage_report_shows_result(client, app, scenario):
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=req_coverage")
    assert page.status_code == 200
    assert b"Covered requirement" in page.data
    assert b"1 covered" in page.data
    # execute failed → rollup shows failed
    from testorchestrator.tm.models import TMBuild
    with app.app_context():
        bid = TMBuild.query.filter_by(plan_id=scenario["plan"]).one().id
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case']}/record",
        data={"build_id": bid, "status": "failed"}, follow_redirects=True)
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=req_coverage")
    assert b"failed" in page.data


def test_traceability_matrix_rows(client, app, scenario):
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=traceability")
    assert page.status_code == 200
    assert b"COV-REQ-0001" in page.data
    assert b"COV-TC-0001" in page.data


def test_coverage_csv_export(client, app, scenario):
    resp = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=req_coverage&format=csv")
    assert resp.mimetype == "text/csv"
    assert b"identifier,title,status,coverage" in resp.data
