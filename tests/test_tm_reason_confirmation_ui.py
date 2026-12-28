"""T91 — shared audited-reason confirmation UX regression tests."""

import ast
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.audit_catalogue import (
    BASE_MANDATORY_REASON_CODES, canonical_event_code)
from testorchestrator.execution import Runner
from testorchestrator.extensions import db
from testorchestrator.tm.models import (TMCustomField, TMPlan, TMProject,
                                        TMReportFilter, TMTestCase)
from tests.conftest import login

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_ROOTS = (
    ROOT / "testorchestrator" / "templates",
    ROOT / "testorchestrator" / "tm" / "templates",
)
SHARED_REASON_TEMPLATE = ROOT / "testorchestrator" / "templates" / "shared" / "_reason_confirm.html"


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
def project(client, app):
    with app.app_context():
        row = TMProject(code="RUI", name="Reason UI", owner="admin",
                        created_by="admin")
        db.session.add(row)
        db.session.commit()
        project_id = row.id
    login(client, "admin")
    return project_id


def _product_templates():
    for root in TEMPLATE_ROOTS:
        yield from sorted(root.rglob("*.html"))


def test_reason_inputs_are_only_defined_by_the_shared_component():
    """No product template renders its own permanent reason input."""
    offenders = []
    input_re = re.compile(r"<input\b[^>]*\bname=[\"']reason[\"']", re.I | re.S)
    placeholder_re = re.compile(r"placeholder=[\"'][^\"']*reason", re.I)
    inline_form_re = re.compile(
        r"<form\b[^>]*class=[\"'][^\"']*inline[^\"']*[\"'][\s\S]*?</form>", re.I)
    inline_reason_comment_re = re.compile(
        r"<(?:input|textarea)\b[^>]*\bname=[\"'][^\"']*(?:reason|comment)[^\"']*[\"']",
        re.I | re.S)
    for path in _product_templates():
        if path == SHARED_REASON_TEMPLATE:
            continue
        text = path.read_text(encoding="utf-8")
        if input_re.search(text) or placeholder_re.search(text):
            offenders.append(str(path.relative_to(ROOT)))
        for form in inline_form_re.finditer(text):
            if inline_reason_comment_re.search(form.group(0)):
                offenders.append(str(path.relative_to(ROOT)) + " (inline reason/comment field)")
    assert offenders == []

    adopted = (
        "testorchestrator/tm/templates/tm/case_detail.html",
        "testorchestrator/tm/templates/tm/execute.html",
        "testorchestrator/tm/templates/tm/plan_detail.html",
        "testorchestrator/tm/templates/tm/spec_tree.html",
        "testorchestrator/templates/portal/project_detail.html",
        "testorchestrator/templates/portal/execution_detail.html",
        "testorchestrator/templates/system/users.html",
        "testorchestrator/templates/system/network.html",
    )
    for relative in adopted:
        path = ROOT / relative
        assert "reason_ui.reason_confirm" in path.read_text(encoding="utf-8"), relative


def test_shared_reason_confirmation_is_progressively_enhanced_and_accessible():
    template = SHARED_REASON_TEMPLATE.read_text(encoding="utf-8")
    assert "<details" in template
    assert "<summary" in template
    assert "<label>" in template
    assert 'name="{{ reason_name }}"' in template
    assert "required" in template
    assert 'minlength="{{ minlength }}"' in template
    assert "comment" in template
    assert "confirm_label" in template

    base = (ROOT / "testorchestrator" / "templates" / "base.html").read_text(encoding="utf-8")
    assert 'js/reason-confirm.js' in base
    assert "<script>" not in base

    script = (ROOT / "testorchestrator" / "static" / "js" / "reason-confirm.js").read_text(encoding="utf-8")
    for expected in (
        "Escape", "focus()", "requestSubmit", "data-reason-confirm",
        "aria-modal", "event.key !== \"Tab\"", "closeModal",
    ):
        assert expected in script


class _ReasonInputLocations(HTMLParser):
    def __init__(self):
        super().__init__()
        self.details_depth = 0
        self.reason_inputs = []
        self.shared_confirmations = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "details":
            self.details_depth += 1
            if "data-reason-confirm" in attrs:
                self.shared_confirmations += 1
        if tag == "input" and attrs.get("name") == "reason":
            self.reason_inputs.append({
                "inside_details": self.details_depth > 0,
                "required": "required" in attrs,
                "minlength": attrs.get("minlength"),
            })

    def handle_endtag(self, tag):
        if tag == "details" and self.details_depth:
            self.details_depth -= 1


def test_rendered_case_detail_keeps_reason_inputs_inside_confirmation_steps(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Reason confirmation rendering", "execution_type": "manual"},
        follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        case_id = case.id

    response = client.get(f"/tm/projects/{project}/cases/{case_id}")
    assert response.status_code == 200
    parser = _ReasonInputLocations()
    parser.feed(response.get_data(as_text=True))
    assert parser.shared_confirmations > 0
    assert parser.reason_inputs, "audited actions must still collect reasons"
    assert all(row["inside_details"] for row in parser.reason_inputs)
    assert any(row["required"] and row["minlength"] == "10"
               for row in parser.reason_inputs)


def test_case_delete_still_refuses_missing_or_short_reason(client, app, project):
    client.post(f"/tm/projects/{project}/cases/new", data={
        "title": "Reason protected delete", "execution_type": "manual"},
        follow_redirects=True)
    with app.app_context():
        case = TMTestCase.query.filter_by(project_id=project).one()
        case_id = case.id

    for payload in ({}, {"reason": "short"}):
        response = client.post(
            f"/tm/projects/{project}/cases/{case_id}/delete",
            data=payload, follow_redirects=True)
        assert b"at least 10 characters" in response.data
        with app.app_context():
            assert db.session.get(TMTestCase, case_id) is not None

    response = client.post(
        f"/tm/projects/{project}/cases/{case_id}/delete",
        data={"reason": "obsolete verification target"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(TMTestCase, case_id) is None


def _literal_route_methods(decorator):
    if not (isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr == "route"):
        return None
    methods = []
    for keyword in decorator.keywords:
        if keyword.arg == "methods" and isinstance(
                keyword.value, (ast.List, ast.Tuple)):
            methods = [item.value for item in keyword.value.elts
                       if isinstance(item, ast.Constant)]
    return methods


def _is_post_route(node):
    for decorator in node.decorator_list:
        methods = _literal_route_methods(decorator)
        if methods is not None and (not methods or "POST" in methods):
            return True
    return False


def _audit_call_name(node):
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _literal_mandatory_audit_code(node):
    if not isinstance(node, ast.Call):
        return ""
    call_name = _audit_call_name(node)
    if (call_name not in ("record_audit", "write_audit_record")
            or len(node.args) < 2
            or not isinstance(node.args[1], ast.Constant)):
        return ""
    code = canonical_event_code(str(node.args[1].value))
    return code if code in BASE_MANDATORY_REASON_CODES else ""


def _mandatory_audit_codes(node):
    codes = set()
    for child in ast.walk(node):
        code = _literal_mandatory_audit_code(child)
        if code:
            codes.add(code)
    return codes


def _post_endpoint_codes(tree):
    endpoints = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not _is_post_route(node):
            continue
        codes = _mandatory_audit_codes(node)
        if codes:
            endpoints[node.name] = codes
    return endpoints


def _parsed_product_python_trees():
    source_root = ROOT / "testorchestrator"
    for path in sorted(source_root.rglob("*.py")):
        try:
            yield ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue


def _literal_mandatory_post_endpoints():
    endpoints = {}
    for tree in _parsed_product_python_trees():
        endpoints.update(_post_endpoint_codes(tree))
    endpoints.setdefault("database_pg_activate", {"settings.changed"})
    return endpoints


def _forms_by_endpoint():
    form_re = re.compile(r"<form\b[\s\S]*?</form>", re.I)
    endpoint_re = re.compile(
        r"url_for\(['\"](?:[A-Za-z0-9_]+\.)?([A-Za-z0-9_]+)['\"]")
    forms = {}
    for path in _product_templates():
        text = path.read_text(encoding="utf-8")
        for match in form_re.finditer(text):
            block = match.group(0)
            for endpoint in set(endpoint_re.findall(block)):
                forms.setdefault(endpoint, []).append((path, block))
    return forms


def _form_collects_reason(block):
    shared = ("reason_ui.reason_confirm" in block
              or "reason_ui.reason_fields" in block)
    direct_reason = re.search(
        r"<input\b[^>]*\bname=[\"']reason[\"']", block, re.I | re.S)
    return bool(shared or direct_reason)


def _implicit_template_reason_missing(endpoint, relative):
    text = (ROOT / relative).read_text(encoding="utf-8")
    if "reason_ui.reason_confirm" in text:
        return []
    return [endpoint + " (implicit form)"]


def _unmatched_endpoint(endpoint, rows, no_browser_form):
    if rows or endpoint in no_browser_form:
        return []
    return [endpoint]


def _forms_missing_reason(endpoint, rows):
    return [f"{endpoint} in {path.relative_to(ROOT)}"
            for path, block in rows if not _form_collects_reason(block)]


def test_every_enforced_browser_mutation_form_collects_a_reason():
    endpoints = _literal_mandatory_post_endpoints()
    forms = _forms_by_endpoint()
    implicit_templates = {
        "home_settings": "testorchestrator/tm/templates/tm/home_settings.html",
        "watch_settings": "testorchestrator/tm/templates/tm/watch_settings.html",
    }
    no_browser_form = {"delete_report_filter"}
    missing = []
    unmatched = []
    for endpoint in sorted(endpoints):
        if endpoint in implicit_templates:
            missing.extend(_implicit_template_reason_missing(
                endpoint, implicit_templates[endpoint]))
            continue
        rows = forms.get(endpoint, [])
        unmatched.extend(_unmatched_endpoint(endpoint, rows, no_browser_form))
        missing.extend(_forms_missing_reason(endpoint, rows))
    assert unmatched == []
    assert missing == []


def _form_fragment(document, action_suffix):
    action_match = re.search(
        r"<form\b[^>]*\baction=[\"']([^\"']*" + re.escape(action_suffix) +
        r")[\"']", document, re.I)
    assert action_match, action_suffix
    start = action_match.start()
    end = document.find("</form>", action_match.end())
    assert end > start
    return action_match.group(1), document[start:end + len("</form>")]


def _infrastructure_runner(app, **fields):
    with app.app_context():
        runner = Runner(**fields)
        db.session.add(runner)
        db.session.commit()
        return runner.id


def test_rendered_infrastructure_forms_collect_and_submit_required_reasons(
        client, app, monkeypatch):
    login(client, "admin")
    ssh_id = _infrastructure_runner(
        app, name="ssh-reason-ui", target_type="ssh", connection_mode="remote",
        ssh_host="192.0.2.10", ssh_port=22, ssh_username="runner",
        ssh_credential_ref="ssh-test", check_status="unverified",
        check_error="SHA256:Displayed")
    worker_id = _infrastructure_runner(
        app, name="worker-reason-ui", target_type="buildbot-worker",
        connection_mode="remote")

    response = client.get("/system/infrastructure")
    assert response.status_code == 200
    document = response.get_data(as_text=True)
    hostkey_action, hostkey_form = _form_fragment(
        document, f"/system/infrastructure/runners/{ssh_id}/approve-hostkey")
    secret_action, secret_form = _form_fragment(
        document, f"/system/infrastructure/runners/{worker_id}/issue-bb-secret")
    for fragment in (hostkey_form, secret_form):
        assert "data-reason-confirm" in fragment
        assert 'name="reason"' in fragment
        assert 'minlength="10"' in fragment
        assert "required" in fragment

    import testorchestrator.ssh_check as ssh_check
    monkeypatch.setattr(
        ssh_check, "probe_host_key",
        lambda host, port: ("ssh-ed25519", "SHA256:Displayed"))
    monkeypatch.setattr(
        "testorchestrator.buildbot_cfg.sync",
        lambda: {"workers": 1, "targets": 1})

    missing_hostkey = client.post(hostkey_action, data={
        "fingerprint": "SHA256:Displayed"}, follow_redirects=False)
    assert missing_hostkey.status_code == 400
    with app.app_context():
        assert db.session.get(Runner, ssh_id).ssh_host_key_fingerprint == ""

    approved = client.post(hostkey_action, data={
        "fingerprint": "SHA256:Displayed",
        "reason": "verified fingerprint with the host administrator"},
        follow_redirects=True)
    assert approved.status_code == 200
    with app.app_context():
        runner = db.session.get(Runner, ssh_id)
        assert runner.ssh_host_key_alg == "ssh-ed25519"
        assert runner.ssh_host_key_fingerprint == "SHA256:Displayed"

    missing_secret = client.post(secret_action, data={}, follow_redirects=False)
    assert missing_secret.status_code == 400
    with app.app_context():
        assert not db.session.get(Runner, worker_id).bb_credential_ref

    issued = client.post(secret_action, data={
        "reason": "initial worker credential issuance"}, follow_redirects=False)
    assert issued.status_code == 200
    with app.app_context():
        runner = db.session.get(Runner, worker_id)
        assert runner.bb_credential_ref.startswith("buildbot-worker-")
        assert runner.bb_worker_name
    assert b"Worker password" in issued.data


def _form_containing(document, needle):
    position = document.find(needle)
    assert position >= 0, needle
    start = document.rfind("<form", 0, position + len(needle))
    end = document.find("</form>", position)
    assert start >= 0
    assert end > position
    return document[start:end + len("</form>")]


def _assert_shared_reason_fields(fragment):
    assert "data-reason-confirm" in fragment
    assert 'name="reason"' in fragment
    assert 'minlength="10"' in fragment
    assert "required" in fragment


def test_mixed_action_and_implicit_mutation_forms_collect_reasons():
    """Sweep action-dispatching and implicit-action forms missed by URL matching.

    Several audited pages post back to their own URL or multiplex unrelated
    actions through one endpoint. The endpoint-oriented static scan cannot
    infer those action branches, so this manifest pins the reason-collecting
    branch of each swept form explicitly.
    """
    cases = [
        ("testorchestrator/tm/templates/tm/api_settings.html", "<form method=\"post\""),
        ("testorchestrator/tm/templates/tm/attachment_settings.html", 'name="action" value="settings"'),
        ("testorchestrator/tm/templates/tm/attachment_settings.html", 'name="action" value="prune"'),
        ("testorchestrator/tm/templates/tm/cf_admin.html", 'name="action" value="retire"'),
        ("testorchestrator/tm/templates/tm/cf_project.html", "<form method=\"post\""),
        ("testorchestrator/tm/templates/tm/copy_settings.html", "<form method=\"post\""),
        ("testorchestrator/tm/templates/tm/document_settings.html", "<form method=\"post\""),
        ("testorchestrator/tm/templates/tm/extensions.html", 'name="action" value="threshold"'),
        ("testorchestrator/tm/templates/tm/extensions.html", 'name="action" value="disable"'),
        ("testorchestrator/tm/templates/tm/extensions.html", 'name="action" value="enable"'),
        ("testorchestrator/tm/templates/tm/extensions.html", 'name="action" value="configure"'),
        ("testorchestrator/tm/templates/tm/home_settings.html", "<form method=\"post\""),
        ("testorchestrator/tm/templates/tm/watch_settings.html", "<form method=\"post\""),
        ("testorchestrator/tm/templates/tm/issue_tracker_mapping.html", "confirm_value='save'"),
        ("testorchestrator/tm/templates/tm/issue_tracker_settings.html", 'name="action" value="{{ action }}"'),
        ("testorchestrator/tm/templates/tm/issue_tracker_settings.html", 'name="action" value="toggle"'),
        ("testorchestrator/tm/templates/tm/issue_tracker_settings.html", 'name="action" value="sync_settings"'),
        ("testorchestrator/tm/templates/tm/keywords.html", 'name="action" value="delete"'),
        ("testorchestrator/tm/templates/tm/platforms.html", 'name="action" value="toggle"'),
        ("testorchestrator/tm/templates/tm/platforms.html", 'name="action" value="delete"'),
        ("testorchestrator/tm/templates/tm/project_option_settings.html", "Save precedence"),
        ("testorchestrator/tm/templates/tm/project_option_settings.html", "Save defaults"),
        ("testorchestrator/tm/templates/tm/project_option_settings.html", "Save priority limits"),
        ("testorchestrator/tm/templates/tm/signature_settings.html", "<form method=\"post\""),
        ("testorchestrator/tm/templates/tm/reports.html", 'name="action" value="delete_filter"'),
        ("testorchestrator/tm/templates/tm/repository_settings.html", 'name="action" value="{{ action }}"'),
        ("testorchestrator/tm/templates/tm/repository_settings.html", 'name="action" value="toggle"'),
        ("testorchestrator/tm/templates/tm/requirement_source_run.html", "requirement_source_run_confirm"),
        ("testorchestrator/tm/templates/tm/requirement_source_settings.html", 'name="action" value="{{ action }}"'),
        ("testorchestrator/tm/templates/tm/requirement_source_settings.html", 'name="action" value="toggle"'),
        ("testorchestrator/tm/templates/tm/review_settings.html", "<form method=\"post\""),
        ("testorchestrator/tm/templates/tm/storage_settings.html", 'name="action" value="destinations"'),
        ("testorchestrator/tm/templates/tm/text_templates.html", 'name="action" value="delete"'),
        ("testorchestrator/tm/templates/tm/project_links.html", 'name="action" value="settings"'),
        ("testorchestrator/tm/templates/tm/search.html", 'name="action" value="delete_filter"'),
        ("testorchestrator/tm/templates/tm/inventory_detail.html", "inventory_toggle"),
        ("testorchestrator/tm/templates/tm/inventory_detail.html", "inventory_delete"),
    ]
    for relative, needle in cases:
        text = (ROOT / relative).read_text(encoding="utf-8")
        form = _form_containing(text, needle)
        assert "reason_ui.reason_confirm" in form, f"{relative}: {needle}"


def test_rendered_custom_field_retire_form_collects_and_submits_reason(
        client, app):
    login(client, "admin")
    with app.app_context():
        field = TMCustomField(name="reason_sweep", label="Reason sweep",
                              type="text", applies_to="case")
        db.session.add(field)
        db.session.commit()
        field_id = field.id

    response = client.get("/tm/settings/custom-fields")
    assert response.status_code == 200
    form = _form_containing(response.get_data(as_text=True),
                            'name="action" value="retire"')
    _assert_shared_reason_fields(form)

    missing = client.post("/tm/settings/custom-fields", data={
        "action": "retire", "field_id": field_id}, follow_redirects=False)
    assert missing.status_code == 400
    with app.app_context():
        assert db.session.get(TMCustomField, field_id).retired is False

    retired = client.post("/tm/settings/custom-fields", data={
        "action": "retire", "field_id": field_id,
        "reason": "retired after replacing the field definition"},
        follow_redirects=True)
    assert retired.status_code == 200
    with app.app_context():
        assert db.session.get(TMCustomField, field_id).retired is True


def test_rendered_report_filter_delete_form_collects_and_submits_reason(
        client, app):
    with app.app_context():
        project = TMProject(code="RFR", name="Report filter reasons",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        plan = TMPlan(project_id=project.id,
                      identifier=project.next_identifier("PLAN"),
                      name="Reason report plan", created_by="admin")
        db.session.add(plan)
        db.session.flush()
        preset = TMReportFilter(project_id=project.id,
                                report_kind="query_metrics",
                                name="Reason sweep preset",
                                filters_json="{}", created_by="admin")
        db.session.add(preset)
        db.session.commit()
        project_id, plan_id, preset_id = project.id, plan.id, preset.id
    login(client, "admin")

    url = (f"/tm/projects/{project_id}/plans/{plan_id}"
           "/reports?report=query_metrics")
    response = client.get(url)
    assert response.status_code == 200
    form = _form_containing(response.get_data(as_text=True),
                            'name="action" value="delete_filter"')
    _assert_shared_reason_fields(form)

    missing = client.post(url, data={
        "report": "query_metrics", "action": "delete_filter",
        "preset_id": preset_id}, follow_redirects=False)
    assert missing.status_code == 400
    with app.app_context():
        assert db.session.get(TMReportFilter, preset_id) is not None

    deleted = client.post(url, data={
        "report": "query_metrics", "action": "delete_filter",
        "preset_id": preset_id,
        "reason": "obsolete shared report filter cleanup"},
        follow_redirects=True)
    assert deleted.status_code == 200
    with app.app_context():
        assert db.session.get(TMReportFilter, preset_id) is None
