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
from testorchestrator.tm.baseline_models import (
    BASELINE_STORAGE_DATABASE, BASELINE_STORAGE_OBJECT, TMBaseline)
from testorchestrator.tm.document_models import TMGeneratedDocument
from testorchestrator.tm.exec_models import (
    TMExecution, TMExecutionSequence, TMExecutionStep, TMResultStatus)
from testorchestrator.tm.models import (
    TMBuild, TMBuildState, TMPlan, TMPlanEntry, TMPlanStatus, TMProject,
    TMStep, TMSuite, TMTestCase, TMTestCaseVersion, new_id, tm_setting,
    tm_set_setting)
from testorchestrator.tm.storage_svc import (
    LOCAL_DESTINATION, PURPOSE_ATTACHMENT, PURPOSE_BASELINE,
    PURPOSE_DOCUMENT, non_guessable_key, put_file)
from tests.conftest import make_app

PASS = "backup-passphrase-123"
ATTACHMENT_BYTES = b"drumlin attachment backup bytes\n" * 4
DOCUMENT_BYTES = b"drumlin generated document bytes\n" * 3
BASELINE_BYTES = b"drumlin object baseline bytes\n" * 3
DATABASE_BASELINE_BYTES = b"drumlin database baseline bytes\n"


@pytest.fixture
def tm_seed(app):
    """Seed one compact but complete vertical TM object graph."""
    with app.app_context():
        tm_set_setting("attachment.max_bytes", "123456")
        project = TMProject(code="BKP", name="Backup project", owner="admin",
                            created_by="admin", start_date=date(2026, 1, 2))
        db.session.add(project)
        db.session.flush()
        suite = TMSuite(project_id=project.id, name="Backup suite", order=0)
        db.session.add(suite)
        db.session.flush()
        child_suite = TMSuite(project_id=project.id, parent_id=suite.id,
                              name="Backup child suite", order=1)
        db.session.add(child_suite)
        db.session.flush()
        case = TMTestCase(project_id=project.id, suite_id=suite.id,
                          created_by="admin")
        case.identifier = project.next_identifier("TC")
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(case_id=case.id, version=1,
                                    title="Backup case", author="admin")
        db.session.add(version)
        db.session.flush()
        step = TMStep(version_id=version.id, order=0, action="backup",
                      expected="restored")
        db.session.add(step)
        plan = TMPlan(project_id=project.id, name="Backup plan",
                      status=TMPlanStatus.ACTIVE, created_by="admin")
        plan.identifier = project.next_identifier("PLAN")
        db.session.add(plan)
        db.session.flush()
        build = TMBuild(plan_id=plan.id, name="build-1",
                        state=TMBuildState.OPEN, created_by="admin")
        entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                            pinned_version_id=version.id)
        db.session.add_all([build, entry])
        db.session.flush()
        execution = TMExecution(
            plan_id=plan.id, case_id=case.id, build_id=build.id,
            case_version_id=version.id, status=TMResultStatus.PASSED,
            executor="tester", notes="round trip")
        db.session.add(execution)
        db.session.flush()
        execution_step = TMExecutionStep(
            execution_id=execution.id, position=0,
            status=TMResultStatus.PASSED, actual="restored")
        db.session.add(execution_step)

        attachment_id = new_id()
        key = non_guessable_key(project.id, attachment_id)
        source = Path(app.instance_path) / "attachment-source.bin"
        source.write_bytes(ATTACHMENT_BYTES)
        stored_ref = put_file(source, key, LOCAL_DESTINATION,
                              PURPOSE_ATTACHMENT)
        attachment = TMAttachment(
            id=attachment_id, project_id=project.id, object_type="case",
            object_id=case.id, filename="evidence.txt",
            content_type="text/plain", size_bytes=len(ATTACHMENT_BYTES),
            checksum_sha256=hashlib.sha256(ATTACHMENT_BYTES).hexdigest(),
            storage_path=stored_ref,
            storage_destination=LOCAL_DESTINATION,
            description="backup evidence", uploaded_by="tester")
        db.session.add(attachment)

        document_id = new_id()
        document_key = non_guessable_key(project.id, document_id)
        document_source = Path(app.instance_path) / "document-source.bin"
        document_source.write_bytes(DOCUMENT_BYTES)
        document_ref = put_file(document_source, document_key,
                                LOCAL_DESTINATION, PURPOSE_DOCUMENT)
        document = TMGeneratedDocument(
            id=document_id, project_id=project.id, kind="report",
            title="Backup report", format="html", status="completed",
            filename="report.html", content_type="text/html",
            size_bytes=len(DOCUMENT_BYTES),
            checksum_sha256=hashlib.sha256(DOCUMENT_BYTES).hexdigest(),
            storage_path=document_ref,
            storage_destination=LOCAL_DESTINATION,
            created_by="tester")
        baseline_id = new_id()
        baseline_key = non_guessable_key(project.id, baseline_id)
        baseline_source = Path(app.instance_path) / "baseline-source.bin"
        baseline_source.write_bytes(BASELINE_BYTES)
        baseline_ref = put_file(baseline_source, baseline_key,
                                LOCAL_DESTINATION, PURPOSE_BASELINE)
        baseline = TMBaseline(
            id=baseline_id, project_id=project.id, kind="specification",
            name="object baseline", creator="tester",
            storage_mode=BASELINE_STORAGE_OBJECT,
            storage_destination=LOCAL_DESTINATION,
            storage_path=baseline_ref,
            checksum_sha256=hashlib.sha256(BASELINE_BYTES).hexdigest(),
            size_bytes=len(BASELINE_BYTES))
        database_baseline = TMBaseline(
            project_id=project.id, kind="specification",
            name="database baseline", creator="tester",
            storage_mode=BASELINE_STORAGE_DATABASE,
            payload_blob=DATABASE_BASELINE_BYTES,
            checksum_sha256=hashlib.sha256(
                DATABASE_BASELINE_BYTES).hexdigest(),
            size_bytes=len(DATABASE_BASELINE_BYTES))
        db.session.add_all([document, baseline, database_baseline])
        db.session.commit()
        return {
            "project": project.id, "suite": suite.id,
            "child_suite": child_suite.id, "case": case.id,
            "version": version.id, "step": step.id, "plan": plan.id,
            "build": build.id, "entry": entry.id,
            "execution": execution.id, "execution_step": execution_step.id,
            "execution_sequence": execution.sequence,
            "attachment": attachment.id, "document": document.id,
            "baseline": baseline.id,
            "database_baseline": database_baseline.id,
            "identifier": case.identifier,
        }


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
