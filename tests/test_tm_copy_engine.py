"""Delta D1 phase 1 — specification copy engine and wizard."""

import io

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm import copy_engine
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.copy_models import TMCopyItem, TMCopyRun
from testorchestrator.tm.models import (
    TMCaseVersionKeyword, TMCustomField, TMCustomFieldProject, TMCustomFieldValue,
    TMKeyword, TMMainStatus, TMProject, TMProjectStatus, TMStep, TMSuite,
    TMTestCase, TMTestCaseVersion)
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


@pytest.fixture
def project(client, app):
    with app.app_context():
        p = TMProject(code="CPY", name="Copy Project", owner="admin",
                      created_by="admin", status=TMProjectStatus.ACTIVE)
        db.session.add(p)
        db.session.commit()
        pid = p.id
    login(client, "admin")
    return pid


def _make_case(app, project_id, suite_id=None, title="Login checks",
               versions=2):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        case = TMTestCase(project_id=project_id, suite_id=suite_id,
                          status=TMMainStatus.APPROVED, owner="author",
                          created_by="author", current_version=versions,
                          estimated_minutes=12, order=3)
        case.identifier = project.next_identifier("TC")
        db.session.add(case)
        db.session.flush()
        rows = []
        for number in range(1, versions + 1):
            version = TMTestCaseVersion(
                case_id=case.id, version=number,
                title=title if number == versions else f"{title} old",
                summary=f"summary v{number}",
                preconditions="preconditions",
                postconditions="postconditions", author="author",
                change_note=f"version {number}")
            db.session.add(version)
            db.session.flush()
            db.session.add(TMStep(version_id=version.id, order=0,
                                  action=f"open {number}",
                                  expected=f"opened {number}"))
            rows.append(version)
        db.session.commit()
        return {"id": case.id, "identifier": case.identifier,
                "versions": [row.id for row in rows]}


def _make_suite_tree(app, project_id):
    with app.app_context():
        root = TMSuite(project_id=project_id, name="Regression",
                       description="root suite", order=1)
        db.session.add(root)
        db.session.flush()
        child = TMSuite(project_id=project_id, parent_id=root.id,
                        name="Billing", description="child suite", order=2)
        db.session.add(child)
        db.session.commit()
        return root.id, child.id


def _default_options(**overrides):
    values = {
        "target_suite_id": "", "include_cases": "1", "status_filter": "",
        "keyword_filter": "", "wrapper_suite": "0", "keep_origin": "1",
        "version_mode": "latest", "status_mode": "keep",
        "keep_original_author": "0", "copy_attachments": "1",
        "keyword_missing": "create", "enable_custom_fields": "0",
        "already_copied": "reuse", "name_conflict": "suffix",
        "invalid_policy": "atomic", "match_links_by_title": "0",
    }
    values.update(overrides)
    return values


def _wizard_payload(step, suite_ids, case_ids, options):
    data = dict(options)
    data["step"] = step
    if suite_ids:
        data["suite_ids"] = list(suite_ids)
    if case_ids:
        data["case_ids"] = list(case_ids)
    return data


def _run_wizard(client, project_id, suite_ids, case_ids, **overrides):
    options = _default_options(**overrides)
    preview = client.post(
        f"/tm/projects/{project_id}/copy/specification",
        data=_wizard_payload("preview", suite_ids, case_ids, options))
    assert preview.status_code == 200
    confirm = client.post(
        f"/tm/projects/{project_id}/copy/specification",
        data=_wizard_payload("confirm", suite_ids, case_ids, options),
        follow_redirects=False)
    assert confirm.status_code == 302, confirm.get_data(as_text=True)
    return preview, confirm


def test_wizard_preview_then_confirm_copies_hierarchy_origin_versions_and_report(
        client, app, project):
    root_id, child_id = _make_suite_tree(app, project)
    made = _make_case(app, project, suite_id=child_id, versions=2)
    with app.app_context():
        keyword = TMKeyword(project_id=project, name="smoke")
        db.session.add(keyword)
        db.session.flush()
        db.session.add(TMCaseVersionKeyword(
            keyword_id=keyword.id, version_id=made["versions"][-1]))
        db.session.commit()
        before_suites = TMSuite.query.count()
        before_cases = TMTestCase.query.count()

    options = _default_options()
    preview = client.post(
        f"/tm/projects/{project}/copy/specification",
        data=_wizard_payload("preview", [root_id], [], options))
    assert preview.status_code == 200
    page = preview.get_data(as_text=True)
    assert "Dry run only" in page
    assert "Predicted outcome counts" in page
    with app.app_context():
        # CPY-21: preview is a dry run.
        assert TMSuite.query.count() == before_suites
        assert TMTestCase.query.count() == before_cases
        assert TMCopyRun.query.count() == 0
    confirm = client.post(
        f"/tm/projects/{project}/copy/specification",
        data=_wizard_payload("confirm", [root_id], [], options),
        follow_redirects=False)
    assert confirm.status_code == 302

    with app.app_context():
        copied_root = TMSuite.query.filter_by(name="Regression (copy)").one()
        copied_child = TMSuite.query.filter_by(
            parent_id=copied_root.id, name="Billing").one()
        copied_case = TMTestCase.query.filter_by(
            suite_id=copied_child.id).one()
        assert copied_case.identifier != made["identifier"]
        assert copied_case.identifier.startswith("CPY-TC-")
        assert copied_case.origin_project_code == "CPY"
        assert copied_case.origin_identifier == made["identifier"]
        assert copied_case.origin_version == 2
        assert copied_case.origin_copied_by == "admin"
        assert copied_case.status == TMMainStatus.APPROVED  # within-project default
        assert copied_case.current_version == 1
        assert len(copied_case.versions) == 1
        assert copied_case.version_row().title == "Login checks"
        assert "Copied from CPY-TC-0001 v2" in copied_case.version_row().change_note
        assert copied_case.version_row().steps[0].action == "open 2"
        assert copied_root.origin_project_code == "CPY"
        assert copied_child.parent_id == copied_root.id
        copied_keyword_links = TMCaseVersionKeyword.query.filter_by(
            version_id=copied_case.version_row().id).count()
        assert copied_keyword_links == 1
        run = TMCopyRun.query.filter_by(status="completed").one()
        assert run.source_project_id == project
        assert run.target_project_id == project
        item_rows = {(row.object_type, row.outcome)
                     for row in run.items}
        assert ("suite", "copied") in item_rows
        assert ("case", "copied") in item_rows
        assert ("keyword", "reused") in item_rows
        case_map = TMCopyItem.query.filter_by(
            copy_run_id=run.id, object_type="case", outcome="copied").one()
        assert case_map.source_identifier == made["identifier"]
        assert case_map.new_identifier == copied_case.identifier
        assert AuditEvent.query.filter_by(event="tm.copy.completed").count() == 1
        copied_case_id = copied_case.id

    detail = client.get(f"/tm/projects/{project}/cases/{copied_case_id}")
    assert "Copied from CPY-TC-0001, version 2" in detail.get_data(as_text=True)
    search = client.get(f"/tm/search?q={made['identifier']}")
    assert copied_case.identifier in search.get_data(as_text=True)

    report = client.get(f"/tm/projects/{project}/copy-runs/{run.id}")
    assert report.status_code == 200
    assert made["identifier"] in report.get_data(as_text=True)
    csv_report = client.get(f"/tm/projects/{project}/copy-runs/{run.id}.csv")
    assert csv_report.status_code == 200
    assert "source_identifier" in csv_report.get_data(as_text=True)


def test_preview_counts_match_actual_counts_and_second_copy_reuses_by_default(
        client, app, project):
    root_id, child_id = _make_suite_tree(app, project)
    _make_case(app, project, suite_id=child_id)
    options = _default_options()
    with app.app_context():
        user = User.query.filter_by(username="admin").first()
        source = db.session.get(TMProject, project)
        plan = copy_engine.build_spec_copy_plan(
            user, source, source, [root_id], [], options)
        assert not plan["errors"]
        preview_counts = plan["counts"]
        run = copy_engine.execute_spec_copy(plan)
        assert run.counts() == preview_counts
        suites_after_first = TMSuite.query.count()
        cases_after_first = TMTestCase.query.count()

    _run_wizard(client, project, [root_id], [])
    with app.app_context():
        assert TMSuite.query.count() == suites_after_first
        assert TMTestCase.query.count() == cases_after_first
        second = TMCopyRun.query.order_by(TMCopyRun.created_at.desc()).first()
        assert second.counts()["suite"]["reused"] == 2
        assert second.counts()["suite"]["copied"] == 0
        assert second.counts()["case"]["reused"] == 1
        assert second.counts()["case"]["copied"] == 0


def test_full_history_name_conflicts_wrapper_and_reset_status(
        client, app, project):
    root_id, child_id = _make_suite_tree(app, project)
    made = _make_case(app, project, suite_id=child_id, title="Checkout", versions=3)
    # Copy only the case into the same suite: its current title conflicts and
    # receives the CPY-45 suffix while full history numbers are retained.
    _run_wizard(client, project, [], [made["id"]], version_mode="full",
                status_mode="reset", target_suite_id=child_id)
    with app.app_context():
        copied = TMTestCase.query.filter(
            TMTestCase.id != made["id"], TMTestCase.suite_id == child_id).one()
        assert copied.current_version == 3
        assert [row.version for row in copied.versions] == [1, 2, 3]
        assert copied.version_row(1).title == "Checkout old"
        assert copied.version_row(3).title == "Checkout (copy)"
        assert copied.status == TMMainStatus.DRAFT


def test_copy_can_be_atomic_on_mid_copy_failure(client, app, project,
                                                monkeypatch):
    root_id, child_id = _make_suite_tree(app, project)
    made = _make_case(app, project, suite_id=child_id)
    with app.app_context():
        user = User.query.filter_by(username="admin").first()
        source = db.session.get(TMProject, project)
        plan = copy_engine.build_spec_copy_plan(
            user, source, source, [root_id], [], _default_options())
        before_suites = TMSuite.query.count()
        before_cases = TMTestCase.query.count()
        before_versions = TMTestCaseVersion.query.count()

    def boom(*args, **kwargs):
        raise RuntimeError("injected mid-copy failure")

    monkeypatch.setattr(copy_engine, "_copy_versions", boom)
    with app.app_context():
        with pytest.raises(copy_engine.CopyExecutionError):
            copy_engine.execute_spec_copy(plan)
        assert TMSuite.query.count() == before_suites
        assert TMTestCase.query.count() == before_cases
        assert TMTestCaseVersion.query.count() == before_versions
        failed = TMCopyRun.query.filter_by(status="failed").one()
        assert "injected mid-copy failure" in failed.error
        assert TMTestCase.query.filter(
            TMTestCase.identifier != made["identifier"]).count() == 0


def test_copy_attachments_are_independent_files_and_markdown_refs_remap(
        client, app, project):
    root_id, child_id = _make_suite_tree(app, project)
    made = _make_case(app, project, suite_id=child_id, versions=1)
    png = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
           b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89")
    with app.app_context():
        case = db.session.get(TMTestCase, made["id"])
        version = case.version_row()
        step = version.steps[0]
        version.summary = "before upload"
        db.session.commit()
    upload = client.post(
        f"/tm/projects/{project}/attachments/case/{made['id']}/upload",
        data={"file": (io.BytesIO(png), "screen.png", "image/png")},
        content_type="multipart/form-data", follow_redirects=True)
    assert upload.status_code == 200
    with app.app_context():
        case = db.session.get(TMTestCase, made["id"])
        attachment = TMAttachment.query.filter_by(
            object_type="case", object_id=case.id).one()
        version = case.version_row()
        version.summary = f"![image](attachment:{attachment.id})"
        db.session.commit()
        old_attachment_id = attachment.id
        old_path = attachment.storage_path

    _run_wizard(client, project, [], [made["id"]], target_suite_id=child_id)
    with app.app_context():
        copied = TMTestCase.query.filter(
            TMTestCase.id != made["id"], TMTestCase.suite_id == child_id).one()
        copied_attachment = TMAttachment.query.filter_by(
            object_type="case", object_id=copied.id).one()
        assert copied_attachment.id != old_attachment_id
        assert copied_attachment.storage_path != old_path
        assert copied_attachment.checksum_sha256 == TMAttachment.query.filter_by(
            id=old_attachment_id).one().checksum_sha256
        assert f"attachment:{copied_attachment.id}" in copied.version_row().summary
        assert old_attachment_id not in copied.version_row().summary
        copied_items = TMCopyItem.query.filter_by(
            object_type="attachment", outcome="copied").count()
        assert copied_items == 1


def test_wizard_selection_and_options_render_with_same_suite_default(
        client, app, project):
    root_id, _child_id = _make_suite_tree(app, project)
    made = _make_case(app, project, suite_id=root_id)
    start = client.get(
        f"/tm/projects/{project}/copy/specification?case_id={made['id']}")
    assert start.status_code == 200
    assert "1. Selection" in start.get_data(as_text=True)
    options_page = client.post(
        f"/tm/projects/{project}/copy/specification",
        data={"step": "options", "case_ids": [made["id"]]})
    assert options_page.status_code == 200
    html = options_page.get_data(as_text=True)
    assert "2. Target location" in html
    assert "3. Options" in html
    # CPY-65: a within-project case copy defaults to the source suite.
    assert f'<option value="{root_id}" selected>' in html or \
        f'<option value="{root_id}" selected>' in html.replace("  ", " ")


def test_enabled_valid_custom_field_values_copy_and_disabled_option_drops(
        client, app, project):
    made = _make_case(app, project, versions=1)
    with app.app_context():
        field = TMCustomField(name="copy-field", label="Copy field",
                              type="text", applies_to="case")
        db.session.add(field)
        db.session.flush()
        db.session.add(TMCustomFieldProject(
            project_id=project, field_id=field.id))
        db.session.add(TMCustomFieldValue(
            field_id=field.id, object_type="case", object_id=made["id"],
            value="portable value"))
        db.session.commit()

    _run_wizard(client, project, [], [made["id"]], already_copied="copy_again")
    with app.app_context():
        copied = TMTestCase.query.filter(
            TMTestCase.id != made["id"], TMTestCase.project_id == project).one()
        assert TMCustomFieldValue.query.filter_by(
            object_type="case", object_id=copied.id,
            value="portable value").count() == 1
        row = db.session.get(TMProject, project)
        row.opt_custom_fields = False
        db.session.commit()
        user = User.query.filter_by(username="admin").first()
        plan = copy_engine.build_spec_copy_plan(
            user, row, row, [], [made["id"]],
            _default_options(already_copied="copy_again"))
        cf_deps = [dep for item in plan["case_items"]
                   for dep in item["dependencies"]
                   if dep["type"] == "custom_field_value"]
        assert cf_deps
        assert all(dep["outcome"] == "dropped" for dep in cf_deps)
        assert "disabled in the target project" in cf_deps[0]["note"]


def test_test_designer_cannot_enable_missing_custom_fields(client, app, project):
    made = _make_case(app, project, versions=1)
    with app.app_context():
        field = TMCustomField(name="designer-copy-field",
                              label="Designer copy field", type="text",
                              applies_to="case")
        db.session.add(field)
        db.session.flush()
        db.session.add(TMCustomFieldValue(
            field_id=field.id, object_type="case", object_id=made["id"],
            value="must not enable"))
        designer = User.query.filter_by(username="tester").first()
        designer.tm_access = True
        designer.tm_role = "test_designer"
        from testorchestrator.tm.models import TMProjectMember
        db.session.add(TMProjectMember(
            project_id=project, user_id=designer.id,
            project_role="test_designer", added_by="admin"))
        db.session.commit()
        field_id = field.id
    login(client, "tester")

    options_page = client.post(
        f"/tm/projects/{project}/copy/specification",
        data={"step": "options", "case_ids": [made["id"]]})
    assert options_page.status_code == 200
    assert 'name="enable_custom_fields"' not in options_page.get_data(as_text=True)

    forged = client.post(
        f"/tm/projects/{project}/copy/specification",
        data=_wizard_payload(
            "preview", [], [made["id"]],
            _default_options(enable_custom_fields="1")))
    assert forged.status_code == 200
    assert "Only Admin or Test Manager users may enable missing custom fields" \
        in forged.get_data(as_text=True)
    with app.app_context():
        assert TMCustomFieldProject.query.filter_by(
            project_id=project, field_id=field_id).count() == 0
        assert TMTestCase.query.count() == 1
        assert TMCopyRun.query.count() == 0


def test_copy_requires_preview_and_spec_create_rights(client, app, project):
    root_id, _child_id = _make_suite_tree(app, project)
    made = _make_case(app, project, suite_id=root_id)
    options = _default_options()
    direct = client.post(
        f"/tm/projects/{project}/copy/specification",
        data=_wizard_payload("confirm", [], [made["id"]], options),
        follow_redirects=True)
    assert "mandatory dry-run preview" in direct.get_data(as_text=True)
    with app.app_context():
        assert TMTestCase.query.count() == 1
        tester = User.query.filter_by(username="tester").first()
        tester.tm_access = True
        tester.tm_role = "tester"
        from testorchestrator.tm.models import TMProjectMember
        db.session.add(TMProjectMember(project_id=project, user_id=tester.id,
                                       project_role="tester", added_by="admin"))
        db.session.commit()
    login(client, "tester")
    forbidden = client.post(
        f"/tm/projects/{project}/copy/specification",
        data=_wizard_payload("preview", [], [made["id"]], options))
    assert forbidden.status_code == 403


def test_closed_or_on_hold_project_is_not_a_copy_target(client, app, project):
    made = _make_case(app, project)
    with app.app_context():
        row = db.session.get(TMProject, project)
        row.status = TMProjectStatus.ON_HOLD
        db.session.commit()
    options = _default_options()
    resp = client.post(
        f"/tm/projects/{project}/copy/specification",
        data=_wizard_payload("preview", [], [made["id"]], options),
        follow_redirects=True)
    assert "target project must be Active" in resp.get_data(as_text=True)
    with app.app_context():
        assert TMTestCase.query.count() == 1
        assert TMCopyRun.query.count() == 0
