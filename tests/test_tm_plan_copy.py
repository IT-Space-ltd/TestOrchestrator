"""Delta D1 phase 3 — test-plan copy modes, background jobs and cancel."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import User
from testorchestrator.tm.assign_models import TMAssignment
from testorchestrator.tm.copy_jobs import process_copy_jobs, queue_copy_job
from testorchestrator.tm.copy_models import TMCopyRun
from testorchestrator.tm.copy_engine import (build_spec_copy_plan,
                                             execute_spec_copy)
from testorchestrator.tm.exec_models import TMExecution, TMResultStatus
from testorchestrator.tm.models import (
    TMBuild, TMBuildState, TMMainStatus, TMMilestone, TMPlan, TMPlanEntry,
    TMPlanPlatform, TMPlanStatus, TMPlatform, TMProject, TMProjectMember,
    TMProjectStatus, TMSuite, TMTestCase, TMTestCaseVersion,
    TMVisibility, tm_set_setting)
from testorchestrator.tm.plan_copy import (build_plan_copy_plan,
                                           default_plan_options,
                                           execute_plan_copy)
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


def _project(code, name):
    row = TMProject(code=code, name=name, owner="admin", created_by="admin",
                    status=TMProjectStatus.ACTIVE)
    db.session.add(row)
    db.session.flush()
    return row


def _case(project, title, suite=None, versions=2):
    case = TMTestCase(project_id=project.id, suite_id=suite.id if suite else None,
                      status=TMMainStatus.APPROVED, owner="author",
                      created_by="author", current_version=versions)
    case.identifier = project.next_identifier("TC")
    db.session.add(case)
    db.session.flush()
    rows = []
    for number in range(1, versions + 1):
        version = TMTestCaseVersion(
            case_id=case.id, version=number,
            title=f"{title} v{number}", summary=f"summary {number}",
            author="author", change_note=f"source v{number}")
        db.session.add(version)
        db.session.flush()
        rows.append(version)
    return case, rows


def _plan_scenario(with_second_case=False):
    source = _project("PCS", "Plan copy source")
    target = _project("PCT", "Plan copy target")
    suite = TMSuite(project_id=source.id, name="Checkout", order=1)
    db.session.add(suite)
    db.session.flush()
    case, versions = _case(source, "Checkout", suite=suite, versions=2)
    second = None
    second_versions = []
    if with_second_case:
        second, second_versions = _case(source, "Unmapped", suite=suite,
                                        versions=1)
    platform = TMPlatform(project_id=source.id, name="Linux/Firefox")
    db.session.add(platform)
    db.session.flush()
    plan = TMPlan(project_id=source.id, name="Release regression",
                  description="source plan", status=TMPlanStatus.ACTIVE,
                  planned_start="2026-01-01", planned_end="2026-01-31",
                  owner="admin", created_by="admin")
    plan.identifier = source.next_identifier("PLAN")
    db.session.add(plan)
    db.session.flush()
    db.session.add(TMPlanPlatform(plan_id=plan.id, platform_id=platform.id))
    entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                        pinned_version_id=versions[0].id, position=7,
                        urgency="high")
    db.session.add(entry)
    db.session.flush()
    entries = [entry]
    if second is not None:
        # Added only when the mode-c test needs an intentionally unmapped row.
        second_entry = TMPlanEntry(
            plan_id=plan.id, case_id=second.id,
            pinned_version_id=second_versions[0].id, position=8,
            urgency="medium")
        db.session.add(second_entry)
        db.session.flush()
        entries.append(second_entry)
    milestone = TMMilestone(plan_id=plan.id, name="RC", target_date="2026-01-10",
                            goal_basis="executed", goal_overall=100,
                            position=1, created_by="admin")
    build = TMBuild(plan_id=plan.id, name="build-1", description="candidate",
                    release_date="2026-01-05", state=TMBuildState.CLOSED,
                    created_by="admin")
    db.session.add_all([milestone, build])
    db.session.flush()
    db.session.add(TMExecution(
        plan_id=plan.id, case_id=case.id, build_id=build.id,
        case_version_id=versions[0].id, status=TMResultStatus.PASSED,
        executor="admin"))
    db.session.commit()
    return {
        "source": source, "target": target, "suite": suite, "case": case,
        "versions": versions, "second": second,
        "second_versions": second_versions, "platform": platform,
        "plan": plan, "entries": entries, "milestone": milestone,
        "build": build,
    }


def _options(scn, **overrides):
    values = default_plan_options(scn["target"].id)
    values.update({
        "content_mode": "with_cases", "case_placement": "recreate",
        "copy_builds": "1", "copy_assignments": "1",
        "milestone_date_shift": "10", "copy_execution_order": "1",
        "copy_urgency": "1",
    })
    values.update(overrides)
    return values


def _admin():
    return User.query.filter_by(username="admin").one()


def test_mode_b_copies_only_plan_cases_pins_source_version_and_never_results(app):
    with app.app_context():
        scn = _plan_scenario()
        admin = _admin()
        source_entry = scn["entries"][0]
        db.session.add(TMAssignment(
            entry_id=source_entry.id, build_id=scn["build"].id,
            platform_id=scn["platform"].id, user_id=admin.id,
            due_date="2026-01-08", assigned_by="admin"))
        db.session.commit()
        plan = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], _options(scn))
        assert plan["errors"] == []
        assert plan["case_plan"] is not None
        assert len(plan["case_plan"]["case_items"]) == 1
        run = execute_plan_copy(plan)
        assert run.status == "completed"

        copied_plan = TMPlan.query.filter_by(
            project_id=scn["target"].id).one()
        assert copied_plan.identifier != scn["plan"].identifier
        assert copied_plan.status == TMPlanStatus.DRAFT
        assert copied_plan.origin_project_code == "PCS"
        assert copied_plan.origin_identifier == scn["plan"].identifier
        assert len(copied_plan.entries) == 1
        copied_entry = copied_plan.entries[0]
        copied_case = db.session.get(TMTestCase, copied_entry.case_id)
        assert copied_case.project_id == scn["target"].id
        assert copied_case.identifier != scn["case"].identifier
        assert copied_case.origin_project_code == "PCS"
        assert copied_case.origin_identifier == scn["case"].identifier
        # Latest-only copying still copies the pinned source version, not the
        # newer latest version; the copied object itself starts at version 1.
        assert copied_case.origin_version == 1
        assert copied_case.current_version == 1
        assert copied_case.version_row().title == "Checkout v1"
        pinned = db.session.get(TMTestCaseVersion,
                                copied_entry.pinned_version_id)
        assert pinned.case_id == copied_case.id
        assert pinned.version == 1
        assert copied_entry.position == 7
        assert copied_entry.urgency == "high"

        copied_build = TMBuild.query.filter_by(plan_id=copied_plan.id).one()
        assert copied_build.name == "build-1"
        assert copied_build.state == TMBuildState.OPEN
        copied_milestone = TMMilestone.query.filter_by(
            plan_id=copied_plan.id).one()
        assert copied_milestone.target_date == "2026-01-20"
        copied_platform = TMPlatform.query.filter_by(
            project_id=scn["target"].id, name="Linux/Firefox").one()
        assert copied_platform in copied_plan.platforms
        assert TMAssignment.query.filter_by(entry_id=copied_entry.id).count() == 1
        # CPY-84: executions/results are source-only history and are never copied.
        assert TMExecution.query.filter_by(plan_id=copied_plan.id).count() == 0
        assert TMExecution.query.filter_by(plan_id=scn["plan"].id).count() == 1
        assert run.counts()["plan_entry"]["copied"] == 1
        assert run.counts()["build"]["copied"] == 1


def test_mode_c_reuses_earlier_case_copies_and_reports_unmapped_entries(app):
    with app.app_context():
        scn = _plan_scenario(with_second_case=False)
        admin = _admin()
        first = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], _options(scn))
        assert first["errors"] == []
        execute_plan_copy(first)
        copied_case = TMTestCase.query.filter_by(
            project_id=scn["target"].id).one()
        target_cases_after_first = TMTestCase.query.filter_by(
            project_id=scn["target"].id).count()

        # Add a second source-plan entry after the first copy. It has no
        # earlier target copy and therefore must be dropped and listed in c.
        second, second_versions = _case(scn["source"], "Unmapped",
                                        suite=scn["suite"], versions=1)
        db.session.add(TMPlanEntry(
            plan_id=scn["plan"].id, case_id=second.id,
            pinned_version_id=second_versions[0].id, position=8,
            urgency="medium"))
        db.session.commit()

        values = _options(scn, content_mode="mapped_existing",
                          already_copied="copy_again", copy_builds="0",
                          copy_assignments="0")
        preview = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], values)
        assert preview["errors"] == []
        outcomes = {item["source_identifier"]: item for item in preview["entry_items"]}
        mapped = outcomes[scn["case"].identifier]
        unmapped = outcomes[second.identifier]
        assert mapped["outcome"] == "copied"
        assert mapped["target_case_id"] == copied_case.id
        assert "origin reference" in mapped["note"]
        assert unmapped["outcome"] == "dropped"
        assert "unmapped entry" in unmapped["note"]
        run = execute_plan_copy(preview)
        assert run.status == "completed"

        copied_plans = TMPlan.query.filter_by(
            project_id=scn["target"].id).order_by(TMPlan.created_at).all()
        assert len(copied_plans) == 2
        second_copy = copied_plans[-1]
        assert len(second_copy.entries) == 1
        assert second_copy.entries[0].case_id == copied_case.id
        assert TMTestCase.query.filter_by(
            project_id=scn["target"].id).count() == target_cases_after_first
        dropped = [row for row in run.items
                   if row.object_type == "plan_entry" and row.outcome == "dropped"]
        assert len(dropped) == 1
        assert second.identifier in dropped[0].source_identifier


def test_plan_copy_wizard_mode_a_preview_is_dry_run_and_creates_empty_plan(
        client, app):
    login(client, "admin")
    with app.app_context():
        scn = _plan_scenario()
        ids = {"source": scn["source"].id, "target": scn["target"].id,
               "plan": scn["plan"].id}
    values = default_plan_options(ids["target"])
    values.update({
        "step": "preview", "plan_id": ids["plan"],
        "content_mode": "plan_only", "copy_builds": "0",
        "copy_assignments": "0", "milestone_date_shift": "5",
    })
    select_page = client.get(
        f"/tm/projects/{ids['source']}/copy/plans",
        query_string={"plan_id": ids["plan"]})
    assert select_page.status_code == 200
    assert "Source plan selection" in select_page.get_data(as_text=True)
    settings_page = client.get("/tm/settings/copy")
    assert settings_page.status_code == 200
    assert "Background threshold" in settings_page.get_data(as_text=True)
    preview = client.post(f"/tm/projects/{ids['source']}/copy/plans", data=values)
    assert preview.status_code == 200
    page = preview.get_data(as_text=True)
    assert "Mandatory dry run" in page
    assert "plan_only" in page
    with app.app_context():
        assert TMPlan.query.count() == 1
        assert TMCopyRun.query.count() == 0
    values["step"] = "confirm"
    confirm = client.post(f"/tm/projects/{ids['source']}/copy/plans",
                          data=values, follow_redirects=False)
    assert confirm.status_code == 302, confirm.get_data(as_text=True)
    with app.app_context():
        copied = TMPlan.query.filter_by(project_id=ids["target"]).one()
        assert copied.status == TMPlanStatus.DRAFT
        assert copied.entries == []
        assert copied.origin_identifier is not None
        assert TMMilestone.query.filter_by(plan_id=copied.id).one().target_date == "2026-01-15"
        assert TMBuild.query.filter_by(plan_id=copied.id).count() == 0
        run = TMCopyRun.query.one()
        assert run.content_mode == "plan_only"
        assert run.status == "completed"


def test_background_threshold_queues_plan_copy_and_worker_completes_it(app):
    with app.app_context():
        scn = _plan_scenario()
        tm_set_setting("copy.background_threshold", "1")
        db.session.commit()
        admin = _admin()
        plan = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], _options(scn))
        assert plan["object_count"] > 1
        run = queue_copy_job("plan", plan, {"plan_id": scn["plan"].id})
        assert run.status == "queued"
        assert run.progress_total == sum(row["total"] for row in plan["counts"].values())
        assert process_copy_jobs() == 1
        db.session.refresh(run)
        assert run.status == "completed"
        assert run.progress_message == "completed"
        assert run.progress_done == run.progress_total
        assert TMPlan.query.filter_by(project_id=scn["target"].id).count() == 1
        assert run.counts()["plan"]["copied"] == 1


def test_cancelled_background_copy_rolls_back_without_partial_objects(app):
    with app.app_context():
        scn = _plan_scenario()
        admin = _admin()
        plan = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], _options(scn))
        run = queue_copy_job("plan", plan, {"plan_id": scn["plan"].id})
        execute_plan_copy(plan, existing_run=run,
                          cancel_checker=lambda: True)
        persisted = db.session.get(TMCopyRun, run.id)
        assert persisted.status == "cancelled"
        assert persisted.cancel_requested is True
        assert "no partial result" in persisted.progress_message
        # The atomic transaction rolled back every plan/case/suite/build row;
        # only the source project objects remain.
        assert TMPlan.query.filter_by(project_id=scn["target"].id).count() == 0
        assert TMTestCase.query.filter_by(project_id=scn["target"].id).count() == 0
        assert TMSuite.query.filter_by(project_id=scn["target"].id).count() == 0


def test_full_history_keeps_version_numbers_and_pins_the_same_source_version(app):
    with app.app_context():
        scn = _plan_scenario()
        admin = _admin()
        values = _options(scn, version_mode="full", copy_builds="0",
                          copy_assignments="0")
        plan = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], values)
        assert plan["errors"] == []
        execute_plan_copy(plan)
        copied_plan = TMPlan.query.filter_by(project_id=scn["target"].id).one()
        copied_entry = copied_plan.entries[0]
        copied_case = db.session.get(TMTestCase, copied_entry.case_id)
        assert copied_case.current_version == 2
        assert sorted(row.version for row in copied_case.versions) == [1, 2]
        pinned = db.session.get(TMTestCaseVersion,
                                copied_entry.pinned_version_id)
        assert pinned.version == 1
        assert pinned.title == "Checkout v1"


def test_mode_b_flat_placement_uses_only_the_chosen_target_suite(app):
    with app.app_context():
        scn = _plan_scenario()
        admin = _admin()
        target_suite = TMSuite(project_id=scn["target"].id,
                               name="Copied cases", order=1)
        db.session.add(target_suite)
        db.session.commit()
        values = _options(scn, case_placement="flat",
                          target_suite_id=target_suite.id,
                          copy_builds="0", copy_assignments="0")
        plan = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], values)
        assert plan["errors"] == []
        execute_plan_copy(plan)
        copied_plan = TMPlan.query.filter_by(project_id=scn["target"].id).one()
        copied_case = db.session.get(TMTestCase,
                                     copied_plan.entries[0].case_id)
        assert copied_case.suite_id == target_suite.id
        # Only the pinned plan case is copied. The source suite is not copied
        # when flat placement is chosen.
        assert TMSuite.query.filter_by(project_id=scn["target"].id).count() == 1
        assert TMTestCase.query.filter_by(project_id=scn["target"].id).count() == 1


def test_obsolete_plan_cases_are_flagged_and_can_be_excluded(app):
    with app.app_context():
        scn = _plan_scenario()
        scn["case"].status = TMMainStatus.OBSOLETE
        db.session.commit()
        admin = _admin()
        preview = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], _options(scn))
        assert preview["errors"] == []
        assert len(preview["obsolete_items"]) == 1
        assert preview["entry_items"][0]["outcome"] == "copied"
        assert "obsolete" in preview["entry_items"][0]["note"]

        excluded = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"],
            _options(scn, exclude_obsolete="1"))
        assert excluded["errors"] == []
        assert excluded["entry_items"][0]["outcome"] == "skipped"
        assert "excluded" in excluded["entry_items"][0]["note"]


def test_superseded_pinned_versions_are_flagged_and_can_be_excluded(app):
    with app.app_context():
        scn = _plan_scenario()  # the plan pins v1 while the case is current at v2
        admin = _admin()
        assert scn["case"].status == TMMainStatus.APPROVED
        preview = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], _options(scn))
        assert preview["errors"] == []
        assert len(preview["obsolete_items"]) == 1
        entry = preview["entry_items"][0]
        assert entry["outcome"] == "copied"
        assert "pinned version 1 is superseded by current version 2" in entry["note"]

        excluded = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"],
            _options(scn, exclude_obsolete="1"))
        assert excluded["errors"] == []
        assert excluded["entry_items"][0]["outcome"] == "skipped"
        assert "superseded" in excluded["entry_items"][0]["note"]
        assert "excluded" in excluded["entry_items"][0]["note"]


def test_queued_copy_cancel_route_leaves_no_partial_result(client, app):
    login(client, "admin")
    with app.app_context():
        scn = _plan_scenario()
        admin = _admin()
        plan = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], _options(scn))
        run = queue_copy_job("plan", plan, {"plan_id": scn["plan"].id})
        ids = {"source": scn["source"].id, "target": scn["target"].id,
               "run": run.id}
    response = client.post(
        f"/tm/projects/{ids['source']}/copy-runs/{ids['run']}/cancel",
        follow_redirects=False)
    assert response.status_code == 302
    with app.app_context():
        run = db.session.get(TMCopyRun, ids["run"])
        assert run.status == "cancelled"
        assert run.cancel_requested is True
        assert process_copy_jobs() == 0
        assert TMPlan.query.filter_by(project_id=ids["target"]).count() == 0
        assert TMTestCase.query.filter_by(project_id=ids["target"]).count() == 0
    report = client.get(f"/tm/projects/{ids['source']}/copy-runs/{ids['run']}")
    assert report.status_code == 200
    assert "cancelled" in report.get_data(as_text=True)



def test_source_project_manager_cannot_cancel_copy_without_target_rights(client, app):
    login(client, "admin")
    with app.app_context():
        scn = _plan_scenario()
        admin = _admin()
        plan = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], _options(scn))
        run = queue_copy_job("plan", plan, {"plan_id": scn["plan"].id})
        # Internal target visibility gets the manager as far as the cancel
        # authorization check; membership/visibility alone must not confer it.
        scn["target"].visibility = TMVisibility.INTERNAL
        manager = User.query.filter_by(username="test_manager").one()
        db.session.add(TMProjectMember(
            project_id=scn["source"].id, user_id=manager.id,
            project_role="test_manager", added_by="admin"))
        db.session.commit()
        ids = {"source": scn["source"].id, "target": scn["target"].id,
               "run": run.id}
    login(client, "test_manager")
    response = client.post(
        f"/tm/projects/{ids['source']}/copy-runs/{ids['run']}/cancel")
    assert response.status_code == 403
    with app.app_context():
        run = db.session.get(TMCopyRun, ids["run"])
        assert run.status == "queued"
        assert run.cancel_requested is False


def test_copy_history_and_reports_require_delta_matrix_role(client, app):
    login(client, "admin")
    with app.app_context():
        scn = _plan_scenario()
        admin = _admin()
        plan = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], _options(scn))
        run = queue_copy_job("plan", plan, {"plan_id": scn["plan"].id})
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=scn["source"].id, user_id=tester.id,
            project_role="tester", added_by="admin"))
        db.session.commit()
        ids = {"source": scn["source"].id, "run": run.id}
    login(client, "tester")
    assert client.get(f"/tm/projects/{ids['source']}/copy-runs").status_code == 403
    assert client.get(
        f"/tm/projects/{ids['source']}/copy-runs/{ids['run']}").status_code == 403
    assert client.get(
        f"/tm/projects/{ids['source']}/copy-runs/{ids['run']}.csv").status_code == 403
    plans_page = client.get(f"/tm/projects/{ids['source']}/plans")
    assert plans_page.status_code == 200
    assert "Copy reports" not in plans_page.get_data(as_text=True)


def test_specification_copy_above_threshold_is_queued_and_rebuilt_by_worker(app):
    with app.app_context():
        source = _project("SBJ", "Spec background source")
        target = _project("TBJ", "Spec background target")
        suite = TMSuite(project_id=source.id, name="Jobs", order=1)
        db.session.add(suite)
        db.session.flush()
        case, _versions = _case(source, "Background", suite=suite, versions=1)
        tm_set_setting("copy.background_threshold", "1")
        db.session.commit()
        admin = _admin()
        raw = {"target_project_id": target.id, "target_suite_id": "",
               "include_cases": "1", "keep_origin": "1",
               "version_mode": "latest", "status_mode": "reset",
               "copy_attachments": "0", "already_copied": "reuse",
               "name_conflict": "suffix", "invalid_policy": "atomic"}
        plan = build_spec_copy_plan(admin, source, target, [], [case.id], raw)
        assert plan["errors"] == []
        run = queue_copy_job("specification", plan, {"case_ids": [case.id],
                                                     "suite_ids": []})
        assert run.status == "queued"
        assert process_copy_jobs() == 1
        db.session.refresh(run)
        assert run.status == "completed"
        copied = TMTestCase.query.filter_by(project_id=target.id).one()
        assert copied.origin_identifier == case.identifier
        assert copied.status == TMMainStatus.DRAFT


def test_plan_wizard_above_threshold_queues_visible_background_job(client, app):
    login(client, "admin")
    with app.app_context():
        scn = _plan_scenario()
        tm_set_setting("copy.background_threshold", "1")
        db.session.commit()
        ids = {"source": scn["source"].id, "target": scn["target"].id,
               "plan": scn["plan"].id}
    values = default_plan_options(ids["target"])
    values.update({
        "plan_id": ids["plan"], "content_mode": "plan_only",
        "copy_builds": "0", "copy_assignments": "0",
    })
    values["step"] = "preview"
    preview = client.post(f"/tm/projects/{ids['source']}/copy/plans",
                          data=values)
    assert preview.status_code == 200
    values["step"] = "confirm"
    confirm = client.post(f"/tm/projects/{ids['source']}/copy/plans",
                          data=values, follow_redirects=False)
    assert confirm.status_code == 302
    with app.app_context():
        run = TMCopyRun.query.one()
        assert run.status == "queued"
        assert run.progress_total > 1
        assert "queued" in run.progress_message
        assert TMPlan.query.filter_by(project_id=ids["target"]).count() == 0
        run_id = run.id
    report = client.get(f"/tm/projects/{ids['source']}/copy-runs/{run_id}")
    assert report.status_code == 200
    page = report.get_data(as_text=True)
    assert "queued" in page
    assert "work items" in page
    history = client.get(f"/tm/projects/{ids['source']}/copy-runs")
    assert "Copy history and reports" in history.get_data(as_text=True)
    with app.app_context():
        assert process_copy_jobs() == 1
        run = db.session.get(TMCopyRun, run_id)
        assert run.status == "completed"
        assert TMPlan.query.filter_by(project_id=ids["target"]).count() == 1


def test_mode_b_reused_case_that_cannot_satisfy_pin_is_dropped_in_preview(app):
    with app.app_context():
        scn = _plan_scenario()
        admin = _admin()
        raw = {"target_project_id": scn["target"].id, "target_suite_id": "",
               "include_cases": "1", "keep_origin": "1",
               "version_mode": "latest", "status_mode": "reset",
               "copy_attachments": "0", "already_copied": "reuse",
               "name_conflict": "suffix", "invalid_policy": "atomic"}
        first = build_spec_copy_plan(
            admin, scn["source"], scn["target"], [], [scn["case"].id], raw)
        assert first["errors"] == []
        execute_spec_copy(first)

        preview = build_plan_copy_plan(
            admin, scn["source"], scn["target"], scn["plan"], _options(scn))
        assert preview["errors"] == []
        assert preview["case_plan"]["case_items"][0]["outcome"] == "reused"
        assert preview["entry_items"][0]["outcome"] == "dropped"
        assert "cannot satisfy the pinned version" in preview["entry_items"][0]["note"]
        run = execute_plan_copy(preview)
        copied_plan = TMPlan.query.filter_by(project_id=scn["target"].id).one()
        assert copied_plan.entries == []
        assert TMTestCase.query.filter_by(project_id=scn["target"].id).count() == 1
        assert any(row.object_type == "plan_entry" and row.outcome == "dropped"
                   for row in run.items)


def test_plan_copy_drops_and_reports_priority_data_when_target_prioritization_off(app):
    """OPT-04/PRI-05: urgency and priority-class milestone goals do not cross
    into a target project whose prioritization option is off."""
    with app.app_context():
        scn = _plan_scenario()
        scn["target"].opt_prioritization = False
        scn["milestone"].goal_overall = None
        scn["milestone"].goal_high = 100
        scn["milestone"].goal_medium = 80
        scn["milestone"].goal_low = 60
        db.session.commit()
        preview = build_plan_copy_plan(
            _admin(), scn["source"], scn["target"], scn["plan"], _options(scn))
        assert preview["errors"] == []
        entry_note = preview["entry_items"][0]["note"]
        milestone_note = preview["milestone_items"][0]["note"]
        assert "prioritization is disabled" in entry_note
        assert "priority-class goals" in milestone_note

        run = execute_plan_copy(preview)
        copied_plan = TMPlan.query.filter_by(project_id=scn["target"].id).one()
        copied_entry = copied_plan.entries[0]
        assert copied_entry.urgency == ""
        copied_milestone = TMMilestone.query.filter_by(plan_id=copied_plan.id).one()
        assert copied_milestone.goal_overall is None
        assert copied_milestone.goal_high is None
        assert copied_milestone.goal_medium is None
        assert copied_milestone.goal_low is None
        entry_report = [row for row in run.items
                        if row.object_type == "plan_entry"][0]
        milestone_report = [row for row in run.items
                            if row.object_type == "milestone"][0]
        assert "prioritization is disabled" in entry_report.note
        assert "priority-class goals" in milestone_report.note
