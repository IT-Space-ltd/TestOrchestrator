"""Regression coverage for behavior preserved by the SonarLint cleanup."""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from werkzeug.datastructures import MultiDict

from testorchestrator.extensions import db
from testorchestrator.models import ElectronicSignature, User
from testorchestrator.op_log_retention import (ARCHIVE_FORMAT,
                                               ArchiveVerificationError,
                                               verify_archive_files)
from testorchestrator.tm.audit_review_routes import _parse_scope_form
from testorchestrator.validation_svc import periodic_report_content
from tests.conftest import login


def test_archive_readback_rejects_invalid_utf8_json(tmp_path):
    line = b"\xff"
    data = line + b"\n"
    data_hash = hashlib.sha256(data).hexdigest()
    manifest = json.dumps({
        "format_version": ARCHIVE_FORMAT,
        "row_count": 1,
        "data_sha256": data_hash,
    }).encode("utf-8")
    manifest_hash = hashlib.sha256(manifest).hexdigest()
    data_path = tmp_path / "archive.jsonl"
    manifest_path = tmp_path / "archive.manifest.json"
    data_path.write_bytes(data)
    manifest_path.write_bytes(manifest)
    (tmp_path / "archive.jsonl.sha256").write_text(
        f"{data_hash}  archive.jsonl", encoding="ascii")
    (tmp_path / "archive.manifest.json.sha256").write_text(
        f"{manifest_hash}  archive.manifest.json", encoding="ascii")

    row_hash = hashlib.sha256(line).hexdigest()
    with pytest.raises(ArchiveVerificationError, match="archive JSON is unreadable"):
        verify_archive_files(
            data_path, manifest_path, 1, 1, 1, data_hash, manifest_hash,
            [row_hash])


def test_scope_form_date_validation_error_propagates():
    form = MultiDict({"scope_start": "not-a-date", "scope_end": "2026-01-01"})

    with pytest.raises(ValueError, match="scope start must be an ISO date"):
        _parse_scope_form(form)


def test_periodic_report_signature_counts_keep_meaning_keys(app):
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        signed_at = datetime.now(timezone.utc)
        db.session.add(ElectronicSignature(
            signer_user_id=user.id, signer_username=user.username,
            signer_printed_name=user.display_name or user.username,
            signed_at=signed_at, meaning="Reviewed",
            action="audit_review_completion", object_type="audit_review",
            object_id="sonar-remediation", content_hash="0" * 64,
            auth_method="password"))
        db.session.commit()

        content = periodic_report_content(
            signed_at - timedelta(minutes=1), signed_at + timedelta(minutes=1))

    assert content["electronic_signature_counts"] == {"Reviewed": 1}


def test_invalid_uploaded_baseline_encoding_is_refused_without_error(client):
    login(client, "admin")

    response = client.post(
        "/system/validation/baselines/compare-upload",
        data={"baseline_file": (BytesIO(b"\xff"), "broken.json")},
        content_type="multipart/form-data")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/system/validation")
