"""Delta 1 — D13 builds active/inactive (BLD-01/06) + D14 time summary (TIM-03)."""

from datetime import timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent
from testorchestrator.tm.milestones import latest_active_build
from testorchestrator.tm.models import (TMBuild, TMBuildState, TMPlan,
                                        TMProject, TMTestCase)
from testorchestrator.tm.plan_routes import plan_progress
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
                data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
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
        f"/builds/{scenario['build']}/active",
            data={"reason": "build visibility review"}, follow_redirects=True)
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(TMBuild, scenario["build"]).active is False
    client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/builds/{scenario['build']}/active",
            data={"reason": "build visibility review"}, follow_redirects=True)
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


def test_inactive_included_in_history_unless_filtered_out(
        client, app, scenario):
    base = (f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
            "/reports")
    r = client.get(base + "?report=execution_history")
    assert "<td>b1</td>" in r.get_data(as_text=True)
    with app.app_context():
        b = db.session.get(TMBuild, scenario["build"])
        b.active = False
        db.session.commit()
    r = client.get(base + "?report=execution_history")
    assert "<td>b1</td>" in r.get_data(as_text=True)
    r = client.get(base + "?report=execution_history&exclude_inactive=1")
    assert "<td>b1</td>" not in r.get_data(as_text=True)


def test_latest_build_is_most_recently_created_active_build(
        client, app, scenario):
    with app.app_context():
        first = db.session.get(TMBuild, scenario["build"])
        newer = TMBuild(plan_id=scenario["plan"], name="b2-newer",
                        active=False, created_by="admin",
                        created_at=first.created_at + timedelta(minutes=1))
        db.session.add(newer)
        db.session.commit()
        plan = db.session.get(TMPlan, scenario["plan"])
        assert latest_active_build(plan).id == scenario["build"]
        assert plan_progress(plan)["counts"]["passed"] == 1

    body = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}/execute") \
        .get_data(as_text=True)
    assert f'<option value="{scenario["build"]}" selected>' in body
    assert "b2-newer" not in body


def test_build_flags_ui_explanations_closed_recording_and_audit(
        client, app, scenario):
    response = client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/builds/{scenario['build']}/active",
            data={"reason": "build visibility review"}, follow_redirects=True)
    assert response.status_code == 200
    response = client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/builds/{scenario['build']}/state", data={"action": "close", "reason": "test lifecycle reason"},
        follow_redirects=True)
    assert response.status_code == 200

    with app.app_context():
        build = db.session.get(TMBuild, scenario["build"])
        assert build.active is False
        assert build.state == TMBuildState.CLOSED
        active_audit = AuditEvent.query.filter_by(
            event="tm.build.deactivated").one()
        state_audit = AuditEvent.query.filter_by(
            event="tm.build.close").one()
        assert "active True -> False" in active_audit.detail
        assert "state open -> closed" in state_audit.detail

    detail = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}") \
        .get_data(as_text=True)
    assert "<th>State</th><th>Activity</th>" in detail
    assert "Closed builds are locked against new results." in detail
    assert "Inactive builds are hidden from pickers" in detail

    execute = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute?build={scenario['build']}&case={scenario['case']}") \
        .get_data(as_text=True)
    assert "This build is closed — results are locked." in execute
    assert "execution-record-form" not in execute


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
