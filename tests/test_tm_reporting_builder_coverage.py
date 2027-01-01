"""Behavioral coverage for composable custom report construction."""

import csv
import io
import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from testorchestrator.models import Role
from testorchestrator.reporting import builder
from testorchestrator.reporting import queries


ADMIN_AUDIT_KEY = "audit-events-table"
EXECUTION_TABLE_KEY = "execution-table"
SUMMARY_CARDS_KEY = "summary-cards"
TREND_TABLE_KEY = "trend-table"
OUTCOME_CHART_KEY = "outcome-trend-chart"
UNKNOWN_KEY = "not-a-real-section"
EUROPE_BERLIN = "Europe/Berlin"
DAY = "2027-01-01"
EXECUTION_SUMMARY_REPORT = "execution-summary"
TRENDS_REPORT = "trends"
PROJECT_FIELD = "project"
PASSED_FIELD = "passed"
FAILED_FIELD = "failed"
TRUNCATED_FIELD = "truncated"
PASS_RATE_FIELD = "pass_rate"
BUILDER_SECTIONS_FIELD = "builder_sections"
LOGICAL_RUNS_FIELD = "logical_runs"
SECTION_FIELD = "section"


def user(role=Role.ADMIN, username="reporter"):
    return SimpleNamespace(username=username, role=role)


def csv_rows(body):
    reader = csv.DictReader(io.StringIO(body))
    return reader.fieldnames, list(reader)


def test_metadata_columns_match_exact_and_prefixed_contract():
    assert builder._is_metadata_column("tz")
    assert builder._is_metadata_column("generated_at_local")
    assert builder._is_metadata_column("total_logical_runs")
    assert not builder._is_metadata_column("total")
    assert not builder._is_metadata_column(LOGICAL_RUNS_FIELD)


def test_normalize_builder_sections_defaults_and_accepts_a_scalar_string():
    assert builder.normalize_builder_sections(None) == (
        list(builder.DEFAULT_CUSTOM_SECTIONS), [])
    assert builder.normalize_builder_sections([]) == (
        list(builder.DEFAULT_CUSTOM_SECTIONS), [])
    assert builder.normalize_builder_sections(EXECUTION_TABLE_KEY) == (
        [EXECUTION_TABLE_KEY], [])


def test_normalize_builder_sections_drops_invalid_values_without_reordering():
    selected, dropped = builder.normalize_builder_sections(
        ["", UNKNOWN_KEY, ADMIN_AUDIT_KEY, EXECUTION_TABLE_KEY,
         EXECUTION_TABLE_KEY], include_admin=False)

    assert selected == [EXECUTION_TABLE_KEY]
    assert dropped == [UNKNOWN_KEY, ADMIN_AUDIT_KEY + " (admin only)"]


def test_normalize_builder_sections_falls_back_when_everything_is_dropped():
    long_unknown = "x" * 120
    selected, dropped = builder.normalize_builder_sections(
        [long_unknown, ADMIN_AUDIT_KEY], include_admin=False)

    assert selected == list(builder.DEFAULT_CUSTOM_SECTIONS)
    assert dropped == ["x" * 80, ADMIN_AUDIT_KEY + " (admin only)"]


def test_normalize_builder_sections_enforces_the_section_limit():
    public_keys = [key for key, spec in builder.CUSTOM_SECTIONS.items()
                   if not spec[4]]
    selected, dropped = builder.normalize_builder_sections(
        public_keys[:builder.MAX_CUSTOM_SECTIONS + 2], include_admin=True)

    assert selected == public_keys[:builder.MAX_CUSTOM_SECTIONS]
    assert dropped == [
        f"2 section(s) beyond the {builder.MAX_CUSTOM_SECTIONS}-section limit"]


def test_builder_section_options_hide_admin_sections_from_non_administrators():
    admin_options = builder.builder_section_options(user(Role.ADMIN))
    tester_options = builder.builder_section_options(user(Role.TESTER))
    roleless_options = builder.builder_section_options(SimpleNamespace())

    admin_keys = {item["key"] for item in admin_options}
    tester_keys = {item["key"] for item in tester_options}
    assert ADMIN_AUDIT_KEY in admin_keys
    assert ADMIN_AUDIT_KEY not in tester_keys
    assert ADMIN_AUDIT_KEY not in {item["key"] for item in roleless_options}
    assert tester_keys == admin_keys - {
        key for key, spec in builder.CUSTOM_SECTIONS.items() if spec[4]}
    assert all(set(item) == {"key", "title", "kind", "admin_only"}
               for item in tester_options)
    assert all(not item["admin_only"] for item in tester_options)


def figure_payload(figure_json):
    assert figure_json != "null"
    payload = json.loads(figure_json)
    assert payload["data"]
    return payload


def test_figure_json_reconstructs_every_supported_report_contract():
    trend_report = {
        "outcome_trend": [{"day": DAY, PASSED_FIELD: 1,
                           FAILED_FIELD: 0, "incomplete": 0, "none": 0}],
        PASS_RATE_FIELD: [{"day": DAY, PASSED_FIELD: 1,
                       FAILED_FIELD: 1, "error": 0}],
        "durations": [{"day": DAY, "seconds": 2.5}],
    }
    trend_figures = builder.figure_json_for_report(TRENDS_REPORT, trend_report)
    assert set(trend_figures) == {"outcomes", PASS_RATE_FIELD, "duration"}
    assert figure_payload(trend_figures["outcomes"])["data"][0]["type"] == "bar"
    assert figure_payload(trend_figures[PASS_RATE_FIELD])["data"][0]["type"] == "scatter"

    failures = builder.figure_json_for_report(
        "failures", {"chart_rows": [{"case": "case-a", "count": 3}]})
    assert figure_payload(failures["failures"])["data"][0]["x"] == [3]

    kinds = builder.figure_json_for_report(
        "failure-analysis", {"rows": [{"kind": "test failure", LOGICAL_RUNS_FIELD: 2}]})
    assert figure_payload(kinds["failure_kinds"])["data"][0]["y"] == ["test failure"]

    traceability = builder.figure_json_for_report(
        "traceability", {"status_counts": {"passing": 4, "failing": 1}})
    assert figure_payload(traceability["coverage"])["data"][0]["y"] == [4, 1]

    audit = builder.figure_json_for_report(
        "audit-compliance", {"aggregates": [{"event": "login", "count": 5}]})
    assert figure_payload(audit["audit_events"])["data"][0]["x"] == [5]

    frameworks = builder.figure_json_for_report(
        "framework-comparison", {"rows": [{"framework": "pytest", PASSED_FIELD: 2,
                                           FAILED_FIELD: 1, "incomplete": 0,
                                           "none": 0}]})
    assert figure_payload(frameworks["frameworks"])["data"][0]["x"] == ["pytest"]

    target_rows = {"rows": [{"name": "suite-a", "success_rate": 75.0, "runs": 4}]}
    targets = builder.figure_json_for_report("target-results", target_rows)
    assert figure_payload(targets["targets"])["data"][0]["y"] == ["suite-a"]

    utilization = builder.figure_json_for_report(
        "utilization", {"runner_rows": [{"name": "runner-a", "utilization_pct": 40.0}]})
    assert figure_payload(utilization["utilization"])["data"][0]["x"] == [40.0]

    reliability = builder.figure_json_for_report("schedule-reliability", target_rows)
    assert figure_payload(reliability["reliability"])["data"][0]["y"] == ["suite-a"]

    custom_source = {"figures": {"custom__one": "{\"data\": []}"}}
    assert builder.figure_json_for_report("custom", custom_source) == {
        "custom__one": "{\"data\": []}"}
    assert builder.figure_json_for_report("custom", {}) == {}
    assert builder.figure_json_for_report("unknown-report", {}) == {}


def test_source_mapping_exposes_all_report_query_and_csv_pairs():
    mapping = builder._source_mapping()

    assert set(mapping) == {
        EXECUTION_SUMMARY_REPORT, TRENDS_REPORT, "failures", "failure-analysis",
        "schedule-reliability", "utilization", "target-results",
        "framework-comparison", "audit-compliance", "traceability"}
    assert mapping[EXECUTION_SUMMARY_REPORT] == (
        queries.execution_summary, queries.execution_csv)
    assert mapping[TRENDS_REPORT] == (queries.trend_report, queries.trend_csv)
    assert all(callable(report_fn) and callable(csv_fn)
               for report_fn, csv_fn in mapping.values())


def test_parse_source_csv_removes_metadata_and_normalizes_rows():
    fields, rows = builder._parse_source_csv(
        "case,project,owner,total_hidden,tz\n"
        "case-a,project-a,owner-a,9,UTC\n"
        "case-b,project-b,,8,UTC\n")

    assert fields == ["case", PROJECT_FIELD, "owner"]
    assert rows == [
        {"case": "case-a", PROJECT_FIELD: "project-a", "owner": "owner-a"},
        {"case": "case-b", PROJECT_FIELD: "project-b", "owner": ""}]
    assert builder._parse_source_csv("") == ([], [])


def install_source_doubles(monkeypatch, execution_body, trend_body,
                           execution_report=None, trend_report=None):
    calls = []

    def execution_double(current_user, filters, tz=None):
        calls.append((EXECUTION_SUMMARY_REPORT, current_user.username,
                      dict(filters), tz))
        return execution_report or {
            "total": 2, TRUNCATED_FIELD: True, "max_rows": 17,
            "cards": {"executions": 2}}

    def trend_double(current_user, filters, tz=None):
        calls.append((TRENDS_REPORT, current_user.username, dict(filters), tz))
        return trend_report or {
            TRUNCATED_FIELD: False,
            "outcome_trend": [{"day": DAY, PASSED_FIELD: 1,
                               FAILED_FIELD: 0, "incomplete": 0, "none": 0}],
            PASS_RATE_FIELD: [{"day": DAY, PASSED_FIELD: 1,
                           FAILED_FIELD: 0, "error": 0}],
            "durations": [{"day": DAY, "seconds": 4.0}]}

    monkeypatch.setattr(queries, "execution_summary", execution_double)
    monkeypatch.setattr(queries, "execution_csv", lambda _report: execution_body)
    monkeypatch.setattr(queries, "trend_report", trend_double)
    monkeypatch.setattr(queries, "trend_csv", lambda _report: trend_body)
    return calls


def standard_source_bodies():
    execution_body = (
        "case,project,owner,total_hidden,tz\n"
        "=alpha,project-a,owner-a,9,UTC\n"
        "beta,project-b,,8,UTC\n")
    trend_body = (
        "day,logical_runs,owner,report_type\n"
        "2027-01-01,2,owner-a,trends\n")
    return execution_body, trend_body


def test_compute_custom_report_composes_cached_section_backing_rows_and_safe_csv(monkeypatch):
    execution_body, trend_body = standard_source_bodies()
    calls = install_source_doubles(
        monkeypatch, execution_body, trend_body)
    filters = {"days": "30", "project_id": "p1", "blank": " ",
               "long": "x" * 300}
    tz = ZoneInfo(EUROPE_BERLIN)

    report, csv_body, figures = builder.compute_custom_report(
        user(Role.TESTER, "tester"), filters,
        [SUMMARY_CARDS_KEY, EXECUTION_TABLE_KEY, OUTCOME_CHART_KEY,
         TREND_TABLE_KEY], tz=tz)

    assert [call[0] for call in calls] == [EXECUTION_SUMMARY_REPORT, TRENDS_REPORT]
    assert report["selected_sections"] == [
        SUMMARY_CARDS_KEY, EXECUTION_TABLE_KEY, OUTCOME_CHART_KEY,
        TREND_TABLE_KEY]
    assert report["dropped_sections"] == []
    assert report["total"] == 6
    assert report[TRUNCATED_FIELD] is True
    assert report["max_rows"] == queries.MAX_REPORT_ROWS
    assert report["timezone"] == EUROPE_BERLIN
    assert report["filters"] == {
        "days": "30", "project_id": "p1", "long": "x" * 256}
    assert isinstance(report["generated_at"], datetime)

    payloads = {item["key"]: item for item in report[BUILDER_SECTIONS_FIELD]}
    assert payloads[SUMMARY_CARDS_KEY]["metrics"]["cards"] == {"executions": 2}
    assert payloads[EXECUTION_TABLE_KEY]["metrics"] is None
    assert payloads[EXECUTION_TABLE_KEY]["source_total"] == 2
    assert payloads[TREND_TABLE_KEY]["source_total"] == 1
    assert payloads[OUTCOME_CHART_KEY]["figure_key"] == "custom__outcome_trend_chart"
    assert set(figures) == {"custom__outcome_trend_chart"}
    assert figure_payload(figures["custom__outcome_trend_chart"])

    assert [row[SECTION_FIELD] for row in report["rows"]] == [
        SUMMARY_CARDS_KEY, SUMMARY_CARDS_KEY, EXECUTION_TABLE_KEY,
        EXECUTION_TABLE_KEY, OUTCOME_CHART_KEY, TREND_TABLE_KEY]
    assert report["rows"][0]["case"] == "=alpha"
    assert report["rows"][4]["day"] == DAY
    union_headers = []
    for item in report[BUILDER_SECTIONS_FIELD]:
        for header in item["headers"]:
            if header not in union_headers:
                union_headers.append(header)
    assert union_headers == ["case", PROJECT_FIELD, "owner", "day", LOGICAL_RUNS_FIELD]

    headers, rows = csv_rows(csv_body)
    assert headers[:6] == [
        SECTION_FIELD, "case", PROJECT_FIELD, "owner", "day", LOGICAL_RUNS_FIELD]
    assert len(rows) == 6
    assert rows[0]["case"] == "'=alpha"
    assert rows[0]["tz"] == EUROPE_BERLIN
    assert rows[0]["report_type"] == "custom"
    assert rows[0][TRUNCATED_FIELD] == "true"
    assert json.loads(rows[0]["filters_json"]) == report["filters"]
    assert json.loads(rows[0]["selected_sections_json"]) == report["selected_sections"]
    assert "UTC " in rows[0]["generated_at_local"]
    assert rows[2][SECTION_FIELD] == EXECUTION_TABLE_KEY
    assert rows[4][SECTION_FIELD] == OUTCOME_CHART_KEY
    assert rows[5][SECTION_FIELD] == TREND_TABLE_KEY
    assert rows[5]["case"] == ""


def test_compute_custom_report_bounds_preview_but_keeps_all_export_rows(monkeypatch):
    lines = ["case,project,owner"] + [
        f"case-{index},project-{index},owner-{index}" for index in range(101)]
    execution_body = "\n".join(lines) + "\n"
    _, trend_body = standard_source_bodies()
    install_source_doubles(
        monkeypatch, execution_body, trend_body,
        execution_report={"total": 101, TRUNCATED_FIELD: False,
                          "max_rows": 5000})

    report, csv_body, _figures = builder.compute_custom_report(
        user(), {"days": "7"}, [EXECUTION_TABLE_KEY], tz=None)

    payload = report[BUILDER_SECTIONS_FIELD][0]
    assert payload["row_count"] == 101
    assert len(payload["rows"]) == builder.CUSTOM_SECTION_ROW_PREVIEW
    assert payload["preview_truncated"] is True
    assert report["total"] == 101
    assert report[TRUNCATED_FIELD] is False
    _, rows = csv_rows(csv_body)
    assert len(rows) == 101
    assert rows[-1]["case"] == "case-100"
    assert rows[-1]["tz"] == "UTC"


def test_compute_custom_report_drops_disallowed_sections_then_uses_defaults(monkeypatch):
    execution_body, trend_body = standard_source_bodies()
    install_source_doubles(monkeypatch, execution_body, trend_body)

    report, _, _figures = builder.compute_custom_report(
        user(Role.TESTER), {}, [UNKNOWN_KEY, ADMIN_AUDIT_KEY], tz=EUROPE_BERLIN)

    assert report["selected_sections"] == list(builder.DEFAULT_CUSTOM_SECTIONS)
    assert report["dropped_sections"] == [
        UNKNOWN_KEY, ADMIN_AUDIT_KEY + " (admin only)"]
    assert "audit" not in " ".join(item["key"] for item in report[BUILDER_SECTIONS_FIELD])


def test_custom_source_caches_report_and_csv_work_per_source(monkeypatch):
    calls = []

    def report_double(current_user, filters, tz=None):
        calls.append((current_user.username, dict(filters), tz))
        return {"total": 1}

    def csv_double(_report):
        return "name\ncase-a\n"

    cache = {}
    mapping = {"example": (report_double, csv_double)}
    first = builder._custom_source(
        "example", user(), {"days": "30"}, None, mapping, cache)
    second = builder._custom_source(
        "example", user(), {"days": "30"}, None, mapping, cache)

    assert first is second
    assert calls == [("reporter", {"days": "30"}, None)]
    assert first[2:] == (["name"], [{"name": "case-a"}])
