"""Delta 1 — D2 milestones on test plans (MIL-01..06)."""

from datetime import date, datetime
from types import SimpleNamespace

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.milestones import (milestone_completions,
                                            selected_build)
from testorchestrator.tm.models import (TMBuild, TMImportance,
                                        TMMemberPlan, TMMilestone,
                                        TMPlan, TMPlanEntry, TMPlanPlatform,
                                        TMPlatform, TMProject, TMProjectMember,
                                        TMTestCase,
                                        TMTestCaseVersion, milestone_state)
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
def project(client, app):
    with app.app_context():
        p = TMProject(code="MIL", name="MilestoneProj", owner="admin",
                      created_by="admin", opt_prioritization=False)
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    return pid


def _make_plan(app, project_id, case_specs=None, prioritization=False):
    """Directly create a deterministic plan: created 2026-01-01, two
    builds, and entries with controlled importance/urgency classes."""
    case_specs = case_specs or [
        ("high", "high"), ("high", "low"), ("low", "low"), ("medium", "high")]
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        project.opt_prioritization = prioritization
        plan = TMPlan(project_id=project_id,
                      identifier=project.next_identifier("PLAN"),
                      name="Milestone plan", created_by="admin",
                      created_at=datetime(2026, 1, 1, 8, 0, 0))
        db.session.add(plan)
        db.session.flush()
        builds = []
        for idx, name in enumerate(("build one", "build two"), start=1):
            build = TMBuild(plan_id=plan.id, name=name, created_by="admin",
                            created_at=datetime(2026, 1, idx, 9, 0, 0))
            db.session.add(build)
            db.session.flush()
            builds.append(build)
        entries = []
        for pos, (importance, urgency) in enumerate(case_specs, start=1):
            case = TMTestCase(
                project_id=project_id,
                identifier=project.next_identifier("TC"),
                importance=TMImportance(importance), created_by="admin")
            db.session.add(case)
            db.session.flush()
            version = TMTestCaseVersion(case_id=case.id, version=1,
                                        title=f"Case {pos}", author="admin")
            db.session.add(version)
            db.session.flush()
            entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                                pinned_version_id=version.id, position=pos,
                                urgency=urgency)
            db.session.add(entry)
            db.session.flush()
            entries.append(entry)
        db.session.commit()
        return {"plan": plan.id, "build1": builds[0].id,
                "build2": builds[1].id,
                "entries": [e.id for e in entries],
                "cases": [e.case_id for e in entries]}


def _execute(app, ids, case_index, build_key, status, when, platform_id=None):
    with app.app_context():
        entry = db.session.get(TMPlanEntry, ids["entries"][case_index])
        db.session.add(TMExecution(
            plan_id=ids["plan"], case_id=entry.case_id,
            build_id=ids[build_key], platform_id=platform_id,
            case_version_id=entry.pinned_version_id,
            status=TMResultStatus(status), origin=TMResultOrigin.MANUAL,
            executor="admin", executed_at=when))
        db.session.commit()


def test_milestone_state_four_states_with_controlled_dates():
    plan = SimpleNamespace(created_at=datetime(2026, 1, 1))
    base = {"target_date": "2026-01-11", "goal_overall": 80,
            "goal_high": None, "goal_medium": None, "goal_low": None}
    today = date(2026, 1, 6)

    reached = milestone_state(plan, SimpleNamespace(**base),
                              {"overall": (4, 4)}, today=today)
    assert reached[0] == "reached"
    assert reached[1]["overall"] == {"done": 4, "total": 4, "pct": 100,
                                     "goal": 80}

    on_track = milestone_state(plan, SimpleNamespace(**base),
                               {"overall": (2, 4)}, today=today)
    assert on_track[0] == "on_track"

    at_risk = milestone_state(plan, SimpleNamespace(**base),
                              {"overall": (1, 4)}, today=today)
    assert at_risk[0] == "at_risk"

    missed_data = dict(base, target_date="2026-01-05")
    missed = milestone_state(plan, SimpleNamespace(**missed_data),
                             {"overall": (1, 4)}, today=today)
    assert missed[0] == "missed"

    priority_goals = {"target_date": "2026-01-05", "goal_overall": None,
                      "goal_high": 100, "goal_medium": 50, "goal_low": 0}
    state, details = milestone_state(
        plan, SimpleNamespace(**priority_goals),
        {"high": (1, 1), "medium": (1, 4), "low": (0, 1)}, today=today)
    assert state == "missed"
    assert "overall" not in details
    assert details["medium"]["pct"] == 25


def test_completion_counts_selected_build_and_goal_basis(app, project):
    ids = _make_plan(app, project)
    _execute(app, ids, 0, "build1", "passed", datetime(2026, 1, 3, 10))
    _execute(app, ids, 1, "build1", "failed", datetime(2026, 1, 3, 11))
    _execute(app, ids, 2, "build1", "skipped", datetime(2026, 1, 3, 12))
    _execute(app, ids, 0, "build2", "passed", datetime(2026, 1, 4, 10))
    _execute(app, ids, 0, "build2", "failed", datetime(2026, 1, 4, 11))

    with app.app_context():
        project_obj = db.session.get(TMProject, project)
        plan = db.session.get(TMPlan, ids["plan"])
        build1 = db.session.get(TMBuild, ids["build1"])
        build2 = db.session.get(TMBuild, ids["build2"])

        executed = milestone_completions(project_obj, plan, build1,
                                         "executed")
        passed = milestone_completions(project_obj, plan, build1, "passed")
        assert executed["overall"] == (3, 4)
        assert passed["overall"] == (1, 4)

        assert milestone_completions(project_obj, plan, build2,
                                     "executed")["overall"] == (1, 4)
        assert milestone_completions(project_obj, plan, build2,
                                     "passed")["overall"] == (0, 4)
        assert selected_build(plan, ids["build1"]).id == ids["build1"]


def test_completion_excludes_detached_and_requires_every_platform(app,
                                                                  project):
    ids = _make_plan(app, project, case_specs=[("high", "high"),
                                               ("low", "low")])
    with app.app_context():
        plan = db.session.get(TMPlan, ids["plan"])
        platforms = []
        for name in ("Linux", "Windows"):
            platform = TMPlatform(project_id=project, name=name)
            db.session.add(platform)
            db.session.flush()
            db.session.add(TMPlanPlatform(plan_id=ids["plan"],
                                          platform_id=platform.id))
            platforms.append(platform.id)
        db.session.get(TMPlanEntry, ids["entries"][1]).detached = True
        db.session.commit()

    _execute(app, ids, 0, "build1", "passed", datetime(2026, 1, 3, 10),
             platform_id=platforms[0])
    with app.app_context():
        project_obj = db.session.get(TMProject, project)
        plan = db.session.get(TMPlan, ids["plan"])
        build = db.session.get(TMBuild, ids["build1"])
        assert milestone_completions(project_obj, plan, build,
                                     "executed")["overall"] == (0, 1)

    _execute(app, ids, 0, "build1", "failed", datetime(2026, 1, 3, 11),
             platform_id=platforms[1])
    with app.app_context():
        project_obj = db.session.get(TMProject, project)
        plan = db.session.get(TMPlan, ids["plan"])
        build = db.session.get(TMBuild, ids["build1"])
        assert milestone_completions(project_obj, plan, build,
                                     "executed")["overall"] == (1, 1)
        assert milestone_completions(project_obj, plan, build,
                                     "passed")["overall"] == (0, 1)

    _execute(app, ids, 0, "build1", "passed", datetime(2026, 1, 3, 12),
             platform_id=platforms[1])
    with app.app_context():
        project_obj = db.session.get(TMProject, project)
        plan = db.session.get(TMPlan, ids["plan"])
        build = db.session.get(TMBuild, ids["build1"])
        assert milestone_completions(project_obj, plan, build,
                                     "passed")["overall"] == (1, 1)


def test_priority_goal_scopes_and_form_adaptation(client, app, project):
    ids = _make_plan(app, project,
                     case_specs=[("high", "high"), ("high", "low"),
                                 ("low", "low")],
                     prioritization=True)
    _execute(app, ids, 0, "build1", "passed", datetime(2026, 1, 3, 10))
    _execute(app, ids, 1, "build1", "failed", datetime(2026, 1, 3, 11))

    with app.app_context():
        project_obj = db.session.get(TMProject, project)
        plan = db.session.get(TMPlan, ids["plan"])
        build = db.session.get(TMBuild, ids["build1"])
        comp = milestone_completions(project_obj, plan, build, "executed")
        assert comp["high"] == (1, 1)
        assert comp["medium"] == (1, 1)
        assert comp["low"] == (0, 1)

    page = client.get(f"/tm/projects/{project}/plans/{ids['plan']}") \
        .get_data(as_text=True)
    assert "high priority goal" in page
    assert "medium priority goal" in page
    assert "low priority goal" in page
    assert "Overall goal" not in page

    resp = client.post(
        f"/tm/projects/{project}/plans/{ids['plan']}/milestones/new",
        data={"name": "Priority gate", "target_date": "2026-02-01",
              "goal_basis": "passed", "goal_high": "90", "goal_medium": "70",
              "goal_low": "50"}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        milestone = TMMilestone.query.filter_by(
            plan_id=ids["plan"], name="Priority gate").one()
        assert milestone.goal_overall is None
        assert (milestone.goal_high, milestone.goal_medium,
                milestone.goal_low) == (90, 70, 50)


def test_milestone_crud_validation_permissions_and_audit(client, app,
                                                         project):
    ids = _make_plan(app, project)
    url = f"/tm/projects/{project}/plans/{ids['plan']}/milestones/new"
    resp = client.post(url, data={
        "name": "Beta readiness", "target_date": "2026-02-01",
        "description": "before beta", "goal_basis": "executed",
        "goal_overall": "75"}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        milestone = TMMilestone.query.filter_by(plan_id=ids["plan"]).one()
        assert milestone.goal_overall == 75
        assert milestone.goal_high is None
        mid = milestone.id

    bad_posts = [
        {"target_date": "2026-02-01", "goal_overall": "75"},
        {"name": "bad", "target_date": "2026-2-01", "goal_overall": "75"},
        {"name": "bad", "target_date": "2026-02-30", "goal_overall": "75"},
        {"name": "bad", "target_date": "2026-02-01", "goal_overall": "101"},
        {"name": "bad", "target_date": "2026-02-01", "goal_overall": "-1"},
        {"name": "bad", "target_date": "2026-02-01", "goal_overall": "x"},
        {"name": "bad", "goal_overall": "75"},
        {"name": "bad", "target_date": "2026-02-01",
         "goal_basis": "wrong", "goal_overall": "75"},
    ]
    for data in bad_posts:
        client.post(url, data=data, follow_redirects=True)
    with app.app_context():
        assert TMMilestone.query.filter_by(plan_id=ids["plan"]).count() == 1

    edit_url = (f"/tm/projects/{project}/plans/{ids['plan']}"
                f"/milestones/{mid}/edit")
    client.post(edit_url, data={
        "name": "Release readiness", "target_date": "2026-03-01",
        "description": "changed", "goal_basis": "passed",
        "goal_overall": "80"}, follow_redirects=True)
    with app.app_context():
        milestone = db.session.get(TMMilestone, mid)
        assert milestone.name == "Release readiness"
        assert milestone.goal_basis == "passed"
        assert milestone.goal_overall == 80

    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=project, user_id=tester.id,
            project_role="test_designer", added_by="admin"))
        db.session.commit()
    login(client, "tester")
    forbidden = client.post(url, data={
        "name": "Forbidden", "target_date": "2026-02-01",
        "goal_overall": "50"})
    assert forbidden.status_code == 403
    with app.app_context():
        member = TMProjectMember.query.filter_by(project_id=project).one()
        member.project_role = "test_manager"
        db.session.commit()
    allowed = client.post(url, data={
        "name": "Manager milestone", "target_date": "2026-02-01",
        "goal_overall": "50"}, follow_redirects=True)
    assert allowed.status_code == 200

    with app.app_context():
        member = TMProjectMember.query.filter_by(project_id=project).one()
        member.project_role = "test_designer"
        db.session.add(TMMemberPlan(member_id=member.id, plan_id=ids["plan"],
                                    role_override="test_manager"))
        db.session.commit()
    override_allowed = client.post(url, data={
        "name": "Override milestone", "target_date": "2026-02-01",
        "goal_overall": "50"}, follow_redirects=True)
    assert override_allowed.status_code == 200

    login(client, "admin")
    delete_url = (f"/tm/projects/{project}/plans/{ids['plan']}"
                  f"/milestones/{mid}/delete")
    client.post(delete_url, data={"reason": "test coverage deletion"},
           follow_redirects=True)
    with app.app_context():
        assert db.session.get(TMMilestone, mid) is None
        events = [row.event for row in AuditEvent.query.filter(
            AuditEvent.event.like("tm.milestone.%")).all()]
        assert "tm.milestone.created" in events
        assert "tm.milestone.updated" in events
        assert "tm.milestone.deleted" in events


def test_milestones_displayed_on_plan_overview_and_dashboard(client, app,
                                                             project):
    ids = _make_plan(app, project, case_specs=[("high", "high"),
                                               ("medium", "medium")])
    _execute(app, ids, 0, "build1", "passed", datetime(2026, 1, 3, 10))
    _execute(app, ids, 0, "build2", "passed", datetime(2026, 1, 4, 10))
    client.post(
        f"/tm/projects/{project}/plans/{ids['plan']}/milestones/new",
        data={"name": "Halfway checkpoint", "target_date": "2099-01-01",
              "goal_basis": "executed", "goal_overall": "75"},
        follow_redirects=True)

    detail = client.get(
        f"/tm/projects/{project}/plans/{ids['plan']}?build={ids['build1']}") \
        .get_data(as_text=True)
    assert "Halfway checkpoint" in detail
    assert "On track" in detail
    assert "overall: 1/2" in detail
    assert "50% of 75%" in detail
    assert "Overall goal" in detail

    overview = client.get(f"/tm/projects/{project}/plans") \
        .get_data(as_text=True)
    assert "Halfway checkpoint" in overview
    assert "On track" in overview
    dashboard = client.get(f"/tm/projects/{project}").get_data(as_text=True)
    assert "Halfway checkpoint" in dashboard
    assert "On track" in dashboard

    report = client.get(
        f"/tm/projects/{project}/plans/{ids['plan']}/reports"
        f"?report=milestones&build={ids['build1']}").get_data(as_text=True)
    assert "Halfway checkpoint" in report
    assert "On track" in report
    assert "overall: 1/2" in report
    assert "50% of 75%" in report
    csv_resp = client.get(
        f"/tm/projects/{project}/plans/{ids['plan']}/reports"
        f"?report=milestones&build={ids['build1']}&format=csv")
    csv_report = csv_resp.get_data(as_text=True)
    assert "milestone,target date,goal basis,state" in csv_report
    assert "Halfway checkpoint" in csv_report

    with app.app_context():
        build1 = db.session.get(TMBuild, ids["build1"])
        build1.active = False
        db.session.commit()
    included = client.get(
        f"/tm/projects/{project}/plans/{ids['plan']}/reports"
        f"?report=milestones&build={ids['build1']}").get_data(as_text=True)
    assert "Milestone completion uses build <strong>build one</strong>" in included
    excluded_resp = client.get(
        f"/tm/projects/{project}/plans/{ids['plan']}/reports"
        f"?report=milestones&build={ids['build1']}&exclude_inactive=1")
    excluded = excluded_resp.get_data(as_text=True)
    assert "Milestone completion uses build <strong>build one</strong>" not in excluded


def test_plan_copy_carries_milestones_without_results(client, app, project):
    ids = _make_plan(app, project)
    client.post(
        f"/tm/projects/{project}/plans/{ids['plan']}/milestones/new",
        data={"name": "Copy me", "target_date": "2026-02-01",
              "goal_overall": "60"}, follow_redirects=True)
    _execute(app, ids, 0, "build1", "passed", datetime(2026, 1, 3, 10))
    resp = client.post(
        f"/tm/projects/{project}/plans/{ids['plan']}/copy",
        data={"mode": "cases"}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        copied = TMPlan.query.filter(
            TMPlan.project_id == project, TMPlan.id != ids["plan"]).one()
        milestones = TMMilestone.query.filter_by(plan_id=copied.id).all()
        assert len(milestones) == 1
        assert milestones[0].name == "Copy me"
        assert milestones[0].goal_overall == 60
        assert TMExecution.query.filter_by(plan_id=copied.id).count() == 0
