"""Manual execution tests (spec §7.10)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.exec_models import (TMExecution, TMResultStatus,
                                             effective_execution)
from testorchestrator.tm.models import (TMBuild, TMBuildState, TMPlan,
                                        TMPlanStatus, TMProject, TMTestCase)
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
    """project + case + active plan with the case + one open build."""
    with app.app_context():
        p = TMProject(code="EXE", name="ExeProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    client.post(f"/tm/projects/{pid}/cases/new", data={
        "title": "Pay by card", "importance": "high",
        "execution_type": "manual",
        "step_action": ["open checkout", "pay"],
        "step_expected": ["form", "success"]}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/new",
                data={"name": "Sprint 40"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=pid).one()
        case = TMTestCase.query.filter_by(project_id=pid).one()
        ids = {"project": pid, "plan": plan.id, "case": case.id}
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/entries/add",
                data={"case_ids": [ids["case"]]}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/state",
                data={"action": "activate"}, follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    return ids


def _record(client, ids, status="passed", **extra):
    data = {"build_id": ids["build"], "status": status, "notes": "n"}
    data.update(extra)
    return client.post(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
        f"/execute/{ids['case']}/record",
        data=data, follow_redirects=True)


def test_record_result_and_effective(client, app, scenario):
    resp = _record(client, scenario, "passed")
    assert resp.status_code == 200
    with app.app_context():
        exe = TMExecution.query.one()
        assert exe.status == TMResultStatus.PASSED
        assert exe.executor == "admin"
        eff = effective_execution(scenario["plan"], scenario["case"],
                                  scenario["build"], None)
        assert eff.id == exe.id


def test_reexecution_appends_latest_wins(client, app, scenario):
    _record(client, scenario, "failed")
    _record(client, scenario, "passed")
    with app.app_context():
        assert TMExecution.query.count() == 2
        eff = effective_execution(scenario["plan"], scenario["case"],
                                  scenario["build"], None)
        assert eff.status == TMResultStatus.PASSED


def test_closed_build_rejects(client, app, scenario):
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/builds/{scenario['build']}/state",
        data={"action": "close"}, follow_redirects=True)
    _record(client, scenario, "passed")
    with app.app_context():
        assert TMExecution.query.count() == 0


def test_correction_within_grace_updates_in_place(client, app, scenario):
    _record(client, scenario, "failed")
    with app.app_context():
        exe_id = TMExecution.query.one().id
    _record(client, scenario, "passed", correct="1")
    with app.app_context():
        assert TMExecution.query.count() == 1  # no new record
        exe = db.session.get(TMExecution, exe_id)
        assert exe.status == TMResultStatus.PASSED
        assert exe.corrections == 1


def test_bulk_requires_note_and_records_each(client, app, scenario):
    url = (f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
           "/execute/bulk")
    client.post(url, data={"build_id": scenario["build"], "status": "passed",
                           "case_ids": [scenario["case"]], "notes": ""},
                follow_redirects=True)
    with app.app_context():
        assert TMExecution.query.count() == 0  # note mandatory
    client.post(url, data={"build_id": scenario["build"], "status": "passed",
                           "case_ids": [scenario["case"]],
                           "notes": "smoke pass"},
                follow_redirects=True)
    with app.app_context():
        assert TMExecution.query.count() == 1


def test_step_results_stored(client, app, scenario):
    _record(client, scenario, "failed",
            step_status=["passed", "failed"], step_actual=["ok", "boom"])
    with app.app_context():
        exe = TMExecution.query.one()
        assert len(exe.step_results) == 2
        assert exe.step_results[1].status == TMResultStatus.FAILED
        assert exe.step_results[1].actual == "boom"


def test_entry_removal_blocked_with_executions(client, app, scenario):
    _record(client, scenario, "passed")
    with app.app_context():
        from testorchestrator.tm.models import TMPlanEntry
        entry = TMPlanEntry.query.filter_by(plan_id=scenario["plan"]).one()
        eid = entry.id
    # plain removal blocked
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/entries/{eid}/remove", follow_redirects=True)
    with app.app_context():
        from testorchestrator.tm.models import TMPlanEntry
        assert TMPlanEntry.query.filter_by(id=eid).count() == 1
    # detach works for admin and keeps history
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/entries/{eid}/remove", data={"detach": "1"},
        follow_redirects=True)
    with app.app_context():
        from testorchestrator.tm.models import TMPlanEntry
        assert db.session.get(TMPlanEntry, eid).detached is True
        assert TMExecution.query.count() == 1  # history kept


def test_execution_view_renders_and_carry_forward(client, app, scenario):
    _record(client, scenario, "passed")
    # new build with carry-forward shows the previous result
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/builds/new",
        data={"name": "b2", "carry_forward": "1"}, follow_redirects=True)
    with app.app_context():
        b2 = TMBuild.query.filter_by(name="b2").one().id
    page = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute?build={b2}")
    assert page.status_code == 200
    assert b"passed" in page.data  # carried-forward previous result
    # progress counts now include the execution
    page2 = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}")
    assert b"1 passed" in page2.data or b"passed" in page2.data
