"""Defect-driven branch coverage for backup archive and restore behavior."""

import base64
import copy
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import Column, String, Table

from backup_restore_helpers import (
    ATTACHMENT_BYTES, decrypted_backup_payload, fresh_restore_target,
    seed_tm_backup_graph)
from testorchestrator import backup as bk
from testorchestrator.execution import ArtifactStore, Project, Schedule
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent, User
from testorchestrator.tm.attachment_models import TMAttachment
from testorchestrator.tm.models import TMProject, tm_set_setting
from testorchestrator.tm.storage_svc import local_root
from tests.conftest import login

PASS = "backup-passphrase-123"
ADMIN_PW = "TestPassword-12345"


def _file_entry(raw=b"archive-bytes", object_id="object1"):
    digest = hashlib.sha256(raw).hexdigest()
    entry = {
        "purpose": "attachment", "object_id": object_id,
        "storage_path": "project/object.bin", "size_bytes": len(raw),
        "sha256": digest, "data": base64.b64encode(raw).decode(),
    }
    meta = {key: entry[key] for key in
            ("purpose", "object_id", "storage_path", "size_bytes", "sha256")}
    return f"tm/attachment/{object_id}", entry, meta


def _encrypted_container(raw: bytes, passphrase=PASS) -> bytes:
    salt, nonce = os.urandom(16), os.urandom(12)
    header = {
        "format_version": bk.FORMAT_VERSION,
        "app_version": "coverage-test",
        "db_revision": "test-revision",
        "platform": "test",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "kdf": {"name": "scrypt", "salt": base64.b64encode(salt).decode(),
                "n": 2 ** 12, "r": 1, "p": 1, "length": 32},
        "cipher": "AES-256-GCM",
        "nonce": base64.b64encode(nonce).decode(),
    }
    hbytes = json.dumps(header, separators=(",", ":")).encode()
    key = bk._derive(passphrase, header["kdf"])
    ciphertext = AESGCM(key).encrypt(nonce, raw, hbytes)
    return bk.MAGIC + len(hbytes).to_bytes(4, "little") + hbytes + ciphertext


def test_tm_model_catalogue_rejects_unmapped_metadata_table(app):
    fake = Table("tm_backup_catalogue_orphan", db.metadata,
                 Column("id", String(32), primary_key=True))
    try:
        with app.app_context(), pytest.raises(
                bk.BackupError, match="catalogue is incomplete"):
            bk._tm_models()
    finally:
        db.metadata.remove(fake)
    with app.app_context():
        assert bk._tm_models()


def test_tm_model_catalogue_rejects_unsortable_dependency_graph(
        app, monkeypatch):
    def broken_sorted_tables(_metadata):
        raise RuntimeError("dependency cycle")

    monkeypatch.setattr(type(db.metadata), "sorted_tables",
                        property(broken_sorted_tables))
    with app.app_context(), pytest.raises(
            bk.BackupError, match="dependency graph is not restorable"):
        bk._tm_models()


def test_json_identity_file_key_and_kdf_boundaries():
    assert bk._hashable_json_value({"b": [2, 1], "a": 1}) == \
        '{"a": 1, "b": [2, 1]}'
    assert bk._hashable_json_value("plain") == "plain"
    assert bk._tm_file_key("at-tachment!", "obj ect-123") == \
        "tm/attachment/object123"
    with pytest.raises(bk.BackupError, match="payload identity"):
        bk._tm_file_key("!!!", "object")
    with pytest.raises(bk.BackupError, match="payload identity"):
        bk._tm_file_key("attachment", "!!!")
    with pytest.raises(bk.BackupError, match="unsupported KDF"):
        bk._derive(PASS, {"name": "pbkdf2"})
    key = bk._derive(PASS, {
        "name": "scrypt", "salt": base64.b64encode(b"0123456789abcdef").decode(),
        "n": 2, "r": 1, "p": 1, "length": 16})
    assert len(key) == 16


def _local_row(ref, object_id="file-object", checksum="", size=None):
    return SimpleNamespace(
        id=object_id, checksum_sha256=checksum, size_bytes=size,
        storage_destination="local", storage_path=ref)


def test_read_tm_file_entry_success_and_refusal_branches(app):
    with app.app_context():
        root = local_root("attachment")
        target = root / "coverage" / "object.bin"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(ATTACHMENT_BYTES)
        row = _local_row(
            "coverage/object.bin",
            checksum=hashlib.sha256(ATTACHMENT_BYTES).hexdigest(),
            size=len(ATTACHMENT_BYTES))
        key, entry, meta = bk._read_tm_file_entry(
            row, "attachment", row.storage_path)
        assert key == "tm/attachment/fileobject"
        assert base64.b64decode(entry["data"]) == ATTACHMENT_BYTES
        assert meta["sha256"] == row.checksum_sha256

        missing_reference_row = _local_row("")
        unreadable_row = _local_row("coverage/missing.bin")
        checksum_row = _local_row("coverage/object.bin", checksum="0" * 64)
        size_row = _local_row(
            "coverage/object.bin",
            checksum=hashlib.sha256(ATTACHMENT_BYTES).hexdigest(),
            size=len(ATTACHMENT_BYTES) + 1)
        with pytest.raises(bk.BackupError, match="no local storage reference"):
            bk._read_tm_file_entry(missing_reference_row, "attachment", "")
        with pytest.raises(bk.BackupError, match="bytes are unreadable"):
            bk._read_tm_file_entry(
                unreadable_row, "attachment", "coverage/missing.bin")
        with pytest.raises(bk.BackupError, match="checksum mismatch"):
            bk._read_tm_file_entry(
                checksum_row, "attachment", "coverage/object.bin")
        with pytest.raises(bk.BackupError, match="size mismatch"):
            bk._read_tm_file_entry(
                size_row, "attachment", "coverage/object.bin")


def test_collect_tm_files_reports_external_objects_without_embedding(app):
    seed = seed_tm_backup_graph(app)
    with app.app_context():
        attachment = db.session.get(TMAttachment, seed["attachment"])
        attachment.storage_destination = "external-store"
        db.session.commit()
        entries, _manifest, summary = bk.collect_tm_files()
        assert f"tm/attachment/{seed['attachment']}" not in entries
        assert f"tm/document/{seed['document']}" in entries
        assert summary["embedded_count"] == 2
        assert summary["not_embedded_count"] == 1
        assert summary["not_embedded"] == [{
            "purpose": "attachment", "object_id": seed["attachment"],
            "destination": "external-store"}]
        assert "not embedded" in summary["warning"]


def test_tm_storage_manifest_missing_external_secret_free_and_error(app,
                                                                   monkeypatch):
    with app.app_context():
        tm_set_setting("attachment.storage_destination", "missing-store")
        db.session.commit()
        missing = bk.tm_storage_manifest()
        assert {"id": "missing-store", "kind": "missing",
                "location": "missing"} in missing["destinations"]
        assert missing["warning"] == ""

        project = Project(name="backup storage")
        db.session.add(project)
        db.session.flush()
        store = ArtifactStore(
            project_id=project.id, name="Mounted share", kind="mounted",
            config_json=json.dumps({
                "root": "/mnt/backups", "credential": "hidden",
                "secret": "hidden-too"}),
            credential_ref="credential-reference")
        db.session.add(store)
        db.session.flush()
        tm_set_setting("attachment.storage_destination", store.id)
        tm_set_setting("document.storage_destination", store.id)
        db.session.commit()
        external = bk.tm_storage_manifest()
        row = next(item for item in external["destinations"]
                   if item["id"] == store.id)
        assert row["config"] == {"root": "/mnt/backups"}
        assert row["credential_ref"] == "credential-reference"
        assert "require filesystem backup" in external["warning"]

        import testorchestrator.tm.storage_svc as storage_svc

        def broken_configured_destination(_purpose):
            raise RuntimeError("settings backend unavailable")

        monkeypatch.setattr(storage_svc, "configured_destination",
                            broken_configured_destination)
        unreadable = bk.tm_storage_manifest()
        assert unreadable["configured"] is False
        assert "settings backend unavailable" in unreadable["warning"]


def test_create_backup_passphrase_and_payload_size_boundaries(app, monkeypatch):
    with app.app_context():
        with pytest.raises(bk.BackupError, match="passphrase"):
            bk.create_backup(app, "short")
        monkeypatch.setattr(bk, "MAX_PAYLOAD_BYTES", 128)
        with pytest.raises(bk.BackupError, match="payload exceeds size bound"):
            bk.create_backup(app, PASS)


def test_parse_header_rejects_archive_boundaries(app, monkeypatch):
    with app.app_context():
        valid = bk.create_backup(app, PASS)
    monkeypatch.setattr(bk, "MAX_ARCHIVE_BYTES", 8)
    with pytest.raises(bk.BackupError, match="maximum size"):
        bk.parse_header(valid[:9])
    monkeypatch.undo()

    empty_length_archive = bk.MAGIC + (0).to_bytes(4, "little") + b"x"
    oversized_length_archive = bk.MAGIC + (
        bk.MAX_HEADER_BYTES + 1).to_bytes(4, "little") + b"x"
    short_header_archive = bk.MAGIC + (2).to_bytes(4, "little") + b"{}"
    truncated_json_archive = bk.MAGIC + (1).to_bytes(4, "little") + b"{x"
    with pytest.raises(bk.BackupError, match="corrupt header length"):
        bk.parse_header(empty_length_archive)
    with pytest.raises(bk.BackupError, match="corrupt header length"):
        bk.parse_header(oversized_length_archive)
    with pytest.raises(bk.BackupError, match="corrupt header length"):
        bk.parse_header(short_header_archive)
    with pytest.raises(bk.BackupError, match="corrupt header"):
        bk.parse_header(truncated_json_archive)
    bad_cipher = json.dumps({"format_version": 1, "cipher": "none"}).encode()
    bad_cipher_archive = bk.MAGIC + len(bad_cipher).to_bytes(4, "little") + \
        bad_cipher + b"ciphertext"
    with pytest.raises(bk.BackupError, match="unsupported cipher"):
        bk.parse_header(bad_cipher_archive)


def test_section_file_and_tm_payload_validation_branches():
    with pytest.raises(bk.BackupError, match="missing from payload"):
        bk._validate_section_checksums(
            {"sections": {}}, {"sections": {"users": {"sha256": "x"}}})
    rows = [{"id": 1}]
    wrong = hashlib.sha256(b"different").hexdigest()
    with pytest.raises(bk.BackupError, match="checksum mismatch in section"):
        bk._validate_section_checksums(
            {"sections": {"users": rows}},
            {"sections": {"users": {"sha256": wrong}}})
    with pytest.raises(bk.BackupError, match="unexpected file entry"):
        bk._validate_payload_file_names({"files": {"evil.exe": "AA=="}})
    with pytest.raises(bk.BackupError, match="corrupt TM file entry"):
        bk._tm_file_entry_bytes("tm/attachment/object1", {"data": "not b64!"})

    key, entry, meta = _file_entry()
    valid_payload = {"tm_files": {key: entry}}
    valid_manifest = {"tm_files": {key: dict(meta)}}
    bk._validate_tm_file_entries(valid_payload, valid_manifest)
    with pytest.raises(bk.BackupError, match=bk.CORRUPT_TM_FILE_PAYLOAD):
        bk._validate_tm_file_entries({"tm_files": []}, valid_manifest)
    with pytest.raises(bk.BackupError, match="does not match the payload"):
        bk._validate_tm_file_entries(valid_payload, {"tm_files": {}})
    bad_meta_payload = {"tm_files": {key: entry}}
    bad_meta_manifest = {"tm_files": {key: "not-a-dict"}}
    with pytest.raises(bk.BackupError, match=bk.CORRUPT_TM_FILE_PAYLOAD):
        bk._validate_tm_file_entries(bad_meta_payload, bad_meta_manifest)
    with pytest.raises(bk.BackupError, match="unexpected TM file entry"):
        bk._validate_tm_file_entries(
            {"tm_files": {"bad-key": entry}},
            {"tm_files": {"bad-key": dict(meta)}})
    mismatched = dict(entry)
    mismatched["object_id"] = "other-object"
    with pytest.raises(bk.BackupError, match="manifest mismatch"):
        bk._validate_tm_file_entries(
            {"tm_files": {key: mismatched}}, valid_manifest)
    wrong_size_entry = dict(entry)
    wrong_size_entry["size_bytes"] = len(base64.b64decode(entry["data"])) + 1
    wrong_size_meta = dict(meta)
    wrong_size_meta["size_bytes"] = wrong_size_entry["size_bytes"]
    with pytest.raises(bk.BackupError, match="checksum mismatch in TM file"):
        bk._validate_tm_file_entries(
            {"tm_files": {key: wrong_size_entry}},
            {"tm_files": {key: wrong_size_meta}})


def test_tm_section_and_file_completeness_validation_branches():
    with pytest.raises(bk.BackupError, match=bk.CORRUPT_BACKUP_FORMAT_VERSION):
        bk._validate_tm_section_completeness(
            {"sections": {}}, {"format_version": "not-a-version"})
    bk._validate_tm_section_completeness(
        {"sections": {}}, {"format_version": 1})
    with pytest.raises(bk.BackupError, match="incomplete Test Management backup"):
        bk._validate_tm_section_completeness(
            {"sections": {}}, {"format_version": 2})

    assert bk._payload_section_rows({"sections": {}}, "tm_attachments") == []
    with pytest.raises(bk.BackupError, match="corrupt section"):
        bk._payload_section_rows(
            {"sections": {"tm_attachments": {"not": "a list"}}},
            "tm_attachments")

    with pytest.raises(bk.BackupError, match=bk.CORRUPT_BACKUP_FORMAT_VERSION):
        bk._validate_tm_file_completeness(
            {"sections": {}}, {"format_version": "bad"})
    bk._validate_tm_file_completeness({"sections": {}}, {"format_version": 1})
    missing_payload = {
        "sections": {"tm_attachments": [{
            "id": "attachment-missing-file", "file_state": "stored"}]},
        "tm_files": {},
    }
    with pytest.raises(bk.BackupError, match="missing tm/attachment"):
        bk._validate_tm_file_completeness(
            missing_payload, {"format_version": 2})
    unexpected_payload = {
        "sections": {"tm_attachments": []},
        "tm_files": {"tm/attachment/unexpected": {}},
    }
    with pytest.raises(bk.BackupError, match="unexpected tm/attachment"):
        bk._validate_tm_file_completeness(
            unexpected_payload, {"format_version": 2})


def test_decrypt_backup_rejects_oversized_and_non_json_payloads(monkeypatch):
    oversized_archive = _encrypted_container(b"12345")
    non_json_archive = _encrypted_container(b"not-json")
    monkeypatch.setattr(bk, "MAX_PAYLOAD_BYTES", 4)
    with pytest.raises(bk.BackupError, match="payload exceeds size bound"):
        bk.decrypt_backup(oversized_archive, PASS)
    monkeypatch.undo()
    with pytest.raises(bk.BackupError, match="corrupt payload"):
        bk.decrypt_backup(non_json_archive, PASS)


def test_setup_token_lifecycle_and_validation_edges(app, monkeypatch):
    path = bk._setup_token_path(app)
    path.unlink(missing_ok=True)
    monkeypatch.setattr(bk, "unconfigured", lambda: False)
    path.write_text("stale-token|9999999999")
    bk.ensure_setup_token(app)
    assert not path.exists()

    monkeypatch.setattr(bk, "unconfigured", lambda: True)
    path.write_text("malformed")
    bk.ensure_setup_token(app)
    first = path.read_text()
    token, expiry = first.split("|", 1)
    assert len(token) > 20
    assert float(expiry) > time.time()
    bk.ensure_setup_token(app)
    assert path.read_text() == first

    path.write_text(f"expired-token|{time.time() - 1}")
    bk.ensure_setup_token(app)
    assert path.read_text().split("|", 1)[0] != "expired-token"


def test_setup_token_database_probe_failure_returns_quietly(app, monkeypatch):
    def broken_unconfigured():
        raise RuntimeError("database not migrated")

    monkeypatch.setattr(bk, "unconfigured", broken_unconfigured)
    bk.ensure_setup_token(app)
    assert not bk._setup_token_path(app).exists()


def test_check_setup_token_shape_expiry_and_digest(app):
    path = bk._setup_token_path(app)
    path.unlink(missing_ok=True)
    assert bk.check_setup_token(app, "") is False
    assert bk.check_setup_token(app, "anything") is False
    path.write_text("malformed")
    assert bk.check_setup_token(app, "malformed") is False
    path.write_text(f"expired|{time.time() - 1}")
    assert bk.check_setup_token(app, "expired") is False
    path.write_text(f"correct|{time.time() + 60}")
    assert bk.check_setup_token(app, "wrong") is False
    assert bk.check_setup_token(app, "correct") is True


def test_staged_path_and_cleanup_edges(app):
    with pytest.raises(bk.BackupError, match="invalid staged id"):
        bk.staged_path(app, "../not-hex")
    with pytest.raises(bk.BackupError, match="expired"):
        bk.staged_path(app, "0" * 32)

    staging = Path(app.instance_path) / "restore-staging"
    staging.mkdir(parents=True, exist_ok=True)
    stale = staging / "stale.tobackup"
    fresh = staging / "fresh.tobackup"
    stale.write_bytes(b"old")
    fresh.write_bytes(b"new")
    old = time.time() - bk.STAGE_TTL - 10
    os.utime(stale, (old, old))
    bk.cleanup_staging(app)
    assert not stale.exists()
    assert fresh.exists()
    fresh.unlink()
    staging.rmdir()
    bk.cleanup_staging(app)


def test_rearm_schedule_all_outcomes():
    now = datetime.now(timezone.utc)
    assert bk._rearm_schedule({"enabled": False}, now) == ""
    assert bk._rearm_schedule({"enabled": True, "next_run_at": "bad"}, now) == ""
    future = {"enabled": True,
              "next_run_at": {"__dt__": (now + timedelta(minutes=5)).isoformat()}}
    assert bk._rearm_schedule(future, now) == ""

    naive_once = {
        "enabled": True, "kind": "once", "name": "once",
        "next_run_at": {"__dt__": (now - timedelta(minutes=5))
                                  .replace(tzinfo=None).isoformat()},
    }
    assert "disabled" in bk._rearm_schedule(naive_once, now)
    assert naive_once["enabled"] is False

    interval = {
        "enabled": True, "kind": "interval", "interval_minutes": 15,
        "next_run_at": {"__dt__": (now - timedelta(minutes=5)).isoformat()},
    }
    assert bk._rearm_schedule(interval, now) == "re-armed to next interval"
    rearmed = datetime.fromisoformat(interval["next_run_at"]["__dt__"])
    assert rearmed == now + timedelta(minutes=15)


def test_prepare_restored_row_schedule_timezone_and_key_normalization(app):
    now = datetime.now(timezone.utc)
    report = {"attention": []}
    schedule_cols = {c.name: c for c in Schedule.__table__.columns}
    raw_schedule = {
        "name": "nightly", "enabled": True, "kind": "interval",
        "interval_minutes": 30,
        "next_run_at": {"__dt__": (now - timedelta(minutes=1)).isoformat()},
    }
    clean_schedule = bk._prepare_restored_row(
        "schedules", raw_schedule, schedule_cols, now, report)
    assert clean_schedule["next_run_at"] == now + timedelta(minutes=30)
    assert any("nightly: re-armed" in item for item in report["attention"])
    future_schedule = dict(raw_schedule)
    future_schedule["next_run_at"] = {
        "__dt__": (now + timedelta(minutes=10)).isoformat()}
    before_attention = list(report["attention"])
    bk._prepare_restored_row(
        "schedules", future_schedule, schedule_cols, now, report)
    assert report["attention"] == before_attention

    user_cols = {c.name: c for c in User.__table__.columns}
    clean_user = bk._prepare_restored_row(
        "users", {"username": "restored", "timezone": "Invalid/Zone"},
        user_cols, now, report)
    assert clean_user["timezone"] == "UTC"
    assert any("invalid time zone" in item for item in report["attention"])

    attachment_cols = {c.name: c for c in TMAttachment.__table__.columns}
    clean_attachment = bk._prepare_restored_row(
        "tm_attachments", {"storage_path": "project\\object.bin"},
        attachment_cols, now, report)
    assert clean_attachment["storage_path"] == "project/object.bin"


def test_prepare_tm_sections_partial_v1_and_current_row_bound(app, monkeypatch):
    seed_tm_backup_graph(app)
    with app.app_context():
        tm_name = next(name for name, _model in bk._tm_models())
        report = {"attention": []}
        with pytest.raises(bk.BackupError, match="incomplete Test Management"):
            bk._prepare_tm_sections_for_restore(
                {tm_name: []}, "replace", report, 1)

        monkeypatch.setattr(bk, "MAX_ROWS_PER_SECTION", 0)
        with pytest.raises(bk.BackupError, match="current TM section"):
            bk._prepare_tm_sections_for_restore({}, "replace", report, 1)


def test_prepare_tm_sections_v1_replace_with_no_current_rows_is_quiet(app):
    with app.app_context():
        report = {"attention": []}
        carried = bk._prepare_tm_sections_for_restore(
            {}, "replace", report, 1)
        tm_names = {name for name, _model in bk._tm_models()}
        assert tm_names <= set(carried)
        assert all(carried[name] == [] for name in tm_names)
        assert report["attention"] == []


def test_local_file_path_write_and_validation_guards(app, monkeypatch):
    with app.app_context():
        root = local_root("attachment").resolve()
        assert bk._safe_local_tm_file_path(
            "attachment", "coverage/nested.bin") == root / "coverage/nested.bin"
        with pytest.raises(bk.BackupError, match="escapes the local root"):
            bk._safe_local_tm_file_path("attachment", "../outside.bin")
        with pytest.raises(bk.BackupError, match=bk.CORRUPT_TM_FILE_PAYLOAD):
            bk._validated_tm_file_entries({"tm_files": ["corrupt"]})

        bk._write_tm_local_file("attachment", "coverage/write.bin", b"payload")
        assert (root / "coverage/write.bin").read_bytes() == b"payload"

        real_replace = os.replace

        def tampering_replace(src, dst):
            real_replace(src, dst)
            Path(dst).write_bytes(b"tampered")

        monkeypatch.setattr(bk.os, "replace", tampering_replace)
        with pytest.raises(bk.BackupError, match="verification failed"):
            bk._write_tm_local_file(
                "attachment", "coverage/tampered.bin", b"payload")
        monkeypatch.undo()

        real_unlink = Path.unlink

        def unlink_fails_for_temp(self, *args, **kwargs):
            if self.name.startswith(".restore-"):
                raise OSError("cleanup failed")
            return real_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", unlink_fails_for_temp)
        bk._write_tm_local_file(
            "attachment", "coverage/cleanup.bin", b"payload")
        assert (root / "coverage/cleanup.bin").read_bytes() == b"payload"


def test_tm_file_row_entry_matching_and_byte_validation(app):
    key, entry, _meta = _file_entry(object_id="row-object")
    with pytest.raises(bk.BackupError, match="corrupt TM file entry"):
        bk._tm_file_row_for_entry(key, {"purpose": "unknown"}, {})
    with app.app_context():
        with pytest.raises(bk.BackupError, match="no restored metadata row"):
            bk._tm_file_row_for_entry(
                key, entry, {"attachment": TMAttachment})

    row = SimpleNamespace(storage_destination="external",
                          storage_path=entry["storage_path"],
                          checksum_sha256=entry["sha256"], size_bytes=12)
    with pytest.raises(bk.BackupError, match="not a local object"):
        bk._tm_file_entry_matches_row(key, entry, row)
    row.storage_destination = "local"
    bk._tm_file_entry_matches_row(key, entry, row)
    bad_path = dict(entry, storage_path="other/path.bin")
    with pytest.raises(bk.BackupError, match="does not match its metadata row"):
        bk._tm_file_entry_matches_row(key, bad_path, row)
    bad_checksum = dict(entry, sha256="0" * 64)
    with pytest.raises(bk.BackupError, match="does not match its metadata row"):
        bk._tm_file_entry_matches_row(key, bad_checksum, row)

    raw = base64.b64decode(entry["data"])
    row.size_bytes = len(raw)
    assert bk._tm_file_bytes_for_row(key, entry, row) == raw
    wrong_size = dict(entry, size_bytes=len(raw) + 1)
    with pytest.raises(bk.BackupError, match="corrupt TM file size"):
        bk._tm_file_bytes_for_row(key, wrong_size, row)
    wrong_checksum = dict(entry, sha256="0" * 64)
    with pytest.raises(bk.BackupError, match="checksum mismatch in TM file"):
        bk._tm_file_bytes_for_row(key, wrong_checksum, row)
    row.size_bytes = len(raw) + 1
    with pytest.raises(bk.BackupError, match="size does not match"):
        bk._tm_file_bytes_for_row(key, entry, row)


def test_apply_restore_records_unknown_sections_and_post_restore_evidence(
        app, tmp_path):
    seed_tm_backup_graph(app)
    payload = decrypted_backup_payload(app)
    payload["sections"]["legacy_unknown_section"] = [{"id": 1}]
    fresh = fresh_restore_target(tmp_path)
    with fresh.app_context():
        report = bk.apply_restore(fresh, payload, "fresh", "backup-test")
        assert any("legacy_unknown_section" in item
                   for item in report["skipped"])
        from testorchestrator.models import ValidationRestoreReport
        from testorchestrator.validation_svc import restore_report_content
        evidence = ValidationRestoreReport.query.one()
        content = restore_report_content(evidence)
        assert evidence.status == "pending"
        assert content["mode"] == "fresh"
        assert content["sections"]["tm_projects"] == 1
        assert content["sections"]["tm_local_files"] == 3
        assert content["verification"]["status"] == "pending"


def test_apply_restore_rejects_corrupt_format_version_before_mutation(
        app, tmp_path):
    seed_tm_backup_graph(app)
    payload = decrypted_backup_payload(app)
    payload["manifest"]["format_version"] = "not-an-integer"
    fresh = fresh_restore_target(tmp_path)
    with fresh.app_context(), pytest.raises(
            bk.BackupError, match=bk.CORRUPT_BACKUP_FORMAT_VERSION):
        bk.apply_restore(fresh, payload, "fresh", "backup-test")
    with fresh.app_context():
        assert TMProject.query.count() == 0
        assert not (Path(fresh.instance_path) / "MAINTENANCE").exists()


def test_restore_file_metadata_failure_rolls_back_rows_and_evidence(
        app, tmp_path):
    seed = seed_tm_backup_graph(app)
    payload = decrypted_backup_payload(app)
    key = f"tm/attachment/{seed['attachment']}"
    payload["tm_files"][key]["storage_path"] = "different/object.bin"
    fresh = fresh_restore_target(tmp_path)
    with fresh.app_context(), pytest.raises(
            bk.BackupError, match="does not match its metadata row"):
        bk.apply_restore(fresh, payload, "fresh", "backup-test")
    with fresh.app_context():
        assert TMProject.query.count() == 0
        assert TMAttachment.query.count() == 0
        assert not (Path(fresh.instance_path) / "MAINTENANCE").exists()
        assert AuditEvent.query.filter_by(
            event="backup.restore_failed").count() == 1
        from testorchestrator.models import ValidationRestoreReport
        assert ValidationRestoreReport.query.count() == 0
        restored_file = (Path(fresh.instance_path) / "tm_attachments" /
                         "different/object.bin")
        assert not restored_file.exists()


def test_restore_failure_audit_commit_failure_still_reraises_original(
        app, tmp_path, monkeypatch):
    seed = seed_tm_backup_graph(app)
    payload = decrypted_backup_payload(app)
    key = f"tm/attachment/{seed['attachment']}"
    payload["tm_files"][key]["storage_path"] = "different/object.bin"
    fresh = fresh_restore_target(tmp_path)
    with fresh.app_context():
        real_commit = db.session.commit
        calls = {"count": 0}

        def flaky_commit():
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("failure-audit commit unavailable")
            return real_commit()

        monkeypatch.setattr(db.session, "commit", flaky_commit)
        with pytest.raises(bk.BackupError,
                           match="does not match its metadata row"):
            bk.apply_restore(fresh, payload, "fresh", "backup-test")
        assert calls["count"] == 2
        assert TMProject.query.count() == 0
        assert not (Path(fresh.instance_path) / "MAINTENANCE").exists()


def test_restore_integrity_marker_failure_does_not_rollback_restore(
        app, tmp_path, monkeypatch):
    seed_tm_backup_graph(app)
    payload = decrypted_backup_payload(app)
    import testorchestrator.audit_integrity as audit_integrity

    def broken_marker():
        raise RuntimeError("integrity scheduler unavailable")

    monkeypatch.setattr(audit_integrity,
                        "mark_restore_for_integrity_verification",
                        broken_marker)
    fresh = fresh_restore_target(tmp_path)
    with fresh.app_context():
        report = bk.apply_restore(fresh, payload, "fresh", "backup-test")
        assert report["restored"]["tm_projects"] == 1
        assert TMProject.query.count() == 1
        assert not (Path(fresh.instance_path) / "MAINTENANCE").exists()


def test_validate_restore_mode_rejects_unknown_values(app):
    with app.app_context(), pytest.raises(bk.BackupError,
                                          match="unknown restore mode"):
        bk._validate_restore_mode("merge")


def test_last_backup_info_missing_corrupt_and_valid(app):
    marker = Path(app.instance_path) / "last-backup.json"
    marker.unlink(missing_ok=True)
    assert bk.last_backup_info(app) == {}
    marker.write_text("not-json")
    assert bk.last_backup_info(app) == {}
    marker.write_text(json.dumps({"created_utc": "now", "format_version": 2}))
    assert bk.last_backup_info(app)["format_version"] == 2


def _create_valid_archive(app):
    with app.app_context():
        return bk.create_backup(app, PASS)


def test_backup_page_available_on_fresh_install_without_login(fresh_app):
    response = fresh_app.test_client().get("/system/backup")
    assert response.status_code == 200
    assert b"setup token" in response.data.lower()


def test_backup_create_mismatch_and_backup_error_are_audited(app, client,
                                                             monkeypatch):
    assert login(client, "admin").status_code == 200
    response = client.post("/system/backup/create", data={
        "passphrase": PASS, "confirm": PASS + "x", "password": ADMIN_PW},
        follow_redirects=True)
    assert b"passphrases do not match" in response.data
    with app.app_context():
        assert AuditEvent.query.filter_by(event="backup.created").count() == 0

    def forced_failure(_app, _passphrase):
        raise bk.BackupError("forced archive failure")

    monkeypatch.setattr(bk, "create_backup", forced_failure)
    response = client.post("/system/backup/create", data={
        "passphrase": PASS, "confirm": PASS, "password": ADMIN_PW},
        follow_redirects=True)
    assert b"forced archive failure" in response.data
    with app.app_context():
        row = AuditEvent.query.filter_by(event="backup.create_failed").one()
        assert "forced archive failure" in row.detail


def test_backup_restore_cancel_removes_existing_stage_and_ignores_bad_id(
        app, client):
    assert login(client, "admin").status_code == 200
    stage_id = bk.stage_backup(app, b"encrypted-stage")
    path = bk.staged_path(app, stage_id)
    response = client.post(f"/system/backup/restore/cancel/{stage_id}")
    assert response.status_code == 302
    assert not path.exists()
    response = client.post("/system/backup/restore/cancel/not-a-stage-id")
    assert response.status_code == 302


def test_backup_restore_stage_invalid_form_redirects_without_validation(
        app, client):
    assert login(client, "admin").status_code == 200
    response = client.post("/system/backup/restore/stage", data={
        "credential": ADMIN_PW}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Restore request invalid" in response.data
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="backup.validate_failed").count() == 0


def _stage_archive_directly(app, data):
    stage_id = bk.stage_backup(app, data)
    return stage_id, bk.staged_path(app, stage_id)


def test_backup_restore_apply_authorization_invalid_and_staged_failures(
        app, client):
    assert login(client, "admin").status_code == 200
    response = client.post("/system/backup/restore/apply", data={
        "staged_id": "0" * 32, "mode": "replace", "passphrase": PASS,
        "credential": "wrong"})
    assert response.status_code == 403
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="backup.restore_denied").count() == 1

    response = client.post("/system/backup/restore/apply", data={
        "staged_id": "0" * 32, "mode": "replace",
        "credential": ADMIN_PW}, follow_redirects=True)
    assert b"Restore confirmation invalid" in response.data

    response = client.post("/system/backup/restore/apply", data={
        "staged_id": "0" * 32, "mode": "replace", "passphrase": PASS,
        "credential": ADMIN_PW}, follow_redirects=True)
    assert b"staged backup expired" in response.data
    with app.app_context():
        row = AuditEvent.query.filter_by(
            event="backup.restore_failed").one()
        assert "staged backup expired" in row.detail


def test_backup_restore_apply_defers_while_executions_active(
        app, client, monkeypatch):
    assert login(client, "admin").status_code == 200
    data = _create_valid_archive(app)
    stage_id, _path = _stage_archive_directly(app, data)
    import testorchestrator.system.routes as system_routes
    monkeypatch.setattr(system_routes, "_active_work_count", lambda: 1)
    response = client.post("/system/backup/restore/apply", data={
        "staged_id": stage_id, "mode": "replace", "passphrase": PASS,
        "credential": ADMIN_PW}, follow_redirects=True)
    assert b"Restore deferred" in response.data
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="backup.safety_created").count() == 0


def test_backup_restore_apply_failure_keeps_staged_file_for_retry(
        app, client, monkeypatch):
    assert login(client, "admin").status_code == 200
    data = _create_valid_archive(app)
    stage_id, path = _stage_archive_directly(app, data)

    def forced_restore_failure(*_args, **_kwargs):
        raise RuntimeError("forced restore transaction failure")

    monkeypatch.setattr(bk, "apply_restore", forced_restore_failure)
    response = client.post("/system/backup/restore/apply", data={
        "staged_id": stage_id, "mode": "replace", "passphrase": PASS,
        "credential": ADMIN_PW}, follow_redirects=True)
    assert b"Restore failed" in response.data
    assert path.exists()


def test_backup_restore_apply_survives_acting_admin_absent_after_restore(
        app, client):
    assert login(client, "admin").status_code == 200
    payload = decrypted_backup_payload(app)
    users = []
    admin_copy = None
    for row in payload["sections"]["users"]:
        if row.get("username") == "admin":
            admin_copy = copy.deepcopy(row)
            admin_copy["username"] = "restored-admin"
        else:
            users.append(row)
    assert admin_copy is not None
    users.append(admin_copy)
    payload["sections"]["users"] = users
    digest = hashlib.sha256(json.dumps(users, sort_keys=True).encode()).hexdigest()
    payload["manifest"]["sections"]["users"]["sha256"] = digest
    payload["manifest"]["sections"]["users"]["count"] = len(users)
    raw = json.dumps(payload, separators=(",", ":")).encode()
    data = _encrypted_container(raw)
    stage_id, _path = _stage_archive_directly(app, data)

    response = client.post("/system/backup/restore/apply", data={
        "staged_id": stage_id, "mode": "replace", "passphrase": PASS,
        "credential": ADMIN_PW}, follow_redirects=False)
    assert response.status_code == 302
    assert "/system/backup/restore/report" in response.headers.get(
        "Location", "")
    with app.app_context():
        assert User.query.filter_by(username="admin").count() == 0
        assert User.query.filter_by(username="restored-admin").count() == 1


def test_backup_restore_report_without_stashed_report_redirects(client):
    response = client.get("/system/backup/restore/report")
    assert response.status_code == 302
    assert "/system/backup" in response.headers.get("Location", "")
