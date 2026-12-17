"""Delta 1 — D11 report additions (REP-30..35, REP-38)."""

from datetime import datetime

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.exec_models import (TMExecution, TMResultOrigin,
                                             TMResultStatus)
from testorchestrator.tm.models import (TMBuild, TMCaseVersionKeyword,
                                        TMCustomField,
                                        TMCustomFieldProject,
                                        TMCustomFieldValue, TMImportance,
                                        TMKeyword, TMMilestone, TMPlan,
                                        TMPlanEntry, TMPlanPlatform,
                                        TMPlatform, TMProject,
                                        TMProjectMember, TMSuite,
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
def scenario(client, app):
    """Deterministic plan data across two suites, keywords, owners,
    priorities, a case custom field and two builds."""
    with app.app_context():
        project = TMProject(code="DRP", name="Delta reports", owner="admin",
                            created_by="admin", opt_prioritization=True,
                            opt_custom_fields=True)
        db.session.add(project)
        db.session.flush()

        root = TMSuite(project_id=project.id, name="Root suite", order=1)
        db.session.add(root)
        db.session.flush()
        child = TMSuite(project_id=project.id, parent_id=root.id,
                        name="Child suite", order=1)
        db.session.add(child)
        db.session.flush()

        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Report plan", created_by="admin",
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

        kw_smoke = TMKeyword(project_id=project.id, name="smoke")
        kw_regression = TMKeyword(project_id=project.id, name="regression")
        db.session.add_all([kw_smoke, kw_regression])
        db.session.flush()

        field = TMCustomField(name="component", label="Component",
                              type="text", applies_to="case")
        db.session.add(field)
        db.session.flush()
        db.session.add(TMCustomFieldProject(field_id=field.id,
                                            project_id=project.id))

        cases = []
        versions = []
        case_specs = [
            ("Alpha report case", child.id, "alice", TMImportance.HIGH, "high"),
            ("Beta report case", child.id, "bob", TMImportance.MEDIUM, "low"),
            ("Gamma report case", None, "alice", TMImportance.LOW, "high"),
        ]
        for pos, (title, suite_id, owner, importance, urgency) in enumerate(
                case_specs, start=1):
            case = TMTestCase(project_id=project.id, suite_id=suite_id,
                              identifier=project.next_identifier("TC"),
                              owner=owner, importance=importance,
                              created_by="admin")
            db.session.add(case)
            db.session.flush()
            version = TMTestCaseVersion(case_id=case.id, version=1,
                                        title=title, author="admin")
            db.session.add(version)
            db.session.flush()
            entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                                pinned_version_id=version.id, position=pos,
                                urgency=urgency)
            db.session.add(entry)
            cases.append(case)
            versions.append(version)
        db.session.add_all([
            TMCaseVersionKeyword(version_id=versions[0].id, keyword_id=kw_smoke.id),
            TMCaseVersionKeyword(version_id=versions[1].id, keyword_id=kw_smoke.id),
            TMCaseVersionKeyword(version_id=versions[1].id,
                                 keyword_id=kw_regression.id),
            TMCustomFieldValue(field_id=field.id, object_type="case",
                               object_id=cases[0].id, value="ui"),
        ])

        def execute(case_index, build_index, status, executor, notes,
                    when):
            db.session.add(TMExecution(
                plan_id=plan.id, case_id=cases[case_index].id,
                build_id=builds[build_index].id,
                case_version_id=versions[case_index].id,
                status=TMResultStatus(status),
                origin=TMResultOrigin.MANUAL, executor=executor,
                executed_at=when, notes=notes))

        execute(0, 0, "failed", "tester", "superseded alpha note",
                datetime(2026, 1, 3, 10, 0, 0))
        execute(0, 0, "passed", "admin", "latest alpha note",
                datetime(2026, 1, 3, 11, 0, 0))
        execute(1, 0, "failed", "tester", "beta failure note",
                datetime(2026, 1, 3, 12, 0, 0))
        execute(0, 1, "failed", "tester", "alpha build two note",
                datetime(2026, 1, 4, 10, 0, 0))
        db.session.commit()
        return {
            "project": project.id, "plan": plan.id,
            "build1": builds[0].id, "build2": builds[1].id,
            "cases": [c.id for c in cases],
            "keywords": {"smoke": kw_smoke.id,
                         "regression": kw_regression.id},
            "suites": {"root": root.id, "child": child.id},
            "field": field.id,
        }


def _reports_url(ids, report, extra=""):
    return (f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
            f"/reports?report={report}{extra}")


def test_metrics_by_top_level_suite_keyword_and_people(client, scenario):
    login(client, "admin")
    build = f"&build={scenario['build1']}"

    page = client.get(_reports_url(scenario, "metrics_top_suite", build))
    assert page.status_code == 200
    assert b"Root suite" in page.data
    assert b"(no suite)" in page.data
    assert b"50%" in page.data
    assert b"100%" in page.data

    page = client.get(_reports_url(scenario, "metrics_keyword", build))
    assert page.status_code == 200
    assert b"smoke" in page.data
    assert b"regression" in page.data
    assert b"(no keyword)" in page.data
    assert b"50%" in page.data

    page = client.get(_reports_url(scenario, "metrics_people", build))
    assert page.status_code == 200
    assert b"Executing tester" in page.data
    assert b"Case owner" in page.data
    assert b"admin" in page.data
    assert b"tester" in page.data
    assert b"alice" in page.data
    assert b"bob" in page.data


def test_metrics_by_build_uses_latest_and_states_counting_rule(client,
                                                               scenario):
    login(client, "admin")
    page = client.get(_reports_url(scenario, "metrics_build"))
    assert page.status_code == 200
    assert b"build one" in page.data
    assert b"build two" in page.data
    # Latest-only counting: the superseded alpha failure is not counted in
    # build one, so build one has one passed and one failed among three cases.
    assert b"latest result" in page.data
    assert b"1 / 3 (33%)" in page.data


def test_query_metrics_combines_filters_and_saves_project_preset(client,
                                                                 app,
                                                                 scenario):
    login(client, "admin")
    query = (f"&build={scenario['build1']}"
             f"&keyword={scenario['keywords']['smoke']}"
             "&owner=alice&priority=high"
             f"&cf_field={scenario['field']}&cf_value=ui")
    page = client.get(_reports_url(scenario, "query_metrics", query))
    assert page.status_code == 200
    assert b"Alpha report case" in page.data
    assert b"Beta report case" not in page.data
    assert b"Gamma report case" not in page.data

    resp = client.post(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        "/reports?report=query_metrics",
        data={"action": "save_filter", "name": "Smoke UI high",
              "build": scenario["build1"],
              "keyword": scenario["keywords"]["smoke"],
              "owner": "alice", "priority": "high",
              "cf_field": scenario["field"], "cf_value": "ui"},
        follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        from testorchestrator.tm.models import TMReportFilter
        saved = TMReportFilter.query.filter_by(name="Smoke UI high").one()
        preset_id = saved.id

    page = client.get(_reports_url(scenario, "query_metrics",
                                   f"&preset={preset_id}"))
    assert page.status_code == 200
    assert b"Alpha report case" in page.data
    assert b"Beta report case" not in page.data
    assert b"Smoke UI high" in page.data


def test_query_metrics_tester_suite_platform_and_csv(client, app, scenario):
    login(client, "admin")

    # Suite filtering includes descendants: the child suite contains Alpha
    # and Beta, while suite-less Gamma is excluded.
    page = client.get(_reports_url(
        scenario, "query_metrics",
        f"&build={scenario['build1']}&suite={scenario['suites']['child']}"))
    assert b"Alpha report case" in page.data
    assert b"Beta report case" in page.data
    assert b"Gamma report case" not in page.data

    # A platform filter narrows the execution unit. Only Beta has a tester
    # execution on this platform, so the combined tester filter isolates it.
    with app.app_context():
        platform = TMPlatform(project_id=scenario["project"],
                              name="Linux")
        db.session.add(platform)
        db.session.flush()
        db.session.add(TMPlanPlatform(plan_id=scenario["plan"],
                                      platform_id=platform.id))
        from testorchestrator.tm.models import TMPlanEntry
        beta_entry = TMPlanEntry.query.filter_by(
            plan_id=scenario["plan"], case_id=scenario["cases"][1]).one()
        db.session.add(TMExecution(
            plan_id=scenario["plan"], case_id=scenario["cases"][1],
            build_id=scenario["build1"], platform_id=platform.id,
            case_version_id=beta_entry.pinned_version_id,
            status=TMResultStatus.PASSED, origin=TMResultOrigin.MANUAL,
            executor="tester", executed_at=datetime(2026, 1, 3, 13, 0, 0),
            notes="beta platform note"))
        db.session.commit()
        platform_id = platform.id
    page = client.get(_reports_url(
        scenario, "query_metrics",
        f"&build={scenario['build1']}&tester=tester"
        f"&platform={platform_id}"))
    assert b"Beta report case" in page.data
    assert b"Alpha report case" not in page.data
    assert b"Linux" in page.data

    resp = client.get(_reports_url(
        scenario, "query_metrics",
        f"&build={scenario['build1']}&tester=tester"
        f"&platform={platform_id}&format=csv"))
    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    assert b"identifier,title,suite,owner,priority,result,tester" in resp.data
    assert b"Beta report case" in resp.data


def test_query_filter_preset_management_requires_plan_rights(client, app,
                                                             scenario):
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        tester_id = tester.id
        db.session.add(TMProjectMember(
            project_id=scenario["project"], user_id=tester_id,
            project_role="viewer", added_by="admin"))
        db.session.commit()
    login(client, "tester")
    url = (f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
           "/reports?report=query_metrics")
    page = client.get(url)
    assert page.status_code == 200
    assert b"Save current filters as" not in page.data
    resp = client.post(url, data={"action": "save_filter",
                                  "name": "Viewer preset"})
    assert resp.status_code == 403

    with app.app_context():
        member = TMProjectMember.query.filter_by(
            project_id=scenario["project"], user_id=tester_id).one()
        member.project_role = "test_manager"
        db.session.commit()
    resp = client.post(url, data={"action": "save_filter",
                                  "name": "Manager preset"},
                       follow_redirects=True)
    assert resp.status_code == 200
    assert b"Manager preset" in resp.data


def test_full_test_report_matrix_has_notes_and_issue_column(client,
                                                            scenario):
    login(client, "admin")
    page = client.get(_reports_url(scenario, "full_test"))
    assert page.status_code == 200
    assert b"build one" in page.data
    assert b"build two" in page.data
    assert b"latest alpha note" in page.data
    assert b"superseded alpha note" not in page.data
    assert b"beta failure note" in page.data
    assert b"alpha build two note" in page.data
    assert b"Linked issues" in page.data
    assert b"Latest result" in page.data


def test_milestone_report_shows_goal_satisfaction(client, app, scenario):
    login(client, "admin")
    with app.app_context():
        db.session.add(TMMilestone(
            plan_id=scenario["plan"], name="Midpoint",
            target_date="2026-01-10", goal_basis="executed",
            goal_overall=50, created_by="admin"))
        db.session.commit()
    page = client.get(_reports_url(scenario, "milestones",
                                   f"&build={scenario['build1']}"))
    assert page.status_code == 200
    assert b"Midpoint" in page.data
    assert b"Reached" in page.data
    assert b"2/3" in page.data
    assert b"67% of 50%" in page.data
