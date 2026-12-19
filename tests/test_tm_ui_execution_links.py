"""Regression contracts for execution links in latest-execution tables."""

import html as html_lib
import re
from datetime import datetime
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.models import (TMBuild, TMPlan, TMPlanEntry,
                                        TMPlanPlatform, TMPlanStatus,
                                        TMPlatform, TMProject, TMTestCase,
                                        TMTestCaseVersion)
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
def execution_scenario(app):
    """One platformed execution record in a visible active plan."""
    with app.app_context():
        project = TMProject(code="EXL", name="Execution links",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()

        platform = TMPlatform(project_id=project.id, name="Linux x86_64")
        db.session.add(platform)
        db.session.flush()

        case = TMTestCase(project_id=project.id, created_by="admin")
        case.identifier = project.next_identifier("TC")
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(
            case_id=case.id, version=1, title="Linked dashboard case",
            author="admin")
        db.session.add(version)
        db.session.flush()

        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Execution link plan", status=TMPlanStatus.ACTIVE,
                      created_by="admin", created_at=datetime(2026, 1, 1, 8))
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="execution link build",
                        created_by="admin", created_at=datetime(2026, 1, 2, 9))
        db.session.add(build)
        db.session.flush()
        db.session.add(TMPlanPlatform(plan_id=plan.id, platform_id=platform.id))
        db.session.add(TMPlanEntry(plan_id=plan.id, case_id=case.id,
                                   pinned_version_id=version.id, position=1))
        db.session.add(TMExecution(
            plan_id=plan.id, case_id=case.id, build_id=build.id,
            platform_id=platform.id, case_version_id=version.id,
            status=TMResultStatus.FAILED, origin=TMResultOrigin.MANUAL,
            executor="admin", executed_at=datetime(2026, 1, 3, 10),
            recorded_at=datetime(2026, 1, 3, 10)))
        db.session.commit()
        return {
            "project": project.id,
            "plan": plan.id,
            "build": build.id,
            "platform": platform.id,
            "case": case.id,
            "identifier": case.identifier,
            "title": version.title,
        }


def _execution_object_links(text):
    return re.findall(
        r'<a class="tm-execution-object-link" href="([^"]+)"', text)


def _assert_focused_execution_link(client, text, ids):
    links = _execution_object_links(text)
    assert len(links) == 1
    href = html_lib.unescape(links[0])
    assert href.startswith(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/execute?")
    for fragment in (
            f"build={ids['build']}",
            f"platform={ids['platform']}",
            f"case={ids['case']}",
    ):
        assert fragment in href

    link_markup = re.search(
        r'<a class="tm-execution-object-link" href="[^"]+">(?P<body>.*?)</a>',
        text, re.DOTALL)
    assert link_markup is not None
    body = " ".join(link_markup.group("body").split())
    assert ids["identifier"] in body
    assert ids["title"] in body
    assert 'class="tm-execution-object-title"' in body

    focused = client.get(href)
    assert focused.status_code == 200
    focused_text = focused.get_data(as_text=True)
    assert re.search(
        rf'data-case-id="{re.escape(ids["case"])}"[^>]*aria-current="true"',
        focused_text)


def test_project_dashboard_latest_execution_links_to_focused_execution(
        client, execution_scenario):
    login(client, "admin")
    text = client.get(
        f"/tm/projects/{execution_scenario['project']}").get_data(as_text=True)

    assert "Latest executions" in text
    _assert_focused_execution_link(client, text, execution_scenario)


def test_module_home_recent_execution_links_to_same_focused_execution(
        client, execution_scenario):
    login(client, "admin")
    text = client.get("/tm/home").get_data(as_text=True)

    assert "Recent executions" in text
    _assert_focused_execution_link(client, text, execution_scenario)


def test_execution_object_link_uses_design_system_link_and_focus_styles():
    css = (Path(__file__).resolve().parents[1] /
           "testorchestrator" / "static" / "css" / "app.css").read_text(
               encoding="utf-8")

    link_block = re.search(
        r"\.tm-execution-object-link \{(?P<body>.*?)\}", css, re.DOTALL)
    title_block = re.search(
        r"\.tm-execution-object-title \{(?P<body>.*?)\}", css, re.DOTALL)
    focus_block = re.search(
        r"\.tm-execution-object-link:focus-visible \{(?P<body>.*?)\}",
        css, re.DOTALL)
    assert link_block is not None
    assert title_block is not None
    assert focus_block is not None
    assert "color: var(--accent)" in title_block.group("body")
    assert "text-decoration: underline" in title_block.group("body")
    assert "box-shadow: var(--focus-ring)" in focus_block.group("body")
