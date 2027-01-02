"""Behavioral coverage for durable copy jobs, run payloads and progress sidecars."""

import json
from datetime import timedelta

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLog
from testorchestrator.models import User
from testorchestrator.tm import copy_jobs, copy_progress
from testorchestrator.tm.copy_engine import (
    CopyExecutionError, CopyValidationError, build_spec_copy_plan)
from testorchestrator.tm.copy_models import TMCopyRun
from testorchestrator.tm.models import (
    TMMainStatus, TMPlan, TMProject, TMProjectStatus, TMSuite, TMTestCase,
    TMTestCaseVersion, TMVisibility, tm_set_setting, utcnow)


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _project(code, name, visibility=TMVisibility.PRIVATE):
    row = TMProject(code=code, name=name, owner="admin", created_by="admin",
                    status=TMProjectStatus.ACTIVE, visibility=visibility)
    db.session.add(row)
    db.session.flush()
    return row


def _case(project, title="Queued copy case", suite=None):
    case = TMTestCase(project_id=project.id,
                      suite_id=suite.id if suite else None,
                      status=TMMainStatus.APPROVED, owner="author",
                      created_by="author", current_version=1)
    case.identifier = project.next_identifier("TC")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(
        case_id=case.id, version=1, title=title, summary="summary",
        preconditions="preconditions", postconditions="postconditions",
        author="author", change_note="created")
    db.session.add(version)
    db.session.flush()
    return case, version


def _copy_options(target, **overrides):
    values = {
        "target_project_id": target.id,
        "target_suite_id": "",
        "include_cases": "1",
        "keep_origin": "1",
        "version_mode": "latest",
        "status_mode": "reset",
        "copy_attachments": "0",
        "already_copied": "reuse",
        "name_conflict": "suffix",
        "invalid_policy": "atomic",
    }
    values.update(overrides)
    return values


def _admin():
    return User.query.filter_by(username="admin").one()


def _manager():
    return User.query.filter_by(username="test_manager").one()


def _job_plan(user, source, target, **overrides):
    values = {
        "user": user,
        "source_project": source,
        "target_project": target,
        "options": {"name_conflict": "suffix", "copy_attachments": "0"},
        "counts": {"case": {"copied": 2, "reused": 0, "skipped": 0,
                            "dropped": 0, "total": 2}},
        "content_mode": "specification",
        "errors": [],
    }
    values.update(overrides)
    return values


def _queued_run(source, target, payload=None, **overrides):
    values = {
        "source_project_id": source.id,
        "target_project_id": target.id,
        "content_mode": "specification",
        "status": "queued",
        "created_by": "admin",
        "payload_json": json.dumps(payload or {}, sort_keys=True),
    }
    values.update(overrides)
    row = TMCopyRun(**values)
    db.session.add(row)
    db.session.commit()
    return row


def _operational_copy_messages():
    return [row.message for row in OperationalLog.query.filter_by(
        component="tm.copy").all()]


def test_copy_job_sizing_thresholds_and_background_decision(app):
    with app.app_context():
        assert copy_jobs.copy_operation_size({"object_count": "7"}) == 7
        counts = {"case": {"total": "3"}, "suite": {"total": 2},
                  "empty": {"total": None}}
        assert copy_jobs.copy_operation_size({"counts": counts}) == 5
        assert copy_jobs.copy_operation_size({"counts": {}}) == 1
        assert copy_jobs.copy_progress_total({"counts": counts}) == 5
        empty_counts = {"counts": {"case": {"total": 0}}, "object_count": 4}
        assert copy_jobs.copy_progress_total(empty_counts) == 4

        tm_set_setting("copy.background_threshold", "2")
        assert copy_jobs.copy_background_threshold() == 2
        tm_set_setting("copy.background_threshold", "0")
        assert copy_jobs.copy_background_threshold() == 1
        tm_set_setting("copy.background_threshold", "not-a-number")
        assert copy_jobs.copy_background_threshold() == 200
        tm_set_setting("copy.background_threshold", "")
        assert copy_jobs.copy_background_threshold() == 200

        tm_set_setting("copy.background_threshold", "1")
        plan = {"counts": {"case": {"total": 2}}}
        assert copy_jobs.should_run_background(plan) is True
        tm_set_setting("copy.background_threshold", "2")
        assert copy_jobs.should_run_background(plan) is False


def test_copy_run_json_accessors_round_trip_and_refuse_malformed_values():
    row = TMCopyRun(
        source_project_id="source", target_project_id="target",
        counts_json='{"case": {"total": 2}}',
        options_json='{"copy_attachments": "0"}',
        payload_json='{"kind": "specification"}')
    assert row.counts() == {"case": {"total": 2}}
    assert row.options() == {"copy_attachments": "0"}
    assert row.payload() == {"kind": "specification"}

    row.counts_json = "not-json"
    row.options_json = ["not", "a", "json", "string"]
    row.payload_json = "{broken"
    assert row.counts() == {}
    assert row.options() == {}
    assert row.payload() == {}

    row.counts_json = None
    row.options_json = ""
    row.payload_json = None
    assert row.counts() == {}
    assert row.options() == {}
    assert row.payload() == {}


def test_queue_copy_job_persists_confirmed_payload_and_commit_false_is_transactional(app):
    with app.app_context():
        source = _project("QSRC", "Queue source")
        target = _project("QTGT", "Queue target")
        admin = _admin()
        plan = _job_plan(admin, source, target, object_count=9)
        selection = {"case_ids": ["case-1"], "suite_ids": []}

        run = copy_jobs.queue_copy_job("specification", plan, selection)
        persisted = db.session.get(TMCopyRun, run.id)
        assert persisted is not None
        assert persisted.status == "queued"
        assert persisted.content_mode == "specification"
        assert persisted.created_by == "admin"
        assert persisted.created_by_id == admin.id
        assert persisted.progress_total == 2
        assert persisted.progress_done == 0
        assert persisted.progress_message == "queued for the background worker"
        assert persisted.counts() == plan["counts"]
        assert persisted.options() == plan["options"]
        assert persisted.payload() == {
            "kind": "specification",
            "user_id": admin.id,
            "source_project_id": source.id,
            "target_project_id": target.id,
            "selection": selection,
            "options": plan["options"],
        }

        fallback = _job_plan(admin, source, target)
        fallback.pop("content_mode")
        uncommitted = copy_jobs.queue_copy_job(
            "requirements", fallback, {"requirement_ids": ["req-1"]},
            commit=False)
        assert uncommitted in db.session.new
        db.session.rollback()
        assert uncommitted not in db.session
        assert TMCopyRun.query.filter_by(content_mode="requirements").count() == 0


def test_cancellation_marker_file_and_database_fallbacks(app):
    with app.app_context():
        source = _project("CNCS", "Cancel source")
        target = _project("CNCT", "Cancel target")
        run = _queued_run(source, target, cancel_requested=False)
        run_id = run.id

        assert copy_jobs.cancellation_requested(run_id) is False
        copy_jobs.write_cancellation_marker(run_id)
        assert copy_jobs.cancellation_marker_path(run_id).read_text() == "cancelled\n"
        assert copy_jobs.cancellation_requested(run_id) is True
        copy_jobs.clear_cancellation_marker(run_id)
        assert copy_jobs.cancellation_marker_path(run_id).exists() is False
        assert copy_jobs.cancellation_requested(run_id) is False
        copy_jobs.clear_cancellation_marker(run_id)

        run.cancel_requested = True
        db.session.commit()
        assert copy_jobs.cancellation_requested(run_id) is True
        assert copy_jobs.cancellation_requested("missing-run") is False


def test_cancellation_probe_tolerates_marker_and_database_errors(app, monkeypatch):
    with app.app_context():
        source = _project("CERS", "Cancel error source")
        target = _project("CERT", "Cancel error target")
        run = _queued_run(source, target, cancel_requested=True)

        class BrokenMarker:
            def is_file(self):
                raise OSError("instance filesystem unavailable")

        monkeypatch.setattr(copy_jobs, "cancellation_marker_path",
                            lambda _run_id: BrokenMarker())
        assert copy_jobs.cancellation_requested(run.id) is True

        class QuietMarker:
            def is_file(self):
                return False

        monkeypatch.setattr(copy_jobs, "cancellation_marker_path",
                            lambda _run_id: QuietMarker())

        def broken_get(*_args, **_kwargs):
            raise RuntimeError("database probe unavailable")

        with monkeypatch.context() as session_patch:
            session_patch.setattr(copy_jobs.db.session, "get", broken_get)
            assert copy_jobs.cancellation_requested(run.id) is False


def test_copy_progress_sidecar_round_trip_clamps_and_clears(app):
    with app.app_context():
        run_id = "progress-run"
        copy_progress.write_copy_progress(run_id, "3", "7", "copying cases")
        path = copy_progress.copy_progress_path(run_id)
        assert path.parent.name == "tm-copy-progress"
        assert copy_progress.read_copy_progress(run_id) == {
            "done": 3, "total": 7, "message": "copying cases"}

        path.write_text(json.dumps(
            {"done": -4, "total": -8, "message": None}, sort_keys=True))
        assert copy_progress.read_copy_progress(run_id) == {
            "done": 0, "total": 0, "message": ""}

        copy_progress.clear_copy_progress(run_id)
        assert path.exists() is False
        assert copy_progress.read_copy_progress(run_id) is None
        copy_progress.clear_copy_progress(run_id)


def test_copy_progress_sidecar_malformed_and_unwritable_files_fail_closed(
        app, monkeypatch):
    with app.app_context():
        run_id = "broken-progress"
        copy_progress.write_copy_progress(run_id, 1, 2)
        path = copy_progress.copy_progress_path(run_id)
        path.write_text("{not-json")
        assert copy_progress.read_copy_progress(run_id) is None

        def broken_path(_run_id):
            raise RuntimeError("progress filesystem unavailable")

        monkeypatch.setattr(copy_progress, "copy_progress_path", broken_path)
        copy_progress.write_copy_progress(run_id, 2, 2)
        assert copy_progress.read_copy_progress(run_id) is None
        copy_progress.clear_copy_progress(run_id)


def test_rebuild_dispatchers_validate_rights_and_pass_exact_selections(
        app, monkeypatch):
    with app.app_context():
        source = _project("RBS", "Rebuild source")
        target = _project("RBT", "Rebuild target")
        admin = _admin()
        calls = []

        def spec_builder(user, src, dst, suite_ids, case_ids, options):
            calls.append(("spec", user, src, dst, suite_ids, case_ids, options))
            return {"kind": "specification"}

        def requirement_builder(user, src, dst, specification_ids, group_ids,
                                requirement_ids, options):
            calls.append(("requirements", user, src, dst, specification_ids,
                          group_ids, requirement_ids, options))
            return {"kind": "requirements"}

        def plan_builder(user, src, dst, source_plan, options):
            calls.append(("plan", user, src, dst, source_plan, options))
            return {"kind": "plan"}

        monkeypatch.setattr(copy_jobs, "build_spec_copy_plan", spec_builder)
        monkeypatch.setattr(copy_jobs, "build_requirement_copy_plan",
                            requirement_builder)
        monkeypatch.setattr(copy_jobs, "build_plan_copy_plan", plan_builder)

        options = {"name_conflict": "suffix"}
        spec_plan = copy_jobs._rebuild_specification_plan(
            admin, source, target, {"case_ids": ["case-1"]}, options)
        assert spec_plan == {"kind": "specification"}
        assert calls[-1] == ("spec", admin, source, target, [], ["case-1"],
                             options)

        requirement_plan = copy_jobs._rebuild_requirements_plan(
            admin, source, target,
            {"specification_ids": ["spec-1"], "group_ids": ["group-1"],
             "requirement_ids": ["req-1"]}, options)
        assert requirement_plan == {"kind": "requirements"}
        assert calls[-1] == ("requirements", admin, source, target,
                             ["spec-1"], ["group-1"], ["req-1"], options)

        source_plan = TMPlan(project_id=source.id, identifier="RBS-PLAN-0001",
                             name="Release", owner="admin", created_by="admin")
        db.session.add(source_plan)
        db.session.commit()
        plan_copy = copy_jobs._rebuild_test_plan_copy(
            admin, source, target, {"plan_id": source_plan.id}, options)
        assert plan_copy == {"kind": "plan"}
        assert calls[-1] == ("plan", admin, source, target, source_plan,
                             options)

        target.visibility = TMVisibility.INTERNAL
        db.session.commit()
        manager = _manager()
        with pytest.raises(CopyValidationError,
                           match=copy_jobs.COPY_CREATE_RIGHTS_LOST_MESSAGE):
            copy_jobs._rebuild_specification_plan(
                manager, source, target, {}, options)


def test_rebuild_test_plan_copy_refuses_missing_or_foreign_source_plan(
        app, monkeypatch):
    with app.app_context():
        source = _project("PLS", "Plan source")
        other_source = _project("PLO", "Other source")
        target = _project("PLT", "Plan target")
        admin = _admin()
        monkeypatch.setattr(copy_jobs, "build_plan_copy_plan",
                            lambda *_args: {"unexpected": True})

        with pytest.raises(CopyValidationError,
                           match="source plan no longer exists"):
            copy_jobs._rebuild_test_plan_copy(
                admin, source, target, {"plan_id": "missing"}, {})

        foreign = TMPlan(project_id=other_source.id,
                         identifier="PLO-PLAN-0001", name="Foreign",
                         owner="admin", created_by="admin")
        db.session.add(foreign)
        db.session.commit()
        with pytest.raises(CopyValidationError,
                           match="source plan no longer exists"):
            copy_jobs._rebuild_test_plan_copy(
                admin, source, target, {"plan_id": foreign.id}, {})


def test_rebuild_plan_refuses_lost_identity_access_and_unknown_kind(app):
    with app.app_context():
        source = _project("IDS", "Identity source")
        target = _project("IDT", "Identity target")
        admin = _admin()
        base = {
            "kind": "specification",
            "user_id": admin.id,
            "source_project_id": source.id,
            "target_project_id": target.id,
        }

        with pytest.raises(CopyValidationError,
                           match="copy user or project no longer exists"):
            copy_jobs._rebuild_plan({})
        missing_user = dict(base, user_id=999999)
        with pytest.raises(CopyValidationError,
                           match="copy user or project no longer exists"):
            copy_jobs._rebuild_plan(missing_user)
        missing_source = dict(base, source_project_id="missing")
        with pytest.raises(CopyValidationError,
                           match="copy user or project no longer exists"):
            copy_jobs._rebuild_plan(missing_source)
        missing_target = dict(base, target_project_id="missing")
        with pytest.raises(CopyValidationError,
                           match="copy user or project no longer exists"):
            copy_jobs._rebuild_plan(missing_target)

        manager = _manager()
        no_source_access = dict(base, user_id=manager.id)
        with pytest.raises(CopyValidationError,
                           match="copying user no longer has source read access"):
            copy_jobs._rebuild_plan(no_source_access)

        unknown = dict(base, kind="unexpected")
        with pytest.raises(CopyValidationError, match="unknown copy job kind"):
            copy_jobs._rebuild_plan(unknown)


def test_rebuild_plan_dispatches_supported_kinds_with_default_payload_parts(
        app, monkeypatch):
    with app.app_context():
        source = _project("DPS", "Dispatch source")
        target = _project("DPT", "Dispatch target")
        admin = _admin()
        calls = []

        def rebuild(kind):
            def inner(user, src, dst, selection, options):
                calls.append((kind, user, src, dst, selection, options))
                return {"kind": kind}
            return inner

        monkeypatch.setattr(copy_jobs, "_rebuild_specification_plan",
                            rebuild("specification"))
        monkeypatch.setattr(copy_jobs, "_rebuild_requirements_plan",
                            rebuild("requirements"))
        monkeypatch.setattr(copy_jobs, "_rebuild_test_plan_copy",
                            rebuild("plan"))

        for kind in ("specification", "requirements", "plan"):
            result_kind, plan = copy_jobs._rebuild_plan({
                "kind": kind,
                "user_id": admin.id,
                "source_project_id": source.id,
                "target_project_id": target.id,
                "selection": None,
                "options": None,
            })
            assert result_kind == kind
            assert plan == {"kind": kind}
            assert calls[-1] == (kind, admin, source, target, {}, {})


def test_execute_rebuilt_dispatches_kind_and_live_cancellation_checker(
        app, monkeypatch):
    with app.app_context():
        source = _project("EXS", "Execute source")
        target = _project("EXT", "Execute target")
        run = _queued_run(source, target)
        calls = []

        def executor(kind):
            def inner(plan, existing_run=None, cancel_checker=None):
                calls.append((kind, plan, existing_run, cancel_checker()))
                return {"finished": kind}
            return inner

        monkeypatch.setattr(copy_jobs, "execute_spec_copy",
                            executor("specification"))
        monkeypatch.setattr(copy_jobs, "execute_requirement_copy",
                            executor("requirements"))
        monkeypatch.setattr(copy_jobs, "execute_plan_copy", executor("plan"))
        monkeypatch.setattr(copy_jobs, "cancellation_requested",
                            lambda run_id: run_id == run.id)

        for kind in ("specification", "requirements", "plan"):
            plan = {"kind": kind}
            assert copy_jobs._execute_rebuilt(kind, plan, run) == {
                "finished": kind}
            assert calls[-1] == (kind, plan, run, True)


def test_process_copy_jobs_rebuilds_and_executes_real_specification_copy(app):
    with app.app_context():
        source = _project("WKS", "Worker source")
        target = _project("WKT", "Worker target")
        suite = TMSuite(project_id=source.id, name="Worker suite", order=1)
        db.session.add(suite)
        db.session.flush()
        case, _version = _case(source, suite=suite)
        db.session.commit()
        admin = _admin()
        plan = build_spec_copy_plan(
            admin, source, target, [], [case.id], _copy_options(target))
        assert plan["errors"] == []
        run = copy_jobs.queue_copy_job(
            "specification", plan,
            {"case_ids": [case.id], "suite_ids": []})

        assert copy_jobs.process_copy_jobs() == 1
        db.session.refresh(run)
        assert run.status == "completed"
        assert run.progress_message == "completed"
        assert run.progress_done == run.progress_total
        copied = TMTestCase.query.filter_by(project_id=target.id).one()
        assert copied.origin_identifier == case.identifier
        assert copied.status == TMMainStatus.DRAFT
        assert run.counts()["case"]["copied"] == 1
        assert copy_jobs.cancellation_marker_path(run.id).exists() is False


def test_process_copy_jobs_rechecks_create_rights_and_logs_preexecution_failure(app):
    with app.app_context():
        source = _project("PRS", "Permission source",
                          visibility=TMVisibility.INTERNAL)
        target = _project("PRT", "Permission target",
                          visibility=TMVisibility.INTERNAL)
        suite = TMSuite(project_id=source.id, name="Permission suite", order=1)
        db.session.add(suite)
        db.session.flush()
        case, _version = _case(source, suite=suite)
        db.session.commit()
        manager = _manager()
        plan = build_spec_copy_plan(
            manager, source, target, [], [case.id], _copy_options(target))
        run = copy_jobs.queue_copy_job(
            "specification", plan,
            {"case_ids": [case.id], "suite_ids": []})

        assert copy_jobs.process_copy_jobs() == 1
        db.session.refresh(run)
        assert run.status == "failed"
        assert run.error == copy_jobs.COPY_CREATE_RIGHTS_LOST_MESSAGE
        assert run.progress_message == "failed before atomic execution"
        assert TMTestCase.query.filter_by(project_id=target.id).count() == 0
        messages = _operational_copy_messages()
        assert any(copy_jobs.COPY_CREATE_RIGHTS_LOST_MESSAGE in message
                   for message in messages)


def test_process_copy_jobs_refuses_malformed_and_unknown_payloads(app):
    with app.app_context():
        source = _project("MPS", "Malformed source")
        target = _project("MPT", "Malformed target")
        admin = _admin()
        malformed = _queued_run(source, target, payload_json="{not-json")
        valid_payload = {
            "kind": "unknown-kind",
            "user_id": admin.id,
            "source_project_id": source.id,
            "target_project_id": target.id,
            "selection": {},
            "options": {},
        }
        unknown = _queued_run(source, target, payload=valid_payload)

        assert copy_jobs.process_copy_jobs(limit=2) == 2
        db.session.refresh(malformed)
        assert malformed.status == "failed"
        assert malformed.error == "copy user or project no longer exists"
        db.session.refresh(unknown)
        assert unknown.status == "failed"
        assert unknown.error == "unknown copy job kind"
        messages = _operational_copy_messages()
        assert any("copy user or project no longer exists" in message
                   for message in messages)
        assert any("unknown copy job kind" in message for message in messages)


def test_process_copy_jobs_plan_errors_fail_before_atomic_execution(
        app, monkeypatch):
    with app.app_context():
        source = _project("ERS", "Error source")
        target = _project("ERT", "Error target")
        run = _queued_run(source, target)
        monkeypatch.setattr(
            copy_jobs, "_rebuild_plan",
            lambda _payload: ("specification", {"errors": ["stale selection"]}))

        def forbidden_execute(*_args, **_kwargs):
            raise AssertionError("invalid plan reached atomic execution")

        monkeypatch.setattr(copy_jobs, "_execute_rebuilt", forbidden_execute)
        assert copy_jobs.process_copy_jobs() == 1
        db.session.refresh(run)
        assert run.status == "failed"
        assert run.error == "stale selection"
        assert run.progress_message == "failed before atomic execution"


def test_process_copy_jobs_terminal_execution_error_is_not_double_failed(
        app, monkeypatch):
    with app.app_context():
        source = _project("TES", "Terminal source")
        target = _project("TET", "Terminal target")
        run = _queued_run(source, target)
        monkeypatch.setattr(
            copy_jobs, "_rebuild_plan",
            lambda _payload: ("specification", {
                "errors": [], "counts": {"case": {"total": 1}}}))

        def terminal_failure(_kind, _plan, current_run):
            current_run.status = "failed"
            current_run.error = "atomic failure already recorded"
            db.session.commit()
            raise CopyExecutionError("atomic failure already recorded")

        monkeypatch.setattr(copy_jobs, "_execute_rebuilt", terminal_failure)
        assert copy_jobs.process_copy_jobs() == 1
        db.session.refresh(run)
        assert run.status == "failed"
        assert run.error == "atomic failure already recorded"
        assert run.progress_message == "running atomic copy"
        assert _operational_copy_messages() == []


def test_process_copy_jobs_unexpected_failure_marks_run_and_clears_marker(
        app, monkeypatch):
    with app.app_context():
        source = _project("UFS", "Unexpected source")
        target = _project("UFT", "Unexpected target")
        run = _queued_run(source, target)
        copy_jobs.write_cancellation_marker(run.id)
        monkeypatch.setattr(
            copy_jobs, "_rebuild_plan",
            lambda _payload: ("specification", {
                "errors": [], "counts": {"case": {"total": 1}}}))

        def unexpected_failure(*_args, **_kwargs):
            raise RuntimeError("worker database vanished")

        monkeypatch.setattr(copy_jobs, "_execute_rebuilt", unexpected_failure)
        assert copy_jobs.process_copy_jobs() == 1
        db.session.refresh(run)
        assert run.status == "failed"
        assert run.error == "worker database vanished"
        assert run.progress_message == "failed before atomic execution"
        assert run.finished_at is not None
        assert copy_jobs.cancellation_marker_path(run.id).exists() is False
        messages = _operational_copy_messages()
        assert any("worker database vanished" in message for message in messages)


def test_process_copy_jobs_disappearing_failed_row_is_still_logged(
        app, monkeypatch):
    with app.app_context():
        source = _project("DPS", "Disappearing source")
        target = _project("DPT", "Disappearing target")
        run = _queued_run(source, target)
        run_id = run.id
        monkeypatch.setattr(
            copy_jobs, "_rebuild_plan",
            lambda _payload: ("specification", {
                "errors": [], "counts": {"case": {"total": 1}}}))

        def delete_then_fail(_kind, _plan, current_run):
            db.session.delete(current_run)
            db.session.commit()
            raise RuntimeError("deleted while running")

        monkeypatch.setattr(copy_jobs, "_execute_rebuilt", delete_then_fail)
        assert copy_jobs.process_copy_jobs() == 1
        assert db.session.get(TMCopyRun, run_id) is None
        messages = _operational_copy_messages()
        assert any("deleted while running" in message for message in messages)


def test_process_copy_jobs_claim_race_leaves_job_queued(app, monkeypatch):
    with app.app_context():
        source = _project("CLS", "Claim source")
        target = _project("CLT", "Claim target")

        class LostClaimQuery:
            def filter(self, *_args):
                return self

            def update(self, *_args, **_kwargs):
                return 0

        raced = _queued_run(source, target)
        with monkeypatch.context() as session_patch:
            session_patch.setattr(
                copy_jobs.db.session, "query", lambda _model: LostClaimQuery())
            assert copy_jobs.process_copy_jobs() == 0
        db.session.refresh(raced)
        assert raced.status == "queued"


def test_process_copy_jobs_limit_processes_oldest_first(app, monkeypatch):
    with app.app_context():
        source = _project("LMS", "Limit source")
        target = _project("LMT", "Limit target")
        now = utcnow()
        oldest = _queued_run(
            source, target, created_at=now - timedelta(minutes=3))
        middle = _queued_run(
            source, target, created_at=now - timedelta(minutes=2))
        newest = _queued_run(
            source, target, created_at=now - timedelta(minutes=1))
        monkeypatch.setattr(
            copy_jobs, "_rebuild_plan",
            lambda _payload: ("specification", {
                "errors": [], "counts": {"case": {"total": 1}}}))

        def complete(_kind, _plan, current_run):
            current_run.status = "completed"
            db.session.commit()

        monkeypatch.setattr(copy_jobs, "_execute_rebuilt", complete)
        assert copy_jobs.process_copy_jobs(limit=1) == 1
        db.session.refresh(oldest)
        db.session.refresh(middle)
        db.session.refresh(newest)
        assert oldest.status == "completed"
        assert middle.status == "queued"
        assert newest.status == "queued"
