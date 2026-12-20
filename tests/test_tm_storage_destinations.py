"""Delta D19 STO-02..12 — TM files on shared storage destinations."""

import hashlib
import io
import json
import os
from pathlib import Path

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.execution import ArtifactStore, Project
from testorchestrator.logs import OperationalLog
from testorchestrator.models import AuditEvent, User
from testorchestrator.storage import backend_for
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.document_models import TMGeneratedDocument
from testorchestrator.tm.models import (TMProject, TMTestCase,
                                        TMTestCaseVersion, tm_setting)
from testorchestrator.tm.storage_jobs import process_storage_migrations
from testorchestrator.tm.storage_models import (TMStorageMigration,
                                                TMStorageMigrationItem)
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
        row = TMProject(code="STO", name="Storage project", owner="admin",
                        created_by="admin")
        db.session.add(row)
        db.session.commit()
        pid = row.id
    login(client, "admin")
    return pid


def _case(app, project_id):
    with app.app_context():
        project = db.session.get(TMProject, project_id)
        case = TMTestCase(project_id=project_id, created_by="admin")
        case.identifier = project.next_identifier("TC")
        db.session.add(case)
        db.session.flush()
        db.session.add(TMTestCaseVersion(
            case_id=case.id, version=1, title="Storage case", author="admin"))
        db.session.commit()
        return case.id


def _upload(client, project_id, case_id, data=b"storage payload\n",
            filename="evidence.txt"):
    return client.post(
        f"/tm/projects/{project_id}/attachments/case/{case_id}/upload",
        data={"file": (io.BytesIO(data), filename, "text/plain")},
        content_type="multipart/form-data", follow_redirects=True)


def _tested_local_store(app, name="tm-ext"):
    """A real validated existing storage destination. It uses the existing
    local backend inside the administrator-approved instance artifact root;
    that exercises the same backend abstraction without needing a network."""
    with app.app_context():
        holder = Project(name="Storage holder", description="tm")
        db.session.add(holder)
        db.session.flush()
        root = Path(app.instance_path).resolve() / "artifacts" / name
        store = ArtifactStore(
            project_id=holder.id, name=name, kind="local",
            config_json=json.dumps({"root": str(root)}))
        ok, message = backend_for(store).probe()
        assert ok, message
        from testorchestrator.tm.models import utcnow
        store.validated_at = utcnow()
        store.last_error = ""
        db.session.add(store)
        db.session.commit()
        return store.id, root


def _select_destinations(client, attachment_id, document_id=""):
    return client.post("/tm/settings/storage", data={
        "reason": "test configuration change",
        "action": "destinations",
        "attachment_destination": attachment_id,
        "document_destination": document_id,
    }, follow_redirects=True)


def test_admin_selects_tested_destination_and_old_files_stay_readable(
        client, app, project):
    case_id = _case(app, project)
    first = b"before destination switch\n"
    assert _upload(client, project, case_id, first, "before.txt").status_code == 200
    store_id, root = _tested_local_store(app)

    page = client.get("/tm/settings/storage")
    assert page.status_code == 200
    assert b"Arktos Drumlin attachment storage" in page.data
    assert b"tested" in page.data

    # Admin-only system setting: a non-admin TM user cannot mutate it.
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.commit()
    login(client, "tester")
    assert _select_destinations(client, store_id).status_code == 403
    login(client, "admin")

    response = _select_destinations(client, store_id)
    assert response.status_code == 200
    assert b"Storage destination settings saved" in response.data
    with app.app_context():
        assert tm_setting("attachment.storage_destination") == store_id
        assert AuditEvent.query.filter_by(
            event="tm.storage.settings").count() == 1

    second = b"after destination switch\n"
    assert _upload(client, project, case_id, second, "after.txt").status_code == 200
    with app.app_context():
        rows = TMAttachment.query.order_by(TMAttachment.created_at).all()
        assert len(rows) == 2
        old, new = rows
        assert old.storage_destination == "local"
        assert new.storage_destination == store_id
        assert "/" in new.storage_path
        assert "after.txt" not in new.storage_path  # non-guessable object key
        assert (root / new.storage_path).read_bytes() == second
        assert new.checksum_sha256 == hashlib.sha256(second).hexdigest()
        old_id, new_id = old.id, new.id

    # Changing the destination affects new files only; historical local bytes
    # remain readable through their recorded destination.
    assert client.get(
        f"/tm/projects/{project}/attachments/{old_id}/download").data == first
    assert client.get(
        f"/tm/projects/{project}/attachments/{new_id}/download").data == second


def test_untested_destination_refused_and_outage_is_explicit(
        client, app, project):
    case_id = _case(app, project)
    store_id, root = _tested_local_store(app, "tm-outage")
    with app.app_context():
        store = db.session.get(ArtifactStore, store_id)
        store.validated_at = None
        db.session.commit()
    response = _select_destinations(client, store_id)
    assert b"must pass its existing connection test" in response.data

    with app.app_context():
        store = db.session.get(ArtifactStore, store_id)
        from testorchestrator.tm.models import utcnow
        store.validated_at = utcnow()
        db.session.commit()
    assert _select_destinations(client, store_id).status_code == 200
    payload = b"stored before outage\n"
    assert _upload(client, project, case_id, payload).status_code == 200
    with app.app_context():
        attachment = TMAttachment.query.one()
        aid = attachment.id
        # Simulate a destination configuration/share failure after selection.
        # The backend policy check fails closed; there is no local fallback.
        store = db.session.get(ArtifactStore, store_id)
        store.config_json = json.dumps({"root": "/outside-approved-root"})
        db.session.commit()

    download = client.get(f"/tm/projects/{project}/attachments/{aid}/download")
    assert download.status_code == 503
    assert b"temporarily unavailable" in download.data
    upload = _upload(client, project, case_id, b"new bytes\n", "new.txt")
    assert b"storage is unavailable" in upload.data
    assert b"No local fallback" in upload.data
    with app.app_context():
        assert TMAttachment.query.count() == 1
        assert tm_setting("storage.last_error")
        assert OperationalLog.query.filter_by(
            component="tm.storage", severity="error").count() >= 1

    health = client.get("/system/health")
    assert health.status_code == 200
    assert b"Arktos Drumlin storage" in health.data
    assert b"unreachable" in health.data


def test_migration_verifies_checksums_removes_source_and_reports(
        client, app, project):
    case_id = _case(app, project)
    payload = b"migration checksum payload\n"
    assert _upload(client, project, case_id, payload).status_code == 200
    store_id, root = _tested_local_store(app, "migration-target")
    with app.app_context():
        attachment = TMAttachment.query.one()
        original_key = attachment.storage_path
        original_file = Path(app.instance_path) / "tm_attachments" / original_key
        assert original_file.is_file()
        checksum = attachment.checksum_sha256

    response = client.post("/tm/settings/storage", data={
        "reason": "test configuration change",
        "action": "start_migration", "target_destination": store_id,
        "include_attachments": "1", "remove_after_verification": "1",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"Storage migration report" in response.data
    with app.app_context():
        migration = TMStorageMigration.query.one()
        assert migration.status == "queued"
        process_storage_migrations(limit=1, batch_size=25)
        migration = db.session.get(TMStorageMigration, migration.id)
        assert migration.status == "completed"
        assert migration.total_count == 1
        assert migration.verified_count == 1
        assert migration.failed_count == 0
        report = migration.report()
        assert report["verified"] == 1
        assert report["cleanup_pending"] == 0
        item = TMStorageMigrationItem.query.one()
        assert item.status == "verified"
        assert item.checksum_sha256 == checksum
        assert item.source_key == original_key
        attachment = db.session.get(TMAttachment, attachment.id)
        assert attachment.storage_destination == store_id
        assert attachment.storage_path == item.target_key
        assert not original_file.exists()
        assert (root / attachment.storage_path).read_bytes() == payload
        aid = attachment.id
        assert AuditEvent.query.filter_by(
            event="tm.storage_migration.started").count() == 1

    assert client.get(
        f"/tm/projects/{project}/attachments/{aid}/download").data == payload


def test_failed_migration_finishes_and_explicit_resume_retries(
        client, app, project, monkeypatch):
    case_id = _case(app, project)
    payload = b"retry me\n"
    assert _upload(client, project, case_id, payload).status_code == 200
    store_id, _root = _tested_local_store(app, "resume-target")
    import testorchestrator.tm.storage_jobs as jobs
    real_copy = jobs.copy_stream_to_destination

    def failing_copy(*args, **kwargs):
        raise RuntimeError("injected target write failure")

    monkeypatch.setattr(jobs, "copy_stream_to_destination", failing_copy)
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        migration = jobs.queue_storage_migration(
            user, store_id, include_attachments=True,
            remove_after_verification=True)
        process_storage_migrations(limit=1, batch_size=5)
        migration = db.session.get(TMStorageMigration, migration.id)
        # A permanently bad file must not loop forever: it is reported and
        # the job finishes with errors while the source metadata is untouched.
        assert migration.status == "completed_with_errors"
        assert migration.failed_count == 1
        attachment = TMAttachment.query.one()
        assert attachment.storage_destination == "local"
        migration_id = migration.id

    monkeypatch.setattr(jobs, "copy_stream_to_destination", real_copy)
    resumed = client.post(
        f"/tm/settings/storage/migrations/{migration_id}/resume",
        follow_redirects=True)
    assert resumed.status_code == 200
    assert b"requeued" in resumed.data
    with app.app_context():
        process_storage_migrations(limit=1, batch_size=5)
        migration = db.session.get(TMStorageMigration, migration_id)
        assert migration.status == "completed"
        # Counts are state-based, not cumulative attempts: the retry did not
        # double-count the earlier injected failure.
        assert migration.verified_count == 1
        assert migration.failed_count == 0
        attachment = TMAttachment.query.one()
        assert attachment.storage_destination == store_id


def test_generated_documents_use_optional_destination_and_migrate(
        client, app, project):
    store_id, root = _tested_local_store(app, "document-target")
    with app.app_context():
        document = TMGeneratedDocument(
            project_id=project, kind="test_specification", title="Spec",
            format="html", status="completed", filename="spec.html",
            content_type="text/html")
        db.session.add(document)
        db.session.flush()
        from testorchestrator.tm.document_jobs import _store_bytes
        payload = b"<html>retained report</html>"
        _store_bytes(document, payload)
        db.session.commit()
        document_id = document.id
        original_path = Path(app.instance_path) / "tm_generated_documents" / \
            document.storage_path
        assert original_path.is_file()
        assert document.storage_destination == "local"

    response = client.post("/tm/settings/storage", data={
        "reason": "test configuration change",
        "action": "start_migration", "target_destination": store_id,
        "include_documents": "1", "remove_after_verification": "1",
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        process_storage_migrations(limit=1, batch_size=10)
        migration = TMStorageMigration.query.one()
        assert migration.status == "completed"
        document = db.session.get(TMGeneratedDocument, document_id)
        assert document.storage_destination == store_id
        assert (root / document.storage_path).read_bytes() == payload
        assert not original_path.exists()

    # STO-03: generated documents may use a separately configured destination.
    # New document bytes then go there directly rather than using the
    # attachment destination or a hidden local fallback.
    assert _select_destinations(client, "local", store_id).status_code == 200
    with app.app_context():
        assert tm_setting("document.storage_destination") == store_id
        second = TMGeneratedDocument(
            project_id=project, kind="test_specification", title="Direct",
            format="html", status="completed", filename="direct.html",
            content_type="text/html")
        db.session.add(second)
        db.session.flush()
        from testorchestrator.tm.document_jobs import _store_bytes
        direct_payload = b"<html>direct</html>"
        _store_bytes(second, direct_payload)
        db.session.commit()
        assert second.storage_destination == store_id
        assert (root / second.storage_path).read_bytes() == direct_payload


def test_independent_copy_and_integrity_report(client, app, project):
    case_id = _case(app, project)
    payload = b"copy integrity\n"
    assert _upload(client, project, case_id, payload).status_code == 200
    with app.app_context():
        source = TMAttachment.query.one()
        source_path = Path(app.instance_path) / "tm_attachments" / \
            source.storage_path
        from testorchestrator.tm.storage_svc import copy_attachment_file
        ref, destination = copy_attachment_file(source, project, "copyobject1")
        copied_path = Path(app.instance_path) / "tm_attachments" / ref
        assert destination == "local"
        assert copied_path.read_bytes() == payload
        assert os.stat(copied_path).st_ino != os.stat(source_path).st_ino
        copied_path.unlink()  # direct service probe; not a metadata row

        # The maintenance/orphan check sees both directions honestly.
        orphan = Path(app.instance_path) / "tm_attachments" / project / "orphan"
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_text("unreferenced")
        from testorchestrator.tm.storage_svc import tm_storage_integrity_report
        report = tm_storage_integrity_report()
        assert any(row["key"] == f"{project}/orphan"
                   for row in report["unmatched_file_candidates"])
        source_path.unlink()
        report = tm_storage_integrity_report()
        assert any(row["id"] == source.id
                   for row in report["records_missing_file"])

        from testorchestrator import evidence
        cli_report = evidence.prune_orphans(dry_run=True)
        assert cli_report["tm_storage"]["available"] is True
        assert cli_report["tm_storage"]["records_missing_file"]


def test_backup_records_external_storage_warning(client, app, project):
    with app.app_context():
        holder = Project(name="S3 holder", description="tm")
        db.session.add(holder)
        db.session.flush()
        store = ArtifactStore(
            project_id=holder.id, name="objects", kind="s3",
            config_json=json.dumps({"bucket": "tm-files", "prefix": "tm"}),
            credential_ref="s3-credential-name")
        from testorchestrator.tm.models import utcnow, tm_set_setting
        store.validated_at = utcnow()
        db.session.add(store)
        db.session.flush()
        tm_set_setting("attachment.storage_destination", store.id)
        db.session.commit()
        from testorchestrator.backup import _payload
        storage = _payload(app)["manifest"]["tm_storage"]
        assert storage["configured"] is True
        assert "external object storage" in storage["warning"]
        destination = storage["destinations"][0]
        assert destination["credential_ref"] == "s3-credential-name"
        assert "credential" not in destination["config"]
        assert "secret" not in destination["config"]
    page = client.get("/system/backup")
    assert page.status_code == 200
    assert b"Backup scope warning" in page.data
    assert b"external object storage" in page.data


def test_attachment_delete_uses_retryable_byte_deletion_queue(
        client, app, project):
    case_id = _case(app, project)
    payload = b"delete through queue\n"
    assert _upload(client, project, case_id, payload).status_code == 200
    store_id, root = _tested_local_store(app, "delete-target")
    assert _select_destinations(client, store_id).status_code == 200
    with app.app_context():
        # Move the existing local file to the external destination first.
        user = User.query.filter_by(username="admin").one()
        from testorchestrator.tm.storage_jobs import queue_storage_migration
        queue_storage_migration(user, store_id, include_attachments=True,
                                remove_after_verification=True)
        process_storage_migrations(limit=1, batch_size=5)
        attachment = TMAttachment.query.one()
        assert attachment.storage_destination == store_id
        byte_path = root / attachment.storage_path
        assert byte_path.is_file()
        aid = attachment.id

    response = client.post(
        f"/tm/projects/{project}/attachments/{aid}/delete",
        data={"reason": "test coverage deletion"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(TMAttachment, aid) is None
        from testorchestrator.tm.storage_models import TMStorageDeletion
        deletion = TMStorageDeletion.query.one()
        assert deletion.status == "pending"
        assert byte_path.is_file()  # metadata is gone; byte cleanup is durable
        process_storage_migrations(limit=1, batch_size=1)
        deletion = db.session.get(TMStorageDeletion, deletion.id)
        assert deletion.status == "completed"
        assert not byte_path.exists()


def test_batched_migration_continues_running_job_without_data_loss(
        client, app, project):
    case_id = _case(app, project)
    assert _upload(client, project, case_id, b"first\n", "first.txt").status_code == 200
    assert _upload(client, project, case_id, b"second\n", "second.txt").status_code == 200
    store_id, _root = _tested_local_store(app, "batch-target")
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        from testorchestrator.tm.storage_jobs import queue_storage_migration
        migration = queue_storage_migration(
            user, store_id, include_attachments=True,
            remove_after_verification=False)
        migration_id = migration.id
        first_pass = process_storage_migrations(limit=1, batch_size=1)
        assert first_pass == 1
        migration = db.session.get(TMStorageMigration, migration_id)
        assert migration.status == "running"
        assert migration.verified_count == 1
        # Exactly one row has moved; the other remains readable at local.
        states = [row.storage_destination for row in TMAttachment.query.all()]
        assert states.count("local") == 1
        assert states.count(store_id) == 1
        # The next worker tick continues a fresh running job; it does not
        # wait for the stale-heartbeat window because batches are bounded.
        second_pass = process_storage_migrations(limit=1, batch_size=1)
        assert second_pass == 1
        migration = db.session.get(TMStorageMigration, migration_id)
        assert migration.status == "completed"
        assert migration.verified_count == 2
        assert {row.storage_destination for row in TMAttachment.query.all()} == {store_id}
        # remove_after_verification was false: both independent source copies
        # remain as administrator-visible rollback/cleanup state.
        local_files = list((Path(app.instance_path) / "tm_attachments").rglob("*"))
        assert len([path for path in local_files if path.is_file()]) == 2


class _FakeS3Client:
    """Small in-memory S3-compatible client implementing exactly the backend
    methods used by the existing artifact-store abstraction."""

    def __init__(self):
        self.objects = {}

    def head_bucket(self, Bucket):
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def upload_file(self, filename, Bucket, Key):
        self.objects[Key] = Path(filename).read_bytes()

    def put_object(self, Bucket, Key, Body):
        self.objects[Key] = Body

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise FileNotFoundError(Key)
        return {"ContentLength": len(self.objects[Key])}

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise FileNotFoundError(Key)
        return {"Body": io.BytesIO(self.objects[Key])}

    def copy_object(self, Bucket, Key, CopySource):
        source = CopySource["Key"]
        if source not in self.objects:
            raise FileNotFoundError(source)
        self.objects[Key] = bytes(self.objects[source])

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)
        return {}

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken=None):
        return {"Contents": [{"Key": key} for key in sorted(self.objects)
                             if key.startswith(Prefix)],
                "IsTruncated": False}


def test_validated_s3_compatible_destination_receives_new_uploads(
        client, app, project, monkeypatch):
    case_id = _case(app, project)
    old_payload = b"local before s3\n"
    assert _upload(client, project, case_id, old_payload, "old.txt").status_code == 200
    fake = _FakeS3Client()
    import boto3
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: fake)
    with app.app_context():
        holder = Project(name="S3 TM holder", description="tm")
        db.session.add(holder)
        db.session.flush()
        store = ArtifactStore(
            project_id=holder.id, name="s3-compatible", kind="s3",
            config_json=json.dumps({"bucket": "tm-bucket", "prefix": "tm",
                                    "path_style": True}))
        ok, message = backend_for(store).probe()
        assert ok, message
        from testorchestrator.tm.models import utcnow
        store.validated_at = utcnow()
        db.session.add(store)
        db.session.commit()
        store_id = store.id
    assert _select_destinations(client, store_id).status_code == 200
    new_payload = b"new object storage bytes\n"
    assert _upload(client, project, case_id, new_payload, "new.txt").status_code == 200
    with app.app_context():
        rows = TMAttachment.query.order_by(TMAttachment.created_at).all()
        old, new = rows
        assert old.storage_destination == "local"
        assert new.storage_destination == store_id
        assert new.storage_path.startswith(f"tm/{project}/")
        assert "new.txt" not in new.storage_path
        assert fake.objects[new.storage_path] == new_payload
        old_id, new_id = old.id, new.id
    assert client.get(
        f"/tm/projects/{project}/attachments/{old_id}/download").data == old_payload
    assert client.get(
        f"/tm/projects/{project}/attachments/{new_id}/download").data == new_payload


def test_project_delete_queues_attachment_and_document_byte_cleanup(
        client, app, project):
    case_id = _case(app, project)
    assert _upload(client, project, case_id, b"project bytes\n").status_code == 200
    with app.app_context():
        attachment = TMAttachment.query.one()
        attachment_path = Path(app.instance_path) / "tm_attachments" / \
            attachment.storage_path
        document = TMGeneratedDocument(
            project_id=project, kind="test_specification", title="Project doc",
            format="html", status="completed", filename="doc.html",
            content_type="text/html")
        db.session.add(document)
        db.session.flush()
        from testorchestrator.tm.document_jobs import _store_bytes
        _store_bytes(document, b"<html>project</html>")
        row = db.session.get(TMProject, project)
        from testorchestrator.tm.models import TMProjectStatus
        row.status = TMProjectStatus.ARCHIVED
        db.session.commit()
        document_path = Path(app.instance_path) / "tm_generated_documents" / \
            document.storage_path
        assert attachment_path.is_file()
        assert document_path.is_file()

    response = client.post(f"/tm/projects/{project}/delete",
                           data={"confirm_code": "STO", "reason": "test lifecycle reason"},
                           follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        from testorchestrator.tm.storage_models import TMStorageDeletion
        deletions = TMStorageDeletion.query.all()
        assert {row.object_kind for row in deletions} == {"attachment", "document"}
        assert attachment_path.is_file()
        assert document_path.is_file()
        assert process_storage_migrations(limit=1, batch_size=1) == 2
        assert not attachment_path.exists()
        assert not document_path.exists()
        assert {row.status for row in TMStorageDeletion.query.all()} == {"completed"}
