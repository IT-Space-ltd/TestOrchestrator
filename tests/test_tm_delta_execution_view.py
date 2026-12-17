"""Delta 1 — D10 execution view additions (EXE-01/30/31/32)."""

from datetime import datetime

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.exec_models import (TMExecution, TMExecutionStep,
                                             TMResultStatus)
from testorchestrator.tm.models import (
    TMBuild, TMBuildState, TMCaseVersionKeyword, TMImportance, TMInventoryItem,
    TMKeyword, TMMainStatus, TMPlan, TMPlanEntry, TMPlanStatus, TMPlatform,
    TMProject, TMProjectMember, TMSuite, TMStep, TMTestCase,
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
def scenario(client, app):
    """Two cases in two suites, two builds, platforms, assignment, keyword
    and inventory — enough controlled data to exercise every D10 filter."""
    with app.app_context():
        project = TMProject(code="EXV", name="Execution view",
                            owner="admin", created_by="admin",
                            opt_inventory=True, opt_prioritization=True)
        db.session.add(project)
        db.session.flush()

        smoke = TMSuite(project_id=project.id, name="Smoke", order=1)
        regression = TMSuite(project_id=project.id, name="Regression", order=2)
        db.session.add_all([smoke, regression])
        db.session.flush()

        case_a = TMTestCase(
            project_id=project.id, suite_id=smoke.id,
            identifier="EXV-TC-0001", importance=TMImportance.HIGH,
            status=TMMainStatus.APPROVED, created_by="admin")
        case_b = TMTestCase(
            project_id=project.id, suite_id=regression.id,
            identifier="EXV-TC-0002", importance=TMImportance.MEDIUM,
            status=TMMainStatus.APPROVED, created_by="admin")
        db.session.add_all([case_a, case_b])
        db.session.flush()
        version_a = TMTestCaseVersion(case_id=case_a.id, version=1,
                                      title="Alpha login", author="admin")
        version_b = TMTestCaseVersion(case_id=case_b.id, version=1,
                                      title="Beta checkout", author="admin")
        db.session.add_all([version_a, version_b])
        db.session.flush()
        db.session.add(TMStep(version_id=version_b.id, order=0,
                              action="open checkout",
                              expected="checkout opens"))
        db.session.flush()

        keyword = TMKeyword(project_id=project.id, name="smoke")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMCaseVersionKeyword(keyword_id=keyword.id,
                                            version_id=version_a.id))

        chrome = TMPlatform(project_id=project.id, name="Chrome")
        firefox = TMPlatform(project_id=project.id, name="Firefox")
        db.session.add_all([chrome, firefox])
        db.session.flush()

        item = TMInventoryItem(project_id=project.id, name="Rig One",
                               created_by="admin")
        db.session.add(item)
        db.session.flush()

        plan = TMPlan(project_id=project.id, identifier="EXV-PLAN-0001",
                      name="Execution plan", status=TMPlanStatus.ACTIVE,
                      created_by="admin")
        plan.platforms.extend([chrome, firefox])
        db.session.add(plan)
        db.session.flush()
        entry_a = TMPlanEntry(plan_id=plan.id, case_id=case_a.id,
                              pinned_version_id=version_a.id, position=1,
                              urgency="high")
        entry_b = TMPlanEntry(plan_id=plan.id, case_id=case_b.id,
                              pinned_version_id=version_b.id, position=2,
                              urgency="low")
        db.session.add_all([entry_a, entry_b])
        db.session.flush()
        build1 = TMBuild(plan_id=plan.id, name="b1", state=TMBuildState.OPEN,
                         created_by="admin",
                         created_at=datetime(2026, 1, 1, 8, 0, 0))
        build2 = TMBuild(plan_id=plan.id, name="b2", state=TMBuildState.OPEN,
                         created_by="admin",
                         created_at=datetime(2026, 1, 2, 8, 0, 0))
        db.session.add_all([build1, build2])
        db.session.flush()

        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(project_id=project.id,
                                       user_id=tester.id,
                                       project_role="tester",
                                       added_by="admin"))
        db.session.add(TMAssignment(entry_id=entry_a.id, build_id=build2.id,
                                    platform_id=chrome.id, user_id=tester.id,
                                    assigned_by="admin"))

        # Earlier-build results: alpha failed and beta was skipped on b1.
        beta_current = TMExecution(
            plan_id=plan.id, case_id=case_b.id,
            build_id=build2.id, platform_id=chrome.id,
            case_version_id=version_b.id,
            inventory_item_id=item.id,
            status=TMResultStatus.BLOCKED, executor="admin",
            executed_at=datetime(2026, 1, 2, 9, 0, 0),
            notes="environment unavailable")
        db.session.add_all([
            TMExecution(plan_id=plan.id, case_id=case_a.id,
                        build_id=build1.id, platform_id=chrome.id,
                        case_version_id=version_a.id,
                        status=TMResultStatus.FAILED, executor="admin",
                        executed_at=datetime(2026, 1, 1, 9, 0, 0),
                        notes="alpha b1 failure"),
            TMExecution(plan_id=plan.id, case_id=case_b.id,
                        build_id=build1.id, platform_id=chrome.id,
                        case_version_id=version_b.id,
                        status=TMResultStatus.SKIPPED, executor="admin",
                        executed_at=datetime(2026, 1, 1, 9, 5, 0),
                        notes="beta b1 skip"),
            beta_current,
            # The same case passed on Firefox in the current build, proving
            # that the platform filter selects one platform's effective result.
            TMExecution(plan_id=plan.id, case_id=case_b.id,
                        build_id=build2.id, platform_id=firefox.id,
                        case_version_id=version_b.id,
                        status=TMResultStatus.PASSED, executor="admin",
                        executed_at=datetime(2026, 1, 2, 10, 0, 0),
                        notes="firefox pass"),
        ])
        db.session.flush()
        db.session.add(TMExecutionStep(
            execution_id=beta_current.id, position=0,
            status=TMResultStatus.BLOCKED,
            actual="checkout service unavailable"))
        db.session.commit()
        ids = {
            "project": project.id, "plan": plan.id,
            "case_a": case_a.id, "case_b": case_b.id,
            "build1": build1.id, "build2": build2.id,
            "chrome": chrome.id, "firefox": firefox.id,
            "keyword": keyword.id, "item": item.id,
            "smoke_suite": smoke.id, "regression_suite": regression.id,
            "tester": tester.id,
        }
    login(client, "admin")
    return ids


def _url(ids, **params):
    query = {"build": ids["build2"], "platform": ids["chrome"]}
    query.update(params)
    qs = "&".join(f"{key}={value}" for key, value in query.items())
    return (f"/tm/projects/{ids['project']}/plans/{ids['plan']}"
            f"/execute?{qs}")


def test_d10_filters_assignee_keyword_priority_identifier_inventory_and_status(client, scenario):
    def titles(params):
        body = client.get(_url(scenario, **params)).get_data(as_text=True)
        return body

    body = titles({})
    assert "Alpha login" in body
    assert "Beta checkout" in body

    body = titles({"keyword": scenario["keyword"]})
    assert "Alpha login" in body
    assert "Beta checkout" not in body

    body = titles({"assignee": scenario["tester"]})
    assert "Alpha login" in body
    assert "Beta checkout" not in body

    body = titles({"assignee": "unassigned"})
    assert "Alpha login" not in body
    assert "Beta checkout" in body

    body = titles({"priority": "high"})
    assert "Alpha login" in body
    assert "Beta checkout" not in body

    body = titles({"importance": "medium"})
    assert "Alpha login" not in body
    assert "Beta checkout" in body

    body = titles({"suite": scenario["smoke_suite"]})
    assert "Alpha login" in body
    assert "Beta checkout" not in body

    body = titles({"suite": "none"})
    assert "Alpha login" not in body
    assert "Beta checkout" not in body

    body = titles({"identifier": "TC-0001"})
    assert "Alpha login" in body
    assert "Beta checkout" not in body

    body = titles({"inventory_item": scenario["item"]})
    assert "Alpha login" not in body
    assert "Beta checkout" in body

    body = titles({"status": "blocked"})
    assert "Alpha login" not in body
    assert "Beta checkout" in body


def test_d10_header_suite_counters_and_icons_use_current_build_only(client, scenario):
    body = client.get(_url(scenario)).get_data(as_text=True)
    # Alpha is not run in b2 even though it failed in b1; beta is blocked.
    assert 'data-overall-count="not-run" data-count="1"' in body
    assert 'data-overall-count="blocked" data-count="1"' in body
    assert 'data-overall-count="failed" data-count="0"' in body
    assert 'data-suite-count="Smoke"' in body
    assert 'data-not-run="1"' in body
    assert 'data-suite-count="Regression"' in body
    assert 'data-blocked="1"' in body
    # Every status has a textual/icon cue, not colour alone.
    assert 'class="result-icon"' in body
    assert ">○<" in body  # not run
    assert ">⊘<" in body  # blocked


def test_d10_latest_result_option_and_filter_are_distinct_from_current(client, scenario):
    body = client.get(_url(scenario)).get_data(as_text=True)
    assert "Earlier build · not counted" not in body

    body = client.get(_url(scenario, show_latest="1")).get_data(as_text=True)
    assert "Earlier build · not counted" in body
    assert "failed" in body
    # The earlier failed alpha result does not enter current-build metrics.
    assert 'data-overall-count="failed" data-count="0"' in body
    assert 'data-overall-count="not-run" data-count="1"' in body

    body = client.get(_url(scenario, latest_result="failed")).get_data(as_text=True)
    assert "Alpha login" in body
    assert "Beta checkout" not in body

    body = client.get(_url(scenario, latest_result="blocked")).get_data(as_text=True)
    assert "Alpha login" not in body
    assert "Beta checkout" in body


def test_d10_platform_filter_selects_that_platforms_effective_result(client, scenario):
    chrome = client.get(_url(scenario)).get_data(as_text=True)
    firefox = client.get(_url(scenario, platform=scenario["firefox"])).get_data(as_text=True)
    assert 'data-case="EXV-TC-0002" data-effective="blocked"' in chrome
    assert 'data-case="EXV-TC-0002" data-effective="passed"' in firefox


def test_d10_suite_filter_includes_descendants_and_counters_rollup(client, app, scenario):
    with app.app_context():
        regression = db.session.get(TMSuite, scenario["regression_suite"])
        regression.parent_id = scenario["smoke_suite"]
        db.session.commit()

    body = client.get(_url(scenario, suite=scenario["smoke_suite"])).get_data(as_text=True)
    assert "Alpha login" in body
    assert "Beta checkout" in body
    smoke_start = body.index('data-suite-count="Smoke"')
    smoke_row = body[smoke_start:body.index(">", smoke_start)]
    assert 'data-not-run="1"' in smoke_row
    assert 'data-blocked="1"' in smoke_row


def test_d10_execution_list_print_html_and_csv_export(client, scenario):
    printed = client.get(_url(scenario, print="1"))
    assert printed.status_code == 200
    assert "text/html" in printed.content_type
    body = printed.get_data(as_text=True)
    assert "Execution list print" in body
    assert "Alpha login" in body
    assert "Beta checkout" in body
    assert "Record result" not in body
    assert 'data-overall-count="blocked" data-count="1"' in body
    html_format = client.get(_url(scenario, format="html"))
    assert "Execution list print" in html_format.get_data(as_text=True)

    exported = client.get(_url(scenario, format="csv"))
    assert exported.status_code == 200
    assert "text/csv" in exported.content_type
    assert "attachment" in exported.headers.get("Content-Disposition", "")
    csv_body = exported.get_data(as_text=True)
    assert "identifier,title,suite,current_result" in csv_body
    assert "EXV-TC-0001,Alpha login,Smoke,not run" in csv_body
    assert "EXV-TC-0002,Beta checkout,Regression,blocked" in csv_body

    # CSV export honours the same execution-view filters.
    filtered = client.get(_url(scenario, format="csv", keyword=scenario["keyword"]))
    filtered_body = filtered.get_data(as_text=True)
    assert "EXV-TC-0001" in filtered_body
    assert "EXV-TC-0002" not in filtered_body


def test_d10_single_case_last_result_print_html_and_csv(client, scenario):
    base = (f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
            f"/execute/{scenario['case_b']}/last-result"
            f"?build={scenario['build2']}&platform={scenario['chrome']}")
    html = client.get(base + "&format=html")
    assert html.status_code == 200
    body = html.get_data(as_text=True)
    assert "Last result" in body
    assert "Beta checkout" in body
    assert "blocked" in body
    assert "environment unavailable" in body
    assert "Rig One" in body
    assert "open checkout" in body
    assert "checkout opens" in body
    assert "checkout service unavailable" in body

    # "Last result" is the case's latest cross-build execution, so alpha
    # prints its b1 failure even though it is not run in the selected b2.
    alpha_html = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case_a']}/last-result"
        f"?build={scenario['build2']}&platform={scenario['chrome']}&format=html"
    ).get_data(as_text=True)
    assert "failed" in alpha_html
    assert "Result build" in alpha_html
    assert "b1" in alpha_html

    csv_resp = client.get(base + "&format=csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.content_type
    csv_body = csv_resp.get_data(as_text=True)
    assert "EXV-TC-0002" in csv_body
    assert "blocked" in csv_body
    assert "environment unavailable" in csv_body
    assert "Rig One" in csv_body


def test_d10_single_case_export_keeps_assigned_only_visibility(client, app, scenario):
    with app.app_context():
        project = db.session.get(TMProject, scenario["project"])
        project.opt_tester_assigned_only = True
        db.session.commit()
    login(client, "tester")
    alpha = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case_a']}/last-result"
        f"?build={scenario['build2']}&platform={scenario['chrome']}")
    beta = client.get(
        f"/tm/projects/{scenario['project']}/plans/{scenario['plan']}"
        f"/execute/{scenario['case_b']}/last-result"
        f"?build={scenario['build2']}&platform={scenario['chrome']}")
    assert alpha.status_code == 200
    assert beta.status_code == 404
