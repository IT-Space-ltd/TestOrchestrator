"""Composable custom report builder.

A custom report is an ordered, bounded selection of existing report sections.
Every section reuses the same scoped query and Plotly figure definition as the
single-purpose report it came from; the composite CSV is the canonical data
contract for preview and all export formats.  No schema is required because the
selection is stored in the saved-report definition JSON.
"""

import csv
import io
import json
from datetime import datetime, timezone

from . import queries as q

MAX_CUSTOM_SECTIONS = 8
CUSTOM_SECTION_ROW_PREVIEW = 100

# key: (title, kind, source report, original figure key, admin-only)
CUSTOM_SECTIONS = {
    "summary-cards": ("Execution summary cards", "metrics", "execution-summary", None, False),
    "execution-table": ("Execution rows", "table", "execution-summary", None, False),
    "outcome-trend-chart": ("Outcome trend chart", "chart", "trends", "outcomes", False),
    "pass-rate-chart": ("Pass-rate trend chart", "chart", "trends", "pass_rate", False),
    "duration-chart": ("Duration trend chart", "chart", "trends", "duration", False),
    "trend-table": ("Daily trend rows", "table", "trends", None, False),
    "failure-chart": ("Top failures chart", "chart", "failures", "failures", False),
    "failure-table": ("Top failing and flaky rows", "table", "failures", None, False),
    "failure-kind-chart": ("Failure kind chart", "chart", "failure-analysis", "failure_kinds", False),
    "failure-kind-table": ("Failure kind rows", "table", "failure-analysis", None, False),
    "schedule-reliability-chart": ("Schedule reliability chart", "chart", "schedule-reliability", "reliability", False),
    "schedule-reliability-table": ("Schedule reliability rows", "table", "schedule-reliability", None, False),
    "utilization-chart": ("Utilization chart", "chart", "utilization", "utilization", False),
    "utilization-table": ("Runner/runtime utilization rows", "table", "utilization", None, False),
    "target-results-chart": ("Target results chart", "chart", "target-results", "targets", False),
    "target-results-table": ("Target result rows", "table", "target-results", None, False),
    "framework-comparison-chart": ("Framework comparison chart", "chart", "framework-comparison", "frameworks", False),
    "framework-comparison-table": ("Framework comparison rows", "table", "framework-comparison", None, False),
    "traceability-chart": ("Traceability coverage chart", "chart", "traceability", "coverage", False),
    "traceability-table": ("Traceability rows", "table", "traceability", None, False),
    "audit-events-chart": ("Audit events chart", "chart", "audit-compliance", "audit_events", True),
    "audit-events-table": ("Audit event rows", "table", "audit-compliance", None, True),
}

DEFAULT_CUSTOM_SECTIONS = (
    "summary-cards", "execution-table", "outcome-trend-chart", "trend-table")

_METADATA_EXACT = {
    "tz", "generated_at_utc", "generated_at_local", "report_type",
    "truncated", "max_rows",
    "max_case_rows", "filters_json", "filters_a_json", "filters_b_json",
    "trigger_origin_disclosure", "tag_snapshot_disclosure",
}


def _is_metadata_column(key):
    return key in _METADATA_EXACT or str(key).startswith("total_")


def _builder_section_key(value, selected, include_admin):
    key = str(value or "").strip()[:80]
    if not key:
        return "", ""
    if len(selected) >= MAX_CUSTOM_SECTIONS:
        return "", "overflow"
    spec = CUSTOM_SECTIONS.get(key)
    if spec is None:
        return "", key
    if spec[4] and not include_admin:
        return "", key + " (admin only)"
    if key in selected:
        return "", ""
    return key, ""


def normalize_builder_sections(values, include_admin=True):
    """Return a bounded ordered unique section selection plus dropped keys."""
    if values is None:
        raw = []
    elif isinstance(values, str):
        raw = [values]
    else:
        raw = list(values)
    if not raw:
        raw = list(DEFAULT_CUSTOM_SECTIONS)
    selected = []
    dropped = []
    overflow = 0
    for value in raw:
        key, drop = _builder_section_key(value, selected, include_admin)
        if drop == "overflow":
            overflow += 1
        elif drop:
            dropped.append(drop)
        elif key:
            selected.append(key)
    if overflow:
        dropped.append(f"{overflow} section(s) beyond the {MAX_CUSTOM_SECTIONS}-section limit")
    if not selected:
        selected = list(DEFAULT_CUSTOM_SECTIONS)
    return selected, dropped


def builder_section_options(user):
    """Template metadata for sections visible to this user."""
    include_admin = getattr(getattr(user, "role", None), "value", "") == "admin"
    return [
        {"key": key, "title": spec[0], "kind": spec[1], "admin_only": spec[4]}
        for key, spec in CUSTOM_SECTIONS.items() if include_admin or not spec[4]
    ]


def figure_json_for_report(report_type, report):
    """Reconstruct the same Plotly definitions used by the Reports UI."""
    from ..charts import (audit_event_bars, duration_trend, failure_breakdown,
                          failure_kind_bars, framework_outcome_bars,
                          logical_outcome_trend, pass_rate_trend,
                          schedule_reliability_bars, traceability_coverage_bars,
                          utilization_bars)
    if report_type == "custom":
        return dict(report.get("figures") or {})
    if report_type == "trends":
        return {
            "outcomes": logical_outcome_trend(report["outcome_trend"]),
            "pass_rate": pass_rate_trend(report["pass_rate"]),
            "duration": duration_trend(report["durations"]),
        }
    if report_type == "failures":
        return {"failures": failure_breakdown(report["chart_rows"])}
    if report_type == "failure-analysis":
        return {"failure_kinds": failure_kind_bars(report["rows"])}
    if report_type == "traceability":
        return {"coverage": traceability_coverage_bars(report["status_counts"])}
    if report_type == "audit-compliance":
        return {"audit_events": audit_event_bars(report["aggregates"])}
    if report_type == "framework-comparison":
        return {"frameworks": framework_outcome_bars(report["rows"])}
    if report_type == "target-results":
        return {"targets": schedule_reliability_bars(report["rows"])}
    if report_type == "utilization":
        return {"utilization": utilization_bars(report["runner_rows"])}
    if report_type == "schedule-reliability":
        return {"reliability": schedule_reliability_bars(report["rows"])}
    return {}


def _source_mapping():
    return {
        "execution-summary": (q.execution_summary, q.execution_csv),
        "trends": (q.trend_report, q.trend_csv),
        "failures": (q.failure_report, q.failure_csv),
        "failure-analysis": (q.failure_analysis_report, q.failure_analysis_csv),
        "schedule-reliability": (q.schedule_reliability_report, q.schedule_reliability_csv),
        "utilization": (q.utilization_report, q.utilization_csv),
        "target-results": (q.target_results_report, q.target_results_csv),
        "framework-comparison": (q.framework_comparison_report, q.framework_comparison_csv),
        "audit-compliance": (q.audit_compliance_report, q.audit_compliance_csv),
        "traceability": (q.traceability_report, q.traceability_csv),
    }


def _parse_source_csv(csv_body):
    reader = csv.DictReader(io.StringIO(csv_body or ""))
    fields = [field for field in (reader.fieldnames or [])
              if field and not _is_metadata_column(field)]
    rows = []
    for raw in reader:
        rows.append({field: ("" if raw.get(field) is None else str(raw.get(field)))
                     for field in fields})
    return fields, rows


def _custom_source(report_type, user, filters, tz, mapping, source_cache):
    if report_type not in source_cache:
        report_fn, csv_fn = mapping[report_type]
        source_report = report_fn(user, filters, tz=tz)
        csv_body = csv_fn(source_report)
        fields, rows = _parse_source_csv(csv_body)
        source_cache[report_type] = (source_report, csv_body, fields, rows)
    return source_cache[report_type]


def _custom_section_data(key, user, filters, tz, mapping, source_cache):
    title, kind, report_type, original_figure, _admin_only = CUSTOM_SECTIONS[key]
    source_report, _body, fields, rows = _custom_source(
        report_type, user, filters, tz, mapping, source_cache)
    figure_key = None
    figure = None
    if kind == "chart" and original_figure:
        source_figures = figure_json_for_report(report_type, source_report)
        figure_key = "custom__" + key.replace("-", "_")
        figure = source_figures.get(original_figure, "null")
    payload = {
        "key": key, "title": title, "kind": kind,
        "source_report_type": report_type, "figure_key": figure_key,
        "headers": fields, "rows": rows[:CUSTOM_SECTION_ROW_PREVIEW],
        "row_count": len(rows),
        "preview_truncated": len(rows) > CUSTOM_SECTION_ROW_PREVIEW,
        "source_total": source_report.get("total", len(rows)),
        "metrics": source_report if kind == "metrics" else None,
    }
    return {"source_report": source_report, "headers": fields,
            "all_rows": rows, "payload": payload,
            "figure_key": figure_key, "figure": figure}


def _custom_csv_row(row, union_fields, timezone_name, generated_at,
                    any_truncated, max_rows, filters_json, selected_json):
    output = {field: q._csv_safe(row.get(field, ""))
              for field in ["section"] + union_fields}
    output.update({
        "tz": timezone_name,
        "generated_at_utc": generated_at.isoformat(),
        "generated_at_local": q._report_generated_display({
            "timezone": timezone_name, "generated_at": generated_at}),
        "report_type": "custom",
        "truncated": "true" if any_truncated else "false",
        "max_rows": max_rows,
        "filters_json": filters_json,
        "selected_sections_json": selected_json,
    })
    return output


def _accumulate_custom_section(section, key, union_fields, composite_rows,
                               section_payloads, figures):
    source_report = section["source_report"]
    fields, rows = section["headers"], section["all_rows"]
    for field in fields:
        if field not in union_fields:
            union_fields.append(field)
    for row in rows:
        composite_rows.append({"section": key, **row})
    if section["figure_key"]:
        figures[section["figure_key"]] = section["figure"]
    section_payloads.append(section["payload"])
    return (bool(source_report.get("truncated")),
            int(source_report.get("max_rows") or q.MAX_REPORT_ROWS))


def _custom_report_csv(composite_rows, union_fields, timezone_name,
                       generated_at, any_truncated, max_rows,
                       filters_json, selected_json):
    meta_fields = ["tz", "generated_at_utc", "report_type", "truncated",
                   "max_rows", "filters_json", "selected_sections_json",
                   "generated_at_local"]
    headers = ["section"] + union_fields + meta_fields
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=headers, extrasaction="ignore")
    writer.writeheader()
    for row in composite_rows:
        writer.writerow(_custom_csv_row(
            row, union_fields, timezone_name, generated_at, any_truncated,
            max_rows, filters_json, selected_json))
    return out.getvalue()


def compute_custom_report(user, filters, sections=None, tz=None):
    """Compute a bounded composite report from existing scoped report sections.

    The returned ``report['rows']`` and CSV contain the same string values.  A
    controlled ``section`` column identifies which selected component produced
    each row, avoiding silent merges of columns that mean different things in
    different source reports.
    """
    include_admin = getattr(getattr(user, "role", None), "value", "") == "admin"
    selected, dropped = normalize_builder_sections(sections, include_admin=include_admin)
    mapping = _source_mapping()
    source_cache = {}
    figures = {}
    union_fields = []
    composite_rows = []
    section_payloads = []
    any_truncated = False
    max_rows = q.MAX_REPORT_ROWS

    for key in selected:
        section = _custom_section_data(
            key, user, filters, tz, mapping, source_cache)
        truncated, section_max_rows = _accumulate_custom_section(
            section, key, union_fields, composite_rows,
            section_payloads, figures)
        any_truncated = any_truncated or truncated
        max_rows = max(max_rows, section_max_rows)

    generated_at = datetime.now(timezone.utc)
    timezone_name = getattr(tz, "key", None) or str(tz or "UTC")
    filter_snapshot = {k: str(filters.get(k, ""))[:256] for k in sorted(filters or {})
                       if str(filters.get(k, "")).strip()}
    selected_json = json.dumps(selected)
    filters_json = json.dumps(filter_snapshot, sort_keys=True)
    csv_body = _custom_report_csv(
        composite_rows, union_fields, timezone_name, generated_at,
        any_truncated, max_rows, filters_json, selected_json)
    report = {
        "generated_at": generated_at,
        "filters": filter_snapshot,
        "timezone": timezone_name,
        "rows": composite_rows,
        "total": len(composite_rows),
        "truncated": any_truncated,
        "max_rows": max_rows,
        "counting": "custom composition of selected report sections; each section uses its source report's documented counting semantics and project scope",
        "builder_sections": section_payloads,
        "selected_sections": selected,
        "dropped_sections": dropped,
        "figures": figures,
    }
    return report, csv_body, figures
