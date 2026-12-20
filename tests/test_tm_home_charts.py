"""REP-41 Home-page widgets and REP-36 report charts."""

import io
import json
from datetime import datetime

import pytest
from PIL import Image

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.models import (TMBuild, TMCaseVersionKeyword, TMKeyword,
                                        TMMilestone, TMPlan, TMPlanPlatform,
                                        TMPlatform,
                                        TMPlanEntry, TMPlanStatus, TMProject,
                                        TMProjectMember, TMSuite, TMTestCase,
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


@pytest.fixture
def scenario(app):
    """Plan with latest-effective results, assignments and a milestone."""
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        project = TMProject(code="HCH", name="Home charts", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        db.session.add(TMProjectMember(project_id=project.id,
                                       user_id=tester.id,
                                       project_role="tester",
                                       added_by="admin"))

        root = TMSuite(project_id=project.id, name="Root suite", order=1)
        db.session.add(root)
        db.session.flush()
        child = TMSuite(project_id=project.id, parent_id=root.id,
                        name="Child suite", order=1)
        db.session.add(child)
        db.session.flush()

        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Widget chart plan", status=TMPlanStatus.ACTIVE,
                      created_by="admin",
                      created_at=datetime(2026, 1, 1, 8, 0, 0))
        db.session.add(plan)
        db.session.flush()
        build1 = TMBuild(plan_id=plan.id, name="build one",
                         created_by="admin",
                         created_at=datetime(2026, 1, 2, 9, 0, 0))
        build2 = TMBuild(plan_id=plan.id, name="build two",
                         created_by="admin", active=False,
                         created_at=datetime(2026, 1, 5, 9, 0, 0))
        db.session.add_all([build1, build2])
        db.session.flush()

        smoke = TMKeyword(project_id=project.id, name="smoke")
        regression = TMKeyword(project_id=project.id, name="regression")
        db.session.add_all([smoke, regression])
        db.session.flush()

        cases = []
        versions = []
        entries = []
        specs = [
            ("Alpha chart case", child.id),
            ("Beta chart case", child.id),
            ("Gamma chart case", None),
        ]
        for position, (title, suite_id) in enumerate(specs, start=1):
            case = TMTestCase(project_id=project.id, suite_id=suite_id,
                              identifier=project.next_identifier("TC"),
                              owner="admin", created_by="admin")
            db.session.add(case)
            db.session.flush()
            version = TMTestCaseVersion(case_id=case.id, version=1,
                                        title=title, author="admin")
            db.session.add(version)
            db.session.flush()
            entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                                pinned_version_id=version.id,
                                position=position)
            db.session.add(entry)
            db.session.flush()
            cases.append(case)
            versions.append(version)
            entries.append(entry)
        db.session.add_all([
            TMCaseVersionKeyword(version_id=versions[0].id, keyword_id=smoke.id),
            TMCaseVersionKeyword(version_id=versions[1].id, keyword_id=smoke.id),
            TMCaseVersionKeyword(version_id=versions[1].id, keyword_id=regression.id),
        ])

        def execute(case_index, status, executor, when):
            db.session.add(TMExecution(
                plan_id=plan.id, case_id=cases[case_index].id,
                build_id=build1.id, case_version_id=versions[case_index].id,
                status=TMResultStatus(status), origin=TMResultOrigin.MANUAL,
                executor=executor, executed_at=when))

        execute(0, "failed", "tester", datetime(2026, 1, 3, 10, 0, 0))
        execute(0, "passed", "admin", datetime(2026, 1, 3, 11, 0, 0))
        execute(1, "failed", "tester", datetime(2026, 1, 3, 12, 0, 0))

        db.session.add_all([
            TMAssignment(entry_id=entries[0].id, build_id=build1.id,
                         user_id=tester.id, due_date="2020-01-01",
                         assigned_by="admin"),
            TMAssignment(entry_id=entries[1].id, build_id=build1.id,
                         user_id=tester.id, due_date="2020-01-02",
                         assigned_by="admin"),
            TMAssignment(entry_id=entries[2].id, build_id=build1.id,
                         user_id=tester.id, due_date="2020-01-03",
                         assigned_by="admin"),
        ])
        db.session.add(TMMilestone(
            plan_id=plan.id, name="Halfway checkpoint",
            target_date="2099-01-01", goal_basis="executed",
            goal_overall=50, position=1, created_by="admin"))
        db.session.commit()
        return {
            "project": project.id, "plan": plan.id, "build1": build1.id,
            "build2": build2.id, "cases": [case.id for case in cases],
            "versions": [version.id for version in versions],
            "entries": [entry.id for entry in entries],
            "tester_user": tester.id,
        }


def _reports_url(ids):
    return (f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
            f"/reports?report=charts&build={ids['build1']}")


def _png_url(ids, key):
    return (f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
            f"/charts/{key}.png?build={ids['build1']}")


def test_home_widgets_default_off_and_admin_settings_enable_them(client, app, scenario):
    login(client, "admin")
    page = client.get("/tm/home")
    assert page.status_code == 200
    assert b"My open assignments" not in page.data
    assert b"Plan progress" not in page.data

    settings_page = client.get("/tm/settings/home-page")
    assert settings_page.status_code == 200
    assert b"Optional Home-page widgets" in settings_page.data

    saved = client.post("/tm/settings/home-page", data={
        "reason": "test configuration change",
        "tester_metrics": "1", "plan_metrics": "1"}, follow_redirects=True)
    assert saved.status_code == 200
    assert b"Home page widget settings saved" in saved.data
    with app.app_context():
        audit = AuditEvent.query.filter_by(event="tm.settings.home").one()
        assert audit.username == "admin"

    page = client.get("/tm/home")
    assert b"My open assignments" in page.data
    assert b"Plan progress" in page.data
    assert b"Home page widgets" in page.data


def test_home_widget_settings_require_system_admin(client):
    login(client, "test_manager")
    assert client.get("/tm/settings/home-page").status_code == 403
    assert client.post("/tm/settings/home-page", data={
        "reason": "test configuration change",
        "tester_metrics": "1"}).status_code == 403


def test_plan_widget_empty_state_is_visible_when_enabled(client, app):
    with app.app_context():
        tm_set_setting("home.plan_metrics", "1")
        db.session.commit()
    login(client, "test_manager")
    text = client.get("/tm/home").get_data(as_text=True)
    assert "Plan progress" in text
    assert "No active plans are visible in your projects." in text
    assert "My open assignments" not in text


def test_tester_home_widgets_show_open_assignments_and_plan_progress(client, app, scenario):
    with app.app_context():
        tm_set_setting("home.tester_metrics", "1")
        tm_set_setting("home.plan_metrics", "1")
        db.session.commit()
    login(client, "tester")
    page = client.get("/tm/home")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "My open assignments" in text
    assert "Gamma chart case" in text
    assert "Alpha chart case" not in text
    assert "Beta chart case" not in text
    assert "1\n        open" in text or ">1</span><span class=\"metric-label\">open" in text
    assert "Plan progress" in text
    assert "build one" in text
    assert "2/3 · 67%" in text
    assert "50% pass rate" in text


def test_plan_restricted_member_does_not_see_hidden_plan_widgets(client, app, scenario):
    with app.app_context():
        tm_set_setting("home.tester_metrics", "1")
        tm_set_setting("home.plan_metrics", "1")
        member = TMProjectMember.query.filter_by(
            project_id=scenario["project"],
            user_id=scenario["tester_user"]).one()
        member.plan_access = "selected"
        db.session.commit()
    login(client, "tester")
    text = client.get("/tm/home").get_data(as_text=True)
    assert "My open assignments" in text
    assert "HCH-PLAN-0001" not in text
    assert "Beta chart case" not in text


def test_charts_report_renders_all_chart_types_with_tables_and_assets(client, scenario):
    login(client, "admin")
    page = client.get(_reports_url(scenario))
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    for title in ("Overall status", "Status by keyword", "Status by tester",
                  "Status by top-level suite", "Burn-up of executed cases",
                  "Milestone chart"):
        assert title in text
    assert text.count("data-plotly-fig=") == 6
    assert text.count("Download PNG") == 6
    assert "vendor/plotly.min.js" in text
    assert "vendor/plot-init.js" in text
    assert "smoke" in text
    assert "Halfway checkpoint" in text


def test_burnup_counts_one_unit_per_required_platform(app, scenario):
    with app.app_context():
        plan = db.session.get(TMPlan, scenario["plan"])
        linux = TMPlatform(project_id=scenario["project"], name="Linux")
        windows = TMPlatform(project_id=scenario["project"], name="Windows")
        db.session.add_all([linux, windows])
        db.session.flush()
        db.session.add_all([
            TMPlanPlatform(plan_id=plan.id, platform_id=linux.id),
            TMPlanPlatform(plan_id=plan.id, platform_id=windows.id),
        ])
        version_ids = scenario["versions"]
        case_ids = scenario["cases"]
        db.session.add_all([
            TMExecution(plan_id=plan.id, case_id=case_ids[0],
                        build_id=scenario["build1"], platform_id=linux.id,
                        case_version_id=version_ids[0],
                        status=TMResultStatus.PASSED,
                        origin=TMResultOrigin.MANUAL, executor="tester",
                        executed_at=datetime(2026, 1, 4, 9, 0, 0)),
            TMExecution(plan_id=plan.id, case_id=case_ids[1],
                        build_id=scenario["build1"], platform_id=windows.id,
                        case_version_id=version_ids[1],
                        status=TMResultStatus.FAILED,
                        origin=TMResultOrigin.MANUAL, executor="tester",
                        executed_at=datetime(2026, 1, 5, 9, 0, 0)),
        ])
        db.session.commit()

        from testorchestrator.tm.report_routes import compute_report
        project = db.session.get(TMProject, scenario["project"])
        admin = User.query.filter_by(username="admin").one()
        data = compute_report(project, plan, "charts",
                              {"build": scenario["build1"]}, user=admin)
    charts = {row["key"]: row for row in data["charts"]}
    assert charts["burnup"]["table_rows"] == [
        ["2026-01-04", 1, 6, 17],
        ["2026-01-05", 2, 6, 33],
    ]
    overall = {row[0]: row[1] for row in charts["overall_status"]["table_rows"]}
    assert overall["not run"] == 4
    assert overall["passed"] == 1
    assert overall["failed"] == 1


def test_chart_aggregation_uses_latest_units_and_correct_burnup(app, scenario):
    with app.app_context():
        from testorchestrator.tm.report_routes import compute_report
        project = db.session.get(TMProject, scenario["project"])
        plan = db.session.get(TMPlan, scenario["plan"])
        admin = User.query.filter_by(username="admin").one()
        data = compute_report(project, plan, "charts",
                              {"build": scenario["build1"]}, user=admin)
    charts = {row["key"]: row for row in data["charts"]}
    overall = {row[0]: row[1] for row in charts["overall_status"]["table_rows"]}
    assert overall == {"not run": 1, "passed": 1, "failed": 1,
                       "blocked": 0, "skipped": 0}

    keyword_rows = {row["label"]: row for row in charts["status_by_keyword"]["metric_rows"]}
    assert keyword_rows["smoke"]["total"] == 2
    assert keyword_rows["smoke"]["counts"]["passed"] == 1
    assert keyword_rows["smoke"]["counts"]["failed"] == 1
    assert keyword_rows["regression"]["counts"]["failed"] == 1
    assert keyword_rows["(no keyword)"]["counts"]["not run"] == 1

    suite_rows = {row["label"]: row for row in charts["status_by_top_suite"]["metric_rows"]}
    assert suite_rows["Root suite"]["total"] == 2
    assert suite_rows["Root suite"]["counts"]["passed"] == 1
    assert suite_rows["(no suite)"]["counts"]["not run"] == 1

    tester_rows = {row["label"]: row for row in charts["status_by_tester"]["metric_rows"]}
    assert tester_rows["admin"]["counts"]["passed"] == 1
    assert tester_rows["tester"]["counts"]["failed"] == 1
    assert tester_rows["admin"]["counts"]["failed"] == 0

    burn_rows = charts["burnup"]["table_rows"]
    assert burn_rows == [["2026-01-03", 2, 3, 67]]
    milestone_rows = charts["milestones"]["table_rows"]
    assert milestone_rows == [["Halfway checkpoint", "overall", 2, 3, 67, 50]]

    pie = json.loads(charts["overall_status"]["figure"])
    assert pie["data"][0]["type"] == "pie"
    assert pie["data"][0]["values"] == [1, 1, 1, 0, 0]


def test_charts_report_csv_export_flattens_chart_tables(client, scenario):
    login(client, "admin")
    response = client.get(_reports_url(scenario) + "&format=csv")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert b"chart,item,total units,done/executed" in response.data
    assert b"Overall status,passed" in response.data
    assert b"Burn-up of executed cases,2026-01-03,3,2" in response.data
    assert b"Milestone chart,Halfway checkpoint" in response.data


def test_single_slice_pie_png_fills_the_full_circle():
    from testorchestrator.reporting.chart_render import render_figure_png
    from testorchestrator.tm.charts import status_pie_figure
    raw = render_figure_png(status_pie_figure({"passed": 4}), key="pie")
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    green_pixels = sum(count for count, pixel in
                       image.getcolors(image.width * image.height) or []
                       if pixel[:3] == (46, 125, 50))
    # A legend swatch alone is only a few hundred pixels; the full pie area
    # must dominate when one status is 100% of the distribution.
    assert green_pixels > 10000


def test_every_chart_has_a_server_rendered_png_export(client, scenario):
    login(client, "admin")
    keys = ["overall_status", "status_by_keyword", "status_by_tester",
            "status_by_top_suite", "burnup", "milestones"]
    for key in keys:
        response = client.get(_png_url(scenario, key))
        assert response.status_code == 200, key
        assert response.mimetype == "image/png"
        assert response.data.startswith(b"\x89PNG\r\n\x1a\n")
        assert "attachment" in response.headers["Content-Disposition"]

    pie_response = client.get(_png_url(scenario, "overall_status"))
    pie = Image.open(io.BytesIO(pie_response.data)).convert("RGB")
    colors = {pixel[:3] for _count, pixel in
              pie.getcolors(pie.width * pie.height) or []}
    assert (46, 125, 50) in colors   # passed slice/legend
    assert (198, 40, 40) in colors   # failed slice/legend
    assert (117, 117, 117) in colors # not-run slice/legend


def test_private_project_charts_are_hidden_from_nonmembers(client, app, scenario):
    with app.app_context():
        po = User.query.filter_by(username="po").one()
        po.tm_access = True
        db.session.commit()
    login(client, "po")
    assert client.get(_reports_url(scenario)).status_code == 404
    assert client.get(_png_url(scenario, "overall_status")).status_code == 404
