"""Behavioral coverage for generated-document jobs and metadata payloads."""

import io
import json
from types import SimpleNamespace

import pytest

from testorchestrator import modules
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLog
from testorchestrator.models import User
from testorchestrator.tm import document_jobs
from testorchestrator.tm.document_jobs import (
    _process_document_candidate, _validate_payload_objects,
    build_content_for_payload, document_background_threshold,
    generated_document_path, generated_document_root,
    read_generated_document)
from testorchestrator.tm.document_models import TMGeneratedDocument
from testorchestrator.tm.models import (
    TMProject, TMProjectMember, TMProjectStatus,
    TMRequirementSpecification, TMRequirementSpecificationStatus,
    TMRequirementSpecificationType, TMVisibility, tm_set_setting, tm_setting)


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _project(code, name, visibility=TMVisibility.PRIVATE):
    row = TMProject(code=code, name=name, owner="admin", created_by="admin",
                    status=TMProjectStatus.ACTIVE, visibility=visibility)
    db.session.add(row)
    db.session.flush()
    return row


def _admin():
    return User.query.filter_by(username="admin").one()


def _requirement_specification(project, title="Generated requirements"):
    row = TMRequirementSpecification(
        project_id=project.id, title=title, scope="Requirement document scope",
        type=TMRequirementSpecificationType.FUNCTIONAL,
        status=TMRequirementSpecificationStatus.VALID,
        created_by="admin")
    db.session.add(row)
    db.session.flush()
    return row


def _payload_document(project, user, payload, *, fmt="html", status="queued",
                      storage_path=""):
    values = dict(payload)
    values.setdefault("user_id", user.id)
    values.setdefault("project_id", project.id)
    values.setdefault("format", fmt)
    row = TMGeneratedDocument(
        project_id=project.id, kind=values.get("kind") or "unknown",
        title="Background document", format=fmt, status=status,
        options_json=json.dumps(values, sort_keys=True),
        storage_path=storage_path, created_by=user.username,
        created_by_id=user.id)
    db.session.add(row)
    db.session.commit()
    return row


def _valid_test_specification_payload(project, user):
    return {"kind": "test_specification", "project_id": project.id,
            "user_id": user.id, "selection": {}, "options": {}}


def test_generated_document_payload_accessor_refuses_malformed_values():
    row = TMGeneratedDocument(
        project_id="project", kind="report", title="Report", format="csv",
        options_json='{"kind": "report", "rows": 2}')
    assert row.payload() == {"kind": "report", "rows": 2}

    row.options_json = "{not-json"
    assert row.payload() == {}
    row.options_json = ["not", "a", "json", "document"]
    assert row.payload() == {}
    row.options_json = '["valid", "json", "wrong-shape"]'
    assert row.payload() == {}
    row.options_json = None
    assert row.payload() == {}


def test_document_background_threshold_uses_safe_default_clamps_minimum(app):
    with app.app_context():
        assert document_background_threshold() == 200
        tm_set_setting("document.background_threshold", "17")
        db.session.flush()
        assert document_background_threshold() == 17
        tm_set_setting("document.background_threshold", "0")
        db.session.flush()
        assert document_background_threshold() == 1
        tm_set_setting("document.background_threshold", "-8")
        db.session.flush()
        assert document_background_threshold() == 1
        tm_set_setting("document.background_threshold", "not-a-number")
        db.session.flush()
        assert document_background_threshold() == 200
        tm_set_setting("document.background_threshold", "")
        db.session.flush()
        assert document_background_threshold() == 200


def test_generated_document_path_rejects_nonlocal_storage_and_root_escape(app):
    with app.app_context():
        nonlocal_document = SimpleNamespace(storage_destination="artifact-store",
                                            storage_path="project/tm/document")
        with pytest.raises(ValueError, match="not on the local default"):
            generated_document_path(nonlocal_document)

        local_document = SimpleNamespace(storage_destination="local",
                                         storage_path="project/tm/document")
        assert generated_document_path(local_document) == (
            generated_document_root() / "project" / "tm" / "document")

        windows_key = SimpleNamespace(storage_destination="local",
                                      storage_path="project\\tm\\document")
        assert generated_document_path(windows_key) == (
            generated_document_root() / "project" / "tm" / "document")

        escaping = SimpleNamespace(storage_destination="local",
                                   storage_path="../outside")
        with pytest.raises(ValueError, match="escapes root"):
            generated_document_path(escaping)


def test_payload_object_validation_requires_existing_objects_and_access(app):
    with app.app_context():
        project = _project("DJP", "Document job permissions")
        admin = _admin()
        valid = {"user_id": admin.id, "project_id": project.id}
        user, resolved_project = _validate_payload_objects(valid)
        assert user.id == admin.id
        assert resolved_project.id == project.id

        with pytest.raises(ValueError, match="no longer has project access"):
            _validate_payload_objects({"user_id": 999999,
                                       "project_id": project.id})
        with pytest.raises(ValueError, match="no longer has project access"):
            _validate_payload_objects({"user_id": admin.id,
                                       "project_id": "missing-project"})

        tester = User.query.filter_by(username="tester").one()
        tester_payload = {"user_id": tester.id, "project_id": project.id}
        with pytest.raises(ValueError, match="no longer has project access"):
            _validate_payload_objects(tester_payload)

        tester.tm_access = True
        db.session.flush()
        with pytest.raises(ValueError, match="no longer has project access"):
            _validate_payload_objects(tester_payload)

        db.session.add(TMProjectMember(project_id=project.id, user_id=tester.id,
                                       project_role="viewer", added_by="admin"))
        db.session.flush()
        member_user, member_project = _validate_payload_objects(tester_payload)
        assert member_user.id == tester.id
        assert member_project.id == project.id


def test_build_content_rebuilds_requirement_specification_from_durable_payload(app):
    with app.app_context():
        project = _project("DJR", "Document requirement rebuild")
        other_project = _project("DJO", "Other document project")
        spec = _requirement_specification(project)
        foreign_spec = _requirement_specification(other_project,
                                                  title="Foreign requirements")
        admin = _admin()
        db.session.commit()

        payload = {"kind": "requirement_specification",
                   "project_id": project.id, "specification_id": spec.id,
                   "user_id": admin.id, "timezone": "Europe/Budapest"}
        resolved_project, plan, content, title = build_content_for_payload(payload)
        assert resolved_project.id == project.id
        assert plan is None
        assert title == "Generated requirements — Requirement specification"
        assert content["title"] == title
        assert content["timezone"] == "Europe/Budapest"
        assert content["sections"][0]["paragraphs"] == [
            "Requirement document scope"]

        missing = dict(payload, specification_id="missing-specification")
        with pytest.raises(ValueError,
                           match="requirement specification no longer exists"):
            build_content_for_payload(missing)
        foreign = dict(payload, specification_id=foreign_spec.id)
        with pytest.raises(ValueError,
                           match="requirement specification no longer exists"):
            build_content_for_payload(foreign)
        unknown = dict(payload, kind="spreadsheet")
        with pytest.raises(ValueError, match="unknown generated document kind"):
            build_content_for_payload(unknown)


def test_process_document_candidate_claim_race_leaves_running_row_untouched(app):
    with app.app_context():
        project = _project("DJRACE", "Document job race")
        admin = _admin()
        payload = _valid_test_specification_payload(project, admin)
        document = _payload_document(project, admin, payload, status="running")
        document_id = document.id

        assert _process_document_candidate(document) is False
        persisted = db.session.get(TMGeneratedDocument, document_id)
        assert persisted.status == "running"
        assert persisted.started_at is None
        assert persisted.finished_at is None
        assert persisted.error == ""


def test_failed_rebuild_marks_document_failed_and_removes_partial_bytes(app):
    with app.app_context():
        project = _project("DJFAIL", "Document failure cleanup")
        admin = _admin()
        payload = {"kind": "unknown-artifact", "project_id": project.id,
                   "user_id": admin.id}
        document = _payload_document(project, admin, payload,
                                     storage_path="partial/unknown-document")
        path = generated_document_path(document)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"partial bytes")
        document_id = document.id

        assert _process_document_candidate(document) is True

        failed = db.session.get(TMGeneratedDocument, document_id)
        assert failed.status == "failed"
        assert failed.error == "unknown generated document kind"
        assert failed.finished_at is not None
        assert not path.exists()
        messages = [row.message for row in OperationalLog.query.filter_by(
            component="tm.documents").all()]
        assert any("unknown generated document kind" in message
                   for message in messages)


def test_storage_failure_is_reported_and_document_is_marked_failed(app):
    with app.app_context():
        project = _project("DJSTO", "Document storage failure")
        admin = _admin()
        payload = _valid_test_specification_payload(project, admin)
        document = _payload_document(project, admin, payload)
        tm_set_setting("document.storage_destination", "missing-store")
        db.session.commit()
        document_id = document.id

        assert _process_document_candidate(document) is True

        failed = db.session.get(TMGeneratedDocument, document_id)
        assert failed.status == "failed"
        assert "Choose an existing storage destination" in failed.error
        assert failed.finished_at is not None
        last_error = tm_setting("storage.last_error", "")
        assert "document/missing-store/generate" in last_error
        storage_messages = [row.message for row in OperationalLog.query.filter_by(
            component="tm.storage").all()]
        assert any("document storage generate failed" in message
                   for message in storage_messages)
        document_messages = [row.message for row in OperationalLog.query.filter_by(
            component="tm.documents").all()]
        assert any("generated document job failed" in message
                   for message in document_messages)


def test_worker_rebuilds_requirement_specification_and_reads_real_bytes(app):
    with app.app_context():
        project = _project("DJOK", "Document worker success")
        spec = _requirement_specification(project)
        admin = _admin()
        db.session.commit()
        payload = {"kind": "requirement_specification",
                   "project_id": project.id, "specification_id": spec.id,
                   "user_id": admin.id}
        document = _payload_document(project, admin, payload)
        document_id = document.id

        assert document_jobs.process_document_jobs(limit=1) == 1

        completed = db.session.get(TMGeneratedDocument, document_id)
        assert completed.status == "completed"
        assert completed.title == "Generated requirements — Requirement specification"
        assert completed.filename.endswith(".html")
        assert completed.content_type == "text/html"
        assert completed.size_bytes > 0
        assert len(completed.checksum_sha256) == 64
        data = read_generated_document(completed)
        assert data.startswith(b"<!doctype html>")
        assert b"Generated requirements" in data
        assert b"Requirement document scope" in data
        assert generated_document_path(completed).is_file()


def test_read_generated_document_tolerates_stream_close_failure(app, monkeypatch):
    with app.app_context():
        document = SimpleNamespace(storage_destination="local",
                                   storage_path="project/tm/document")
        streams = []

        class CloseFailingStream(io.BytesIO):
            def __init__(self, payload):
                super().__init__(payload)
                self.close_attempted = False

            def close(self):
                self.close_attempted = True
                raise OSError("close failed")

        def open_close_failing_stream(row, purpose):
            assert row is document
            assert purpose == "document"
            stream = CloseFailingStream(b"generated bytes")
            streams.append(stream)
            return stream

        with monkeypatch.context() as patch:
            patch.setattr(document_jobs, "open_object",
                          open_close_failing_stream)
            assert read_generated_document(document) == b"generated bytes"
        assert streams[0].close_attempted is True
