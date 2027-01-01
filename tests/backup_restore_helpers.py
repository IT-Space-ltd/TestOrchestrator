"""Shared backup/restore TM graph fixture data and seeding helper."""

import hashlib
from datetime import date
from pathlib import Path

from testorchestrator.extensions import db
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.baseline_models import (
    BASELINE_STORAGE_DATABASE, BASELINE_STORAGE_OBJECT, TMBaseline)
from testorchestrator.tm.document_models import TMGeneratedDocument
from testorchestrator.tm.exec_models import (
    TMExecution, TMExecutionStep, TMResultStatus)
from testorchestrator.tm.models import (
    TMBuild, TMBuildState, TMPlan, TMPlanEntry, TMPlanStatus, TMProject,
    TMStep, TMSuite, TMTestCase, TMTestCaseVersion, new_id, tm_set_setting)
from testorchestrator.tm.storage_svc import (
    LOCAL_DESTINATION, PURPOSE_ATTACHMENT, PURPOSE_BASELINE,
    PURPOSE_DOCUMENT, non_guessable_key, put_file)

ATTACHMENT_BYTES = b"drumlin attachment backup bytes\n" * 4
DOCUMENT_BYTES = b"drumlin generated document bytes\n" * 3
BASELINE_BYTES = b"drumlin object baseline bytes\n" * 3
DATABASE_BASELINE_BYTES = b"drumlin database baseline bytes\n"


def seed_tm_backup_graph(app):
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


def decrypted_backup_payload(app, passphrase="backup-passphrase-123"):
    """Create and decrypt one real backup container for behavioral tests."""
    from testorchestrator import backup as bk
    with app.app_context():
        data = bk.create_backup(app, passphrase)
    return bk.decrypt_backup(data, passphrase)


def fresh_restore_target(tmp_path):
    """Create an isolated empty application database as a restore target."""
    from testorchestrator.extensions import db
    from tests.conftest import make_app
    root = tmp_path / "fresh-target"
    root.mkdir(exist_ok=True)
    fresh = make_app(root, "fresh.db")
    with fresh.app_context():
        db.create_all()
    return fresh
