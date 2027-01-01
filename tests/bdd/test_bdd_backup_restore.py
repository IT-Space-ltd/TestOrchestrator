import io
import json
import re

import pytest
from pytest_bdd import given, scenarios, then, when

from backup_restore_helpers import (
    ATTACHMENT_BYTES, seed_tm_backup_graph)
from testorchestrator import backup as bk
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, ValidationRestoreReport
from testorchestrator.tm.attachment_models import TMAttachment, attachment_file_path
from testorchestrator.tm.models import TMProject
from tests.conftest import login

scenarios("features/backup_restore.feature")

PASS = "backup-passphrase-123"
ADMIN_PW = "TestPassword-12345"


@pytest.fixture
def backup_flow(app, client):
    return {"app": app, "client": client, "archive": None,
            "response": None, "seed": None, "staged_id": ""}


@given("an administrator is signed in for backup administration")
def administrator_signed_in(backup_flow):
    response = login(backup_flow["client"], "admin")
    assert response.status_code == 200


@given("a tester is signed in for backup administration")
def sign_in_tester(backup_flow):
    response = login(backup_flow["client"], "tester")
    assert response.status_code == 200


@given("a Test Management project with local file evidence exists")
def tm_project_with_file_evidence(backup_flow):
    backup_flow["seed"] = seed_tm_backup_graph(backup_flow["app"])
    with backup_flow["app"].app_context():
        assert TMProject.query.count() == 1
        attachment = db.session.get(
            TMAttachment, backup_flow["seed"]["attachment"])
        assert attachment_file_path(attachment).read_bytes() == ATTACHMENT_BYTES


@when("the administrator creates an encrypted backup through the interface")
def create_backup_through_interface(backup_flow):
    backup_flow["response"] = backup_flow["client"].post(
        "/system/backup/create", data={
            "passphrase": PASS, "confirm": PASS, "password": ADMIN_PW})
    assert backup_flow["response"].status_code == 200
    backup_flow["archive"] = backup_flow["response"].data


@given("the administrator has downloaded a backup archive")
def downloaded_backup_archive(backup_flow):
    create_backup_through_interface(backup_flow)


@then("the response is an encrypted backup download")
def response_is_encrypted_backup(backup_flow):
    assert backup_flow["archive"][:4] == b"TOBK"
    disposition = backup_flow["response"].headers.get("Content-Disposition", "")
    assert ".tobackup" in disposition
    assert ATTACHMENT_BYTES not in backup_flow["archive"]


@then("the archive contains every Test Management section exactly once")
def archive_contains_every_tm_section(backup_flow):
    payload = bk.decrypt_backup(backup_flow["archive"], PASS)
    backup_flow["payload"] = payload
    tm_names = {name for name, _model in bk._tm_models()}
    section_names = set(payload["sections"])
    manifest_names = set(payload["manifest"]["sections"])
    assert tm_names
    assert tm_names <= section_names
    assert tm_names <= manifest_names
    assert len(payload["sections"]) == len(manifest_names)


@then("the archive embeds the local attachment bytes with checksum metadata")
def archive_embeds_attachment_bytes(backup_flow):
    payload = backup_flow["payload"]
    key = f"tm/attachment/{backup_flow['seed']['attachment']}"
    entry = payload["tm_files"][key]
    import base64
    import hashlib
    raw = base64.b64decode(entry["data"])
    assert raw == ATTACHMENT_BYTES
    assert entry["sha256"] == hashlib.sha256(ATTACHMENT_BYTES).hexdigest()
    assert payload["manifest"]["tm_files"][key]["size_bytes"] == len(raw)


@then("the backup creation is audited without the passphrase")
def backup_creation_is_audited(backup_flow):
    with backup_flow["app"].app_context():
        row = AuditEvent.query.filter_by(event="backup.created").one()
        assert row.username == "admin"
        assert PASS not in (row.detail or "")


def _upload_archive(state, data):
    return state["client"].post("/system/backup/restore/stage", data={
        "backup_file": (io.BytesIO(data), "roundtrip.tobackup"),
        "passphrase": PASS, "credential": ADMIN_PW},
        content_type="multipart/form-data")


@when("the administrator uploads the archive for restore validation")
def upload_archive_for_restore_validation(backup_flow):
    response = _upload_archive(backup_flow, backup_flow["archive"])
    assert response.status_code == 200
    assert b"Backup verified" in response.data
    match = re.search(rb'name="staged_id"[^>]*value="([0-9a-f]{32})"',
                      response.data)
    assert match
    backup_flow["staged_id"] = match.group(1).decode()
    backup_flow["response"] = response


@when("the administrator applies the staged restore")
def apply_staged_restore(backup_flow):
    backup_flow["response"] = backup_flow["client"].post(
        "/system/backup/restore/apply", data={
            "staged_id": backup_flow["staged_id"], "mode": "replace",
            "passphrase": PASS, "credential": ADMIN_PW},
        follow_redirects=True)
    assert backup_flow["response"].status_code == 200


@then("the restore report shows Test Management rows and local files restored")
def restore_report_shows_tm_restore(backup_flow):
    page = backup_flow["response"].data
    assert b"Restore applied" in page
    assert b"tm_projects" in page
    assert b"tm_local_files" in page
    assert b"restored 3 local Test Management file object" in page
    with backup_flow["app"].app_context():
        attachment = db.session.get(
            TMAttachment, backup_flow["seed"]["attachment"])
        assert attachment_file_path(attachment).read_bytes() == ATTACHMENT_BYTES


@then("immutable post-restore validation evidence is pending")
def post_restore_validation_evidence_pending(backup_flow):
    with backup_flow["app"].app_context():
        row = ValidationRestoreReport.query.one()
        assert row.status == "pending"
        assert row.verification_status == "pending"
        sections = json.loads(row.sections_json)
        assert sections["tm_projects"] == 1
        assert sections["tm_local_files"] == 3


@when("the administrator uploads a corrupted copy of the archive")
def upload_corrupted_archive(backup_flow):
    corrupted = backup_flow["archive"][:-1] + bytes(
        [backup_flow["archive"][-1] ^ 1])
    before = None
    with backup_flow["app"].app_context():
        before = TMProject.query.one().id
    backup_flow["project_before"] = before
    backup_flow["response"] = backup_flow["client"].post(
        "/system/backup/restore/stage", data={
            "backup_file": (io.BytesIO(corrupted), "corrupt.tobackup"),
            "passphrase": PASS, "credential": ADMIN_PW},
        content_type="multipart/form-data", follow_redirects=True)
    assert backup_flow["response"].status_code == 200


@then("the archive validation failure is shown and audited")
def archive_validation_failure_shown_and_audited(backup_flow):
    assert b"decryption failed" in backup_flow["response"].data
    with backup_flow["app"].app_context():
        row = AuditEvent.query.filter_by(event="backup.validate_failed").one()
        assert row.username == "admin"
        assert "decryption failed" in row.detail
        assert AuditEvent.query.filter_by(
            event="backup.validate_ok").count() == 0


@then("the existing Test Management project remains unchanged")
def existing_tm_project_unchanged(backup_flow):
    with backup_flow["app"].app_context():
        assert TMProject.query.count() == 1
        assert TMProject.query.one().id == backup_flow["project_before"]
        attachment = db.session.get(
            TMAttachment, backup_flow["seed"]["attachment"])
        assert attachment_file_path(attachment).read_bytes() == ATTACHMENT_BYTES


@when("the tester attempts backup administration actions")
def attempt_backup_actions_as_tester(backup_flow):
    backup_flow["responses"] = [
        backup_flow["client"].get("/system/backup"),
        backup_flow["client"].post("/system/backup/create", data={
            "passphrase": PASS, "confirm": PASS, "password": ADMIN_PW}),
        backup_flow["client"].post("/system/backup/restore/stage", data={
            "backup_file": (io.BytesIO(b"TOBK-invalid"), "bad.tobackup"),
            "passphrase": PASS, "credential": ADMIN_PW},
            content_type="multipart/form-data"),
        backup_flow["client"].post("/system/backup/restore/apply", data={
            "staged_id": "0" * 32, "mode": "replace", "passphrase": PASS,
            "credential": ADMIN_PW}),
    ]


@then("every backup administration action is forbidden")
def every_backup_action_forbidden(backup_flow):
    assert [response.status_code for response in backup_flow["responses"]] == \
        [403, 403, 403, 403]
    with backup_flow["app"].app_context():
        assert AuditEvent.query.filter_by(event="backup.created").count() == 0
        assert AuditEvent.query.filter_by(event="backup.validate_ok").count() == 0
