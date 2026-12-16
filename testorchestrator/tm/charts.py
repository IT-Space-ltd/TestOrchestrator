"""Test Management Plotly figure builders (REP-36).

Aggregation happens in ``report_routes``; this module only turns already
permission-scoped aggregates into figure JSON for the vendored Plotly asset
and the existing server-side PNG rasterizer (ARC-03/INF-13).
"""

from ..charts import _fig

NOT_RUN_STATUS = "not run"
EXECUTION_UNITS_LABEL = "Execution units"

STATUSES = (NOT_RUN_STATUS, "passed", "failed", "blocked", "skipped")
STATUS_COLORS = {
    NOT_RUN_STATUS: "#757575",
    "passed": "#2e7d32",
    "failed": "#c62828",
    "blocked": "#ef6c00",
    "skipped": "#1565c0",
}


def _layout(title, height, **extra):
    """Layout with enough top room for the exported/in-chart title."""
    layout = {"title": {"text": title}, "height": height,
              "margin": {"l": 48, "r": 14, "t": 42, "b": 48}}
    layout.update(extra)
    return layout


def status_pie_figure(counts, title="Overall status") -> str:
    """Pie chart of the latest-effective status distribution."""
    values = [int(counts.get(status, 0)) for status in STATUSES]
    if not any(values):
        return "null"
    trace = {
        "type": "pie",
        "name": EXECUTION_UNITS_LABEL,
        "labels": list(STATUSES),
        "values": values,
        "marker": {"colors": [STATUS_COLORS[s] for s in STATUSES]},
        "hovertemplate": "%{label}: %{value} (%{percent})<extra></extra>",
        "textinfo": "label+percent",
    }
    return _fig([trace], _layout(title, 300))


def status_stacked_bar_figure(metric_rows, title, label_axis="Group") -> str:
    """Horizontal latest-result stacked bars for grouped metric rows."""
    rows = [row for row in metric_rows if row.get("total")]
    if not rows:
        return "null"
    labels = [row["label"] for row in rows]
    traces = []
    for status in STATUSES:
        traces.append({
            "type": "bar",
            "orientation": "h",
            "name": status,
            "x": [row["counts"].get(status, 0) for row in rows],
            "y": labels,
            "marker": {"color": STATUS_COLORS[status]},
        })
    return _fig(traces, _layout(
        title, max(260, 42 * len(rows) + 110), barmode="stack",
        xaxis={"title": EXECUTION_UNITS_LABEL},
        yaxis={"title": label_axis, "automargin": True,
               "categoryorder": "total ascending"}))


def burnup_figure(rows, total, title="Executed cases over time") -> str:
    """Burn-up of first-executed execution units against the total scope."""
    if not rows or not total:
        return "null"
    days = [row["day"] for row in rows]
    traces = [
        {"type": "scatter", "mode": "lines+markers",
         "name": "Executed execution units",
         "x": days, "y": [row["executed"] for row in rows],
         "line": {"color": STATUS_COLORS["passed"]}},
        {"type": "scatter", "mode": "lines",
         "name": "Total scope",
         "x": days, "y": [total for _row in rows],
         "line": {"color": STATUS_COLORS[NOT_RUN_STATUS], "dash": "dash"}},
    ]
    return _fig(traces, _layout(
        title, 285,
        yaxis={"title": EXECUTION_UNITS_LABEL,
               "range": [0, max(total + 1, 1)]}))


def milestone_figure(rows, title="Milestone completion") -> str:
    """Goal/completion percentage bars for milestone scopes.

    ``rows`` is already flattened as {label, pct, goal}; prioritised plans
    can therefore contribute one bar pair per priority class without losing
    the scope in the category label.
    """
    rows = [row for row in rows if row.get("goal") is not None]
    if not rows:
        return "null"
    labels = [row["label"] for row in rows]
    traces = [
        {"type": "bar", "orientation": "h", "name": "Completion %",
         "x": [row["pct"] for row in rows], "y": labels,
         "marker": {"color": "#1565c0"}},
        {"type": "bar", "orientation": "h", "name": "Goal %",
         "x": [row["goal"] for row in rows], "y": labels,
         "marker": {"color": "#90a4ae"}},
    ]
    return _fig(traces, _layout(
        title, max(260, 42 * len(rows) + 110), barmode="group",
        xaxis={"title": "Percent", "range": [0, 100]},
        yaxis={"automargin": True}))
