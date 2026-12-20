"""Assignment tests (spec §7.11)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.assign_models import TMAssignment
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
        p = TMProject(code="ASG", name="AsgProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    client.post(f"/tm/projects/{pid}/cases/new", data={
        "title": "Refund flow", "importance": "high",
        "execution_type": "manual"}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/new",
                data={"name": "Sprint 41"}, follow_redirects=True)
    with app.app_context():
        ids = {"project": pid,
               "plan": TMPlan.query.filter_by(project_id=pid).one().id,
               "case": TMTestCase.query.filter_by(project_id=pid).one().id}
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def _assign(client, ids, user_id, due=""):
    return client.post(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/assign",
        data={"build_id": ids["build"], "case_ids": [ids["case"]],
              "user_id": user_id, "due_date": due}, follow_redirects=True)


def _admin_id(app):
    with app.app_context():
        return User.query.filter_by(username="admin").one().id


def test_assign_and_my_list(client, app, scenario):
    uid = _admin_id(app)
    resp = _assign(client, scenario, uid, due="2020-01-01")
    assert resp.status_code == 200
    with app.app_context():
        assert TMAssignment.query.count() == 1
    page = client.get("/tm/my-executions")
    assert b"Refund flow" in page.data
    assert b"overdue" in page.data  # due in the past + not run → overdue


def test_reassign_replaces_row(client, app, scenario):
    uid = _admin_id(app)
    _assign(client, scenario, uid)
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        from testorchestrator.tm.models import TMProjectMember
        db.session.add(TMProjectMember(project_id=scenario["project"],
                                       user_id=tester.id,
                                       project_role="tester",
                                       added_by="admin"))
        db.session.commit()
        tid = tester.id
    _assign(client, scenario, tid)
    with app.app_context():
        rows = TMAssignment.query.all()
        assert len(rows) == 1
        assert rows[0].user_id == tid


def test_unassign(client, app, scenario):
    _assign(client, scenario, _admin_id(app))
    with app.app_context():
        aid = TMAssignment.query.one().id
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/unassign",
        data={"assignment_id": aid, "build_id": scenario["build"],
              "reason": "assignment no longer valid"},
        follow_redirects=True)
    with app.app_context():
        assert TMAssignment.query.count() == 0


def test_workload_counts(client, app, scenario):
    _assign(client, scenario, _admin_id(app))
    # not run yet → remaining 1
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/workload")
    assert b"admin" in page.data
    # execute → completed
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case']}/record",
        data={"build_id": scenario["build"], "status": "passed"},
        follow_redirects=True)
    with app.app_context():
        assert TMExecution.query.count() == 1
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/workload")
    assert page.status_code == 200


def test_tester_cannot_assign(client, app, scenario):
    with app.app_context():
        from testorchestrator.tm.models import TMProjectMember
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(project_id=scenario["project"],
                                       user_id=tester.id,
                                       project_role="tester",
                                       added_by="admin"))
        db.session.commit()
    login(client, "tester")
    resp = _assign(client, scenario, _admin_id(app))
    assert resp.status_code == 403
    with app.app_context():
        assert TMAssignment.query.count() == 0


def test_plan_copy_full_carries_assignments(client, app, scenario):
    _assign(client, scenario, _admin_id(app))
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/copy", data={"mode": "full"}, follow_redirects=True)
    with app.app_context():
        assert TMPlan.query.count() == 2
        # original + copied assignment rows
        assert TMAssignment.query.count() == 2
