"""Behavioral coverage for copy wizard, pull, settings, report and cancel routes."""

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm import copy_routes
from testorchestrator.tm.copy_engine import CopyExecutionError
from testorchestrator.tm.copy_jobs import cancellation_marker_path
from testorchestrator.tm.copy_models import TMCopyRun
from testorchestrator.tm.models import (
    TMProjectStatus, TMRequirementSpecification, TMSuite,
    TMTestCase, TMPlan, tm_setting)
from tests.conftest import login
from tests.tm_copy_route_helpers import (
    add_member, form_payload, make_case, make_copy_run, make_plan_world,
    make_project, make_requirement_world, make_suite_tree, plan_options,
    req_options, spec_options)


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
def admin_client(client):
    login(client, "admin")
    return client


def test_specification_same_project_invalid_default_suite_candidates(
        admin_client, app):
    with app.app_context():
        source = make_project("SDFL", "Spec default fallback source")
    url = f"/tm/projects/{source}/copy/specification"

    invalid_case = admin_client.post(url, data={
        "step": "options", "case_ids": ["missing-case"],
        "copy_attachments": "0"})
    assert invalid_case.status_code == 200

    invalid_suite = admin_client.post(url, data={
        "step": "options", "suite_ids": ["missing-suite"],
        "copy_attachments": "0"})
    assert invalid_suite.status_code == 200


def test_requirement_and_plan_error_previews_clear_stale_preview_fingerprints(
        admin_client, app):
    with app.app_context():
        source = make_project("EPRV", "Error preview source")
        target = make_project("ETGT", "Error preview target")
        req_world = make_requirement_world(source)
        plan_world = make_plan_world(source)

    req_url = f"/tm/projects/{source}/copy/requirements"
    req_payload = req_options(target, copy_attachments="0")
    valid_req_preview = admin_client.post(req_url, data=form_payload(
        "preview", req_payload, requirement_ids=[req_world["valid_id"]]))
    assert valid_req_preview.status_code == 200
    req_preview = admin_client.post(req_url, data=form_payload(
        "preview", req_payload, requirement_ids=["missing-requirement"]))
    assert req_preview.status_code == 200
    assert "Some selected requirements no longer exist" in \
        req_preview.get_data(as_text=True)
    stale_req_confirm = admin_client.post(req_url, data=form_payload(
        "confirm", req_payload, requirement_ids=[req_world["valid_id"]]),
        follow_redirects=True)
    assert stale_req_confirm.status_code == 200
    assert "mandatory dry-run preview" in stale_req_confirm.get_data(as_text=True)
    with app.app_context():
        assert TMCopyRun.query.count() == 0

    plan_url = f"/tm/projects/{source}/copy/plans"
    plan_payload = plan_options(target, copy_attachments="0")
    plan_payload.update({
        "plan_id": plan_world["plan_id"], "content_mode": "plan_only"})
    valid_plan_preview = admin_client.post(
        plan_url, data=dict(plan_payload, step="preview"))
    assert valid_plan_preview.status_code == 200
    invalid_plan_payload = dict(
        plan_payload, milestone_date_shift="not-a-number")
    plan_preview = admin_client.post(
        plan_url, data=dict(invalid_plan_payload, step="preview"))
    assert plan_preview.status_code == 200
    assert "Milestone date shift must be a whole number" in \
        plan_preview.get_data(as_text=True)
    stale_plan_confirm = admin_client.post(
        plan_url, data=dict(plan_payload, step="confirm"),
        follow_redirects=True)
    assert stale_plan_confirm.status_code == 200
    assert "mandatory dry-run preview" in stale_plan_confirm.get_data(as_text=True)
    with app.app_context():
        assert TMCopyRun.query.count() == 0
        assert TMPlan.query.filter_by(project_id=target).count() == 0


def test_specification_browser_keeps_nested_ancestors_suite_matches_and_preselection(
        admin_client, app):
    with app.app_context():
        source = make_project("RSRC", "Route copy source")
        target = make_project("RTGT", "Route copy target")
        suites = make_suite_tree(source)
        nested = make_case(source, title="Nested login copy",
                           suite_id=suites["child_id"])
        other = make_case(source, title="Unrelated root copy")
    query = (f"/tm/projects/{source}/copy/specification"
             f"?suite_id={suites['root_id']}&case_id={nested['id']}"
             f"&target_project_id={target}&filter_text=nested")
    response = admin_client.get(query)
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Regression root" in page
    assert "Nested browser child" in page
    assert nested["identifier"] in page
    assert other["identifier"] not in page
    assert f'value="{target}"' in page
    assert f'value="{suites["root_id"]}" checked' in page
    assert f'value="{nested["id"]}" checked' in page

    suite_name_match = admin_client.get(
        f"/tm/projects/{source}/copy/specification?filter_text=browser")
    assert suite_name_match.status_code == 200
    page = suite_name_match.get_data(as_text=True)
    assert "Nested browser child" in page
    assert nested["identifier"] not in page
    assert other["identifier"] not in page


def test_specification_options_defaults_locations_loads_targets_and_validates_selection(
        admin_client, app):
    with app.app_context():
        source = make_project("SOPT", "Spec options source")
        closed = make_project("SCLS", "Spec closed target",
                              status=TMProjectStatus.CLOSED)
        other = make_project("SOTH", "Spec other target")
        suites = make_suite_tree(source)
        nested = make_case(source, suite_id=suites["child_id"])
    url = f"/tm/projects/{source}/copy/specification"

    empty = admin_client.post(url, data={"step": "options"})
    assert empty.status_code == 200
    assert "Select at least one suite or test case" in empty.get_data(as_text=True)

    same_project = admin_client.post(url, data={
        "step": "options", "case_ids": [nested["id"]],
        "copy_attachments": "0"})
    assert same_project.status_code == 200
    page = same_project.get_data(as_text=True)
    assert "Current target:" in page
    assert "Spec options source" in page
    assert "keep status" in page

    suite_default = admin_client.post(url, data={
        "step": "options", "suite_ids": [suites["child_id"]],
        "copy_attachments": "0"})
    assert suite_default.status_code == 200
    assert "Regression root" in suite_default.get_data(as_text=True)

    loaded = admin_client.post(url, data={
        "step": "preview", "load_target": "1", "case_ids": [nested["id"]],
        "target_project_id": other, "target_suite_id": "stale-suite",
        "copy_attachments": "0"})
    assert loaded.status_code == 200
    page = loaded.get_data(as_text=True)
    assert "Spec other target" in page
    assert "reset to Draft" in page
    assert 'value="stale-suite"' not in page

    refused = admin_client.post(url, data={
        "step": "options", "case_ids": [nested["id"]],
        "target_project_id": closed}, follow_redirects=True)
    assert refused.status_code == 200
    assert "target project must be Active" in refused.get_data(as_text=True)


def test_specification_confirm_requires_current_preview_and_reports_rebuild_errors(
        admin_client, app):
    with app.app_context():
        source = make_project("SPRE", "Spec preview source")
        suites = make_suite_tree(source)
        made = make_case(source, suite_id=suites["child_id"])
        temporary_target = TMSuite(project_id=source, name="Temporary target")
        db.session.add(temporary_target)
        db.session.commit()
        temporary_target_id = temporary_target.id
    url = f"/tm/projects/{source}/copy/specification"
    options = spec_options(target_suite_id=temporary_target_id,
                           copy_attachments="0")

    invalid = admin_client.post(url, data=form_payload(
        "bogus", options, case_ids=[made["id"]]))
    assert invalid.status_code == 400

    no_preview = admin_client.post(url, data=form_payload(
        "confirm", options, case_ids=[made["id"]]), follow_redirects=True)
    assert no_preview.status_code == 200
    assert "mandatory dry-run preview" in no_preview.get_data(as_text=True)
    with app.app_context():
        assert TMCopyRun.query.count() == 0

    preview = admin_client.post(url, data=form_payload(
        "preview", options, case_ids=[made["id"]]))
    assert preview.status_code == 200
    assert "Dry run only" in preview.get_data(as_text=True)
    with app.app_context():
        db.session.delete(db.session.get(TMSuite, temporary_target_id))
        db.session.commit()
    stale = admin_client.post(url, data=form_payload(
        "confirm", options, case_ids=[made["id"]]))
    assert stale.status_code == 200
    page = stale.get_data(as_text=True)
    assert "Target suite is not in the target project" in page
    with app.app_context():
        assert TMCopyRun.query.count() == 0
        assert TMTestCase.query.filter_by(project_id=source).count() == 1


def test_specification_confirm_queues_large_copy_and_execution_failure_redirects_without_report(
        admin_client, app, monkeypatch):
    with app.app_context():
        source = make_project("SQUE", "Spec queued source")
        suites = make_suite_tree(source)
        made = make_case(source, suite_id=suites["child_id"])
        from testorchestrator.tm.models import tm_set_setting
        tm_set_setting("copy.background_threshold", "1")
        db.session.commit()
    url = f"/tm/projects/{source}/copy/specification"
    options = spec_options(copy_attachments="0")
    preview = admin_client.post(url, data=form_payload(
        "preview", options, suite_ids=[suites["root_id"]]))
    assert preview.status_code == 200
    confirm = admin_client.post(url, data=form_payload(
        "confirm", options, suite_ids=[suites["root_id"]]),
        follow_redirects=False)
    assert confirm.status_code == 302
    assert "/copy-runs/" in confirm.headers["Location"]
    with app.app_context():
        run = TMCopyRun.query.one()
        assert run.status == "queued"
        assert run.payload()["selection"]["suite_ids"] == [suites["root_id"]]
        db.session.delete(run)
        db.session.commit()

    def broken_execute(_plan):
        raise CopyExecutionError("simulated atomic write failure")

    monkeypatch.setattr(copy_routes, "execute_spec_copy", broken_execute)
    options = spec_options(copy_attachments="0")
    preview = admin_client.post(url, data=form_payload(
        "preview", options, case_ids=[made["id"]]))
    assert preview.status_code == 200
    failed = admin_client.post(url, data=form_payload(
        "confirm", options, case_ids=[made["id"]]), follow_redirects=True)
    assert failed.status_code == 200
    assert "Copy failed atomically" in failed.get_data(as_text=True)
    assert "simulated atomic write failure" in failed.get_data(as_text=True)
    with app.app_context():
        assert TMCopyRun.query.count() == 0


def test_requirement_browser_singular_preselection_options_and_validation(
        admin_client, app):
    with app.app_context():
        source = make_project("QSRC", "Requirement route source")
        closed = make_project("QCLS", "Requirement closed target",
                              status=TMProjectStatus.CLOSED)
        other = make_project("QOTH", "Requirement other target")
        world = make_requirement_world(source)
    url = f"/tm/projects/{source}/copy/requirements"

    selected = admin_client.get(
        f"{url}?specification_id={world['spec_id']}"
        f"&group_id={world['group_id']}&requirement_id={world['valid_id']}"
        f"&target_project_id={other}&filter_text=logs")
    assert selected.status_code == 200
    page = selected.get_data(as_text=True)
    assert world["valid_identifier"] in page
    assert world["draft_identifier"] not in page
    assert f'value="{other}"' in page

    empty = admin_client.post(url, data={"step": "options"})
    assert empty.status_code == 200
    assert "Select at least one requirement" in empty.get_data(as_text=True)

    options_page = admin_client.post(url, data={
        "step": "options", "requirement_ids": [world["valid_id"]],
        "copy_attachments": "0"})
    assert options_page.status_code == 200
    assert "Target specification for loose content" in options_page.get_data(as_text=True)

    loaded = admin_client.post(url, data={
        "step": "preview", "load_target": "1",
        "requirement_ids": [world["valid_id"]], "target_project_id": other,
        "target_specification_id": "stale-spec", "target_group_id": "stale-group",
        "covering_target_suite_id": "stale-suite", "copy_attachments": "0"})
    assert loaded.status_code == 200
    page = loaded.get_data(as_text=True)
    assert "Requirement other target" in page
    assert "reset to Draft" in page
    assert "stale-spec" not in page
    assert "stale-group" not in page
    assert "stale-suite" not in page

    refused = admin_client.post(url, data={
        "step": "options", "requirement_ids": [world["valid_id"]],
        "target_project_id": closed}, follow_redirects=True)
    assert refused.status_code == 200
    assert "target project must be Active" in refused.get_data(as_text=True)


def test_requirement_confirm_requires_preview_reports_rebuild_errors_and_rejects_bad_step(
        admin_client, app):
    with app.app_context():
        source = make_project("QPRE", "Requirement preview source")
        target = make_project("QTRG", "Requirement preview target")
        world = make_requirement_world(source)
        temporary_spec = TMRequirementSpecification(
            project_id=target, title="Temporary target specification",
            created_by="admin")
        db.session.add(temporary_spec)
        db.session.commit()
        temporary_spec_id = temporary_spec.id
    url = f"/tm/projects/{source}/copy/requirements"
    options = req_options(target, target_specification_id=temporary_spec_id,
                          copy_attachments="0")

    invalid = admin_client.post(url, data=form_payload(
        "bogus", options, requirement_ids=[world["valid_id"]]))
    assert invalid.status_code == 400

    no_preview = admin_client.post(url, data=form_payload(
        "confirm", options, requirement_ids=[world["valid_id"]]),
        follow_redirects=True)
    assert no_preview.status_code == 200
    assert "mandatory dry-run preview" in no_preview.get_data(as_text=True)

    preview = admin_client.post(url, data=form_payload(
        "preview", options, requirement_ids=[world["valid_id"]]))
    assert preview.status_code == 200
    assert "Requirement copy preview" in preview.get_data(as_text=True)
    with app.app_context():
        db.session.delete(db.session.get(
            TMRequirementSpecification, temporary_spec_id))
        db.session.commit()
    stale = admin_client.post(url, data=form_payload(
        "confirm", options, requirement_ids=[world["valid_id"]]))
    assert stale.status_code == 200
    assert "Target requirement specification is not in the target project" in \
        stale.get_data(as_text=True)
    with app.app_context():
        assert TMCopyRun.query.count() == 0


def test_requirement_confirm_queues_large_copy_and_execution_failure_redirects_without_report(
        admin_client, app, monkeypatch):
    with app.app_context():
        source = make_project("QQUE", "Requirement queued source")
        target = make_project("QQT", "Requirement queued target")
        world = make_requirement_world(source)
        from testorchestrator.tm.models import tm_set_setting
        tm_set_setting("copy.background_threshold", "1")
        db.session.commit()
    url = f"/tm/projects/{source}/copy/requirements"
    options = req_options(target, copy_attachments="0")
    preview = admin_client.post(url, data=form_payload(
        "preview", options, specification_ids=[world["spec_id"]]))
    assert preview.status_code == 200
    confirm = admin_client.post(url, data=form_payload(
        "confirm", options, specification_ids=[world["spec_id"]]),
        follow_redirects=False)
    assert confirm.status_code == 302
    with app.app_context():
        run = TMCopyRun.query.one()
        assert run.status == "queued"
        assert run.content_mode == "requirements"
        assert run.payload()["selection"]["specification_ids"] == [world["spec_id"]]
        db.session.delete(run)
        db.session.commit()

    def broken_execute(_plan):
        raise CopyExecutionError("simulated requirement write failure")

    monkeypatch.setattr(copy_routes, "execute_requirement_copy", broken_execute)
    preview = admin_client.post(url, data=form_payload(
        "preview", options, requirement_ids=[world["valid_id"]]))
    assert preview.status_code == 200
    failed = admin_client.post(url, data=form_payload(
        "confirm", options, requirement_ids=[world["valid_id"]]),
        follow_redirects=True)
    assert failed.status_code == 200
    page = failed.get_data(as_text=True)
    assert "Copy failed atomically" in page
    assert "simulated requirement write failure" in page
    with app.app_context():
        assert TMCopyRun.query.count() == 0


def test_plan_selection_options_missing_source_bad_step_and_load_target(
        admin_client, app):
    with app.app_context():
        source = make_project("PSRC", "Plan route source")
        other = make_project("POTH", "Plan other target")
        closed = make_project("PCLS", "Plan closed target",
                              status=TMProjectStatus.CLOSED)
        world = make_plan_world(source)
    url = f"/tm/projects/{source}/copy/plans"

    select_page = admin_client.get(f"{url}?plan_id={world['plan_id']}")
    assert select_page.status_code == 200
    assert world["identifier"] in select_page.get_data(as_text=True)

    missing = admin_client.post(url, data={"step": "options"})
    assert missing.status_code == 200
    assert "Choose one visible source test plan" in missing.get_data(as_text=True)

    bad_step = admin_client.post(url, data={
        "step": "bogus", "plan_id": world["plan_id"]})
    assert bad_step.status_code == 400

    options_page = admin_client.post(url, data={
        "step": "options", "plan_id": world["plan_id"],
        "copy_attachments": "0"})
    assert options_page.status_code == 200
    assert "Target project and content mode" in options_page.get_data(as_text=True)

    loaded = admin_client.post(url, data={
        "step": "preview", "load_target": "1", "plan_id": world["plan_id"],
        "target_project_id": other, "target_suite_id": "stale-suite",
        "copy_attachments": "0"})
    assert loaded.status_code == 200
    page = loaded.get_data(as_text=True)
    assert "Plan other target" in page
    assert "reset to Draft" in page
    assert "stale-suite" not in page

    refused = admin_client.post(url, data={
        "step": "options", "plan_id": world["plan_id"],
        "target_project_id": closed}, follow_redirects=True)
    assert refused.status_code == 200
    assert "target project must be Active" in refused.get_data(as_text=True)


def test_plan_confirm_requires_preview_and_handles_rebuilt_validation_errors(
        admin_client, app, monkeypatch):
    with app.app_context():
        source = make_project("PPRE", "Plan preview source")
        target = make_project("PTGT", "Plan preview target")
        world = make_plan_world(source)
    url = f"/tm/projects/{source}/copy/plans"
    options = plan_options(target, copy_attachments="0")
    payload = dict(options)
    payload.update({"plan_id": world["plan_id"], "content_mode": "plan_only"})

    no_preview = admin_client.post(url, data=dict(
        payload, step="confirm"), follow_redirects=True)
    assert no_preview.status_code == 200
    assert "mandatory dry-run preview" in no_preview.get_data(as_text=True)

    preview = admin_client.post(url, data=dict(payload, step="preview"))
    assert preview.status_code == 200
    assert "Mandatory dry run" in preview.get_data(as_text=True)

    real_builder = copy_routes.build_plan_copy_plan
    calls = {"count": 0}

    def invalid_rebuild(*args, **kwargs):
        calls["count"] += 1
        plan = real_builder(*args, **kwargs)
        if calls["count"] >= 1:
            plan["errors"] = ["simulated rebuild validation failure"]
        return plan

    monkeypatch.setattr(copy_routes, "build_plan_copy_plan", invalid_rebuild)
    stale = admin_client.post(url, data=dict(payload, step="confirm"))
    assert stale.status_code == 200
    assert "simulated rebuild validation failure" in stale.get_data(as_text=True)
    with app.app_context():
        assert TMCopyRun.query.count() == 0


def test_plan_confirm_queues_large_copy_and_execution_failure_redirects_without_report(
        admin_client, app, monkeypatch):
    with app.app_context():
        source = make_project("PQUE", "Plan queued source")
        target = make_project("PQT", "Plan queued target")
        world = make_plan_world(source)
        from testorchestrator.tm.models import tm_set_setting
        tm_set_setting("copy.background_threshold", "1")
        db.session.commit()
    url = f"/tm/projects/{source}/copy/plans"
    payload = plan_options(target, copy_attachments="0")
    payload.update({"plan_id": world["plan_id"], "content_mode": "plan_only"})

    preview = admin_client.post(url, data=dict(payload, step="preview"))
    assert preview.status_code == 200
    confirm = admin_client.post(url, data=dict(payload, step="confirm"),
                                follow_redirects=False)
    assert confirm.status_code == 302
    with app.app_context():
        run = TMCopyRun.query.one()
        assert run.status == "queued"
        assert run.payload()["selection"] == {"plan_id": world["plan_id"]}
        db.session.delete(run)
        from testorchestrator.tm.models import tm_set_setting
        tm_set_setting("copy.background_threshold", "200")
        db.session.commit()

    def broken_execute(_plan):
        raise CopyExecutionError("simulated plan write failure")

    monkeypatch.setattr(copy_routes, "execute_plan_copy", broken_execute)
    preview = admin_client.post(url, data=dict(payload, step="preview"))
    assert preview.status_code == 200
    failed = admin_client.post(url, data=dict(payload, step="confirm"),
                               follow_redirects=True)
    assert failed.status_code == 200
    page = failed.get_data(as_text=True)
    assert "Copy failed atomically" in page
    assert "simulated plan write failure" in page
    with app.app_context():
        assert TMCopyRun.query.count() == 0
        assert TMPlan.query.filter_by(project_id=target).count() == 0


def test_copy_settings_require_admin_reason_and_persist_validated_defaults(
        client, app, admin_client):
    login(client, "test_manager")
    assert client.get("/tm/settings/copy").status_code == 403

    login(client, "admin")
    page = admin_client.get("/tm/settings/copy")
    assert page.status_code == 200
    assert "Background threshold" in page.get_data(as_text=True)

    invalid = admin_client.post("/tm/settings/copy", data={
        "background_threshold": "20", "max_objects": "10",
        "reason": "copy limit review"}, follow_redirects=True)
    assert invalid.status_code == 200
    assert "Copy limits must be whole numbers" in invalid.get_data(as_text=True)
    with app.app_context():
        assert tm_setting("copy.max_objects", "10000") == "10000"

    missing_reason = admin_client.post("/tm/settings/copy", data={
        "background_threshold": "20", "max_objects": "200",
        "reason": "short"}, follow_redirects=True)
    assert missing_reason.status_code == 200
    with app.app_context():
        assert tm_setting("copy.background_threshold", "200") == "200"

    saved = admin_client.post("/tm/settings/copy", data={
        "background_threshold": "20", "max_objects": "2000",
        "default_name_conflict": "not-a-mode", "default_reset_status": "0",
        "reason": "copy governance review"}, follow_redirects=True)
    assert saved.status_code == 200
    assert "Copy settings saved" in saved.get_data(as_text=True)
    with app.app_context():
        assert tm_setting("copy.background_threshold", "") == "20"
        assert tm_setting("copy.max_objects", "") == "2000"
        assert tm_setting("copy.default_name_conflict", "") == "suffix"
        assert tm_setting("copy.default_reset_status", "") == "0"
        audit = AuditEvent.query.filter_by(event="tm.settings.copy").one()
        assert audit.detail == "admin updated the copy settings."

    saved_on = admin_client.post("/tm/settings/copy", data={
        "background_threshold": "20", "max_objects": "2000",
        "default_name_conflict": "allow", "default_reset_status": "1",
        "reason": "copy default review"}, follow_redirects=True)
    assert saved_on.status_code == 200
    with app.app_context():
        assert tm_setting("copy.default_reset_status", "") == "1"


def test_copy_pull_validates_kind_active_target_source_visibility_and_redirects(
        client, app, admin_client):
    with app.app_context():
        target = make_project("PUT", "Pull target")
        source = make_project("PUS", "Pull source")
        closed = make_project("PUC", "Pull closed",
                              status=TMProjectStatus.CLOSED)
        invisible = make_project("PUI", "Pull invisible")
    assert admin_client.get(f"/tm/projects/{target}/copy/pull/unknown").status_code == 404
    inactive = admin_client.get(f"/tm/projects/{closed}/copy/pull/specification",
                                follow_redirects=False)
    assert inactive.status_code == 302
    assert f"/tm/projects/{closed}" in inactive.headers["Location"]
    missing_source = admin_client.post(
        f"/tm/projects/{target}/copy/pull/specification",
        data={"source_project_id": "missing"})
    assert missing_source.status_code == 404
    for kind, endpoint in (
            ("specification", "copy/specification"),
            ("requirements", "copy/requirements"),
            ("plans", "copy/plans")):
        response = admin_client.post(
            f"/tm/projects/{target}/copy/pull/{kind}",
            data={"source_project_id": source})
        assert response.status_code == 302
        assert f"/tm/projects/{source}/{endpoint}" in response.headers["Location"]
        assert f"target_project_id={target}" in response.headers["Location"]

    with app.app_context():
        add_member(target, "tester", "test_designer")
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.commit()
    login(client, "tester")
    hidden = client.post(f"/tm/projects/{target}/copy/pull/specification",
                         data={"source_project_id": invisible})
    assert hidden.status_code == 404


def test_copy_report_visibility_creator_exception_foreign_run_and_csv_injection_escaping(
        client, app, admin_client):
    with app.app_context():
        source = make_project("HIS", "History source")
        target = make_project("HIT", "History target")
        foreign = make_project("HIF", "History foreign")
        run_id = make_copy_run(source, target, username="admin",
                               formula_note=True)
        foreign_run = make_copy_run(foreign, foreign, username="admin")
        add_member(source, "tester", "tester")
        add_member(target, "test_manager", "test_manager")
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.commit()

    assert admin_client.get(
        f"/tm/projects/{source}/copy-runs/{foreign_run}").status_code == 404
    csv_response = admin_client.get(f"/tm/projects/{source}/copy-runs/{run_id}.csv")
    assert csv_response.status_code == 200
    assert "'=cmd|'/c calc'!A1" in csv_response.get_data(as_text=True)

    login(client, "test_manager")
    manager_report = client.get(f"/tm/projects/{target}/copy-runs/{run_id}")
    assert manager_report.status_code == 200
    assert "Copy report" in manager_report.get_data(as_text=True)

    login(client, "tester")
    forbidden = client.get(f"/tm/projects/{source}/copy-runs/{run_id}")
    assert forbidden.status_code == 403

    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        own = TMCopyRun(source_project_id=source, target_project_id=target,
                        content_mode="specification", status="completed",
                        created_by="tester", created_by_id=tester.id)
        db.session.add(own)
        db.session.commit()
        own_id = own.id
    own_report = client.get(f"/tm/projects/{source}/copy-runs/{own_id}")
    assert own_report.status_code == 200


def test_copy_cancellation_terminal_running_unknown_and_forbidden_states(
        client, app, admin_client):
    with app.app_context():
        source = make_project("CXS", "Cancel route source")
        target = make_project("CXT", "Cancel route target")
        completed = make_copy_run(source, target, status="completed")
        running = make_copy_run(source, target, status="running")
        unknown = make_copy_run(source, target, status="claimed")
        queued = make_copy_run(source, target, status="queued")

    finished = admin_client.post(
        f"/tm/projects/{source}/copy-runs/{completed}/cancel",
        follow_redirects=True)
    assert finished.status_code == 200
    assert "already finished" in finished.get_data(as_text=True)

    running_response = admin_client.post(
        f"/tm/projects/{source}/copy-runs/{running}/cancel",
        follow_redirects=False)
    assert running_response.status_code == 302
    with app.app_context():
        row = db.session.get(TMCopyRun, running)
        assert row.status == "running"
        assert row.cancel_requested is True
        assert "rollback occurs before commit" in row.progress_message
    with app.app_context():
        assert cancellation_marker_path(running).is_file()

    unknown_response = admin_client.post(
        f"/tm/projects/{source}/copy-runs/{unknown}/cancel",
        follow_redirects=True)
    assert unknown_response.status_code == 200
    assert "cannot be cancelled" in unknown_response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(TMCopyRun, unknown).status == "claimed"

    queued_response = admin_client.post(
        f"/tm/projects/{source}/copy-runs/{queued}/cancel",
        follow_redirects=False)
    assert queued_response.status_code == 302
    with app.app_context():
        row = db.session.get(TMCopyRun, queued)
        assert row.status == "cancelled"
        assert row.progress_message == "cancelled before the worker claimed it"

    with app.app_context():
        second = make_copy_run(source, target, status="queued")
        add_member(source, "tester", "tester")
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.commit()
    login(client, "tester")
    forbidden = client.post(f"/tm/projects/{source}/copy-runs/{second}/cancel")
    assert forbidden.status_code == 403
    with app.app_context():
        assert db.session.get(TMCopyRun, second).status == "queued"
