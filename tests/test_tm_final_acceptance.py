"""Delta 1 final acceptance: workspace shell, role/theme render matrix."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import Role, User
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.models import (TMBuild, TMPlan, TMPlanEntry,
                                        TMPlanStatus, TMProject,
                                        TMProjectMember, TMRequirement,
                                        TMRequirementGroup,
                                        TMRequirementSpecification,
                                        TMRequirementVersion, TMSuite,
                                        TMTestCase, TMTestCaseVersion)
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
def acceptance_scenario(client, app):
    """One populated project plus a member for every default TM role."""
    with app.app_context():
        project = TMProject(code="FINAL", name="Final acceptance",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()

        users = {}
        for tm_role in ("test_manager", "test_designer", "tester", "viewer"):
            username = f"final_{tm_role}"
            user = User(username=username, role=Role.PO,
                        display_name=username.replace("_", " ").title(),
                        tm_access=True, tm_role=tm_role, to_access=False)
            user.set_password("TestPassword-12345")
            db.session.add(user)
            db.session.flush()
            db.session.add(TMProjectMember(project_id=project.id,
                                           user_id=user.id,
                                           added_by="admin"))
            users[tm_role] = user.id

        suite = TMSuite(project_id=project.id, name="Release suite", order=1)
        db.session.add(suite)
        db.session.flush()
        case = TMTestCase(project_id=project.id, suite_id=suite.id,
                          created_by="admin")
        case.identifier = project.next_identifier("TC")
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(
            case_id=case.id, version=1, title="Final smoke",
            summary="Smoke summary", preconditions="Signed in",
            author="admin")
        db.session.add(version)
        db.session.flush()

        spec = TMRequirementSpecification(
            project_id=project.id, title="Product requirements",
            created_by="admin")
        db.session.add(spec)
        db.session.flush()
        group = TMRequirementGroup(project_id=project.id,
                                   specification_id=spec.id,
                                   name="Core", order=1)
        db.session.add(group)
        db.session.flush()
        req = TMRequirement(project_id=project.id, specification_id=spec.id,
                            group_id=group.id, created_by="admin")
        req.identifier = project.next_identifier("REQ")
        db.session.add(req)
        db.session.flush()
        req_version = TMRequirementVersion(
            requirement_id=req.id, version=1, title="Users can sign in",
            description="The product authenticates users.", author="admin")
        db.session.add(req_version)

        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Release plan", status=TMPlanStatus.ACTIVE,
                      created_by="admin")
        db.session.add(plan)
        db.session.flush()
        entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                            pinned_version_id=version.id, position=1)
        build = TMBuild(plan_id=plan.id, name="2.9.0-rc1",
                        created_by="admin")
        db.session.add_all([entry, build])
        db.session.flush()
        db.session.add(TMExecution(
            plan_id=plan.id, case_id=case.id, build_id=build.id,
            case_version_id=version.id, status=TMResultStatus.PASSED,
            origin=TMResultOrigin.MANUAL, executor="admin",
            notes="release smoke"))
        db.session.commit()
        ids = {"project": project.id, "suite": suite.id, "case": case.id,
               "req": req.id, "spec": spec.id, "plan": plan.id,
               "build": build.id, "users": users}
    return ids


def test_workspace_identity_and_sidebar_navigation_contract(client, acceptance_scenario):
    """UIX-07/08: identity cues, nested project navigation, active state."""
    login(client, "admin")
    home = client.get("/tm/home")
    assert home.status_code == 200
    text = home.get_data(as_text=True)
    assert "Arktos Drumlin workspace" not in text
    assert "workspace-identity" not in text
    assert 'class="workspace-badge"' in text
    assert "sidebar-brand-subtitle" in text
    assert "Arktos Drumlin</span>" in text
    assert 'href="/tm/home"' in text
    assert 'aria-current="page">Home</a>' in text

    project_id = acceptance_scenario["project"]
    project_page = client.get(f"/tm/projects/{project_id}/spec")
    assert project_page.status_code == 200
    project_text = project_page.get_data(as_text=True)
    assert "nav-current-project" in project_text
    assert "Current project" not in project_text
    assert 'class="nav-current-project-name">Final acceptance</span>' in project_text
    assert 'class="nav-current-project-code">FINAL</span>' in project_text
    assert 'aria-current="page">Test Cases</a>' in project_text
    assert 'aria-current="page">Home</a>' not in project_text
    assert "Arktos Drumlin workspace" not in project_text


def test_requirements_two_pane_tree_and_selection_contract(client, acceptance_scenario):
    """UIX-09/3.16.4: requirements use the same tree/detail composition."""
    login(client, "admin")
    ids = acceptance_scenario
    project_id = ids["project"]
    page = client.get(f"/tm/projects/{project_id}/requirements")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "specification-layout" in text
    assert "spec-tree-panel" in text
    assert "spec-detail-panel" in text
    assert 'role="tree"' in text
    assert "data-test-tree" in text
    assert "data-spec-tree-filter" in text
    assert "Product requirements" in text
    assert "Core" in text
    assert "1 direct" in text
    assert "Specification statistics" in text

    selected = client.get(
        f"/tm/projects/{project_id}/requirements?req={ids['req']}")
    assert selected.status_code == 200
    selected_text = selected.get_data(as_text=True)
    assert 'aria-current="true"' in selected_text
    assert "Users can sign in" in selected_text
    assert "Requirement relations" in selected_text
    assert "Open full detail" in selected_text


def test_orchestrator_sidebar_highlights_current_area(client):
    """UIX-08 applies the same active-current navigation rule in both workspaces."""
    login(client, "admin")
    dashboard = client.get("/")
    assert dashboard.status_code == 200
    assert 'aria-current="page">Dashboard</a>' in dashboard.get_data(as_text=True)

    projects = client.get("/projects")
    assert projects.status_code == 200
    projects_text = projects.get_data(as_text=True)
    assert 'aria-current="page">Projects</a>' in projects_text
    assert 'aria-current="page">Dashboard</a>' not in projects_text


def test_tm_pages_render_for_every_default_role(client, acceptance_scenario):
    """UIX-23c: the principal TM page family renders for every TM role.

    Theme selection is client-side and uses the same server markup; light and
    dark browser evidence is generated by the release screenshot capture.
    """
    ids = acceptance_scenario
    project_id = ids["project"]
    paths = [
        "/tm/home", "/tm/projects", "/tm/search", "/tm/my-executions",
        f"/tm/projects/{project_id}",
        f"/tm/projects/{project_id}/spec",
        f"/tm/projects/{project_id}/cases/{ids['case']}",
        f"/tm/projects/{project_id}/requirements",
        f"/tm/projects/{project_id}/requirements/{ids['req']}",
        f"/tm/projects/{project_id}/requirements/coverage",
        f"/tm/projects/{project_id}/plans",
        f"/tm/projects/{project_id}/plans/{ids['plan']}",
        f"/tm/projects/{project_id}/plans/{ids['plan']}/execute",
        f"/tm/projects/{project_id}/executions",
        f"/tm/projects/{project_id}/reports",
        f"/tm/projects/{project_id}/keywords",
        f"/tm/projects/{project_id}/platforms",
        f"/tm/projects/{project_id}/settings",
    ]
    for tm_role in ("test_manager", "test_designer", "tester", "viewer"):
        login(client, f"final_{tm_role}")
        for path in paths:
            response = client.get(path)
            assert response.status_code == 200, (
                f"{tm_role} cannot render {path}: {response.status_code}")
            body = response.get_data(as_text=True)
            assert "Internal server error" not in body
            assert 'id="main-content"' in body

        members = client.get(f"/tm/projects/{project_id}/members")
        if tm_role == "test_manager":
            assert members.status_code == 200
            assert 'id="main-content"' in members.get_data(as_text=True)
        else:
            # Membership management is intentionally manager-only in the
            # fixed permission matrix; the role matrix checks that the
            # refusal itself is a controlled rendered response.
            assert members.status_code == 403


def test_cross_workspace_result_status_chip_contract():
    """UIX-11/§6.2-31: status markers share symbols, labels and tokens."""
    from pathlib import Path
    routes = Path("testorchestrator/tm/exec_routes.py").read_text(encoding="utf-8")
    for status, icon in {
        "passed": "✓", "failed": "✕", "blocked": "⊘",
        "skipped": "↷", "not run": "○",
    }.items():
        assert f'"{status}": "{icon}"' in routes

    execute = Path("testorchestrator/tm/templates/tm/execute.html").read_text(
        encoding="utf-8")
    assert 'class="result-chip result-' in execute
    assert 'class="result-icon" aria-hidden="true"' in execute
    assert "{{ status }}" in execute

    css = Path("testorchestrator/static/css/app.css").read_text(encoding="utf-8")
    for selector in (
        ".badge.outcome-passed::before",
        ".badge.outcome-failed::before",
        ".badge.outcome-incomplete::before",
        ".badge.outcome-none::before",
    ):
        assert selector in css
    assert ".result-passed { background: var(--tm-result-passed-surface)" in css
    assert ".badge.outcome-passed" in css
    assert "color: var(--tm-result-passed-text);" in css
    assert ".result-failed { background: var(--tm-result-failed-surface)" in css
    assert "color: var(--tm-result-failed-text);" in css

    portal = Path("testorchestrator/templates/portal/executions.html").read_text(
        encoding="utf-8")
    assert '<span class="badge outcome-{{ e.outcome.value }}">' in portal


def test_theme_modes_have_first_class_stylesheet_and_script_support():
    """UIX-16/23c: explicit light/dark and system resolution are first-class."""
    from pathlib import Path
    theme_js = Path("testorchestrator/static/js/theme.js").read_text(encoding="utf-8")
    assert '"system"' in theme_js
    assert '"light"' in theme_js
    assert '"dark"' in theme_js
    assert "prefers-color-scheme: dark" in theme_js
    assert "document.documentElement.dataset.theme" in theme_js
    css = Path("testorchestrator/static/css/app.css").read_text(encoding="utf-8")
    assert 'html[data-theme="light"]' in css
    assert 'html[data-theme="dark"]' in css
    assert "@media (prefers-color-scheme: dark)" in css
