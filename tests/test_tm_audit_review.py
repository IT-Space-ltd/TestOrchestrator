"""Focused GX audit-review, history, coverage and export regression tests."""

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from testorchestrator import modules
from testorchestrator.audit_foundation import write_audit_record
from testorchestrator.extensions import db
from testorchestrator.models import (AuditEvent, AuditException, AuditReview,
                                     AuditReviewEntry, ElectronicSignature,
                                     User)
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.exec_models import TMExecution
from testorchestrator.tm.models import (TMBuild, TMBuildState, TMPlan,
                                        TMPlanEntry, TMPlanStatus, TMProject,
                                        TMProjectMember, TMTestCase,
                                        TMTestCaseVersion, tm_set_setting,
                                        utcnow)
from tests.conftest import login

PASSWORD = "TestPassword-12345"


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        db.session.commit()
        modules.invalidate_cache()


def _token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="audit review tests",
        token_hash=TMAPIToken.digest(secret), read_only=False,
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def _scenario(app):
    with app.app_context():
        return _scenario_inside()


def _scenario_inside():
    project = TMProject(code="ARV", name="Audit review", owner="admin",
                        created_by="admin")
    db.session.add(project)
    db.session.flush()
    db.session.add(TMProjectMember(
        project_id=project.id, user_id=User.query.filter_by(username="admin").one().id,
        project_role="test_manager", added_by="admin"))
    case = TMTestCase(project_id=project.id,
                      identifier=project.next_identifier("TC"),
                      created_by="admin")
    db.session.add(case)
    db.session.flush()
    version = TMTestCaseVersion(case_id=case.id, version=1, title="Case",
                                author="admin", change_note="initial")
    db.session.add(version)
    db.session.flush()
    plan = TMPlan(project_id=project.id, identifier="ARV-PLAN-0001",
                  name="Reviewed plan", status=TMPlanStatus.ACTIVE,
                  owner="admin", created_by="admin")
    db.session.add(plan)
    db.session.flush()
    build = TMBuild(plan_id=plan.id, name="build 1", created_by="admin")
    entry = TMPlanEntry(plan_id=plan.id, case_id=case.id,
                        pinned_version_id=version.id, position=0)
    db.session.add_all([build, entry])
    db.session.flush()
    db.session.commit()
    return {"project": project.id, "case": case.id, "version": version.id,
            "plan": plan.id, "build": build.id}


def _business_event(user, ids, detail="case changed", when=None):
    row = AuditEvent(
        occurred_at=(when or datetime.now(timezone.utc)),
        username=user.username, event="tm.case.updated", detail=detail,
        detail_full=detail, actor_user_id=user.id, actor_key=user.username,
        event_code="tm.object_changed", object_type="case",
        object_id=ids["case"], project_id=ids["project"], outcome="success",
        source="ui")
    db.session.add(row)
    db.session.flush()
    return row


def _create_review(user, ids, start=None, end=None):
    from testorchestrator.audit_review import create_review
    start = start or datetime.now(timezone.utc) - timedelta(hours=2)
    end = end or datetime.now(timezone.utc) + timedelta(minutes=5)
    review = create_review(
        user, scope_start=start, scope_end=end, project_id=ids["project"],
        comment="periodic review")
    db.session.commit()
    return review.id


def test_signed_review_completion_covers_entries_but_not_reviewers_own(client, app):
    ids = _scenario(app)
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        event = _business_event(user, ids)
        other = User(username="reviewer-other", role=user.role)
        other.set_password(PASSWORD)
        db.session.add(other)
        db.session.flush()
        other_event = _business_event(other, ids, detail="other reviewer change")
        db.session.commit()
        event_id, other_event_id = event.id, other_event.id
        review_id = _create_review(user, ids)

    login(client, "admin")
    response = client.post(f"/tm/audit-reviews/{review_id}/complete", data={
        "result": "reviewed_no_exceptions",
        "signature_comment": "monthly review"})
    assert response.status_code == 302
    with app.app_context():
        review = db.session.get(AuditReview, review_id)
        assert review.status == "open"  # missing fresh password refuses completion
        assert ElectronicSignature.query.count() == 0
        assert AuditReviewEntry.query.count() == 0

    assert client.get("/tm/audit-reviews").status_code == 200
    assert client.get("/tm/audit-reviews/new").status_code == 200
    assert client.get(f"/tm/audit-reviews/{review_id}").status_code == 200
    assert client.get("/tm/audit-reviews/coverage").status_code == 200
    response = client.post(f"/tm/audit-reviews/{review_id}/complete", data={
        "result": "reviewed_no_exceptions",
        "signature_password": PASSWORD,
        "signature_comment": "monthly review"})
    assert response.status_code == 302
    detail = client.get(f"/tm/audit-reviews/{review_id}")
    assert detail.status_code == 200
    assert "Reviewed" in detail.get_data(as_text=True)
    with app.app_context():
        review = db.session.get(AuditReview, review_id)
        assert review.status == "completed"
        assert review.result == "reviewed_no_exceptions"
        assert review.signature is not None
        assert review.signature.meaning == "Reviewed"
        assert review.signature.action == "audit_review_completion"
        assert review.signature.signer_username == "admin"
        covered = {row.audit_event_id for row in AuditReviewEntry.query.all()}
        # The other user's business entry is covered. Entries generated by
        # admin — including the review-creation audit entry — deliberately stay
        # open for a second reviewer even when inside the completed scope.
        assert other_event_id in covered
        assert event_id not in covered
        own_rows = AuditEvent.query.filter(
            AuditEvent.actor_key == "admin",
            AuditEvent.id.in_([row.id for row in AuditEvent.query.all()])).all()
        assert any(row.id not in covered for row in own_rows)
        assert review.own_entry_count >= 1

        # Completion is a database immutability boundary, not only a service
        # convention. Coverage linkage is append-only evidence as well.
        review.comment = "tampered"
        with pytest.raises(IntegrityError):
            db.session.flush()
        db.session.rollback()
        linkage = AuditReviewEntry.query.filter_by(
            audit_event_id=other_event_id).one()
        linkage.review_id = "tampered"
        with pytest.raises(IntegrityError):
            db.session.flush()
        db.session.rollback()


def test_exception_flagging_and_signed_resolution(client, app):
    ids = _scenario(app)
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        event = _business_event(user, ids, detail="suspicious correction")
        db.session.commit()
        event_id = event.id
        review_id = _create_review(user, ids)

    login(client, "admin")
    response = client.post(f"/tm/audit-reviews/{review_id}/exceptions", data={
        "audit_event_id": event_id, "comment": "needs follow-up",
        "owner_username": "admin"})
    assert response.status_code == 302
    with app.app_context():
        exception = AuditException.query.one()
        assert exception.status == "open"
        assert exception.owner_username == "admin"
        exception_id = exception.id

    response = client.post(f"/tm/audit-exceptions/{exception_id}/resolve", data={
        "resolution_comment": "confirmed expected correction",
        "signature_password": PASSWORD})
    assert response.status_code == 302
    with app.app_context():
        exception = db.session.get(AuditException, exception_id)
        assert exception.status == "resolved"
        assert exception.resolution_comment == "confirmed expected correction"
        assert exception.resolution_signature is not None
        assert exception.resolution_signature.action == "audit_exception_resolution"
        assert AuditEvent.query.filter_by(
            event_code="audit.exception_resolved").count() == 1


def test_coverage_excludes_only_signed_entries_and_build_gate(client, app):
    ids = _scenario(app)
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        event = _business_event(user, ids)
        db.session.commit()
        event_id = event.id
        project = db.session.get(TMProject, ids["project"])
        project.opt_require_audit_review_before_build_close = True
        db.session.commit()

    login(client, "admin")
    response = client.post(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/builds/{ids['build']}/state",
        data={"action": "close", "reason": "close reviewed build"})
    assert response.status_code == 302
    with app.app_context():
        build = db.session.get(TMBuild, ids["build"])
        assert build.state == TMBuildState.OPEN

    # Complete the review as a different authorised reviewer so even the
    # business event generated by admin is covered.
    with app.app_context():
        reviewer = User.query.filter_by(username="test_manager").one()
        review_id = _create_review(reviewer, ids)
    login(client, "test_manager")
    response = client.post(f"/tm/audit-reviews/{review_id}/complete", data={
        "result": "reviewed_no_exceptions", "signature_password": PASSWORD})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(AuditReview, review_id).status == "completed"
        assert event_id in {row.audit_event_id for row in AuditReviewEntry.query.all()}

    # The build gate is scoped to the build/plan object family. Unrelated
    # project-level entries remain installation coverage work, but do not
    # falsely block this build closure.
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        db.session.add(AuditEvent(
            occurred_at=datetime.now(timezone.utc), username=user.username,
            event="tm.project.updated", detail="unrelated project setting",
            detail_full="unrelated project setting", actor_user_id=user.id,
            actor_key=user.username, event_code="tm.object_changed",
            object_type="project", object_id=ids["project"],
            project_id=ids["project"], outcome="success", source="ui"))
        db.session.commit()

    login(client, "admin")
    response = client.post(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}/builds/{ids['build']}/state",
        data={"action": "close", "reason": "close reviewed build",
              "signature_password": PASSWORD})
    assert response.status_code == 302
    with app.app_context():
        build = db.session.get(TMBuild, ids["build"])
        # Review coverage is satisfied; optional build signature is off, so the
        # supplied password is simply unused and the state transition applies.
        assert build.state == TMBuildState.CLOSED


def test_record_history_includes_object_and_children(client, app):
    ids = _scenario(app)
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        parent = _business_event(user, ids, detail="case parent event")
        child = AuditEvent(
            occurred_at=datetime.now(timezone.utc), username=user.username,
            event="tm.version.created", detail="case version event",
            detail_full="case version event", actor_user_id=user.id,
            actor_key=user.username, event_code="tm.version_created",
            object_type="test_case_version", object_id=ids["version"],
            project_id=ids["project"], outcome="success", source="ui")
        other = AuditEvent(
            occurred_at=datetime.now(timezone.utc), username=user.username,
            event="tm.plan.updated", detail="unrelated plan event",
            detail_full="unrelated plan event", actor_user_id=user.id,
            actor_key=user.username, event_code="tm.object_changed",
            object_type="plan", object_id=ids["plan"],
            project_id=ids["project"], outcome="success", source="ui")
        db.session.add_all([child, other])
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(TMProjectMember(
            project_id=ids["project"], user_id=tester.id,
            project_role="tester", added_by="admin"))
        db.session.commit()
    login(client, "tester")
    response = client.get(
        f"/tm/projects/{ids['project']}/history/case/{ids['case']}")
    assert response.status_code == 200
    login(client, "test_manager")
    assert client.get(
        f"/tm/projects/{ids['project']}/history/case/{ids['case']}").status_code == 404
    login(client, "admin")
    response = client.get(
        f"/tm/projects/{ids['project']}/history/case/{ids['case']}")
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert "case parent event" in text
    assert "case version event" in text
    assert "unrelated plan event" not in text


def test_plan_build_unreviewed_counts_match_history_rows(client, app):
    """Canonical child object types counted on a plan/build are listable."""
    ids = _scenario(app)
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        when = datetime.now(timezone.utc) + timedelta(seconds=1)
        case_detail = "canonical case event"
        version_detail = "canonical version event"
        case_event = AuditEvent(
            occurred_at=when, username=user.username,
            event="tm.case.updated", detail=case_detail,
            detail_full=case_detail, actor_user_id=user.id,
            actor_key=user.username, event_code="tm.object_changed",
            object_type="test_case", object_id=ids["case"],
            project_id=ids["project"], outcome="success", source="ui")
        version_event = AuditEvent(
            occurred_at=when + timedelta(seconds=1), username=user.username,
            event="tm.version.created", detail=version_detail,
            detail_full=version_detail, actor_user_id=user.id,
            actor_key=user.username, event_code="tm.version_created",
            object_type="test_case_version", object_id=ids["version"],
            project_id=ids["project"], outcome="success", source="api")
        db.session.add_all([case_event, version_event])
        db.session.commit()

    login(client, "admin")
    plan_page = client.get(
        f"/tm/projects/{ids['project']}/plans/{ids['plan']}")
    assert plan_page.status_code == 200
    assert "2 unreviewed audit entries in the plan period" in \
        plan_page.get_data(as_text=True)

    with app.app_context():
        from testorchestrator.audit_review import (build_unreviewed_count,
                                                   plan_unreviewed_count)
        plan = db.session.get(TMPlan, ids["plan"])
        build = db.session.get(TMBuild, ids["build"])
        assert plan_unreviewed_count(plan) == 2
        assert build_unreviewed_count(build) == 2

    for object_type, object_id in (("plan", ids["plan"]),
                                   ("build", ids["build"])):
        response = client.get(
            f"/tm/projects/{ids['project']}/history/{object_type}/{object_id}")
        assert response.status_code == 200
        text = response.get_data(as_text=True)
        assert text.count('<td class="tm-nowrap">') == 2
        assert case_detail in text
        assert version_detail in text


def test_plan_build_review_scopes_cover_evidence_counted_on_badges(app):
    """Evidence children use one shared plan/build object graph everywhere."""
    from testorchestrator.audit_review import (build_unreviewed_count,
                                               create_review,
                                               plan_unreviewed_count,
                                               record_history_query,
                                               review_scope_query)
    from testorchestrator.tm.attachment_models import TMAttachment

    ids = _scenario(app)
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        attachment = TMAttachment(
            project_id=ids["project"], object_type="build",
            object_id=ids["build"], filename="evidence.txt",
            content_type="text/plain", size_bytes=4,
            checksum_sha256="0" * 64, storage_path="audit-review-evidence.txt",
            uploaded_by=user.username, uploaded_by_id=user.id)
        db.session.add(attachment)
        db.session.flush()
        occurred = datetime.now(timezone.utc) + timedelta(seconds=1)
        event = AuditEvent(
            occurred_at=occurred, username=user.username,
            event="tm.attachment.uploaded", detail="build evidence event",
            detail_full="build evidence event", actor_user_id=user.id,
            actor_key=user.username, event_code="tm.object_changed",
            object_type="attachment", object_id=attachment.id,
            project_id="", outcome="success", source="ui")
        db.session.add(event)
        db.session.flush()
        start = datetime.now(timezone.utc) - timedelta(hours=1)
        end = occurred + timedelta(hours=1)
        plan_review = create_review(
            user, scope_start=start, scope_end=end,
            project_id=ids["project"], plan_id=ids["plan"])
        build_review = create_review(
            user, scope_start=start, scope_end=end,
            project_id=ids["project"], build_id=ids["build"])
        event_ids = {event.id}
        assert event.id in {row.id for row in review_scope_query(plan_review)}
        assert event.id in {row.id for row in review_scope_query(build_review)}

        project = db.session.get(TMProject, ids["project"])
        plan = db.session.get(TMPlan, ids["plan"])
        build = db.session.get(TMBuild, ids["build"])
        assert plan_unreviewed_count(plan) == 1
        assert build_unreviewed_count(build) == 1
        for object_type, object_id in (("plan", plan.id), ("build", build.id)):
            target, query = record_history_query(
                project, object_type, object_id)
            assert target is not None
            assert {row.id for row in query} == event_ids
        db.session.commit()


def test_rest_review_parity_openapi_and_history(client, app):
    ids = _scenario(app)
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        _business_event(user, ids)
        db.session.commit()
    with app.app_context():
        headers = _token("admin")
    payload = {
        "scope_start": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
        "scope_end": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
        "project_id": ids["project"], "comment": "REST review"}
    response = client.post("/tm/api/v1/audit/reviews", json=payload,
                           headers=headers)
    assert response.status_code == 201
    review_id = response.get_json()["id"]
    response = client.get(f"/tm/api/v1/audit/reviews/{review_id}/entries",
                          headers=headers)
    assert response.status_code == 200
    assert response.get_json()["pagination"]["total"] >= 1
    response = client.post(
        f"/tm/api/v1/audit/reviews/{review_id}/complete", headers=headers,
        json={"result": "reviewed_no_exceptions",
              "signature_password": PASSWORD})
    assert response.status_code == 200
    assert response.get_json()["status"] == "completed"
    response = client.get(
        f"/tm/api/v1/projects/{ids['project']}/records/case/{ids['case']}/audit-history",
        headers=headers)
    assert response.status_code == 200
    assert response.get_json()["record"]["type"] == "case"
    response = client.post("/tm/api/v1/audit/exports", headers=headers,
                           json={"format": "json",
                                 "filters": {"project_id": ids["project"]}})
    assert response.status_code == 200
    exported = json.loads(response.get_data(as_text=True))
    assert exported["export_metadata"]["format"] == "json"
    assert exported["rows"]
    assert all(row.get("project_id") in {ids["project"], ""}
               for row in exported["rows"])

    response = client.get("/tm/api/v1/openapi.json", headers=headers)
    assert response.status_code == 200
    paths = response.get_json()["paths"]
    assert "/audit/reviews" in paths
    assert "/audit/reviews/{review_id}/complete" in paths
    assert "/audit/coverage" in paths
    assert "/projects/{project_id}/records/{object_type}/{object_id}/audit-history" in paths


def test_audit_json_csv_and_pdf_exports_have_metadata_and_hashes(client, app):
    ids = _scenario(app)
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        _business_event(user, ids, detail="exported audit row")
        db.session.commit()
    login(client, "admin")

    response = client.get("/system/audit/export?format=json")
    assert response.status_code == 200
    document = json.loads(response.get_data(as_text=True))
    assert document["export_metadata"]["format"] == "json"
    assert document["export_metadata"]["system"]
    assert document["export_metadata"]["system_instance"]
    assert document["export_metadata"]["product"] == "Arktos Cryosphere"
    assert document["export_metadata"]["integrity_status"]
    assert any("exported audit row" in row.get("message", "") or
               "exported audit row" in row.get("detail", "")
               for row in document["rows"])

    response = client.get("/system/audit/export?format=csv")
    assert response.status_code == 200
    assert b"event_id,timestamp_utc" in response.data.splitlines()[0:1][0] or \
        response.data.startswith(b"\xef\xbb\xbf")
    assert b"exported audit row" in response.data

    response = client.get("/system/audit/export?format=pdf")
    assert response.status_code == 200
    assert response.data.startswith(b"%PDF")
    assert b"/Page" in response.data
    from io import BytesIO
    from pypdf import PdfReader
    pdf = PdfReader(BytesIO(response.data))
    assert len(pdf.pages) >= 1
    pdf_text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    assert "Arktos Cryosphere audit export" in pdf_text
    assert "System:" in pdf_text
    assert "Product: Arktos Cryosphere" in pdf_text
    assert "File SHA-256:" in pdf_text
    embedded = re.search(rb"File SHA-256: ([0-9a-f]{64})", response.data)
    assert embedded is not None
    printed_digest = embedded.group(1)
    zeroed = response.data.replace(printed_digest, b"0" * 64, 1)
    assert hashlib.sha256(zeroed).hexdigest() == printed_digest.decode("ascii")

    # The fixed matrix deliberately separates viewing the system audit page
    # (admin-only) from exporting audit/log data (admin and test manager).
    login(client, "test_manager")
    response = client.get("/system/audit/export?format=json")
    assert response.status_code == 200
    assert json.loads(response.get_data(as_text=True))["rows"]
    login(client, "tester")
    assert client.get("/system/audit/export?format=json").status_code == 403

    login(client, "admin")
    completed = None
    with app.app_context():
        completed = AuditEvent.query.filter_by(
            event="logs.export.completed").order_by(AuditEvent.id.desc()).first()
        assert completed is not None
        assert len(completed.content_hash) == 64
        assert "integrity" in completed.detail


def test_background_json_export_job_reports_rows_not_stream_chunks(app):
    ids = _scenario(app)
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        _business_event(user, ids, detail="background json export row")
        db.session.commit()
        from testorchestrator import logexport
        max_id = logexport._max_id("audit")
        query = logexport.bounded_query("audit", {}, max_id)
        count = query.count()
        assert count >= 1
        now = datetime.now(timezone.utc)
        job = logexport.LogExportJob(
            created_by="admin", kind="audit", format="json",
            filters_json=json.dumps({"__max_id": max_id, "__tz": "UTC"}),
            cutoff_utc=now, row_count=count,
            file_name="audit-background-json-test.json",
            expires_at=now + timedelta(hours=1))
        db.session.add(job)
        db.session.commit()
        rows, digest = logexport._write_job_export(job, query, "UTC")
        assert rows == count
        assert len(digest) == 64
        path = logexport.job_file(job)
        assert path is not None
        exported = json.loads(path.read_text(encoding="utf-8"))
        assert exported["export_metadata"]["row_count"] == count
        assert len(exported["rows"]) == count


def test_audit_review_settings_are_reason_audited_and_saved(client, app):
    login(client, "admin")
    response = client.post("/tm/settings/audit-review", data={
        "procedure_reference": "SOP-QA-017",
        "alarm_age_days": "40",
        "critical_filters": ["deletions", "restores"],
        "reason": "align review cadence"})
    assert response.status_code == 302
    with app.app_context():
        from testorchestrator.audit_review import review_settings
        values = review_settings()
        assert values["procedure_reference"] == "SOP-QA-017"
        assert values["alarm_age_days"] == 40.0
        assert values["critical_filters"] == ["deletions", "restores"]
        row = AuditEvent.query.filter_by(
            object_type="audit_configuration", object_id="review-settings").one()
        assert row.reason == "align review cadence"
        assert row.event_code == "audit.configuration_changed"
