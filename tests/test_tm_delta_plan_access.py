"""Delta 1 — D5: plan-level access, role overrides, assigned-only."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMMemberPlan, TMPlan, TMProject,
                                        TMProjectMember, TMTestCase,
                                        plan_visible_to, role_in_plan)
from testorchestrator.models import User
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
    """project with two plans and tester as a member."""
    with app.app_context():
        p = TMProject(code="AC5", name="AccProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.commit()
    for name in ("Plan one", "Plan two"):
        client.post(f"/tm/projects/{pid}/plans/new", data={"name": name},
                    follow_redirects=True)
    # tester becomes a member
    client.post(f"/tm/projects/{pid}/members", data={
        "action": "add", "username": "tester", "project_role": "tester",
        "reason": "test coverage membership"},
        follow_redirects=True)
    with app.app_context():
        plans = TMPlan.query.filter_by(project_id=pid).order_by(
            TMPlan.created_at).all()
        tester = User.query.filter_by(username="tester").one()
        member = TMProjectMember.query.filter_by(
            project_id=pid, user_id=tester.id).one()
        return {"project": pid, "plan1": plans[0].id, "plan2": plans[1].id,
                "member": member.id, "tester_id": tester.id}


def test_restricted_member_cannot_see_other_plans(client, app, scenario):
    # restrict tester to plan1 only
    client.post(f"/tm/projects/{scenario['project']}/members", data={
        "action": "plan_access", "member_id": scenario["member"],
        "plan_access": "selected", "plan_ids": [scenario["plan1"]],
        "reason": "test coverage restriction"},
        follow_redirects=True)
    with app.app_context():
        m = db.session.get(TMProjectMember, scenario["member"])
        assert m.plan_access == "selected"
        assert TMMemberPlan.query.filter_by(member_id=m.id).count() == 1
    # tester sees only plan1 in the list, plan2 404s
    login(client, "tester")
    body = client.get(f"/tm/projects/{scenario['project']}/plans") \
        .get_data(as_text=True)
    assert "Plan one" in body
    assert "Plan two" not in body
    r = client.get(f"/tm/projects/{scenario['project']}/plans/"
                   f"{scenario['plan2']}")
    assert r.status_code == 404  # ACC-30/ACC-15 invisible, not forbidden
    r = client.get(f"/tm/projects/{scenario['project']}/plans/"
                   f"{scenario['plan1']}")
    assert r.status_code == 200


def test_plan_role_override(client, app, scenario):
    client.post(f"/tm/projects/{scenario['project']}/members", data={
        "action": "plan_access", "member_id": scenario["member"],
        "plan_access": "selected", "plan_ids": [scenario["plan1"]],
        f"override_{scenario['plan1']}": "test_manager",
        "reason": "test coverage override"},
        follow_redirects=True)
    with app.app_context():
        tester = db.session.get(User, scenario["tester_id"])
        plan = db.session.get(TMPlan, scenario["plan1"])
        # ACC-31: override wins over the project role
        assert role_in_plan(tester, plan, "tester") == "test_manager"
        plan2 = db.session.get(TMPlan, scenario["plan2"])
        assert role_in_plan(tester, plan2, "tester") == "tester"


def test_visibility_helper_defaults_open(client, app, scenario):
    with app.app_context():
        tester = db.session.get(User, scenario["tester_id"])
        plan = db.session.get(TMPlan, scenario["plan1"])
        assert plan_visible_to(tester, plan) is True
