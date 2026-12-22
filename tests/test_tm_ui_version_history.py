"""Version-history table layout and timestamp regressions (T93)."""

import html as html_lib
import re
from datetime import datetime
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.exec_models import TMExecution, TMResultStatus
from testorchestrator.tm.models import (TMBuild, TMCaseVersionKeyword,
                                        TMKeyword, TMPlan, TMPlanStatus,
                                        TMProject, TMRequirement,
                                        TMRequirementVersion, TMTestCase,
                                        TMTestCaseVersion)
from tests.conftest import login

ADMIN = "admin"
PROJECT_KEY = "project"
UTC_SEPARATOR = "· UTC"
VERSION_CELL_CLASS = "version-history-version-cell"
WHEN_CELL_CLASS = "version-history-when"
STYLESHEET = Path(__file__).resolve().parents[1] / "testorchestrator" / \
    "static" / "css" / "app.css"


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
def version_history_scenario(app):
    with app.app_context():
        project = TMProject(code="VHIS", name="Version history",
                            owner=ADMIN, created_by=ADMIN)
        db.session.add(project)
        db.session.flush()

        case = TMTestCase(project_id=project.id, identifier="VHIS-TC-0001",
                          created_by=ADMIN)
        db.session.add(case)
        db.session.flush()
        case_v1 = TMTestCaseVersion(
            case_id=case.id, version=1, title="Original case", author=ADMIN,
            change_note="initial", created_at=datetime(2026, 12, 21, 16, 39, 54))
        db.session.add(case_v1)
        db.session.flush()
        case_v2 = TMTestCaseVersion(
            case_id=case.id, version=2, title="Current case", author=ADMIN,
            change_note="clarified expected result",
            created_at=datetime(2026, 12, 21, 17, 5, 6))
        db.session.add(case_v2)
        db.session.flush()
        case.current_version = 2

        keyword = TMKeyword(project_id=project.id, name="smoke")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMCaseVersionKeyword(
            keyword_id=keyword.id, version_id=case_v2.id))

        plan = TMPlan(project_id=project.id, identifier="VHIS-PLAN-0001",
                      name="History plan", status=TMPlanStatus.ACTIVE,
                      owner=ADMIN, created_by=ADMIN)
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="build 1", created_by=ADMIN)
        db.session.add(build)
        db.session.flush()
        db.session.add(TMExecution(
            plan_id=plan.id, case_id=case.id, build_id=build.id,
            case_version_id=case_v1.id, status=TMResultStatus.PASSED,
            executor=ADMIN))

        requirement = TMRequirement(project_id=project.id,
                                    identifier="VHIS-REQ-0001",
                                    created_by=ADMIN)
        db.session.add(requirement)
        db.session.flush()
        req_v1 = TMRequirementVersion(
            requirement_id=requirement.id, version=1, title="Original requirement",
            author=ADMIN, change_note="initial",
            created_at=datetime(2026, 12, 21, 16, 45, 10))
        req_v2 = TMRequirementVersion(
            requirement_id=requirement.id, version=2, title="Current requirement",
            author=ADMIN, change_note="clarified acceptance rule",
            created_at=datetime(2026, 12, 21, 17, 10, 20))
        db.session.add_all((req_v1, req_v2))
        db.session.flush()
        requirement.current_version = 2
        db.session.commit()
        return {PROJECT_KEY: project.id, "case": case.id,
                "requirement": requirement.id}


def _version_table(html):
    match = re.search(
        r'<table class="data-table version-history-table">(?P<body>.*?)</table>',
        html, re.DOTALL)
    assert match, "redesigned version-history table missing"
    return match.group("body")


def _version_row(html, version):
    match = re.search(
        rf'<tr class="version-history-row" data-version="{version}">(?P<body>.*?)</tr>',
        html, re.DOTALL)
    assert match, f"version-history row v{version} missing"
    return match.group("body")


def _cell(row, class_name):
    match = re.search(
        rf'<td class="{class_name}">(?P<body>.*?)</td>', row, re.DOTALL)
    assert match, f"cell .{class_name} missing"
    return match.group("body")


def _text(fragment):
    return html_lib.unescape(re.sub(r"\s+", " ", re.sub(
        r"<[^>]+>", " ", fragment))).strip()


def _headers(table):
    head = re.search(r"<thead>\s*<tr>(?P<body>.*?)</tr>", table,
                     re.DOTALL)
    assert head, "version-history header row missing"
    return [_text(cell) for cell in re.findall(
        r"<th[^>]*>(.*?)</th>", head.group("body"), re.DOTALL)]


def test_case_version_history_uses_wide_aligned_modern_table(
        client, version_history_scenario):
    login(client, ADMIN)
    response = client.get(
        f"/tm/projects/{version_history_scenario[PROJECT_KEY]}/cases/"
        f"{version_history_scenario['case']}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert 'class="content content-wide"' in html
    assert 'class="version-history-table-wrap"' in html
    table = _version_table(html)
    assert _headers(table) == [
        "Version", "Keywords", "Author", "When", "Change note", "Actions"]

    current = _version_row(html, 2)
    version_cell = _cell(current, VERSION_CELL_CLASS)
    assert "<br" not in version_cell
    assert 'class="version-history-primary"' in version_cell
    assert "current" in _text(version_cell)
    keyword_cell = _cell(current, "version-history-keywords")
    assert 'class="version-history-keyword-list"' in keyword_cell
    assert "smoke" in _text(keyword_cell)
    when_cell = _cell(current, WHEN_CELL_CLASS)
    assert "2026-12-21 17:05:06 +00:00 UTC" in when_cell
    assert UTC_SEPARATOR not in when_cell
    assert when_cell.count("2026-12-21 17:05:06") == 1

    locked = _version_row(html, 1)
    locked_version_cell = _cell(locked, VERSION_CELL_CLASS)
    assert "<br" not in locked_version_cell
    assert "content locked" in _text(locked_version_cell)
    locked_when_cell = _cell(locked, WHEN_CELL_CLASS)
    assert "2026-12-21 16:39:54 +00:00 UTC" in locked_when_cell
    assert UTC_SEPARATOR not in locked_when_cell
    assert locked_when_cell.count("2026-12-21 16:39:54") == 1
    actions_cell = _cell(locked, "version-history-actions")
    assert "Cannot delete" in _text(actions_cell)
    assert "execution results preserve this version" in _text(actions_cell)
    assert '<span class="muted">execution results</span>' not in actions_cell


def test_requirement_version_history_uses_same_wide_aligned_table(
        client, version_history_scenario):
    login(client, ADMIN)
    response = client.get(
        f"/tm/projects/{version_history_scenario[PROJECT_KEY]}/requirements/"
        f"{version_history_scenario['requirement']}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert 'class="content content-wide"' in html
    assert 'class="version-history-table-wrap"' in html
    table = _version_table(html)
    assert _headers(table) == [
        "Version", "Title", "Author", "When", "Change note", "Actions"]
    current = _version_row(html, 2)
    version_cell = _cell(current, VERSION_CELL_CLASS)
    assert "<br" not in version_cell
    assert "current" in _text(version_cell)
    assert "Current requirement" in _text(
        _cell(current, "version-history-title"))
    when_cell = _cell(current, WHEN_CELL_CLASS)
    assert "2026-12-21 17:10:20 +00:00 UTC" in when_cell
    assert UTC_SEPARATOR not in when_cell
    assert when_cell.count("2026-12-21 17:10:20") == 1


def test_version_history_styles_are_fixed_width_design_system_rules():
    css = STYLESHEET.read_text()
    for selector in (
            ".version-history-table-wrap", ".version-history-table",
            ".version-history-primary", ".version-history-keyword-list",
            ".version-history-when", ".version-history-actions",
            ".version-history-unavailable"):
        assert selector in css
    table_rules = re.search(
        r"\.version-history-table\s*\{(?P<body>[^}]+)\}", css)
    assert table_rules, "version-history table rule missing"
    assert "table-layout: fixed" in table_rules.group("body")
    assert "width: 100%" in table_rules.group("body")
