"""Behavioral coverage for scoped reporting query helpers."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from testorchestrator.execution import (CaseStatus, Execution, ExecutionState,
                                        Outcome, Project, Release,
                                        ReleaseItem,
                                        TestResult as DbTestResult)
from testorchestrator.extensions import db
from testorchestrator.reporting import queries


BINDING_ID = "binding-1"
PROJECT_ID = "project-1"
PLAN_ID = "plan-1"
SUITE_PATH = "Test Suites/main.ts"
LEGACY_SUITE_PATH = "Test Suites\\main.ts"
CREATED_BY = "alice"
SOURCE_SHA = "abc123"
MAIN_REF = "main"
PROD_ENV = "prod"
BERLIN = "Europe/Berlin"
UTC = "UTC"
RUNNER_ID = "runner-1"
RUNTIME_ID = "runtime-1"
FAILED = "failed"
PASSED = "passed"
INCOMPLETE = "incomplete"
KATALON = "katalon"
LINKED_NAME = "linked target"
SUITE_KIND = "suite"


def execution_with_snapshot(snapshot=None, **overrides):
    values = {
        "project_id": PROJECT_ID,
        "created_by": CREATED_BY,
        "state": ExecutionState.COMPLETED,
        "outcome": Outcome.PASSED,
        "snapshot_json": json.dumps(snapshot or {}),
    }
    values.update(overrides)
    return Execution(**values)


def add_execution(project, **overrides):
    execution = execution_with_snapshot(project_id=project.id, **overrides)
    db.session.add(execution)
    db.session.flush()
    return execution


def runner_resource(runner_id=RUNNER_ID, name="Runner"):
    return SimpleNamespace(
        id=runner_id, name=name, target_type="local", os_arch="linux/amd64",
        enabled=True, draining=False, health="ready", max_slots=2,
        license_slots=1)


def runtime_resource(runtime_id=RUNTIME_ID, runner_id=RUNNER_ID, name="Runtime"):
    return SimpleNamespace(
        id=runtime_id, name=name, runtime_kind="kre", runner_id=runner_id,
        enabled=True, concurrency=2)


def utilization_attempt(started_at, finished_at, outcome, runner_id=None,
                        runtime_id=None):
    return SimpleNamespace(
        started_at=started_at, finished_at=finished_at, outcome=outcome,
        runner_id=runner_id, runtime_id=runtime_id)


def test_window_bounds_custom_range_uses_viewer_local_day_edges():
    zone = ZoneInfo(BERLIN)

    since, until, days, custom = queries._window_bounds({
        "days": "9", "from_date": "2026-03-28", "to_date": "2026-03-30"},
        tz=zone)

    assert custom is True
    assert since.isoformat() == "2026-03-27T23:00:00+00:00"
    assert until.isoformat() == "2026-03-30T22:00:00+00:00"
    assert days == 3


def test_window_bounds_invalid_or_unsafe_custom_input_falls_back_to_rolling():
    zone = ZoneInfo(BERLIN)
    invalid_inputs = [
        {"days": "9", "from_date": "not-a-date", "to_date": "2026-03-30"},
        {"days": "9", "from_date": "2026-03-30", "to_date": "2026-03-28"},
        {"days": "9", "from_date": "2025-01-01", "to_date": "2026-01-02"},
        {"days": "9", "from_date": "2026-03-28", "to_date": ""},
    ]

    for filters in invalid_inputs:
        since, until, days, custom = queries._window_bounds(filters, tz=zone)
        assert custom is False
        assert until is None
        assert days == 9
        assert since.tzinfo is not None


def test_collection_key_round_trip_canonicalizes_and_rejects_invalid_keys():
    key = queries.collection_key_encode(BINDING_ID, LEGACY_SUITE_PATH)

    assert queries.collection_key_decode(key) == (BINDING_ID, SUITE_PATH)
    assert queries.collection_key_decode("") == ("", "")
    assert queries.collection_key_decode("not-a-key") == ("", "")
    assert queries.collection_key_decode(".abc") == ("", "")

    oversized_path = "a" * 513
    oversized_key = queries.collection_key_encode(BINDING_ID, oversized_path)
    assert queries.collection_key_decode(oversized_key) == ("", "")


def test_snapshot_framework_prefers_explicit_and_uses_legacy_target_markers():
    explicit = execution_with_snapshot({
        "source_target": {"framework": "playwright"}})
    legacy_target = execution_with_snapshot({
        "source_target": {"binding_id": BINDING_ID, "kind": SUITE_KIND,
                          "path": SUITE_PATH}})
    app_suite = execution_with_snapshot({}, suite_id="suite-1")
    snapshot_suite = execution_with_snapshot({"suite_id": "suite-2"})
    unattributed = execution_with_snapshot({})

    assert queries._snapshot_framework(explicit) == "playwright"
    assert queries._snapshot_framework(legacy_target) == KATALON
    assert queries._snapshot_framework(app_suite) == KATALON
    assert queries._snapshot_framework(snapshot_suite) == KATALON
    assert queries._snapshot_framework(unattributed) == "unknown"


def test_filter_optional_column_selects_null_value_or_leaves_query_untouched(app):
    with app.app_context():
        project = Project(name="query optional filtering")
        db.session.add(project)
        db.session.flush()
        missing = add_execution(project, environment=None)
        prod = add_execution(project, environment=PROD_ENV)
        db.session.commit()

        base = Execution.query.filter(Execution.project_id == project.id)
        none_rows = queries._filter_optional_column(
            base, Execution.environment, "__none__").all()
        value_rows = queries._filter_optional_column(
            base, Execution.environment, PROD_ENV).all()
        unfiltered_rows = queries._filter_optional_column(
            base, Execution.environment, "").all()

        assert [row.id for row in none_rows] == [missing.id]
        assert [row.id for row in value_rows] == [prod.id]
        assert {row.id for row in unfiltered_rows} == {missing.id, prod.id}


def test_matches_optional_value_honors_explicit_none_empty_and_exact_values():
    assert queries._matches_optional_value(None, "__none__") is True
    assert queries._matches_optional_value(PROD_ENV, "__none__") is False
    assert queries._matches_optional_value(None, "") is True
    assert queries._matches_optional_value(PROD_ENV, "") is True
    assert queries._matches_optional_value(PROD_ENV, PROD_ENV) is True
    assert queries._matches_optional_value("stage", PROD_ENV) is False


def test_matches_source_identity_checks_every_immutable_identity_dimension():
    final = execution_with_snapshot(
        {"plan_id": PLAN_ID}, environment=None, source_sha=SOURCE_SHA,
        source_ref=None)
    matching = {
        "plan_id": PLAN_ID,
        "environment": "__none__",
        "user": CREATED_BY,
        "source_sha": SOURCE_SHA,
        "source_ref": "__none__",
    }

    assert queries._matches_source_identity(final, matching) is True
    for key, wrong in (
            ("plan_id", "other-plan"),
            ("environment", PROD_ENV),
            ("user", "bob"),
            ("source_sha", "def456"),
            ("source_ref", MAIN_REF)):
        filters = dict(matching)
        filters[key] = wrong
        assert queries._matches_source_identity(final, filters) is False

    concrete = execution_with_snapshot(
        {"plan_id": PLAN_ID}, environment=PROD_ENV, source_sha=SOURCE_SHA,
        source_ref=MAIN_REF)
    concrete_filters = dict(matching, environment=PROD_ENV,
                            source_ref=MAIN_REF)
    assert queries._matches_source_identity(concrete, concrete_filters) is True


def test_report_generated_display_is_dual_zone_and_absent_when_ungenerated():
    instant = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

    assert queries._report_generated_display({}) == ""
    assert queries._report_generated_display({"generated_at": None}) == ""
    assert queries._report_generated_display({
        "generated_at": instant, "timezone": UTC}) == (
            "2026-01-02 03:04:05 +00:00 UTC")

    berlin = queries._report_generated_display({
        "generated_at": instant, "timezone": BERLIN})
    assert "2026-01-02 04:04:05 +01:00 Europe/Berlin" in berlin
    assert "UTC 2026-01-02 03:04:05 +00:00" in berlin

    invalid = queries._report_generated_display({
        "generated_at": instant, "timezone": "not-a-zone"})
    assert invalid == "2026-01-02 03:04:05 +00:00 UTC"


def test_rollup_compatibility_accepts_only_exactly_reproduced_filter_dimensions():
    assert queries._rollup_compatible(None) is True
    assert queries._rollup_compatible({}) is True
    assert queries._rollup_compatible({
        "project_id": PROJECT_ID, "days": "30", "framework": KATALON,
        "from_date": "2026-01-01", "to_date": "2026-01-31"}) is True
    assert queries._rollup_compatible({"suite_id": ""}) is True
    assert queries._rollup_compatible({"suite_id": []}) is True
    assert queries._rollup_compatible({"suite_id": "suite-1"}) is False
    assert queries._rollup_compatible({"suite_id": ["suite-1"]}) is False
    assert queries._rollup_compatible({"suite_id": ("suite-1",)}) is False


def test_case_run_status_uses_severity_precedence_and_display_name_fallbacks():
    assert queries._case_run_status({PASSED: 1, FAILED: 1, "error": 1,
                                     "skipped": 1}) == "error"
    assert queries._case_run_status({PASSED: 1, FAILED: 1,
                                     "skipped": 1}) == FAILED
    assert queries._case_run_status({PASSED: 1, "skipped": 1}) == PASSED
    assert queries._case_run_status({"skipped": 1}) == "skipped"
    assert queries._case_run_status({}) == "skipped"

    assert queries._display_case("case-ref", "case name", "Class") == (
        "Class.case name")
    assert queries._display_case("case-ref", "case name", "") == "case name"
    assert queries._display_case("case-ref", "", "Class") == "case-ref"
    assert queries._display_case("", "", "Class") == "Class"
    assert queries._display_case("", "", "") == "(unnamed case)"


def test_failure_grouped_rows_groups_real_result_rows_without_widening_scope(app):
    assert queries._failure_grouped_rows([]) == []

    with app.app_context():
        project = Project(name="failure grouped rows")
        db.session.add(project)
        db.session.flush()
        selected = add_execution(project)
        other = add_execution(project)
        db.session.add_all([
            DbTestResult(execution_id=selected.id, case_ref="Cases/login.tc",
                       case_name="login", classname="Suite",
                       status=CaseStatus.PASSED, iteration=0),
            DbTestResult(execution_id=selected.id, case_ref="Cases/login.tc",
                       case_name="login", classname="Suite",
                       status=CaseStatus.PASSED, iteration=1),
            DbTestResult(execution_id=selected.id, case_ref="Cases/logout.tc",
                       case_name="logout", classname="Suite",
                       status=CaseStatus.FAILED),
            DbTestResult(execution_id=other.id, case_ref="Cases/other.tc",
                       case_name="other", classname="Suite",
                       status=CaseStatus.FAILED),
        ])
        db.session.commit()

        grouped = list(queries._failure_grouped_rows([selected.id]))

        assert (selected.id, "Cases/login.tc", "login", "Suite",
                CaseStatus.PASSED, 2) in grouped
        assert (selected.id, "Cases/logout.tc", "logout", "Suite",
                CaseStatus.FAILED, 1) in grouped
        assert all(row[0] == selected.id for row in grouped)
        assert len(grouped) == 2


def test_scope_allows_wildcards_intersections_and_fails_closed_on_invalid_scope():
    visible = {"visible-project"}

    assert queries._scope_allows("[]", visible) is True
    assert queries._scope_allows("", visible) is True
    assert queries._scope_allows("{not-json", visible) is False
    assert queries._scope_allows('{"project": true}', visible) is False
    assert queries._scope_allows('"visible-project"', visible) is False
    assert queries._scope_allows('["visible-project"]', visible) is True
    assert queries._scope_allows('["other-project"]', visible) is False
    assert queries._scope_allows("[]", set()) is False


def test_traceability_release_items_are_scoped_ordered_and_never_widened(app):
    with app.app_context():
        visible = Project(name="visible traceability")
        hidden = Project(name="hidden traceability")
        db.session.add_all([visible, hidden])
        db.session.flush()
        zulu = Release(project_id=visible.id, name="Zulu")
        alpha = Release(project_id=visible.id, name="Alpha")
        hidden_release = Release(project_id=hidden.id, name="Hidden release")
        db.session.add_all([zulu, alpha, hidden_release])
        db.session.flush()
        db.session.add_all([
            ReleaseItem(release_id=zulu.id, kind=SUITE_KIND, path="z.ts"),
            ReleaseItem(release_id=alpha.id, kind=SUITE_KIND, path="b.ts"),
            ReleaseItem(release_id=alpha.id, kind=SUITE_KIND, path="a.ts"),
            ReleaseItem(release_id=hidden_release.id, kind=SUITE_KIND,
                        path="hidden.ts"),
        ])
        db.session.commit()

        total, rows = queries._traceability_release_items([visible.id], "")
        filtered_total, filtered_rows = queries._traceability_release_items(
            [visible.id], visible.id)
        denied_total, denied_rows = queries._traceability_release_items(
            [visible.id], hidden.id)

        assert total == 3
        assert [(item.path, release.name) for item, release in rows] == [
            ("a.ts", "Alpha"), ("b.ts", "Alpha"), ("z.ts", "Zulu")]
        assert filtered_total == 3
        assert len(filtered_rows) == 3
        assert denied_total == 0
        assert denied_rows == []


def test_traceability_link_distinguishes_direct_inferred_ambiguous_and_unresolved():
    item = SimpleNamespace(path=SUITE_PATH)
    direct = SimpleNamespace(binding_id="direct-binding", name="",
                             framework="")
    candidate = SimpleNamespace(binding_id=BINDING_ID, name=LINKED_NAME,
                                framework="playwright")
    same_binding_duplicate = SimpleNamespace(
        binding_id=BINDING_ID, name="duplicate", framework="playwright")
    other_candidate = SimpleNamespace(binding_id="other-binding", name="other",
                                      framework=KATALON)

    assert queries._traceability_link(item, direct, []) == {
        "binding_id": "direct-binding", "name": SUITE_PATH,
        "framework": KATALON, "link_state": "linked"}
    assert queries._traceability_link(
        item, None, [candidate, same_binding_duplicate]) == {
            "binding_id": BINDING_ID, "name": LINKED_NAME,
            "framework": "playwright", "link_state": "inferred"}
    assert queries._traceability_link(item, None, [candidate, other_candidate]) == {
        "binding_id": "", "name": SUITE_PATH, "framework": "",
        "link_state": "ambiguous"}
    assert queries._traceability_link(item, None, []) == {
        "binding_id": "", "name": SUITE_PATH, "framework": "",
        "link_state": "unresolved"}


def test_framework_attribution_keeps_legacy_target_rows_honest():
    no_suite = SimpleNamespace(suite_id=None)
    with_suite = SimpleNamespace(suite_id="suite-1")

    assert queries._framework_attribution({
        "source_target": {"framework": "pytest"}}, no_suite) == "pytest"
    assert queries._framework_attribution({
        "source_target": {"binding_id": BINDING_ID}}, no_suite) == KATALON
    assert queries._framework_attribution({}, with_suite) == KATALON
    assert queries._framework_attribution({"suite_id": "snapshot-suite"},
                                          no_suite) == KATALON
    assert queries._framework_attribution({}, no_suite) == "unknown"


def test_utilization_row_for_execution_reuses_creates_or_omits_resource_rows():
    resource = runner_resource()
    existing = {"runner_id": RUNNER_ID, "attempts": 3}
    rows = {RUNNER_ID: existing}
    calls = []

    def make_row(value):
        calls.append(value.id)
        return {"runner_id": value.id, "attempts": 0}

    assert queries._utilization_row_for_execution(
        rows, RUNNER_ID, {RUNNER_ID: resource}, make_row) is existing
    assert calls == []

    created = queries._utilization_row_for_execution(
        {}, RUNNER_ID, {RUNNER_ID: resource}, make_row)
    assert created == {"runner_id": RUNNER_ID, "attempts": 0}
    assert calls == [RUNNER_ID]
    assert queries._utilization_row_for_execution(
        {}, "missing", {RUNNER_ID: resource}, make_row) is None


def test_accumulate_utilization_clips_windows_and_keeps_unassigned_honest():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    since = start
    window_end = start.replace(hour=0, minute=1, second=40)
    runner = runner_resource()
    runtime = runtime_resource()
    runner_rows = {}
    runtime_rows = {}
    attempts = [
        utilization_attempt(start.replace(second=0), start.replace(second=40),
                            Outcome.PASSED),
        utilization_attempt(start.replace(second=10), start.replace(second=30),
                            Outcome.FAILED, runner_id=RUNNER_ID),
        utilization_attempt(start.replace(second=0), start.replace(second=50),
                            Outcome.INCOMPLETE, runtime_id=RUNTIME_ID),
        utilization_attempt(start.replace(second=0), start.replace(second=10),
                            None, runner_id="unknown-runner",
                            runtime_id="unknown-runtime"),
        utilization_attempt(start.replace(minute=1, second=20),
                            start.replace(minute=2, second=0),
                            Outcome.PASSED, runner_id=RUNNER_ID,
                            runtime_id=RUNTIME_ID),
    ]

    unassigned = queries._accumulate_utilization(
        attempts, runner_rows, runtime_rows, {RUNNER_ID: runner},
        {RUNTIME_ID: runtime}, since, window_end)

    assert unassigned == 1
    assert runner_rows[RUNNER_ID]["attempts"] == 2
    assert runner_rows[RUNNER_ID][FAILED] == 1
    assert runner_rows[RUNNER_ID][PASSED] == 1
    assert runner_rows[RUNNER_ID]["busy_seconds"] == 40.0
    assert runtime_rows[RUNTIME_ID]["attempts"] == 2
    assert runtime_rows[RUNTIME_ID][INCOMPLETE] == 1
    assert runtime_rows[RUNTIME_ID][PASSED] == 1
    assert runtime_rows[RUNTIME_ID]["busy_seconds"] == 70.0
    assert "unknown-runner" not in runner_rows
    assert "unknown-runtime" not in runtime_rows
