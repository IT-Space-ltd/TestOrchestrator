"""Delta 1 — D13 builds active/inactive (BLD-01/06) + D14 time summary (TIM-03)."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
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
    """project + case + active plan with the case + one open build + result."""
    with app.app_context():
        p = TMProject(code="DLT", name="DeltaProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    client.post(f"/tm/projects/{pid}/cases/new", data={
        "title": "Case one", "importance": "high",
        "execution_type": "manual", "estimated_minutes": "30"},
        follow_redirects=True)
    client.post(f"/tm/projects/{pid}/plans/new",
                data={"name": "Plan A"}, follow_redirects=True)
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
    client.post(f"/tm/projects/{pid}/plans/{ids['plan']}"
                f"/execute/{ids['case']}/record",
                data={"build_id": ids["build"], "status": "passed",
                      "notes": "n", "duration": "600"},
                follow_redirects=True)
    return ids


def test_build_active_toggle(client, app, scenario):
    r = client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/builds/{scenario['build']}/active", follow_redirects=True)
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(TMBuild, scenario["build"]).active is False
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/builds/{scenario['build']}/active", follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMBuild, scenario["build"]).active is True


def test_inactive_hidden_from_execute_selector(client, app, scenario):
    with app.app_context():
        b = db.session.get(TMBuild, scenario["build"])
        b.active = False
        db.session.commit()
    r = client.get(f"/tm/projects/{scenario['project']}/plans/"
                   f"{scenario['plan']}/execute")
    assert f'<option value="{scenario["build"]}"' not in r.get_data(as_text=True)
    # deep link still works and includes it
    r = client.get(f"/tm/projects/{scenario['project']}/plans/"
                   f"{scenario['plan']}/execute?build={scenario['build']}")
    assert f'<option value="{scenario["build"]}"' in r.get_data(as_text=True)


def test_inactive_excluded_from_history_by_default(client, app, scenario):
    base = (f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
            "/reports")
    r = client.get(base + "?report=execution_history")
    assert "<td>b1</td>" in r.get_data(as_text=True)
    with app.app_context():
        b = db.session.get(TMBuild, scenario["build"])
        b.active = False
        db.session.commit()
    r = client.get(base + "?report=execution_history")
    assert "<td>b1</td>" not in r.get_data(as_text=True)
    r = client.get(base + "?report=execution_history&include_inactive=1")
    assert "<td>b1</td>" in r.get_data(as_text=True)


def test_time_summary_report(client, app, scenario):
    r = client.get(f"/tm/projects/{scenario['project']}/plans/"
                   f"{scenario['plan']}/reports?report=time_summary")
    body = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "Per suite" in body
    assert "Per tester" in body
    assert "Estimated (min)" in body
    # 600 seconds recorded = 10 minutes actual; 30 estimated
    assert "10.0" in body
    assert "30" in body
