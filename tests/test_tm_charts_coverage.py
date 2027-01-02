"""Behavioral coverage for Test Management report chart figure builders."""

import json

from testorchestrator.tm import charts


def figure(payload):
    return json.loads(payload)


def test_layout_uses_export_safe_margin_and_merges_axes():
    layout = charts._layout(
        "Milestone completion", 321,
        barmode="group", xaxis={"title": "Percent"})

    assert layout["title"] == {"text": "Milestone completion"}
    assert layout["height"] == 321
    assert layout["margin"] == {"l": 48, "r": 14, "t": 42, "b": 48}
    assert layout["barmode"] == "group"
    assert layout["xaxis"] == {"title": "Percent"}


def test_status_pie_returns_null_for_empty_or_zero_only_counts():
    assert figure(charts.status_pie_figure({})) is None
    assert figure(charts.status_pie_figure(
        {"passed": 0, "failed": 0, "not run": 0})) is None


def test_status_pie_uses_fixed_status_order_colors_and_count_semantics():
    payload = figure(charts.status_pie_figure(
        {"passed": "4", "failed": 2, "blocked": 1, "obsolete": 99},
        title="Latest results"))

    assert payload is not None
    assert len(payload["data"]) == 1
    trace = payload["data"][0]
    assert trace["type"] == "pie"
    assert trace["name"] == charts.EXECUTION_UNITS_LABEL
    assert trace["labels"] == list(charts.STATUSES)
    assert trace["values"] == [0, 4, 2, 1, 0]
    assert trace["marker"]["colors"] == [
        charts.STATUS_COLORS[status] for status in charts.STATUSES]
    assert trace["hovertemplate"] == "%{label}: %{value} (%{percent})<extra></extra>"
    assert trace["textinfo"] == "label+percent"
    assert payload["layout"]["title"]["text"] == "Latest results"
    assert payload["layout"]["height"] == 300
    assert payload["layout"]["margin"]["t"] == 42


def test_stacked_bar_returns_null_without_positive_total_rows():
    assert figure(charts.status_stacked_bar_figure([], "Empty")) is None
    assert figure(charts.status_stacked_bar_figure(
        [{"label": "Zero", "total": 0, "counts": {"passed": 0}}],
        "Empty")) is None


def test_stacked_bar_flattens_group_rows_in_fixed_status_order():
    rows = [
        {"label": "Regression", "total": 7,
         "counts": {"passed": 4, "failed": 2, "skipped": 1}},
        {"label": "Smoke", "total": 3,
         "counts": {"not run": 2, "blocked": 1}},
        {"label": "Empty", "total": 0, "counts": {"passed": 0}},
    ]

    payload = figure(charts.status_stacked_bar_figure(
        rows, "Suites", label_axis="Top-level suite"))

    assert payload is not None
    assert [trace["name"] for trace in payload["data"]] == list(charts.STATUSES)
    assert [trace["type"] for trace in payload["data"]] == ["bar"] * 5
    assert [trace["orientation"] for trace in payload["data"]] == ["h"] * 5
    assert [trace["y"] for trace in payload["data"]] == [
        ["Regression", "Smoke"]] * 5
    assert [trace["x"] for trace in payload["data"]] == [
        [0, 2], [4, 0], [2, 0], [0, 1], [1, 0]]
    assert [trace["marker"]["color"] for trace in payload["data"]] == [
        charts.STATUS_COLORS[status] for status in charts.STATUSES]
    assert payload["layout"]["title"]["text"] == "Suites"
    assert payload["layout"]["barmode"] == "stack"
    assert payload["layout"]["xaxis"] == {
        "title": charts.EXECUTION_UNITS_LABEL}
    assert payload["layout"]["yaxis"] == {
        "title": "Top-level suite", "automargin": True,
        "categoryorder": "total ascending"}


def test_stacked_bar_height_grows_for_many_groups():
    rows = [
        {"label": f"Suite {number}", "total": 1, "counts": {"passed": 1}}
        for number in range(5)
    ]

    payload = figure(charts.status_stacked_bar_figure(rows, "Many suites"))

    assert payload["layout"]["height"] == 320


def test_burnup_returns_null_without_rows_or_scope():
    rows = [{"day": "2027-01-01", "executed": 1}]
    assert figure(charts.burnup_figure([], 3)) is None
    assert figure(charts.burnup_figure(rows, 0)) is None


def test_burnup_compares_cumulative_execution_with_total_scope():
    rows = [
        {"day": "2027-01-01", "executed": 2},
        {"day": "2027-01-02", "executed": 5},
    ]

    payload = figure(charts.burnup_figure(rows, 6, title="Execution burn-up"))

    assert payload is not None
    executed, scope = payload["data"]
    assert executed["type"] == "scatter"
    assert executed["mode"] == "lines+markers"
    assert executed["name"] == "Executed execution units"
    assert executed["x"] == ["2027-01-01", "2027-01-02"]
    assert executed["y"] == [2, 5]
    assert executed["line"]["color"] == charts.STATUS_COLORS["passed"]
    assert scope["mode"] == "lines"
    assert scope["name"] == "Total scope"
    assert scope["x"] == executed["x"]
    assert scope["y"] == [6, 6]
    assert scope["line"] == {
        "color": charts.STATUS_COLORS[charts.NOT_RUN_STATUS], "dash": "dash"}
    assert payload["layout"]["title"]["text"] == "Execution burn-up"
    assert payload["layout"]["height"] == 285
    assert payload["layout"]["yaxis"] == {
        "title": charts.EXECUTION_UNITS_LABEL, "range": [0, 7]}


def test_milestone_returns_null_without_goal_rows():
    assert figure(charts.milestone_figure([])) is None
    assert figure(charts.milestone_figure(
        [{"label": "No goal", "pct": 50, "goal": None}])) is None


def test_milestone_pairs_completion_and_zero_valued_goals_by_category():
    rows = [
        {"label": "Release 2.9 / high", "pct": 75, "goal": 80},
        {"label": "Release 2.9 / low", "pct": 0, "goal": 0},
        {"label": "No goal", "pct": 50, "goal": None},
    ]

    payload = figure(charts.milestone_figure(rows, title="Milestones"))

    assert payload is not None
    completion, goal = payload["data"]
    labels = ["Release 2.9 / high", "Release 2.9 / low"]
    assert completion["type"] == "bar"
    assert completion["orientation"] == "h"
    assert completion["name"] == "Completion %"
    assert completion["x"] == [75, 0]
    assert completion["y"] == labels
    assert completion["marker"] == {"color": "#1565c0"}
    assert goal["name"] == "Goal %"
    assert goal["x"] == [80, 0]
    assert goal["y"] == labels
    assert goal["marker"] == {"color": "#90a4ae"}
    assert payload["layout"]["title"]["text"] == "Milestones"
    assert payload["layout"]["barmode"] == "group"
    assert payload["layout"]["xaxis"] == {"title": "Percent", "range": [0, 100]}
    assert payload["layout"]["yaxis"] == {"automargin": True}
    assert payload["layout"]["height"] == 260
