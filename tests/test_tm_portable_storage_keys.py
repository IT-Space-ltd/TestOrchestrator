"""Regression coverage for portable object keys in shared/TM storage.

Object keys are logical storage identifiers, not host filesystem paths. They
must remain forward-slash separated across Linux and Windows, while legacy
Windows-written backslash keys remain readable after a backup or filesystem
move to a POSIX host.
"""

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from testorchestrator.backup import _safe_local_tm_file_path
from testorchestrator.extensions import db
from testorchestrator.storage import (StoreError, _FSStore, artifact_key,
                                      portable_object_key)
from testorchestrator.tm.attachment_models import (TMAttachment,
                                                   attachment_file_path)
from testorchestrator.tm.document_jobs import generated_document_path
from testorchestrator.tm.models import TMProject
from testorchestrator.tm.storage_svc import (LOCAL_DESTINATION,
                                             PURPOSE_ATTACHMENT,
                                             open_object,
                                             tm_storage_integrity_report)


def test_filesystem_backend_returns_and_lists_forward_slash_keys(tmp_path):
    backend = _FSStore(tmp_path / "store")
    source = tmp_path / "payload.bin"
    source.write_bytes(b"portable payload")

    stored = backend.put(source, "project/tm/object")
    copied = backend.copy(stored, "project/tm/copy")

    assert stored == "project/tm/object"
    assert copied == "project/tm/copy"
    assert "\\" not in stored
    assert "\\" not in copied
    assert backend.list_keys() == ["project/tm/copy", "project/tm/object"]
    assert backend.list_keys(prefix="project\\tm") == [
        "project/tm/copy", "project/tm/object"]
    assert portable_object_key("project\\tm\\object") == "project/tm/object"
    assert artifact_key("project", "execution", 2, "junit\\result.xml") == \
        "project/execution/2/junit/result.xml"


def test_filesystem_backend_reads_legacy_windows_backslash_key(tmp_path):
    root = tmp_path / "store"
    target = root / "project" / "tm" / "object"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"legacy windows bytes")
    backend = _FSStore(root)

    with backend.open("project\\tm\\object") as stream:
        assert stream.read() == b"legacy windows bytes"
    assert backend.path("project\\tm\\object") == target
    assert backend.delete("project\\tm\\object") is True
    assert not target.exists()


@pytest.mark.parametrize("key", ["../outside", "..\\outside"])
def test_filesystem_backend_rejects_both_traversal_spellings(tmp_path, key):
    backend = _FSStore(tmp_path / "store")
    source = tmp_path / "payload.bin"
    source.write_bytes(b"payload")

    with pytest.raises(StoreError, match="escapes store root"):
        backend.put(source, key)


def test_tm_legacy_backslash_key_reads_and_inventory_matches(app):
    payload = b"attachment moved from windows"
    with app.app_context():
        project = TMProject(code="PKY", name="Portable keys", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        legacy_key = f"{project.id}\\tm\\legacyobject"
        canonical_key = legacy_key.replace("\\", "/")
        host_path = Path(app.instance_path) / "tm_attachments" / project.id / \
            "tm" / "legacyobject"
        host_path.parent.mkdir(parents=True)
        host_path.write_bytes(payload)
        attachment = TMAttachment(
            project_id=project.id, object_type="case", object_id="case-1",
            filename="legacy.txt", content_type="text/plain",
            size_bytes=len(payload),
            checksum_sha256=hashlib.sha256(payload).hexdigest(),
            storage_path=legacy_key,
            storage_destination=LOCAL_DESTINATION,
            uploaded_by="admin")
        db.session.add(attachment)
        db.session.commit()
        attachment_id = attachment.id

        with open_object(attachment, PURPOSE_ATTACHMENT) as stream:
            assert stream.read() == payload
        assert attachment_file_path(attachment) == host_path

        report = tm_storage_integrity_report()
        assert not any(row["id"] == attachment_id
                       for row in report["records_missing_file"])
        unmatched_keys = {row["key"]
                          for row in report["unmatched_file_candidates"]}
        assert canonical_key not in unmatched_keys
        assert legacy_key not in unmatched_keys


def test_local_and_backup_path_helpers_use_portable_key_form(app):
    legacy_key = "project\\tm\\object"
    canonical_parts = ("project", "tm", "object")
    with app.app_context():
        local_row = SimpleNamespace(
            storage_destination=LOCAL_DESTINATION, storage_path=legacy_key)
        attachment_path = attachment_file_path(local_row)
        assert attachment_path.parts[-3:] == canonical_parts

        document_path = generated_document_path(local_row)
        assert document_path.parts[-3:] == canonical_parts

        restore_path = _safe_local_tm_file_path(
            PURPOSE_ATTACHMENT, legacy_key)
        assert restore_path.parts[-3:] == canonical_parts
        assert attachment_path.parent.name == "tm"
        assert document_path.parent.name == "tm"
        assert restore_path.parent.name == "tm"
