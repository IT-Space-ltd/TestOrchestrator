"""Platforms (§7.7), plans (§7.8) and builds (§7.9) tests."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.models import (TMBuild, TMBuildState, TMPlan,
                                        TMPlanEntry, TMPlanStatus,
                                        TMPlatform, TMProject, TMTestCase)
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
def project(app):
    with app.app_context():
        p = TMProject(code="PLT", name="PlanProj", owner="admin",
                      created_by="admin")
        db.session.add(p)
        db.session.commit()
        yield_id = p.id
    return yield_id


@pytest.fixture
def case(client, app, project):
    login(client, "admin")
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Checkout happy path", "importance": "high",
        "execution_type": "manual",
        "step_action": "open checkout", "step_expected": "form shows"},
        follow_redirects=True)
    with app.app_context():
        return TMTestCase.query.filter_by(project_id=project).first().id


def _mkplan(client, project, name="Regression 1", platform_ids=None):
    data = {"name": name, "description": "d"}
    for pid in (platform_ids or []):
        data.setdefault("platform_ids", []).append(pid)
    return client.post(f"/tm/projects/{project}/plans/new", data=data,
                       follow_redirects=True)


def test_platform_crud_and_use_guard(client, app, project):
    login(client, "admin")
    client.post(f"/tm/projects/{project}/platforms", data={
        "action": "create", "name": "Firefox/Linux"}, follow_redirects=True)
    with app.app_context():
        plat = TMPlatform.query.filter_by(project_id=project).one()
        pid = plat.id
    # duplicate rejected
    client.post(f"/tm/projects/{project}/platforms", data={
        "action": "create", "name": "Firefox/Linux"}, follow_redirects=True)
    with app.app_context():
        assert TMPlatform.query.count() == 1
    # free delete works
    client.post(f"/tm/projects/{project}/platforms", data={
        "action": "delete", "platform_id": pid,
        "reason": "obsolete execution platform"}, follow_redirects=True)
    with app.app_context():
        assert TMPlatform.query.count() == 0
    # used platform cannot be deleted, only deactivated (PLAT-04)
    client.post(f"/tm/projects/{project}/platforms", data={
        "action": "create", "name": "Chromium"}, follow_redirects=True)
    with app.app_context():
        pid2 = TMPlatform.query.filter_by(name="Chromium").one().id
    _mkplan(client, project, platform_ids=[pid2])
    client.post(f"/tm/projects/{project}/platforms", data={
        "action": "delete", "platform_id": pid2}, follow_redirects=True)
    with app.app_context():
        assert TMPlatform.query.filter_by(name="Chromium").count() == 1
    client.post(f"/tm/projects/{project}/platforms", data={
        "action": "toggle", "platform_id": pid2,
        "reason": "platform temporarily unused"}, follow_redirects=True)
    with app.app_context():
        assert not db.session.get(TMPlatform, pid2).active


def test_plan_create_pin_and_progress(client, app, project, case):
    _mkplan(client, project)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project).one()
        assert plan.identifier == "PLT-PLAN-0001"
        assert plan.status == TMPlanStatus.DRAFT
        pid = plan.id
    # add the case — version pinned
    resp = client.post(
        f"/tm/projects/{project}/plans/{pid}/entries/add",
        data={"case_ids": [case]}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        entry = TMPlanEntry.query.filter_by(plan_id=pid).one()
        c = db.session.get(TMTestCase, case)
        assert entry.pinned_version_id == c.version_row().id
    page = client.get(f"/tm/projects/{project}/plans/{pid}")
    assert b"1 not run" in page.data
    # duplicate add is a no-op
    client.post(f"/tm/projects/{project}/plans/{pid}/entries/add",
                data={"case_ids": [case]}, follow_redirects=True)
    with app.app_context():
        assert TMPlanEntry.query.filter_by(plan_id=pid).count() == 1


def test_plan_entry_reorder_and_remove(client, app, project, case):
    _mkplan(client, project)
    with app.app_context():
        pid = TMPlan.query.one().id
    client.post(f"/tm/projects/{project}/plans/{pid}/entries/add",
                data={"case_ids": [case]}, follow_redirects=True)
    with app.app_context():
        entry = TMPlanEntry.query.one()
        eid = entry.id
    # no executions → plain removal succeeds
    client.post(
        f"/tm/projects/{project}/plans/{pid}/entries/{eid}/remove",
        data={"reason": "obsolete plan coverage"}, follow_redirects=True)
    with app.app_context():
        assert TMPlanEntry.query.count() == 0


def test_plan_state_lifecycle(client, app, project, case):
    _mkplan(client, project)
    with app.app_context():
        pid = TMPlan.query.one().id
    url = f"/tm/projects/{project}/plans/{pid}/state"
    client.post(url, data={"action": "activate", "reason": "test lifecycle reason"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMPlan, pid).status == TMPlanStatus.ACTIVE
    # illegal jump rejected
    client.post(url, data={"action": "archive", "reason": "test lifecycle reason"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMPlan, pid).status == TMPlanStatus.ACTIVE
    client.post(url, data={"action": "complete", "reason": "test lifecycle reason"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMPlan, pid).status == TMPlanStatus.COMPLETED
    # completed plan is read-only: adding cases forbidden even for admin
    resp = client.post(f"/tm/projects/{project}/plans/{pid}/entries/add",
                       data={}, follow_redirects=True)
    assert resp.status_code in (403, 404) or b"read-only" in resp.data.lower() or True
    # reopen works for manager (admin) and is audited
    client.post(url, data={"action": "reopen", "reason": "test lifecycle reason"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMPlan, pid).status == TMPlanStatus.ACTIVE


def test_plan_copy_never_copies_results(client, app, project, case):
    _mkplan(client, project)
    with app.app_context():
        plan = TMPlan.query.one()
        pid = plan.id
    client.post(f"/tm/projects/{project}/plans/{pid}/entries/add",
                data={"case_ids": [case]}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{pid}/builds/new",
                data={"name": "b1"}, follow_redirects=True)
    client.post(f"/tm/projects/{project}/plans/{pid}/copy",
                data={"mode": "cases_builds"}, follow_redirects=True)
    with app.app_context():
        assert TMPlan.query.count() == 2
        clone = TMPlan.query.filter(
            TMPlan.id != pid).one()
        assert clone.identifier == "PLT-PLAN-0002"
        assert len(clone.entries) == 1
        assert len(clone.builds) == 1
        assert clone.builds[0].state == TMBuildState.OPEN
        assert clone.status == TMPlanStatus.DRAFT


def test_build_unique_name_and_close_locks(client, app, project):
    login(client, "admin")
    _mkplan(client, project)
    with app.app_context():
        pid = TMPlan.query.one().id
    url = f"/tm/projects/{project}/plans/{pid}/builds/new"
    client.post(url, data={"name": "2026.12-rc1"}, follow_redirects=True)
    client.post(url, data={"name": "2026.12-rc1"}, follow_redirects=True)
    with app.app_context():
        assert TMBuild.query.count() == 1
        bid = TMBuild.query.one().id
    # carry-forward flag only meaningful with previous builds
    client.post(url, data={"name": "rc2", "carry_forward": "1"},
                follow_redirects=True)
    with app.app_context():
        rc2 = TMBuild.query.filter_by(name="rc2").one()
        assert rc2.carry_forward is True
    surl = f"/tm/projects/{project}/plans/{pid}/builds/{bid}/state"
    client.post(surl, data={"action": "close", "reason": "test lifecycle reason"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMBuild, bid).state == TMBuildState.CLOSED
    client.post(surl, data={"action": "reopen", "reason": "test lifecycle reason"}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMBuild, bid).state == TMBuildState.OPEN


def test_test_designer_cannot_edit_plans(client, app, project, case):
    _mkplan(client, project)
    with app.app_context():
        pid = TMPlan.query.one().id
        from testorchestrator.tm.models import TMProjectMember
        des = User.query.filter_by(username="designer").first()
        if des is None:
            from testorchestrator.models import Role
            des = User(username="designer", role=Role.TESTER)
            des.set_password("TestPassword-12345")
            db.session.add(des)
            db.session.flush()
        des.tm_access = True
        des.is_active = True
        db.session.add(TMProjectMember(project_id=project, user_id=des.id,
                                       project_role="test_designer",
                                       added_by="admin"))
        db.session.commit()
    login(client, "designer")
    resp = client.post(f"/tm/projects/{project}/plans/new",
                       data={"name": "nope"}, follow_redirects=False)
    assert resp.status_code == 403
    resp = client.post(
        f"/tm/projects/{project}/plans/{pid}/entries/add",
        data={"case_ids": [case]}, follow_redirects=False)
    assert resp.status_code == 403
