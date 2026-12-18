"""T53: Arktos Drumlin module-home dashboard composition and visibility."""

import re
from datetime import datetime
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.models import (TMBuild, TMMemberPlan, TMPlan,
                                        TMPlanEntry, TMPlanPlatform,
                                        TMPlanStatus, TMPlatform, TMProject,
                                        TMProjectMember, TMReqCaseLink,
                                        TMRequirement, TMRequirementStatus,
                                        TMRequirementVersion, TMTestCase,
                                        TMTestCaseVersion, tm_set_setting)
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


def _make_case(project, title):
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      owner="admin", created_by="admin")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1, title=title,
                                author="admin")
    db.session.add(version)
    db.session.flush()
    return case, version


def _make_requirement(project, title):
    req = TMRequirement(project_id=project.id,
                        identifier=project.next_identifier("REQ"),
                        status=TMRequirementStatus.VALID,
                        created_by="admin")
    db.session.add(req)
    db.session.flush()
    version = TMRequirementVersion(requirement_id=req.id, version=1,
                                   title=title, author="admin")
    db.session.add(version)
    db.session.flush()
    return req, version


@pytest.fixture
def dashboard_scenario(app):
    """One visible member project with plan, assignment, results and coverage."""
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        project = TMProject(code="HDB", name="Home dashboard",
                            owner="admin", created_by="admin",
                            description="Home dashboard project")
        db.session.add(project)
        db.session.flush()
        member = TMProjectMember(project_id=project.id, user_id=tester.id,
                                 project_role="tester", added_by="admin")
        db.session.add(member)

        alpha, alpha_v = _make_case(project, "Alpha home execution")
        beta, beta_v = _make_case(project, "Beta home execution")
        gamma, gamma_v = _make_case(project, "Gamma assigned open case")

        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Home dashboard plan", status=TMPlanStatus.ACTIVE,
                      planned_end="2099-02-01", created_by="admin",
                      created_at=datetime(2026, 1, 1, 8, 0, 0))
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="home build", created_by="admin",
                        created_at=datetime(2026, 1, 2, 8, 0, 0))
        db.session.add(build)
        db.session.flush()

        entries = []
        for position, (case, version) in enumerate(
                ((alpha, alpha_v), (beta, beta_v), (gamma, gamma_v)), start=1):
            entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                                pinned_version_id=version.id,
                                position=position)
            db.session.add(entry)
            db.session.flush()
            entries.append(entry)

        db.session.add_all([
            TMExecution(plan_id=plan.id, case_id=alpha.id,
                        build_id=build.id, case_version_id=alpha_v.id,
                        status=TMResultStatus.FAILED,
                        origin=TMResultOrigin.MANUAL, executor="tester",
                        executed_at=datetime(2026, 1, 3, 9, 0, 0),
                        recorded_at=datetime(2026, 1, 3, 9, 0, 0)),
            TMExecution(plan_id=plan.id, case_id=beta.id,
                        build_id=build.id, case_version_id=beta_v.id,
                        status=TMResultStatus.PASSED,
                        origin=TMResultOrigin.MANUAL, executor="tester",
                        executed_at=datetime(2026, 1, 3, 10, 0, 0),
                        recorded_at=datetime(2026, 1, 3, 10, 0, 0)),
        ])
        db.session.add(TMAssignment(
            entry_id=entries[2].id, build_id=build.id, user_id=tester.id,
            due_date="2099-01-15", assigned_by="admin"))

        covered, _covered_v = _make_requirement(
            project, "Covered home requirement")
        uncovered, _uncovered_v = _make_requirement(
            project, "Uncovered login requirement")
        db.session.add(TMReqCaseLink(requirement_id=covered.id,
                                     case_id=alpha.id,
                                     requirement_version=1))
        tm_set_setting("home.tester_metrics", "1")
        tm_set_setting("home.plan_metrics", "1")
        db.session.commit()
        return {
            "project": project.id,
            "member": member.id,
            "tester_user": tester.id,
            "plan": plan.id,
            "build": build.id,
            "alpha": alpha.id,
            "beta": beta.id,
            "gamma": gamma.id,
            "covered_req": covered.id,
            "uncovered_req": uncovered.id,
        }


def _compact(text):
    return re.sub(r"\s+", " ", text)


def test_home_dashboard_uses_wide_composed_design_system_layout(client, dashboard_scenario):
    login(client, "tester")
    page = client.get("/tm/home")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    compact = _compact(text)

    assert 'class="content content-wide"' in text
    assert "tm-home-dashboard-grid" in text
    assert "tm-home-project-grid" in text
    assert "tm-home-stat-list" in text
    assert "tm-home-plan-table" in text
    assert "tm-progress-combo" in text
    assert "tm-result-strip" in text
    assert "My projects" in text
    assert "My open assignments" in text
    assert "Plan progress" in text
    assert "Recent executions" in text
    assert "Watched changes" in text
    assert "Uncovered requirement highlights" in text
    assert "HDB-PLAN-0001" in text
    assert "HDB · Home dashboard plan" in compact
    assert '<span class="mono tm-nowrap">HDB</span>' in text
    assert "2/3" in compact
    assert "67%" in compact
    assert "50% pass rate" in compact
    assert "Gamma assigned open case" in text
    assert ">New project</a>" not in text
    assert "Drumlin administration" not in text


def test_home_dashboard_composes_recent_executions_and_uncovered_requirements(client, dashboard_scenario):
    login(client, "tester")
    text = client.get("/tm/home").get_data(as_text=True)

    assert "Beta home execution" in text
    assert "Alpha home execution" in text
    assert "Uncovered login requirement" in text
    assert "HDB-REQ-0002" in text
    assert "1 uncovered" in text
    uncovered_part = text.split("Uncovered requirement highlights", 1)[1]
    assert "Covered home requirement" not in uncovered_part
    assert "result-passed" in text
    assert "result-failed" in text


def test_home_dashboard_respects_private_projects_and_acc30_plan_access(client, app, dashboard_scenario):
    with app.app_context():
        hidden = TMProject(code="HID", name="Hidden private",
                           owner="admin", created_by="admin")
        db.session.add(hidden)
        db.session.flush()
        hidden_req, _version = _make_requirement(
            hidden, "Hidden uncovered requirement")
        member = db.session.get(TMProjectMember, dashboard_scenario["member"])
        member.plan_access = "selected"
        db.session.commit()

    login(client, "tester")
    text = client.get("/tm/home").get_data(as_text=True)
    assert "Hidden private" not in text
    assert "Hidden uncovered requirement" not in text
    assert "HDB-PLAN-0001" not in text
    assert "Alpha home execution" not in text
    assert "No active plans are visible in your projects." in text


def test_home_dashboard_assignment_shows_and_links_exact_platform(client, app, dashboard_scenario):
    with app.app_context():
        platform = TMPlatform(project_id=dashboard_scenario["project"],
                              name="Linux x86_64")
        db.session.add(platform)
        db.session.flush()
        db.session.add(TMPlanPlatform(
            plan_id=dashboard_scenario["plan"], platform_id=platform.id))
        assignment = TMAssignment.query.filter_by(
            build_id=dashboard_scenario["build"]).one()
        assignment.platform_id = platform.id
        platform_id = platform.id
        db.session.commit()

    login(client, "tester")
    text = client.get("/tm/home").get_data(as_text=True)

    assert "Linux x86_64" in text
    assert f"platform={platform_id}" in text


def test_home_dashboard_acc32_uses_acc31_plan_role_for_scoped_progress(client, app, dashboard_scenario):
    with app.app_context():
        project = db.session.get(TMProject, dashboard_scenario["project"])
        project.opt_tester_assigned_only = True
        member = db.session.get(TMProjectMember, dashboard_scenario["member"])
        member.project_role = "viewer"
        member.plan_access = "selected"
        db.session.add(TMMemberPlan(
            member_id=member.id, plan_id=dashboard_scenario["plan"],
            role_override="tester"))
        gamma_version = TMTestCaseVersion.query.filter_by(
            case_id=dashboard_scenario["gamma"]).one()
        db.session.add(TMExecution(
            plan_id=dashboard_scenario["plan"],
            case_id=dashboard_scenario["gamma"],
            build_id=dashboard_scenario["build"],
            case_version_id=gamma_version.id,
            status=TMResultStatus.PASSED,
            origin=TMResultOrigin.MANUAL, executor="tester",
            executed_at=datetime(2026, 1, 4, 9, 0, 0),
            recorded_at=datetime(2026, 1, 4, 9, 0, 0)))
        db.session.commit()

    login(client, "tester")
    text = client.get("/tm/home").get_data(as_text=True)
    compact = _compact(text)

    assert "HDB-PLAN-0001" in text
    assert "1/1" in compact
    assert "2/3" not in compact
    assert "Alpha home execution" not in text
    assert "Beta home execution" not in text
    recent_part = text.split("Recent executions", 1)[1].split(
        "Watched changes", 1)[0]
    assert "Gamma assigned open case" in recent_part
    assert "assigned-visible progress" in text


def test_home_dashboard_renders_core_panels_when_optional_widgets_disabled(client, app, dashboard_scenario):
    with app.app_context():
        tm_set_setting("home.tester_metrics", "0")
        tm_set_setting("home.plan_metrics", "0")
        db.session.commit()

    login(client, "tester")
    page = client.get("/tm/home")
    text = page.get_data(as_text=True)

    assert page.status_code == 200
    assert "My open assignments" not in text
    assert "Plan progress" not in text
    assert "Recent executions" in text
    assert "Watched changes" in text
    assert "Uncovered requirement highlights" in text
    assert "Beta home execution" in text


def test_home_dashboard_preserves_compact_admin_navigation(client, dashboard_scenario):
    login(client, "admin")
    text = client.get("/tm/home").get_data(as_text=True)

    assert "Drumlin administration" in text
    assert "tm-home-admin-links" in text
    assert ">New project</a>" in text
    for label in (
            "Attachment settings", "Storage destinations",
            "Review workflow", "Project option defaults", "Copy settings",
            "Document settings", "Home page widgets", "Watching",
            "Custom fields", "Issue trackers", "Code repositories",
            "Requirement sources", "REST API settings", "Extensions"):
        assert label in text


def test_home_dashboard_css_sizes_wide_grid_tables_and_nonwrapping_identifiers():
    css = (Path(__file__).resolve().parents[1] /
           "testorchestrator" / "static" / "css" / "app.css").read_text(
               encoding="utf-8")
    for expected in (
            ".tm-home-dashboard-grid",
            "grid-template-columns: repeat(12, minmax(0, 1fr))",
            ".tm-home-plan-table",
            "table-layout: fixed",
            ".tm-nowrap",
            "white-space: nowrap",
            ".tm-table-scroll",
            "overflow-x: auto",
            "@media(max-width: 70rem)",
    ):
        assert expected in css
