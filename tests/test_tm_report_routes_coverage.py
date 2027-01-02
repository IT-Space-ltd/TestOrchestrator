"""Behavioral branch coverage for Test Management project report routes."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from werkzeug.exceptions import BadRequest, MethodNotAllowed, NotFound

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.tm import extension_svc, link_reports, link_svc, report_routes
from testorchestrator.tm.models import (TMKeyword, TMProject, TMReportFilter,
                                        TMSuite)
from tests.conftest import login
from tests.tm_report_helpers import build_report_world


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def test_extension_contributions_and_available_reports_apply_feature_gates(
        monkeypatch):
    contributions = {"z_extension": {"label": "Extension quality"}}
    monkeypatch.setattr(extension_svc, "extension_contributions",
                        lambda kind: contributions if kind == "report_kinds" else {})

    assert report_routes.extension_report_contributions() == contributions

    def broken_contributions(_kind):
        raise RuntimeError("extension registry unavailable")

    monkeypatch.setattr(extension_svc, "extension_contributions",
                        broken_contributions)
    assert report_routes.extension_report_contributions() == {}
    monkeypatch.setattr(extension_svc, "extension_contributions",
                        lambda kind: contributions if kind == "report_kinds" else {})

    project = SimpleNamespace(id="project-1", opt_issue_tracker=False)
    link = SimpleNamespace(settings=lambda: {
        "link_cases": False, "link_releases": False})
    monkeypatch.setattr(link_svc, "active_project_link_for_tm",
                        lambda project_id: link)
    monkeypatch.setattr(link_svc, "link_area_enabled", lambda row: True)

    rows = report_routes.available_reports(project)
    assert "issues_per_case" not in rows
    assert "automation_coverage" not in rows
    assert "release_readiness" not in rows
    assert rows["z_extension"] == "Extension quality"

    link.settings = lambda: {"link_cases": True, "link_releases": True}
    rows = report_routes.available_reports(project)
    assert rows["automation_coverage"] == "Automation coverage"
    assert rows["release_readiness"] == "Release readiness"

    def broken_link_area(_project):
        raise RuntimeError("link bridge unavailable")

    monkeypatch.setattr(link_svc, "link_area_enabled", broken_link_area)
    rows = report_routes.available_reports(project)
    assert "automation_coverage" not in rows
    assert "release_readiness" not in rows


def test_entries_ctx_skips_detached_entries_and_resolves_current_cases(app):
    with app.app_context():
        world = build_report_world()

        rows = report_routes._entries_ctx(world.plan)

        case_ids = {row["case"].id for row in rows}
        assert world.cases.alpha.id in case_ids
        assert world.cases.beta.id in case_ids
        assert world.cases.gamma.id in case_ids
        assert world.cases.detached.id not in case_ids
        assert all(row["version"] is not None for row in rows)


def test_top_suite_returns_current_suite_when_parent_chain_is_broken():
    child = SimpleNamespace(id="child", parent_id="missing-parent")
    suites = {"child": child}

    assert report_routes._top_suite(
        SimpleNamespace(suite_id="child"), suites) is child
    assert report_routes._top_suite(None, suites) is None

    parent = SimpleNamespace(id="parent", parent_id=None)
    child_with_parent = SimpleNamespace(id="child-2", parent_id="parent")
    suites = {"child-2": child_with_parent, "parent": parent}
    assert report_routes._top_suite(
        SimpleNamespace(suite_id="child-2"), suites) is parent


def test_query_metric_filters_invalid_values_fail_closed(app):
    with app.app_context():
        project = TMProject(code="QMF", name="Query metric filters",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        keyword = TMKeyword(project_id=project.id, name="smoke")
        root = TMSuite(project_id=project.id, name="Root", order=1)
        db.session.add_all([keyword, root])
        db.session.flush()
        child = TMSuite(project_id=project.id, parent_id=root.id,
                        name="Child", order=1)
        db.session.add(child)
        db.session.commit()
        suites = {root.id: root, child.id: child}

        valid = report_routes._query_metric_filters(
            project, {"keyword": keyword.id, "suite": root.id,
                      "owner": " alice ", "tester": " tester ",
                      "priority": " HIGH ", "cf_field": " field ",
                      "cf_value": " ui ", "platform": " platform "}, suites)
        invalid = report_routes._query_metric_filters(
            project, {"keyword": "not-a-keyword", "suite": "not-a-suite"},
            suites)

        assert valid["keyword"] == keyword.id
        assert valid["suite_ids"] == {root.id, child.id}
        assert valid["owner"] == "alice"
        assert valid["priority"] == "high"
        assert invalid["keyword"] == "__invalid__"
        assert invalid["suite_ids"] == set()
        assert report_routes._query_metric_filters(project, {}, suites) == {
            "keyword": "", "suite_ids": None, "owner": "", "tester": "",
            "priority": "", "cf_field_id": "", "cf_value": "",
            "platform": ""}


def test_query_metric_keyword_and_custom_field_exclusion_edges():
    keyword = SimpleNamespace(id="kw-1")

    assert report_routes._query_metric_keyword_excluded(
        [keyword], "__invalid__") is True
    assert report_routes._query_metric_keyword_excluded(
        [keyword], "none") is True
    assert report_routes._query_metric_keyword_excluded(
        [keyword], "other-keyword") is True
    assert report_routes._query_metric_keyword_excluded(
        [keyword], "kw-1") is False
    assert report_routes._query_metric_keyword_excluded([], "none") is False

    case = SimpleNamespace(id="case-1")
    field = SimpleNamespace(id="field-1", type="text", default_value="")
    filters = {"cf_value": ""}
    assert report_routes._query_metric_cf_excluded(
        case, filters, [field], False, {}) is False

    filters = {"cf_value": "ui"}
    assert report_routes._query_metric_cf_excluded(
        case, filters, [], True, {}) is True
    assert report_routes._query_metric_cf_excluded(
        case, filters, [field], False,
        {"case-1": {"field-1": "ui"}}) is False
    assert report_routes._query_metric_cf_excluded(
        case, filters, [field], False,
        {"case-1": {"field-1": "backend"}}) is True


def test_signature_report_helpers_render_signed_meaning_and_empty_labels():
    signed_at = datetime(2026, 1, 4, 10, 5, tzinfo=timezone.utc)
    signature = SimpleNamespace(meaning="Verified",
                                signer_printed_name="Ada Lovelace",
                                signed_at=signed_at)

    assert report_routes._signature_report_text(signature) == (
        "Verified by Ada Lovelace at 2026-01-04T10:05:00+00:00")
    assert report_routes._signature_report_label([signature]) == (
        " — Verified by Ada Lovelace at 2026-01-04T10:05:00+00:00")
    assert report_routes._signature_report_label([]) == ""

    unsigned = SimpleNamespace(meaning="Reviewed",
                               signer_printed_name="Grace Hopper",
                               signed_at=None)
    assert report_routes._signature_report_text(unsigned).endswith(" at ")


def test_burnup_rows_empty_scope_and_normal_delegation(monkeypatch):
    plan = SimpleNamespace(platforms=[])

    assert report_routes._burnup_rows(plan, [], "build-1") == ([], 0)

    entry = {"case": SimpleNamespace(id="case-1"),
             "entry": SimpleNamespace(detached=False)}
    monkeypatch.setattr(report_routes, "_first_burnup_executions",
                        lambda plan_arg, build_id, valid_cases, platforms: {
                            ("case-1", None): object()})
    monkeypatch.setattr(report_routes, "_burnup_cumulative_rows",
                        lambda first, total: [
                            {"day": "2026-01-04", "executed": 1,
                             "total": total, "pct": 100}])

    rows, total = report_routes._burnup_rows(plan, [entry], "build-1")
    assert total == 1
    assert rows == [{"day": "2026-01-04", "executed": 1,
                     "total": 1, "pct": 100}]


def test_issue_link_helpers_filter_builds_visibility_and_disabled_maps(
        app, monkeypatch):
    with app.app_context():
        world = build_report_world()

        all_links = report_routes._plan_issue_links(world.plan)
        assert {link.external_id for link in all_links} == {
            "RRC-1", "RRC-2", "ORC-9"}
        limited = report_routes._plan_issue_links(
            world.plan, [world.inactive_build.id])
        assert limited == []
        assert report_routes._plan_issue_links(world.plan, []) == []

        from testorchestrator.tm import issue_svc
        monkeypatch.setattr(
            issue_svc, "issue_link_visible",
            lambda user, link: link.external_id != "ORC-9")
        visible = report_routes._plan_issue_links(
            world.plan, user=world.admin)
        assert {link.external_id for link in visible} == {"RRC-1", "RRC-2"}

        monkeypatch.setattr(
            report_routes, "_plan_issue_links",
            lambda plan, build_ids=None, user=None: [
                SimpleNamespace(case_id="case-1", execution_id="execution-1")])
        assert report_routes._issue_map_by_case(world.plan, True) == {
            "case-1": [SimpleNamespace(case_id="case-1",
                                       execution_id="execution-1")]}
        assert report_routes._issue_map_by_case(world.plan, False) == {}
        assert report_routes._issue_map_by_execution(world.plan, True) == {
            "execution-1": [SimpleNamespace(case_id="case-1",
                                            execution_id="execution-1")]}
        assert report_routes._issue_map_by_execution(world.plan, False) == {}


def test_issues_per_case_visibility_fallbacks_and_project_option(app,
                                                                monkeypatch):
    with app.app_context():
        world = build_report_world()
        from testorchestrator.tm import issue_svc
        monkeypatch.setattr(issue_svc, "issue_link_visible",
                            lambda user, link: True)

        computation = report_routes.ReportComputation(
            world.project, world.plan, {"build": world.build.id}, world.admin)
        computation.entries.append({
            "entry": SimpleNamespace(id="missing-entry"), "case": None,
            "version": None})

        data = computation.issues_per_case()

        rows_by_identifier = {
            row["case"].identifier: row for row in data["issue_rows"]}
        assert world.cases.alpha.identifier in rows_by_identifier
        assert world.cases.orphan.identifier in rows_by_identifier
        assert world.cases.other.identifier not in rows_by_identifier
        orphan_row = rows_by_identifier[world.cases.orphan.identifier]
        assert orphan_row["issue_count"] == 1
        assert "RRC-2" in orphan_row["issues"]
        alpha_row = rows_by_identifier[world.cases.alpha.identifier]
        assert "RRC-1" in alpha_row["issues"]
        assert data["headers"] == [
            "identifier", "title", "issue count",
            report_routes.LINKED_ISSUES_LABEL]
        assert all(len(row) == 4 for row in data["rows"])

        world.project.opt_issue_tracker = False
        with pytest.raises(NotFound):
            computation.issues_per_case()


def test_static_rows_revision_flags_and_platform_matrix_edges():
    case = SimpleNamespace(id="case-1", identifier="RRC-TC-0001")
    version = SimpleNamespace(title="Alpha report case")
    row = {"case": case, "version": version, "status": "failed",
           "executor": "tester", "notes": "notes", "issues": "RRC-1"}

    assert report_routes.ReportComputation._case_status_csv_row(row, True) == [
        "RRC-TC-0001", "Alpha report case", "failed", "tester", "notes",
        "RRC-1"]
    assert report_routes.ReportComputation._case_status_csv_row(row, False) == [
        "RRC-TC-0001", "Alpha report case", "failed", "tester", "notes"]

    requirement_row = {
        "outdated_links": 1, "link_rows": [{"covered_version": 2}],
        "req": SimpleNamespace(current_version=4)}
    assert report_routes.ReportComputation._requirement_revision_flag(
        requirement_row) == "covered at revision 2, current revision 4"
    requirement_row["outdated_links"] = 0
    assert report_routes.ReportComputation._requirement_revision_flag(
        requirement_row) == ""

    computation = report_routes.ReportComputation.__new__(
        report_routes.ReportComputation)
    computation.entries = [{"case": case, "version": version}]
    platforms = [SimpleNamespace(id="platform-1", name="Linux"),
                 SimpleNamespace(id="platform-2", name="Windows")]
    computation.platforms = platforms
    execution = SimpleNamespace(status=SimpleNamespace(value="passed"))
    computation.eff = (
        lambda case_id, pid=None: execution if pid == "platform-1" else None)

    data = computation.platform_matrix()
    assert data["matrix"][0]["cells"] == ["passed", "not run"]
    assert data["headers"] == ["identifier", "title", "Linux", "Windows"]
    assert data["rows"] == [[
        "RRC-TC-0001", "Alpha report case", "passed", "not run"]]


def test_execution_history_filter_and_header_combinations():
    computation = report_routes.ReportComputation.__new__(
        report_routes.ReportComputation)
    computation.include_inactive = False
    inactive_build = SimpleNamespace(active=False)
    active_build = SimpleNamespace(active=True)
    execution_with_item = SimpleNamespace(inventory_item_id="item-1")
    execution_without_item = SimpleNamespace(inventory_item_id=None)

    assert computation._execution_history_included(
        execution_without_item, inactive_build, "") is False
    assert computation._execution_history_included(
        execution_with_item, active_build, "none") is False
    assert computation._execution_history_included(
        execution_without_item, active_build, "item-1") is False
    assert computation._execution_history_included(
        execution_with_item, active_build, "item-1") is True
    computation.include_inactive = True
    assert computation._execution_history_included(
        execution_without_item, inactive_build, "") is True

    base = ["when_local", "when_utc", "timezone", "identifier", "build",
            "result", "origin", "executor"]
    signatures = ["notes", "signature meanings", "signature signers",
                  "signature signed at utc"]
    assert report_routes.ReportComputation._execution_history_headers(
        False, False) == base + signatures
    assert report_routes.ReportComputation._execution_history_headers(
        True, False) == base + ["inventory item"] + signatures
    assert report_routes.ReportComputation._execution_history_headers(
        False, True) == base + signatures + [
            report_routes.LINKED_ISSUES_LABEL]
    assert report_routes.ReportComputation._execution_history_headers(
        True, True) == (base + ["inventory item"] + signatures
                        + [report_routes.LINKED_ISSUES_LABEL])


def test_remaining_assignment_time_uses_assignee_for_not_run_entries(app):
    with app.app_context():
        world = build_report_world()
        computation = report_routes.ReportComputation(
            world.project, world.plan, {"build": world.build.id}, world.admin)
        gamma_row = next(row for row in computation.entries
                         if row["case"].id == world.cases.gamma.id)

        assert computation._remaining_assignment_username(gamma_row) == "tester"
        per_tester = {}
        computation._accumulate_remaining_tester_time(per_tester)

        assert per_tester["tester"]["rem"] == 45
        data = computation.time_summary()
        assert ["tester", 0, 2.0, 45] in data["per_tester_t"]

        computation.entries = [{
            "case": SimpleNamespace(id="done-case", estimated_minutes=12),
            "entry": SimpleNamespace(id="done-entry")}]
        computation.eff = lambda case_id, pid=None: object()
        already_run = {}
        computation._accumulate_remaining_tester_time(already_run)
        assert already_run == {}


def test_compute_dispatches_known_kind_and_rejects_unknown_kind(app):
    computation = report_routes.ReportComputation.__new__(
        report_routes.ReportComputation)
    computation.plan_status = lambda: {"ok": True}

    assert computation.compute("plan_status") == {"ok": True}
    with app.app_context(), pytest.raises(BadRequest):
        computation.compute("not-a-report")


def test_preset_lookup_report_export_args_and_request_validation(app,
                                                                monkeypatch):
    with app.app_context():
        project = TMProject(code="PRV", name="Preset validation",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        valid = TMReportFilter(project_id=project.id,
                               report_kind="query_metrics",
                               name="Smoke", filters_json='{"owner":"alice"}',
                               created_by="admin")
        wrong_kind = TMReportFilter(project_id=project.id,
                                    report_kind="plan_status", name="Wrong",
                                    created_by="admin")
        db.session.add_all([valid, wrong_kind])
        db.session.commit()

        assert report_routes._preset_or_404(project, valid.id) is valid
        with pytest.raises(NotFound):
            report_routes._preset_or_404(project, "missing")
        with pytest.raises(NotFound):
            report_routes._preset_or_404(project, wrong_kind.id)

    assert report_routes._report_export_args(object()) == {}
    exported = report_routes._report_export_args({
        "csrf_token": "secret", "action": "save", "format": "csv",
        "report": "query_metrics", "preset": "preset", "owner": " alice ",
        "empty": "", "long": "x" * 600})
    assert exported == {"owner": "alice", "long": "x" * 512}

    visible = {"plan_status": "Plan status", "extension": "Extension"}
    monkeypatch.setattr(report_routes, "available_reports",
                        lambda project: visible)
    monkeypatch.setattr(report_routes, "extension_report_contributions",
                        lambda: {"extension": {"label": "Extension"}})
    project = SimpleNamespace(id="project-1")
    assert report_routes._validate_report_request(project, "plan_status") is visible
    assert report_routes._validate_report_request(project, "extension") is visible
    with pytest.raises(BadRequest):
        report_routes._validate_report_request(project, "unknown")
    with pytest.raises(NotFound):
        report_routes._validate_report_request(project, "automation_coverage")


def test_deliver_report_export_method_format_and_success_paths(app,
                                                              monkeypatch):
    project = SimpleNamespace(id="project-1")
    plan = SimpleNamespace(id="plan-1")
    data = {"headers": ["h"], "rows": [["v"]]}
    monkeypatch.setattr(report_routes, "build_report_content",
                        lambda *args: {"title": "Report", "body": args})
    monkeypatch.setattr(report_routes, "validate_format",
                        lambda value: value)

    captured = {}

    def deliver(user, project_arg, document_kind, title, export_format,
                payload, content, **kwargs):
        captured.update({
            "project": project_arg, "document_kind": document_kind,
            "title": title, "format": export_format, "payload": payload,
            "content": content, "kwargs": kwargs})
        return "delivered"

    monkeypatch.setattr(report_routes, "deliver_document", deliver)

    with app.test_request_context("/reports", method="GET"):
        with pytest.raises(MethodNotAllowed):
            report_routes._deliver_report_export(
                project, plan, "plan_status", {}, data, "pdf")

    def invalid_format(_value):
        raise ValueError("unsupported")

    monkeypatch.setattr(report_routes, "validate_format", invalid_format)
    with app.test_request_context("/reports", method="GET"):
        with pytest.raises(BadRequest):
            report_routes._deliver_report_export(
                project, plan, "plan_status", {}, data, "csv")

    monkeypatch.setattr(report_routes, "validate_format", lambda value: value)
    with app.test_request_context("/reports", method="POST"):
        result = report_routes._deliver_report_export(
            project, plan, "plan_status",
            {"owner": "alice", "csrf_token": "hidden", "empty": ""},
            data, "csv")

    assert result == "delivered"
    assert captured["project"] is project
    assert captured["document_kind"] == "report"
    assert captured["format"] == "csv"
    assert captured["payload"]["args"] == {"owner": "alice"}
    assert captured["kwargs"]["plan"] is plan
    assert captured["kwargs"]["allow_background"] is True
    assert captured["kwargs"]["persist"] is True


def test_compute_link_report_permission_gates_and_dispatch(app, monkeypatch):
    project = SimpleNamespace(id="project-1")
    user = SimpleNamespace(username="tester")
    link = SimpleNamespace(settings=lambda: {
        "link_cases": True, "link_releases": True})
    monkeypatch.setattr(link_svc, "active_project_link_for_tm",
                        lambda project_id: link)
    monkeypatch.setattr(link_svc, "link_area_enabled", lambda row: True)
    monkeypatch.setattr(link_reports, "automation_coverage_report",
                        lambda project_arg, link_arg, user=None:
                        ("automation", project_arg, link_arg, user))
    monkeypatch.setattr(link_reports, "release_readiness_report",
                        lambda project_arg, link_arg, user=None:
                        ("release", project_arg, link_arg, user))

    with app.app_context():
        monkeypatch.setattr(link_svc, "link_area_enabled", lambda row: False)
        with pytest.raises(NotFound):
            report_routes._compute_link_report(
                project, "automation_coverage", user)

        monkeypatch.setattr(link_svc, "link_area_enabled", lambda row: True)
        monkeypatch.setattr(link_svc, "active_project_link_for_tm",
                            lambda project_id: None)
        with pytest.raises(NotFound):
            report_routes._compute_link_report(
                project, "automation_coverage", user)

        monkeypatch.setattr(link_svc, "active_project_link_for_tm",
                            lambda project_id: link)
        assert report_routes._compute_link_report(
            project, "automation_coverage", user) == (
                "automation", project, link, user)
        assert report_routes._compute_link_report(
            project, "release_readiness", user) == (
                "release", project, link, user)

        link.settings = lambda: {"link_cases": False, "link_releases": True}
        with pytest.raises(NotFound):
            report_routes._compute_link_report(
                project, "automation_coverage", user)
        link.settings = lambda: {"link_cases": True, "link_releases": False}
        with pytest.raises(NotFound):
            report_routes._compute_link_report(
                project, "release_readiness", user)

        link.settings = lambda: {"link_cases": True, "link_releases": True}
        proxy_user = SimpleNamespace(username="proxy-user")
        monkeypatch.setattr(report_routes, "current_user", proxy_user)
        assert report_routes._compute_link_report(
            project, "automation_coverage", None)[3] is proxy_user


def test_plan_chart_png_rejects_unknown_and_downloads_null_or_rendered_chart(
        client, app, monkeypatch):
    with app.app_context():
        world = build_report_world()
        ids = {"project": world.project.id, "plan": world.plan.id}

    login(client, "admin")
    rendered = []

    def render(figure, key=None):
        rendered.append((figure, key))
        return b"\x89PNG\r\n\x1a\nfake-png"

    from testorchestrator.reporting import chart_render
    monkeypatch.setattr(chart_render, "render_figure_png", render)

    base = (f"/tm/projects/{ids['project']}/plans/{ids['plan']}/charts")
    assert client.get(f"{base}/unknown.png").status_code == 404

    null_response = client.get(f"{base}/milestones.png")
    assert null_response.status_code == 200
    assert null_response.mimetype == "image/png"
    assert null_response.data.startswith(b"\x89PNG")
    assert rendered[-1][1] == "milestones"
    assert rendered[-1][0] == '{"data": [], "layout": {}}'
    assert "attachment" in null_response.headers["Content-Disposition"]

    rendered_response = client.get(f"{base}/overall_status.png")
    assert rendered_response.status_code == 200
    assert rendered[-1][1] == "overall_status"
    assert rendered[-1][0] != '{"data": [], "layout": {}}'
