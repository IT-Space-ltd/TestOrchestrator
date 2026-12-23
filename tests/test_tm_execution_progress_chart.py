"""Regression coverage for the server-rendered execution progress chart."""

import re
from decimal import Decimal
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm.execution_progress import execution_progress_chart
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
def progress_scenario(client, app):
    with app.app_context():
        project = TMProject(code="EPG", name="Execution progress",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.commit()
        project_id = project.id
    login(client, "admin")
    for number in range(1, 5):
        client.post(f"/tm/projects/{project_id}/cases/new", data={
            "title": f"Progress case {number}",
            "importance": "medium", "execution_type": "manual"},
            follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/new",
                data={"name": "Progress plan"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project_id).one()
        cases = TMTestCase.query.filter_by(project_id=project_id).order_by(
            TMTestCase.id).all()
        ids = {"project": project_id, "plan": plan.id,
               "cases": [case.id for case in cases]}
    client.post(
        f"/tm/projects/{project_id}/plans/{ids['plan']}/entries/add",
        data={"case_ids": ids["cases"]}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/state",
                data={"action": "activate", "reason": "test lifecycle reason"},
                follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/{ids['plan']}/builds/new",
                data={"name": "progress build"}, follow_redirects=True)
    with app.app_context():
        ids["build"] = TMBuild.query.filter_by(plan_id=ids["plan"]).one().id
    for case_id, status in zip(ids["cases"][:3],
                               ("passed", "failed", "blocked")):
        response = client.post(
            f"/tm/projects/{project_id}/plans/{ids['plan']}"
            f"/execute/{case_id}/record",
            data={"build_id": ids["build"], "status": status},
            follow_redirects=True)
        assert response.status_code == 200
    return ids


def _progress_section(html):
    match = re.search(
        r'<section class="card">\s*<h2>Progress</h2>(?P<body>.*?)</section>',
        html, re.DOTALL)
    assert match, "plan Progress section missing"
    return match.group("body")


def test_progress_projection_is_ordered_contiguous_and_complete():
    chart = execution_progress_chart(
        {"not run": 4, "passed": 8, "failed": 1, "blocked": 1,
         "skipped": 0}, 14)

    segments = chart["segments"]
    assert [row["key"] for row in segments] == [
        "passed", "failed", "blocked", "skipped", "not run"]
    assert [row["count"] for row in segments] == [8, 1, 1, 0, 4]
    assert [row["percent"] for row in segments] == [57, 7, 7, 0, 29]
    assert segments[0]["x"] == "0"

    positive = [row for row in segments if row["count"]]
    for left, right in zip(positive, positive[1:]):
        assert Decimal(left["x"]) + Decimal(left["width"]) == Decimal(right["x"])
    assert Decimal(positive[-1]["x"]) + Decimal(positive[-1]["width"]) == Decimal(640)
    assert segments[3]["width"] == "0"
    assert chart["text_summary"] == (
        "8 passed (57%), 1 failed (7%), 1 blocked (7%), "
        "0 skipped (0%), 4 not run (29%)")


def test_plan_detail_progress_is_accessible_stacked_chart_with_full_legend(
        client, progress_scenario):
    page = client.get(
        f"/tm/projects/{progress_scenario['project']}"
        f"/plans/{progress_scenario['plan']}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    section = _progress_section(html)

    assert '<svg class="tm-status-progress-chart"' in section
    assert 'role="img"' in section
    assert (
        'aria-label="Execution progress: 1 passed (25%), 1 failed (25%), '
        '1 blocked (25%), 0 skipped (0%), 1 not run (25%) across '
        '4 execution units"') in section
    assert 'data-plotly-fig' not in section

    for status in ("passed", "failed", "blocked", "not-run"):
        assert f'class="tm-progress-segment tm-progress-{status}"' in section
    assert 'class="tm-progress-segment tm-progress-skipped"' not in section
    assert 'class="tm-progress-swatch tm-progress-skipped"' in section

    for text in ("1 passed (25%)", "1 failed (25%)", "1 blocked (25%)",
                 "0 skipped (0%)", "1 not run (25%)"):
        assert text in section
    assert "4 execution units" in section
    assert '<span class="badge">1 passed</span>' not in section
    assert '<span class="badge">1 not run</span>' not in section


def test_plan_status_and_query_reports_reuse_the_same_chart(
        client, progress_scenario):
    base = (f"/tm/projects/{progress_scenario['project']}"
            f"/plans/{progress_scenario['plan']}/reports")
    for report in ("plan_status", "query_metrics"):
        page = client.get(f"{base}?report={report}")
        assert page.status_code == 200, report
        html = page.get_data(as_text=True)
        assert html.count('<svg class="tm-status-progress-chart"') == 1
        assert 'role="img"' in html
        assert "1 passed (25%)" in html
        assert "0 skipped (0%)" in html
        assert 'class="tm-progress-swatch tm-progress-not-run"' in html


def test_execute_and_print_current_build_progress_use_shared_chart(
        client, progress_scenario):
    base = (f"/tm/projects/{progress_scenario['project']}"
            f"/plans/{progress_scenario['plan']}/execute"
            f"?build={progress_scenario['build']}")
    for suffix in ("", "&print=1"):
        page = client.get(base + suffix)
        assert page.status_code == 200, suffix
        html = page.get_data(as_text=True)
        match = re.search(
            r'<section class="exec-counterbar exec-progress-summary".*?</section>',
            html, re.DOTALL)
        assert match, f"current-build progress section missing for {suffix!r}"
        section = match.group(0)
        assert '<svg class="tm-status-progress-chart"' in section
        assert (
            'aria-label="Current build execution progress: 1 passed (25%), '
            '1 failed (25%), 1 blocked (25%), 0 skipped (0%), '
            '1 not run (25%) across 4 execution units"') in section
        assert 'data-overall-count="passed" data-count="1"' in section
        assert 'data-overall-count="not-run" data-count="1"' in section
        assert 'class="result-chip result-passed"' not in section
        assert "1 passed (25%)" in section
        assert "0 skipped (0%)" in section


def test_progress_chart_styles_use_existing_status_tokens_and_print_vector_rules():
    css = Path("testorchestrator/static/css/app.css").read_text(
        encoding="utf-8")
    expected = {
        ".tm-progress-passed": "var(--tm-result-passed-border)",
        ".tm-progress-failed": "var(--tm-result-failed-border)",
        ".tm-progress-blocked": "var(--tm-result-blocked-border)",
        ".tm-progress-skipped": "var(--tm-result-skipped-border)",
        ".tm-progress-not-run": "var(--muted)",
    }
    for selector, token in expected.items():
        match = re.search(rf"{re.escape(selector)}\s*\{{(?P<body>.*?)\}}",
                          css, re.DOTALL)
        assert match, f"{selector} rule missing"
        assert token in match.group("body")
    assert ".tm-progress-segment" in css
    assert "fill: var(--tm-progress-color)" in css
    assert "print-color-adjust: exact" in css


def test_all_execution_status_distribution_rows_use_the_shared_macro():
    reports = Path("testorchestrator/tm/templates/tm/reports.html").read_text(
        encoding="utf-8")
    plan_detail = Path(
        "testorchestrator/tm/templates/tm/plan_detail.html").read_text(
        encoding="utf-8")

    assert "progress_ui.status_progress_chart" in plan_detail
    for label in ("Plan execution progress", "Filtered result distribution",
                  "Latest automated result distribution",
                  "Manual result distribution", "Automated result distribution"):
        assert f'label="{label}"' in reports
    assert reports.count("progress_ui.status_progress_chart") == 5
    assert not re.search(
        r"for st in \[[^\]]+\] %\}\s*<span class=\"badge\"", reports)
