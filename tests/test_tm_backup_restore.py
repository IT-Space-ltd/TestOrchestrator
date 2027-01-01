"""Backup/restore coverage for the Test Management data set (T127)."""

import copy
import hashlib
from datetime import date
from pathlib import Path

import pytest

from testorchestrator import backup as bk
from testorchestrator.extensions import db
from testorchestrator.tm.attachment_models import (
    TMAttachment, attachment_file_path)
from testorchestrator.tm.baseline_models import TMBaseline
from testorchestrator.tm.document_models import TMGeneratedDocument
from testorchestrator.tm.exec_models import (
    TMExecution, TMExecutionSequence, TMExecutionStep, TMResultStatus)
from testorchestrator.tm.models import (
    TMBuild, TMPlan, TMProject, TMStep, TMSuite, TMTestCase,
    TMTestCaseVersion, tm_setting)
from backup_restore_helpers import (
    ATTACHMENT_BYTES, BASELINE_BYTES, DATABASE_BASELINE_BYTES,
    DOCUMENT_BYTES, seed_tm_backup_graph)
from tests.conftest import make_app

PASS = "backup-passphrase-123"


@pytest.fixture
def tm_seed(app):
    return seed_tm_backup_graph(app)


def _payload(app):
    with app.app_context():
        data = bk.create_backup(app, PASS)
    return bk.decrypt_backup(data, PASS)


def test_backup_contains_every_tm_table_module_settings_content_and_file(
        app, tm_seed):
    payload = _payload(app)
    tm_names = {name for name, _model in bk._tm_models()}
    assert tm_names
    assert not (tm_names - set(payload["sections"]))
    assert payload["manifest"]["format_version"] == bk.FORMAT_VERSION == 2

    settings_rows = payload["sections"]["tm_module_settings"]
    assert {row["key"] for row in settings_rows} == {"attachment.max_bytes"}
    project_rows = payload["sections"]["tm_projects"]
    assert [row["id"] for row in project_rows] == [tm_seed["project"]]
    assert project_rows[0]["start_date"] == {"__date__": "2026-01-02"}
    assert payload["sections"]["tm_test_cases"][0]["identifier"] == \
        tm_seed["identifier"]
    assert payload["sections"]["tm_executions"][0]["sequence"] == \
        tm_seed["execution_sequence"]
    assert payload["sections"]["tm_execution_steps"][0]["actual"] == \
        "restored"
    assert payload["sections"]["tm_attachments"][0]["id"] == \
        tm_seed["attachment"]

    file_key = f"tm/attachment/{tm_seed['attachment']}"
    assert file_key in payload["tm_files"]
    assert payload["manifest"]["tm_files"][file_key]["sha256"] == \
        hashlib.sha256(ATTACHMENT_BYTES).hexdigest()
    assert f"tm/document/{tm_seed['document']}" in payload["tm_files"]
    assert f"tm/baseline/{tm_seed['baseline']}" in payload["tm_files"]
    database_rows = [row for row in payload["sections"]["tm_baselines"]
                     if row["id"] == tm_seed["database_baseline"]]
    assert database_rows[0]["payload_blob"]["__b64__"]


def _fresh_target(tmp_path):
    root = tmp_path / "fresh-target"
    root.mkdir()
    fresh = make_app(root, "fresh.db")
    with fresh.app_context():
        db.create_all()
    return fresh


def test_fresh_restore_round_trips_tm_graph_and_local_attachment(
        app, tmp_path, tm_seed):
    payload = _payload(app)
    # Exercise row-level ordering inside the self-referential suite tree:
    # even a child-first payload must restore parents before children.
    payload["sections"]["tm_suites"].reverse()
    fresh = _fresh_target(tmp_path)
    with fresh.app_context():
        report = bk.apply_restore(fresh, payload, "fresh", "backup-test")

    assert report["restored"]["tm_projects"] == 1
    assert report["restored"]["tm_local_files"] == 3
    with fresh.app_context():
        project = TMProject.query.one()
        assert project.id == tm_seed["project"]
        assert project.start_date == date(2026, 1, 2)
        assert tm_setting("attachment.max_bytes") == "123456"
        child_suite = db.session.get(TMSuite, tm_seed["child_suite"])
        assert child_suite.parent_id == tm_seed["suite"]
        case = TMTestCase.query.one()
        assert case.identifier == tm_seed["identifier"]
        version = TMTestCaseVersion.query.one()
        assert version.id == tm_seed["version"]
        assert TMStep.query.one().expected == "restored"
        assert TMPlan.query.one().id == tm_seed["plan"]
        assert TMBuild.query.one().id == tm_seed["build"]
        execution = TMExecution.query.one()
        assert execution.sequence == tm_seed["execution_sequence"]
        assert TMExecutionSequence.query.one().value == execution.sequence
        assert execution.status == TMResultStatus.PASSED
        assert TMExecutionStep.query.one().id == tm_seed["execution_step"]
        attachment = TMAttachment.query.one()
        assert attachment_file_path(attachment).read_bytes() == ATTACHMENT_BYTES
        document = db.session.get(TMGeneratedDocument, tm_seed["document"])
        document_path = (Path(fresh.instance_path) /
                         "tm_generated_documents" / document.storage_path)
        assert document_path.read_bytes() == DOCUMENT_BYTES
        baseline = db.session.get(TMBaseline, tm_seed["baseline"])
        baseline_path = (Path(fresh.instance_path) /
                         "tm_baselines" / baseline.storage_path)
        assert baseline_path.read_bytes() == BASELINE_BYTES
        database_baseline = db.session.get(
            TMBaseline, tm_seed["database_baseline"])
        assert database_baseline.payload_blob == DATABASE_BASELINE_BYTES


def _strip_tm_payload(payload):
    tm_names = {name for name, _model in bk._tm_models()}
    for name in tm_names:
        payload["sections"].pop(name, None)
        payload["manifest"]["sections"].pop(name, None)
    payload["tm_files"] = {}
    payload["manifest"]["tm_files"] = {}
    payload["manifest"]["format_version"] = 1
    return payload


def test_pre_fix_backup_without_tm_sections_still_restores_on_fresh_install(
        app, tmp_path, tm_seed):
    payload = _strip_tm_payload(_payload(app))

    fresh = _fresh_target(tmp_path)
    with fresh.app_context():
        report = bk.apply_restore(fresh, payload, "fresh", "backup-test")
        assert TMProject.query.count() == 0
    assert "tm_projects: absent in backup" in report["skipped"]


def test_replace_with_pre_fix_backup_carries_existing_tm_rows_forward(
        app, tm_seed):
    payload = _strip_tm_payload(_payload(app))

    with app.app_context():
        report = bk.apply_restore(app, payload, "replace", "admin")
        assert TMProject.query.count() == 1
        assert TMExecution.query.one().sequence == \
            tm_seed["execution_sequence"]
        attachment = TMAttachment.query.one()
        assert attachment_file_path(attachment).read_bytes() == ATTACHMENT_BYTES
    assert any("carried forward" in item for item in report["attention"])


def test_format_v2_backup_with_missing_tm_section_is_refused(app, tmp_path,
                                                              tm_seed):
    payload = _payload(app)
    payload["sections"].pop("tm_projects")
    payload["manifest"]["sections"].pop("tm_projects")
    fresh = _fresh_target(tmp_path)
    with fresh.app_context(), pytest.raises(
            bk.BackupError, match="incomplete Test Management backup"):
        bk.apply_restore(fresh, payload, "fresh", "backup-test")


def test_format_v2_backup_with_missing_local_file_entry_is_refused(
        app, tmp_path, tm_seed):
    payload = _payload(app)
    payload["tm_files"].pop(f"tm/attachment/{tm_seed['attachment']}")
    fresh = _fresh_target(tmp_path)
    with fresh.app_context(), pytest.raises(
            bk.BackupError, match="incomplete Test Management file payload"):
        bk.apply_restore(fresh, payload, "fresh", "backup-test")


def test_restore_normalizes_legacy_windows_storage_keys(
        app, tmp_path, tm_seed):
    payload = _payload(app)
    attachment_row = payload["sections"]["tm_attachments"][0]
    canonical_key = attachment_row["storage_path"]
    legacy_key = canonical_key.replace("/", "\\")
    attachment_row["storage_path"] = legacy_key
    file_key = f"tm/attachment/{tm_seed['attachment']}"
    payload["tm_files"][file_key]["storage_path"] = legacy_key
    payload["manifest"]["tm_files"][file_key]["storage_path"] = legacy_key

    fresh = _fresh_target(tmp_path)
    with fresh.app_context():
        report = bk.apply_restore(fresh, payload, "fresh", "backup-test")
        attachment = TMAttachment.query.one()
        assert attachment.storage_path == canonical_key
        assert "\\" not in attachment.storage_path
        assert attachment_file_path(attachment).read_bytes() == ATTACHMENT_BYTES
    assert any("tm_attachments: normalized 1 legacy Windows storage key"
               in item for item in report["attention"])


def test_restore_refuses_entries_colliding_at_one_portable_key(
        app, tmp_path, tm_seed):
    payload = _payload(app)
    source_row = payload["sections"]["tm_attachments"][0]
    colliding_row = copy.deepcopy(source_row)
    colliding_row["id"] = "collisionattachment0000000001"
    colliding_row["storage_path"] = source_row["storage_path"].replace("/", "\\")
    payload["sections"]["tm_attachments"].append(colliding_row)

    source_file_key = f"tm/attachment/{tm_seed['attachment']}"
    colliding_file_key = f"tm/attachment/{colliding_row['id']}"
    colliding_entry = copy.deepcopy(payload["tm_files"][source_file_key])
    colliding_entry["object_id"] = colliding_row["id"]
    colliding_entry["storage_path"] = colliding_row["storage_path"]
    payload["tm_files"][colliding_file_key] = colliding_entry

    fresh = _fresh_target(tmp_path)
    with fresh.app_context(), pytest.raises(
            bk.BackupError, match="collide at one portable storage location"):
        bk.apply_restore(fresh, payload, "fresh", "backup-test")
