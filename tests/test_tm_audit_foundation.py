"""Delta-3 audit-record foundation focused tests."""

from datetime import timedelta
from threading import Barrier, Thread

import pytest

from testorchestrator import modules
from testorchestrator.audit_catalogue import (BASE_MANDATORY_REASON_CODES,
                                              canonical_event_code)
from testorchestrator.audit_foundation import (
    AuditReasonRequired, AuditWriteError, expanded_changes,
    pseudonymise_audit_identity, require_valid_reason,
    user_has_audit_footprint, write_audit_record)
from testorchestrator.extensions import db
from testorchestrator.logs import OperationalLog
from testorchestrator.models import (AuditActorIdentity, AuditEvent, Role,
                                     AuditEventValue, AuditReasonPolicy, User)
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import utcnow


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()


def _api_token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="audit-foundation-test",
        token_hash=TMAPIToken.digest(secret),
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def test_rich_record_identity_changes_redaction_and_legacy_mapping(app):
    with app.app_context():
        user = User.query.filter_by(username="admin").one()
        large_old = "old-value-" + "x" * 5000
        row = write_audit_record(
            user.username, "settings.review", "configuration updated",
            actor_user=user, object_type="settings", object_id="review",
            reason="review policy changed",
            changes={
                "password": {"old": "super-secret-old", "new": "super-secret-new"},
                "large_text": {"old": large_old, "new": "new"},
            },
            content_reference="tm-case-version/v1",
            content_hash="a" * 64,
            enforce_reason=True)
        db.session.commit()
        event_id = row.id

        row = db.session.get(AuditEvent, event_id)
        assert row.sequence_no is not None
        assert row.actor_user_id == user.id
        assert row.event_code == "settings.changed"
        assert row.object_type == "settings"
        assert row.outcome == "success"
        assert row.source == "system"
        assert row.reason == "review policy changed"
        assert row.content_reference == "tm-case-version/v1"
        assert row.content_hash == "a" * 64
        assert row.identity is not None
        assert row.identity.user_id == user.id
        assert row.identity.display_name
        assert canonical_event_code("audit.trail_read") == "audit.trail_read"
        assert canonical_event_code("artifact_store.edited") == "settings.storage_changed"
        assert canonical_event_code("artifact.store_retry") == "system.operation"
        assert canonical_event_code("artifact_store.probed") == "system.operation"

        expanded = {item["field"]: item for item in expanded_changes(row)}
        assert expanded["password"]["old"] == "•••"
        assert expanded["large_text"]["old"] == large_old
        assert expanded["large_text"]["old_oversize"] is True
        assert len(expanded["large_text"]["old_hash"]) == 64
        assert AuditEventValue.query.filter_by(audit_event_id=row.id).count() == 1
        assert "super-secret" not in (row.changes_json or "")
        assert "super-secret" not in AuditEventValue.query.filter_by(
            audit_event_id=row.id).one().value_text


def test_generic_api_actor_without_owner_is_not_misattributed(app):
    with app.app_context():
        api_named_user = User(username="api", role=Role.TESTER)
        api_named_user.set_password("TestPassword-12345")
        db.session.add(api_named_user)
        db.session.commit()

        row = write_audit_record(
            "api", "system.operation", "legacy integration bookkeeping")
        db.session.commit()
        assert row.actor_user_id is None
        assert row.identity is not None
        assert row.identity.user_id is None
        assert row.identity.actor_key == "api"


def test_mandatory_reason_refusal_and_policy_extension(app):
    with app.app_context():
        with pytest.raises(AuditReasonRequired):
            require_valid_reason("result.deleted", "short")
        assert require_valid_reason(
            "result.deleted", "documented correction") == "documented correction"

        assert "result.recorded" not in BASE_MANDATORY_REASON_CODES
        db.session.add(AuditReasonPolicy(event_code="result.recorded",
                                         created_by_user_id=None))
        write_audit_record(
            "admin", "audit.configuration", "policy added in test",
            event_code="audit.configuration_changed",
            object_type="audit_configuration", object_id="mandatory-reasons",
            reason="extend mandatory reasons",
            changes={"event_code": {"old": "", "new": "result.recorded"}},
            enforce_reason=True)
        db.session.commit()
        with pytest.raises(AuditReasonRequired):
            require_valid_reason("result.recorded", "")


def test_audit_write_failure_rolls_back_business_change_and_raises_alarm(
        app, monkeypatch):
    with app.app_context():
        import testorchestrator.audit_foundation as foundation
        user = User.query.filter_by(username="admin").one()
        original = user.display_name
        user.display_name = "must not persist"

        def fail_allocation():
            raise RuntimeError("forced sequence failure")

        monkeypatch.setattr(foundation, "allocate_sequence", fail_allocation)
        with pytest.raises(AuditWriteError, match="audit record could not be written"):
            write_audit_record(
                "admin", "settings.changed", "forced failure",
                actor_user=user, object_type="user", object_id=str(user.id),
                reason="forced audit failure", enforce_reason=True)
        db.session.expire_all()
        assert User.query.filter_by(username="admin").one().display_name == original
        alarm = OperationalLog.query.filter_by(
            severity="critical", category="config").order_by(
            OperationalLog.id.desc()).first()
        assert alarm is not None
        assert alarm.details == "audit_write_failure"
        monkeypatch.undo()


def test_sequence_allocation_is_gap_free_under_concurrent_writers(app):
    barrier = Barrier(6)
    errors = []

    def write_one(index):
        try:
            with app.app_context():
                barrier.wait(timeout=10)
                write_audit_record(
                    "admin", "system.operation", f"concurrent {index}",
                    object_type="test", object_id=str(index))
                db.session.commit()
        except Exception as exc:  # collected so the assertion reports all writers
            errors.append(exc)

    threads = [Thread(target=write_one, args=(index,)) for index in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
    assert not errors
    with app.app_context():
        rows = AuditEvent.query.filter(
            AuditEvent.event == "system.operation",
            AuditEvent.detail.like("%concurrent%")).all()
        sequences = sorted(row.sequence_no for row in rows)
        assert len(sequences) == len(set(sequences)) == 6
        assert sequences == list(range(sequences[0], sequences[0] + 6))


def test_identity_pseudonymisation_is_audited_and_preserves_rows(app):
    with app.app_context():
        user = User.query.filter_by(username="po").one()
        original_name = user.username
        row = write_audit_record(
            user.username, "system.operation", "identity footprint",
            actor_user=user, object_type="user", object_id=str(user.id))
        db.session.commit()
        assert user_has_audit_footprint(user.id)
        original_detail = row.detail

        updated = pseudonymise_audit_identity(
            user, actor_username="admin", reason="lawful erasure request")
        db.session.commit()
        assert updated >= 1
        assert user.is_active is False
        identity = AuditActorIdentity.query.filter_by(
            audit_event_id=row.id).one()
        assert identity.pseudonymised is True
        assert original_name not in identity.username
        assert db.session.get(AuditEvent, row.id).detail == original_detail
        audit = AuditEvent.query.filter_by(
            event_code="user.pseudonymised").one()
        assert audit.reason == "lawful erasure request"


def test_audit_rest_parity_catalogue_filters_and_reason_policy(client, app):
    with app.app_context():
        headers = _api_token()
        write_audit_record(
            "admin", "settings.changed", "visible through rest",
            object_type="settings", object_id="review",
            project_id="PRJ", reason="configuration reason",
            changes={"enabled": {"old": False, "new": True}},
            enforce_reason=True)
        db.session.commit()

    denied = client.get("/tm/api/v1/audit/events", headers={})
    assert denied.status_code == 401
    response = client.get(
        "/tm/api/v1/audit/events?event_code=settings.changed&project_id=PRJ",
        headers=headers)
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["items"]
    item = body["items"][0]
    assert item["event_code"] == "settings.changed"
    assert item["legacy_pre_chain"] is False
    assert item["actor_display"]["display_name"]

    detail = client.get(f"/tm/api/v1/audit/events/{item['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.get_json()["changes"]

    catalogue = client.get("/tm/api/v1/audit/catalogue", headers=headers)
    assert catalogue.status_code == 200
    assert any(row["code"] == "result.deleted" and row["mandatory_reason"]
               for row in catalogue.get_json()["items"])

    missing_reason = client.post(
        "/tm/api/v1/audit/reason-policies", headers=headers,
        json={"action": "add", "event_code": "result.recorded", "reason": "short"})
    assert missing_reason.status_code == 400
    added = client.post(
        "/tm/api/v1/audit/reason-policies", headers=headers,
        json={"action": "add", "event_code": "result.recorded",
              "reason": "risk-based recording review"})
    assert added.status_code == 200
    assert "result.recorded" in added.get_json()["administrator_added"]
    with app.app_context():
        assert db.session.get(AuditReasonPolicy, "result.recorded") is not None
        assert AuditEvent.query.filter_by(
            event_code="audit.trail_read").count() >= 1

    openapi = client.get("/tm/api/v1/openapi.json", headers=headers)
    assert openapi.status_code == 200
    paths = openapi.get_json()["paths"]
    assert "/audit/events" in paths
    assert "/audit/catalogue" in paths
    assert "/audit/reason-policies" in paths
    event_params = {row["name"] for row in
                    paths["/audit/events"]["get"].get("parameters", [])}
    assert {"q", "event_code", "project_id", "outcome", "source",
            "request_id", "object_type", "object_id", "actor",
            "from", "to", "page", "per_page"} <= event_params
    assert paths["/audit/reason-policies"]["post"]["requestBody"]
    assert "AuditEvent" in openapi.get_json()["components"]["schemas"]


def test_identity_pseudonymisation_rest_parity(client, app):
    with app.app_context():
        headers = _api_token()
        target = User.query.filter_by(username="po").one()
        write_audit_record(
            target.username, "system.operation", "identity footprint",
            actor_user=target, object_type="user", object_id=str(target.id))
        db.session.commit()
        target_id = target.id
        admin_id = User.query.filter_by(username="admin").one().id
        token_id = TMAPIToken.query.filter_by(
            name="audit-foundation-test").one().id
        original_identity_id = AuditActorIdentity.query.filter_by(
            user_id=target_id).one().id

    refused = client.post(
        f"/tm/api/v1/users/{target_id}/pseudonymise", headers=headers,
        json={"reason": "short"})
    assert refused.status_code == 400
    with app.app_context():
        assert db.session.get(User, target_id).is_active is True

    response = client.post(
        f"/tm/api/v1/users/{target_id}/pseudonymise", headers=headers,
        json={"reason": "lawful erasure request"})
    assert response.status_code == 200, response.get_json()
    payload = response.get_json()
    assert payload["user_id"] == target_id
    assert payload["pseudonymised"] is True
    assert payload["deactivated"] is True
    assert payload["identity_snapshots_updated"] >= 1

    with app.app_context():
        user = db.session.get(User, target_id)
        assert user.is_active is False
        identity = db.session.get(AuditActorIdentity, original_identity_id)
        assert identity.pseudonymised is True
        assert "po" not in identity.username
        audit = AuditEvent.query.filter_by(
            event_code="user.pseudonymised").one()
        assert audit.actor_user_id == admin_id
        assert audit.token_id == token_id
        assert audit.reason == "lawful erasure request"
        assert audit.object_type == "user"
        assert audit.object_id == str(target_id)

    openapi = client.get("/tm/api/v1/openapi.json", headers=headers)
    operation = openapi.get_json()["paths"][
        "/users/{user_id}/pseudonymise"]["post"]
    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert schema["required"] == ["reason"]
    assert schema["properties"]["reason"]["minLength"] == 10
    assert operation["responses"]["200"]["content"]


def test_audit_detail_is_never_truncated_in_authoritative_record(client, app):
    with app.app_context():
        headers = _api_token()
        long_detail = "complete detail " + "x" * 900
        row = write_audit_record(
            "admin", "system.operation", long_detail,
            object_type="settings", object_id="long-detail")
        db.session.commit()
        event_id = row.id
        stored = db.session.get(AuditEvent, event_id)
        assert len(stored.detail) <= 256
        assert "x" * 900 in stored.detail_full
        assert len(stored.detail_full) > 900

    response = client.get(f"/tm/api/v1/audit/events/{event_id}", headers=headers)
    assert response.status_code == 200
    assert "x" * 900 in response.get_json()["detail"]


def test_membership_change_requires_reason_and_writes_one_atomic_record(client, app):
    from testorchestrator.tm.models import TMProject, TMProjectMember
    from tests.conftest import login

    with app.app_context():
        project = TMProject(code="AUDM", name="Audit members", owner="admin",
                            created_by="admin")
        tester = User.query.filter_by(username="tester").one()
        tester.tm_access = True
        db.session.add(project)
        db.session.commit()
        project_id = project.id
    login(client, "admin")

    refused = client.post(f"/tm/projects/{project_id}/members", data={
        "action": "add", "username": "tester", "project_role": "tester"},
        follow_redirects=True)
    assert b"at least 10 characters" in refused.data
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        assert TMProjectMember.query.filter_by(
            project_id=project_id, user_id=tester.id).count() == 0

    allowed = client.post(f"/tm/projects/{project_id}/members", data={
        "action": "add", "username": "tester", "project_role": "tester",
        "reason": "validation membership"}, follow_redirects=True)
    assert allowed.status_code == 200
    with app.app_context():
        tester = User.query.filter_by(username="tester").one()
        member = TMProjectMember.query.filter_by(
            project_id=project_id, user_id=tester.id).one()
        audit = AuditEvent.query.filter_by(event="tm.member.added").one()
        assert audit.event_code == "user.membership_changed"
        assert audit.reason == "validation membership"
        assert audit.project_id == project_id
        assert audit.object_type == "project_membership"
        assert audit.sequence_no is not None


def test_suite_create_and_edit_compatibility_calls_capture_object_and_changes(
        client, app):
    from testorchestrator.tm.models import TMProject, TMSuite
    from tests.conftest import login

    with app.app_context():
        project = TMProject(code="AUDC", name="Audit suite writes",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.commit()
        project_id = project.id
    login(client, "admin")

    created = client.post(f"/tm/projects/{project_id}/suites/new", data={
        "name": "Audit captured suite",
        "description": "initial description",
        "details": "initial details",
    }, follow_redirects=True)
    assert created.status_code == 200
    with app.app_context():
        suite = TMSuite.query.filter_by(name="Audit captured suite").one()
        audit = AuditEvent.query.filter_by(event="tm.suite.created").one()
        assert audit.object_type == "test_suite"
        assert audit.object_id == suite.id
        assert audit.project_id == project_id
        created_fields = {item["field"]: item
                          for item in expanded_changes(audit)}
        assert created_fields["name"]["old"] in (None, "")
        assert created_fields["name"]["new"] == "Audit captured suite"
        assert created_fields["description"]["new"] == "initial description"
        suite_id = suite.id

    edited = client.post(
        f"/tm/projects/{project_id}/suites/{suite_id}/edit", data={
            "name": "Audit captured suite renamed",
            "description": "edited description",
            "details": "initial details",
        }, follow_redirects=True)
    assert edited.status_code == 200
    with app.app_context():
        audit = AuditEvent.query.filter_by(event="tm.suite.updated").order_by(
            AuditEvent.id.desc()).first()
        assert audit.object_type == "test_suite"
        assert audit.object_id == suite_id
        assert audit.project_id == project_id
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["name"]["old"] == "Audit captured suite"
        assert fields["name"]["new"] == "Audit captured suite renamed"
        assert fields["description"]["old"] == "initial description"
        assert fields["description"]["new"] == "edited description"


def test_api_suite_update_compatibility_call_capture_object_and_changes(
        client, app):
    from testorchestrator.tm.models import TMProject, TMSuite

    with app.app_context():
        project = TMProject(code="AUDA", name="Audit API suite writes",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        suite = TMSuite(project_id=project.id, name="API audit suite",
                        description="before")
        db.session.add(suite)
        db.session.commit()
        project_id, suite_id = project.id, suite.id
        headers = _api_token()

    response = client.patch(f"/tm/api/v1/suites/{suite_id}",
                            json={"description": "after"}, headers=headers)
    assert response.status_code == 200, response.get_json()
    with app.app_context():
        audit = AuditEvent.query.filter_by(event="tm.api.suite.updated").one()
        assert audit.object_type == "test_suite"
        assert audit.object_id == suite_id
        assert audit.project_id == project_id
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["description"]["old"] == "before"
        assert fields["description"]["new"] == "after"


def test_flushed_creation_remains_correlated_through_flush_listener(app):
    from testorchestrator.models import record_audit
    from testorchestrator.tm.models import TMProject, TMSuite

    with app.app_context():
        project = TMProject(code="AUDF", name="Audit flushed writes",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        suite = TMSuite(project_id=project.id, name="Flushed audit suite",
                        description="captured despite the early flush")
        db.session.add(suite)
        db.session.flush()  # legacy call sites often need the id before auditing
        record_audit("admin", "tm.suite.created",
                     f"{project.code}: {suite.name}")
        audit = AuditEvent.query.filter_by(event="tm.suite.created").order_by(
            AuditEvent.id.desc()).first()
        assert audit.object_type == "test_suite"
        assert audit.object_id == suite.id
        assert audit.project_id == project.id
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["name"]["new"] == "Flushed audit suite"
        assert fields["description"]["new"] == "captured despite the early flush"


def test_project_creation_selects_project_among_composite_write(client, app):
    from testorchestrator.tm.models import TMProject
    from tests.conftest import login

    login(client, "admin")
    response = client.post("/tm/projects/new", data={
        "name": "Composite audit write", "code": "audmulti",
        "description": "project plus member and requirement specification",
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        project = TMProject.query.filter_by(code="AUDMULTI").one()
        audit = AuditEvent.query.filter_by(event="tm.project.created").one()
        assert audit.object_type == "project"
        assert audit.object_id == project.id
        assert audit.project_id == project.id
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["code"]["new"] == "AUDMULTI"
        assert fields["name"]["new"] == "Composite audit write"
        assert "project_role" not in fields


def test_deleted_compatibility_object_keeps_identity_project_and_old_values(app):
    from testorchestrator.models import record_audit
    from testorchestrator.tm.models import TMProject, TMSuite

    with app.app_context():
        project = TMProject(code="AUDD", name="Audit delete", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        suite = TMSuite(project_id=project.id, name="Delete capture",
                        description="old description")
        db.session.add(suite)
        db.session.commit()
        project_id, suite_id = project.id, suite.id

        suite = db.session.get(TMSuite, suite_id)
        db.session.delete(suite)
        record_audit("admin", "tm.suite.deleted", "AUDD: Delete capture")
        audit = AuditEvent.query.filter_by(event="tm.suite.deleted").order_by(
            AuditEvent.id.desc()).first()
        assert audit.object_type == "test_suite"
        assert audit.object_id == suite_id
        assert audit.project_id == project_id
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["name"]["old"] == "Delete capture"
        assert fields["name"]["new"] is None
        assert fields["description"]["old"] == "old description"


def test_child_object_project_is_resolved_through_foreign_key_chain(app):
    from testorchestrator.models import record_audit
    from testorchestrator.tm.models import (TMProject, TMTestCase,
                                            TMTestCaseVersion)

    with app.app_context():
        project = TMProject(code="AUDK", name="Audit fk chain", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        case = TMTestCase(project_id=project.id, identifier="AUDK-TC-0001",
                          created_by="admin")
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(case_id=case.id, version=1,
                                    title="Chain title", author="admin")
        db.session.add(version)
        db.session.commit()
        project_id, version_id = project.id, version.id

        version = db.session.get(TMTestCaseVersion, version_id)
        version.title = "Chain title edited"
        record_audit("admin", "tm.case.updated", "AUDK-TC-0001 v1")
        audit = AuditEvent.query.filter_by(event="tm.case.updated").order_by(
            AuditEvent.id.desc()).first()
        assert audit.object_type == "test_case_version"
        assert audit.object_id == version_id
        assert audit.project_id == project_id
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["title"]["old"] == "Chain title"
        assert fields["title"]["new"] == "Chain title edited"


def test_suite_delete_requires_reason_and_keeps_suite_on_refusal(client, app):
    from testorchestrator.tm.models import TMProject, TMSuite
    from tests.conftest import login

    with app.app_context():
        project = TMProject(code="AUDS", name="Audit suites", owner="admin",
                            created_by="admin")
        db.session.add(project)
        db.session.flush()
        suite = TMSuite(project_id=project.id, name="Disposable")
        db.session.add(suite)
        db.session.commit()
        project_id, suite_id = project.id, suite.id
    login(client, "admin")

    refused = client.post(
        f"/tm/projects/{project_id}/suites/{suite_id}/delete",
        follow_redirects=True)
    assert b"at least 10 characters" in refused.data
    with app.app_context():
        assert db.session.get(TMSuite, suite_id) is not None
        assert AuditEvent.query.filter_by(event="tm.suite.deleted").count() == 0

    allowed = client.post(
        f"/tm/projects/{project_id}/suites/{suite_id}/delete",
        data={"reason": "obsolete specification area"}, follow_redirects=True)
    assert allowed.status_code == 200
    with app.app_context():
        assert db.session.get(TMSuite, suite_id) is None
        audit = AuditEvent.query.filter_by(event="tm.suite.deleted").one()
        assert audit.event_code == "tm.object_deleted"
        assert audit.reason == "obsolete specification area"


def test_legacy_rows_are_marked_in_audit_ui_and_export_rows(client, app):
    from tests.conftest import login

    with app.app_context():
        db.session.add(AuditEvent(
            username="legacy-admin", event="legacy.delete",
            detail="pre-upgrade deletion", is_legacy=True))
        db.session.commit()
        row = AuditEvent.query.filter_by(event="legacy.delete").one()
        assert row.sequence_no is None

    login(client, "admin")
    response = client.get("/system/audit?event=legacy.delete")
    assert response.status_code == 200
    assert b"legacy, pre-chain" in response.data
    assert b"pre-upgrade deletion" in response.data

    from testorchestrator.logexport import _audit_row
    with app.app_context():
        row = db.session.get(AuditEvent, row.id)
        cells = _audit_row(row)
    assert cells[0] == f"audit-legacy-{row.id}"
    assert "[legacy, pre-chain] pre-upgrade deletion" in cells[16]
    import json
    details = json.loads(cells[17])
    assert details["legacy_pre_chain"] is True


def test_audit_export_text_search_uses_complete_detail(app):
    with app.app_context():
        needle = "only-in-complete-detail-xyz"
        write_audit_record(
            "admin", "system.operation",
            "short compatibility projection " + needle + " " + "x" * 600,
            object_type="settings", object_id="full-detail-search")
        db.session.commit()
        from testorchestrator.logexport import audit_query
        rows = audit_query({"q": needle}).all()
        assert any(row.object_id == "full-detail-search" for row in rows)


def test_audit_page_read_uses_catalogue_read_event(client, app):
    from tests.conftest import login

    login(client, "admin")
    response = client.get("/system/audit")
    assert response.status_code == 200
    with app.app_context():
        row = AuditEvent.query.filter_by(event="page.audit").order_by(
            AuditEvent.id.desc()).first()
        assert row is not None
        assert row.event_code == "audit.trail_read"


def test_queued_copy_cancellation_is_audited_with_terminal_state(client, app):
    from testorchestrator.tm.copy_models import TMCopyRun
    from testorchestrator.tm.models import TMProject
    from tests.conftest import login

    with app.app_context():
        source = TMProject(code="ACPS", name="Audit copy source", owner="admin",
                           created_by="admin")
        target = TMProject(code="ACPT", name="Audit copy target", owner="admin",
                           created_by="admin")
        admin = User.query.filter_by(username="admin").one()
        db.session.add_all([source, target])
        db.session.flush()
        run = TMCopyRun(source_project_id=source.id, target_project_id=target.id,
                        created_by="admin", created_by_id=admin.id,
                        status="queued")
        db.session.add(run)
        db.session.commit()
        project_id, run_id = source.id, run.id
    login(client, "admin")

    response = client.post(
        f"/tm/projects/{project_id}/copy-runs/{run_id}/cancel",
        follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        run = db.session.get(TMCopyRun, run_id)
        assert run.status == "cancelled"
        assert run.cancel_requested is True
        audit = AuditEvent.query.filter_by(
            event="tm.copy.cancel_requested").one()
        assert audit.sequence_no is not None
        assert run.finished_at is not None


def test_audit_settings_browser_parity_adds_and_removes_custom_reason_policy(client, app):
    from tests.conftest import login

    login(client, "admin")
    page = client.get("/system/audit-settings")
    assert page.status_code == 200
    assert b"tm.object_deleted" in page.data
    assert b"fixed baseline" in page.data
    # Operational catalogue rows are published through the shared catalogue API,
    # but they are not audit actions and must not be offered as mandatory-reason policies.
    assert b"operational.chain_started" not in page.data

    refused = client.post("/system/audit-settings/reasons", data={
        "action": "add", "event_code": "result.recorded", "reason": "short"},
        follow_redirects=True)
    assert b"at least 10 characters" in refused.data
    with app.app_context():
        assert db.session.get(AuditReasonPolicy, "result.recorded") is None

    added = client.post("/system/audit-settings/reasons", data={
        "action": "add", "event_code": "result.recorded",
        "reason": "risk based recording review"}, follow_redirects=True)
    assert added.status_code == 200
    with app.app_context():
        assert db.session.get(AuditReasonPolicy, "result.recorded") is not None
        audit = AuditEvent.query.filter_by(
            event_code="audit.configuration_changed").order_by(
            AuditEvent.id.desc()).first()
        assert audit.reason == "risk based recording review"

    removed = client.post("/system/audit-settings/reasons", data={
        "action": "remove", "event_code": "result.recorded",
        "reason": "policy review completed"}, follow_redirects=True)
    assert removed.status_code == 200
    with app.app_context():
        assert db.session.get(AuditReasonPolicy, "result.recorded") is None


def test_queue_deadline_failure_and_audit_are_one_correlated_transaction(app):
    from testorchestrator import dispatch
    from testorchestrator.execution import (Execution, ExecutionState, Outcome,
                                            Project, Suite)

    with app.app_context():
        project = Project(name="Audit queue deadline")
        db.session.add(project)
        db.session.flush()
        suite = Suite(project_id=project.id, name="Queue deadline suite")
        db.session.add(suite)
        db.session.flush()
        execution = Execution(
            project_id=project.id, suite_id=suite.id,
            state=ExecutionState.QUEUED,
            queue_deadline_at=utcnow() - timedelta(seconds=1),
            created_by="admin")
        db.session.add(execution)
        db.session.commit()
        execution_id, project_id = execution.id, project.id

        assert dispatch._expire_queue_deadlines() == 1
        execution = db.session.get(Execution, execution_id)
        assert execution.state == ExecutionState.FAILED
        assert execution.outcome == Outcome.INCOMPLETE
        audit = AuditEvent.query.filter_by(
            event="execution.queue_deadline_expired").one()
        assert audit.object_type == "execution"
        assert audit.object_id == execution_id
        assert audit.project_id == project_id
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["state"]["old"] == "queued"
        assert fields["state"]["new"] == "failed"
        assert fields["error_kind"]["new"] == "queue"
        assert fields["outcome"]["new"] == "incomplete"


def test_schedule_cas_claim_audit_targets_schedule_not_created_execution(app):
    from testorchestrator import dispatch
    from testorchestrator.execution import (Project, Schedule, Suite)

    with app.app_context():
        project = Project(name="Audit schedule claim")
        db.session.add(project)
        db.session.flush()
        suite = Suite(project_id=project.id, name="Scheduled suite")
        db.session.add(suite)
        db.session.flush()
        first_run = utcnow() - timedelta(minutes=1)
        schedule = Schedule(
            project_id=project.id, name="Audit once", target_type="suite",
            suite_id=suite.id, kind="once", next_run_at=first_run,
            enabled=True, created_by="admin")
        db.session.add(schedule)
        db.session.commit()
        schedule_id, project_id = schedule.id, project.id

        assert dispatch.fire_due_schedules(utcnow()) == 1
        audit = AuditEvent.query.filter_by(event="schedule.fired").one()
        assert audit.object_type == "schedule"
        assert audit.object_id == schedule_id
        assert audit.project_id == project_id
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["enabled"]["old"] is True
        assert fields["enabled"]["new"] is False
        assert fields["next_run_at"]["new"] is None
        assert fields["next_run_at"]["old"]


def test_plan_stop_failure_direct_update_records_execution_diff(app):
    from testorchestrator import dispatch
    from testorchestrator.execution import (Execution, ExecutionState, Outcome,
                                            Project)

    with app.app_context():
        project = Project(name="Audit plan cancellation")
        db.session.add(project)
        db.session.flush()
        execution = Execution(project_id=project.id,
                              state=ExecutionState.QUEUED,
                              created_by="admin")
        db.session.add(execution)
        db.session.commit()
        execution_id, project_id = execution.id, project.id

        assert dispatch._cancel_plan_sibling(execution, 2) is True
        execution = db.session.get(Execution, execution_id)
        assert execution.state == ExecutionState.CANCELED
        audit = AuditEvent.query.filter_by(
            event="plan.stop_on_failure_cancel").one()
        assert audit.object_type == "execution"
        assert audit.object_id == execution_id
        assert audit.project_id == project_id
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["state"]["old"] == "queued"
        assert fields["state"]["new"] == "canceled"
        assert fields["outcome"]["old"] == "none"
        assert fields["outcome"]["new"] == "incomplete"
        assert "stop-on-failure" in fields["cancel_reason"]["new"]


def test_api_case_update_is_not_audited_after_metadata_commit(client, app):
    from testorchestrator.tm.models import (TMProject, TMTestCase,
                                            TMTestCaseVersion)

    with app.app_context():
        project = TMProject(code="AUCU", name="Audit case update",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.flush()
        case = TMTestCase(project_id=project.id, identifier="AUCU-TC-0001",
                          created_by="admin", owner="before-owner")
        db.session.add(case)
        db.session.flush()
        version = TMTestCaseVersion(case_id=case.id, version=1,
                                    title="Audit case", author="admin")
        db.session.add(version)
        db.session.commit()
        case_id, project_id = case.id, project.id
        headers = _api_token()

    response = client.patch(f"/tm/api/v1/cases/{case_id}",
                            json={"owner": "after-owner"}, headers=headers)
    assert response.status_code == 200, response.get_json()
    with app.app_context():
        audit = AuditEvent.query.filter_by(event="tm.api.case.updated").one()
        assert audit.object_type == "test_case"
        assert audit.object_id == case_id
        assert audit.project_id == project_id
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["owner"]["old"] == "before-owner"
        assert fields["owner"]["new"] == "after-owner"
        assert audit.content_reference
        assert audit.content_hash


def test_project_access_changes_are_atomic_structured_membership_audits(client, app):
    from testorchestrator.execution import Project
    from tests.conftest import login

    with app.app_context():
        project = Project(name="Audit access project")
        db.session.add(project)
        tester = User.query.filter_by(username="tester").one()
        db.session.commit()
        project_id, tester_id = project.id, tester.id
    login(client, "admin")

    refused = client.post(f"/projects/{project_id}/access",
                          data={"user_ids": [str(tester_id)]},
                          follow_redirects=True)
    assert b"at least 10 characters" in refused.data
    with app.app_context():
        tester = db.session.get(User, tester_id)
        assert project_id not in tester.assigned_project_ids()

    allowed = client.post(
        f"/projects/{project_id}/access",
        data={"user_ids": [str(tester_id)],
              "reason": "project membership review"},
        follow_redirects=True)
    assert allowed.status_code == 200
    with app.app_context():
        tester = db.session.get(User, tester_id)
        assert project_id in tester.assigned_project_ids()
        audit = AuditEvent.query.filter_by(event="user.project_access").one()
        assert audit.event_code == "user.membership_changed"
        assert audit.object_type == "user"
        assert audit.object_id == str(tester_id)
        assert audit.project_id == project_id
        assert audit.reason == "project membership review"
        fields = {item["field"]: item for item in expanded_changes(audit)}
        assert fields["assigned_project_ids"]["old"] == []
        assert fields["assigned_project_ids"]["new"] == [project_id]


def test_ci_delete_is_staged_before_its_audit_commit(client, app, monkeypatch):
    import json

    from testorchestrator import ci_routes
    from testorchestrator.execution import ApiToken, CiIntegration, Project
    from tests.conftest import login

    with app.app_context():
        project = Project(name="Audit CI delete")
        db.session.add(project)
        db.session.flush()
        token = ApiToken(name="ci:audit", scope="ingest",
                         token_hash="a" * 64,
                         allowed_projects=json.dumps([project.id]))
        db.session.add(token)
        db.session.flush()
        integration = CiIntegration(project_id=project.id, system="jenkins",
                                    name="nightly", token_id=token.id)
        db.session.add(integration)
        db.session.commit()
        project_id, integration_id = project.id, integration.id
    login(client, "admin")

    original = ci_routes.record_audit
    observed = {}

    def spy(username, event, detail="", **kwargs):
        if event == "ci.integration.deleted":
            row = db.session.get(CiIntegration, integration_id)
            observed["delete_staged"] = row in db.session.deleted
        return original(username, event, detail, **kwargs)

    monkeypatch.setattr(ci_routes, "record_audit", spy)
    response = client.post(
        f"/projects/{project_id}/settings/ci/{integration_id}/delete",
        data={"reason": "decommissioned integration"},
        follow_redirects=True)
    assert response.status_code == 200
    assert observed["delete_staged"] is True
    with app.app_context():
        assert db.session.get(CiIntegration, integration_id) is None
        assert AuditEvent.query.filter_by(
            event="ci.integration.deleted").count() == 1


def test_collection_delete_is_staged_before_its_audit_commit(client, app, monkeypatch):
    from testorchestrator.portal import routes as portal_routes
    from testorchestrator.execution import Collection, Project
    from tests.conftest import login

    with app.app_context():
        project = Project(name="Audit collection delete")
        db.session.add(project)
        db.session.flush()
        collection = Collection(project_id=project.id, name="regression",
                                created_by="admin")
        db.session.add(collection)
        db.session.commit()
        collection_id = collection.id
    login(client, "admin")

    original = portal_routes.record_audit
    observed = {}

    def spy(username, event, detail="", **kwargs):
        if event == "collection.deleted":
            row = db.session.get(Collection, collection_id)
            observed["delete_staged"] = row in db.session.deleted
        return original(username, event, detail, **kwargs)

    monkeypatch.setattr(portal_routes, "record_audit", spy)
    response = client.post(f"/collections/{collection_id}/delete",
                           data={"reason": "collection no longer needed"},
                           follow_redirects=True)
    assert response.status_code == 200
    assert observed["delete_staged"] is True
    with app.app_context():
        assert db.session.get(Collection, collection_id) is None
        assert AuditEvent.query.filter_by(event="collection.deleted").count() == 1


def test_execution_condition_audits_observe_the_mutations_they_describe(app, monkeypatch):
    from testorchestrator import dispatch
    from testorchestrator.execution import (Execution, ExecutionState, Outcome,
                                            Project)

    with app.app_context():
        project = Project(name="Audit execution conditions")
        db.session.add(project)
        db.session.flush()
        execution = Execution(project_id=project.id,
                              state=ExecutionState.COMPLETED,
                              outcome=Outcome.PASSED,
                              created_by="admin")
        db.session.add(execution)
        db.session.commit()
        execution_id = execution.id

        original = dispatch.record_audit
        observed = {}

        def spy(username, event, detail="", **kwargs):
            ex = db.session.get(Execution, execution_id)
            observed[event] = {"error_text": ex.error_text,
                               "outcome": ex.outcome}
            return original(username, event, detail, **kwargs)

        monkeypatch.setattr(dispatch, "record_audit", spy)
        monkeypatch.setattr(dispatch, "_katalon_engine_termination_logs",
                            lambda _ex: ["logs/kre.log"])

        dispatch._record_artifact_conflicts(execution, ["logs/a.log"])
        dispatch._record_result_conflicts(execution, ["case-one"])
        execution = db.session.get(Execution, execution_id)
        execution.outcome = Outcome.PASSED
        dispatch._apply_engine_termination(execution)
        execution = db.session.get(Execution, execution_id)
        execution.outcome = Outcome.PASSED
        dispatch._apply_unparsable_reports(execution, [("reports/junit.xml", "bad xml")])

        assert "artifact content conflict" in \
            observed["artifacts.content_conflict"]["error_text"]
        assert "result content conflict" in \
            observed["results.content_conflict"]["error_text"]
        assert observed["execution.engine_termination"]["outcome"] is Outcome.INCOMPLETE
        assert observed["execution.unparsable_report"]["outcome"] is Outcome.INCOMPLETE


def test_buildbot_retry_attempt_audit_observes_snapshot_attempt(app, monkeypatch):
    from testorchestrator import dispatch
    from testorchestrator.execution import Execution, ExecutionState, Project

    class Adapter:
        def builds_for_request(self, _brid):
            return [
                {"buildid": 10, "number": 1, "complete": True,
                 "results": 0, "started_at": "t1", "complete_at": "t2"},
                {"buildid": 11, "number": 2, "complete": False,
                 "started_at": "t3"},
            ]

    with app.app_context():
        project = Project(name="Audit buildbot attempts")
        db.session.add(project)
        db.session.flush()
        execution = Execution(project_id=project.id,
                              state=ExecutionState.RUNNING,
                              dispatch_id="bb:77", created_by="admin")
        db.session.add(execution)
        db.session.commit()

        original = dispatch.record_audit
        observed = {}

        def spy(username, event, detail="", **kwargs):
            if event == "execution.buildbot_retry_attempt":
                observed["snapshot"] = execution.snapshot_json
            return original(username, event, detail, **kwargs)

        monkeypatch.setattr(dispatch, "record_audit", spy)
        dispatch._record_buildbot_attempts(Adapter(), execution)
        assert "11" in observed["snapshot"]


def test_ingest_acceptance_audit_observes_receipt_bookkeeping(client, app, monkeypatch):
    import hashlib
    import io
    import json as jsonlib

    from testorchestrator import ingest
    from testorchestrator.execution import ApiToken, CiIntegration, Project

    plaintext = "to_" + "ab" * 24
    with app.app_context():
        project = Project(name="Audit ingest")
        db.session.add(project)
        db.session.flush()
        token = ApiToken(
            name="ci:audit-ingest", scope="ingest",
            token_hash=hashlib.sha256(plaintext.encode()).hexdigest(),
            allowed_projects=jsonlib.dumps([project.id]),
            created_by="admin")
        db.session.add(token)
        db.session.flush()
        binding = CiIntegration(project_id=project.id, system="jenkins",
                                name="nightly", token_id=token.id)
        db.session.add(binding)
        db.session.commit()
        project_id, binding_id = project.id, binding.id
        token_id = token.id
        owner_id = User.query.filter_by(username="admin").one().id

    original = ingest.record_audit
    observed = {}

    def spy(username, event, detail="", **kwargs):
        if event == "ingest.accepted":
            row = db.session.get(CiIntegration, binding_id)
            observed["receipt_verdict"] = row.last_verdict
        return original(username, event, detail, **kwargs)

    monkeypatch.setattr(ingest, "record_audit", spy)
    metadata = {"system": "jenkins", "job": "job/x", "build_number": "1",
                "attempt": 1, "url": "", "vcs_revision": "", "extra": {}}
    junit = b'''<?xml version="1.0"?>
<testsuite name="smoke" tests="1" failures="0" timestamp="2026-12-01T10:00:00">
  <testcase classname="a" name="pass1" time="0.1"/>
</testsuite>'''
    response = client.post(
        f"/api/ingest/results?project_id={project_id}",
        data={"metadata": (io.BytesIO(jsonlib.dumps(metadata).encode()),
                           "metadata.json", "application/json"),
              "results": (io.BytesIO(junit), "results.xml", "text/xml")},
        content_type="multipart/form-data",
        headers={"Authorization": f"Bearer {plaintext}"})
    assert response.status_code == 200, response.get_json()
    assert observed["receipt_verdict"] == "accepted"
    with app.app_context():
        audit = AuditEvent.query.filter_by(event="ingest.accepted").one()
        assert audit.token_id == token_id
        assert audit.actor_user_id == owner_id
        assert audit.identity is not None
        assert audit.identity.user_id == owner_id


def test_report_schedule_failure_audit_observes_terminal_run_fields(app, monkeypatch):
    from testorchestrator.models import ReportDefinition, ReportRun, ReportSchedule
    from testorchestrator.reporting import scheduled

    with app.app_context():
        definition = ReportDefinition(name="audit schedule", owner_username="admin")
        db.session.add(definition)
        db.session.flush()
        schedule = ReportSchedule(definition_id=definition.id,
                                  owner_username="missing-user",
                                  interval_minutes=60,
                                  next_run_at=utcnow() - timedelta(minutes=1))
        db.session.add(schedule)
        db.session.commit()

        original = scheduled.record_audit
        observed = {}

        def spy(username, event, detail="", **kwargs):
            if event == "report_schedule.failed":
                run = db.session.get(ReportRun, detail)
                observed["completed_at"] = run.completed_at
            return original(username, event, detail, **kwargs)

        monkeypatch.setattr(scheduled, "record_audit", spy)
        assert scheduled.fire_due_report_schedules() == 1
        assert observed["completed_at"] is not None


def test_report_cap_warning_audit_observes_warning_flag(app, monkeypatch):
    from testorchestrator import settings as settings_mod
    from testorchestrator.reporting import scheduled

    with app.app_context():
        settings_mod.set("report_files_cap_warned", False)
        db.session.commit()
        monkeypatch.setattr(
            scheduled, "report_files_cap_state",
            lambda: {"capped": True, "use_bytes": 2, "cap_bytes": 1})
        original = scheduled.record_audit
        observed = {}

        def spy(username, event, detail="", **kwargs):
            if event == "report_schedule.retention_cap_warning":
                observed["warned"] = settings_mod.get(
                    "report_files_cap_warned", False)
            return original(username, event, detail, **kwargs)

        monkeypatch.setattr(scheduled, "record_audit", spy)
        scheduled._update_cap_warning()
        assert observed["warned"] is True


def test_author_publish_outbox_is_staged_before_audit(client, app, monkeypatch):
    from testorchestrator import authoring
    from testorchestrator.portal import routes as portal_routes
    from testorchestrator.execution import (AuthoringDraft, GitBinding,
                                            OutboxEvent, Project)
    from tests.conftest import login

    with app.app_context():
        project = Project(name="Audit author publish")
        db.session.add(project)
        db.session.flush()
        binding = GitBinding(project_id=project.id, name="repo",
                             url="https://example.invalid/repo.git")
        db.session.add(binding)
        db.session.flush()
        draft = AuthoringDraft(binding_id=binding.id, project_id=project.id,
                               owner="admin", kind="suite",
                               path="Test Suites/S1.ts", name="S1")
        db.session.add(draft)
        db.session.commit()
        draft_id = draft.id
    login(client, "admin")

    publish_calls = []

    def fake_publish(draft, reviewed_sig="", *, commit=True):
        publish_calls.append(commit)
        draft.status = "published"
        draft.published_sha = "abc123"
        return {"published": True, "sha": "abc123"}

    original = portal_routes.record_audit
    observed = {}

    def spy(username, event, detail="", **kwargs):
        if event == "author.published":
            observed["outbox_pending"] = any(
                isinstance(row, OutboxEvent) and row.kind == "git-sync"
                for row in db.session.new)
        return original(username, event, detail, **kwargs)

    monkeypatch.setattr(authoring, "publish_draft", fake_publish)
    monkeypatch.setattr(portal_routes, "record_audit", spy)
    response = client.post(f"/author/{draft_id}/publish",
                           follow_redirects=False)
    assert response.status_code == 302
    assert publish_calls == [False]
    assert observed["outbox_pending"] is True
    with app.app_context():
        assert OutboxEvent.query.filter_by(kind="git-sync").count() == 1
        assert AuditEvent.query.filter_by(event="author.published").count() == 1


def test_parent_cancellation_audit_commit_is_atomic_across_unit_tree(app, monkeypatch):
    from testorchestrator import dispatch
    from testorchestrator.execution import (Execution, ExecutionState,
                                            Project)

    with app.app_context():
        project = Project(name="Audit cancel tree")
        db.session.add(project)
        db.session.flush()
        parent = Execution(project_id=project.id,
                           state=ExecutionState.RUNNING,
                           role="parent", created_by="admin")
        db.session.add(parent)
        db.session.flush()
        children = [
            Execution(project_id=project.id, state=ExecutionState.RUNNING,
                      role="unit", parent_id=parent.id,
                      unit_index=index, created_by="admin")
            for index in (0, 1)]
        db.session.add_all(children)
        db.session.commit()
        parent_id = parent.id
        child_ids = [child.id for child in children]

        assert dispatch.request_cancel(parent_id, "admin", "stop") is True
        parent = db.session.get(Execution, parent_id)
        assert parent.state == ExecutionState.CANCEL_REQUESTED
        assert all(db.session.get(Execution, child_id).state
                   == ExecutionState.CANCEL_REQUESTED for child_id in child_ids)
        assert AuditEvent.query.filter_by(
            event="execution.cancel_requested").count() == 3


def test_parent_cancellation_rolls_back_whole_tree_when_audit_commit_fails(app, monkeypatch):
    from testorchestrator import dispatch
    from testorchestrator.execution import (Execution, ExecutionState,
                                            Project)

    with app.app_context():
        project = Project(name="Audit cancel rollback")
        db.session.add(project)
        db.session.flush()
        parent = Execution(project_id=project.id,
                           state=ExecutionState.RUNNING,
                           role="parent", created_by="admin")
        db.session.add(parent)
        db.session.flush()
        child = Execution(project_id=project.id,
                          state=ExecutionState.RUNNING,
                          role="unit", parent_id=parent.id,
                          unit_index=0, created_by="admin")
        db.session.add(child)
        db.session.commit()
        parent_id, child_id = parent.id, child.id

        def fail_commit(_rows):
            raise RuntimeError("simulated commit failure")

        monkeypatch.setattr(dispatch, "commit_audit_records", fail_commit)
        with pytest.raises(RuntimeError, match="simulated commit failure"):
            dispatch.request_cancel(parent_id, "admin", "stop")
        assert db.session.get(Execution, parent_id).state == ExecutionState.RUNNING
        assert db.session.get(Execution, child_id).state == ExecutionState.RUNNING
        assert AuditEvent.query.filter_by(
            event="execution.cancel_requested").count() == 0


def test_shared_report_definition_events_use_one_audit_commit(client, app, monkeypatch):
    from testorchestrator.portal import routes as portal_routes
    from tests.conftest import login

    login(client, "admin")
    original = portal_routes.commit_audit_records
    commit_sizes = []

    def spy(rows):
        commit_sizes.append(len(rows))
        return original(rows)

    monkeypatch.setattr(portal_routes, "commit_audit_records", spy)
    response = client.post(
        "/reports/definitions/save",
        data={"definition_name": "shared audit definition",
              "description": "", "scope": "shared", "config_json": "{}"},
        follow_redirects=True)
    assert response.status_code == 200
    assert commit_sizes == [2]
    with app.app_context():
        assert AuditEvent.query.filter_by(
            event="report_definition.created").count() == 1
        assert AuditEvent.query.filter_by(
            event="report_definition.published").count() == 1


def test_storage_failure_audit_observes_failed_states_in_shared_transaction(app, monkeypatch, tmp_path):
    from testorchestrator import dispatch, storage
    from testorchestrator.execution import (Artifact, Execution,
                                            ExecutionState, Project)

    with app.app_context():
        project = Project(name="Audit artifact storage")
        db.session.add(project)
        db.session.flush()
        execution = Execution(project_id=project.id,
                              state=ExecutionState.COMPLETED,
                              created_by="admin")
        db.session.add(execution)
        db.session.flush()
        artifact = Artifact(execution_id=execution.id, kind="log",
                            rel_path="logs/a.log", sha256="a" * 64,
                            size=1)
        db.session.add(artifact)
        db.session.commit()
        artifact_id = artifact.id
        commit_arguments = []

        def fake_store(_ex, _report_dir, *, commit=True):
            commit_arguments.append(commit)
            row = db.session.get(Artifact, artifact_id)
            row.storage_state = "failed"
            return {"stored": 0, "failed": 1, "skipped": 0}

        original = dispatch.record_audit
        observed = {}

        def spy(username, event, detail="", **kwargs):
            if event == "artifacts.store_failed":
                row = db.session.get(Artifact, artifact_id)
                observed["storage_state"] = row.storage_state
            return original(username, event, detail, **kwargs)

        monkeypatch.setattr(storage, "store_execution_artifacts", fake_store)
        monkeypatch.setattr(dispatch, "record_audit", spy)
        dispatch._store_durable_artifacts(execution, tmp_path)
        assert commit_arguments == [False]
        assert observed["storage_state"] == "failed"


def test_kre_rejection_audit_observes_failure_and_evidence_rows(app, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from testorchestrator import dispatch
    from testorchestrator.execution import (Artifact, Execution,
                                            ExecutionState, Project)

    with app.app_context():
        project = Project(name="Audit KRE gating")
        db.session.add(project)
        db.session.flush()
        execution = Execution(project_id=project.id,
                              state=ExecutionState.QUEUED,
                              created_by="admin")
        db.session.add(execution)
        db.session.commit()
        execution_id = execution.id

        original = dispatch.record_audit
        observed = {}

        def spy(username, event, detail="", **kwargs):
            if event == "kre.options_rejected":
                ex = db.session.get(Execution, execution_id)
                observed["state"] = ex.state
                observed["evidence_pending"] = any(
                    isinstance(row, Artifact)
                    and row.rel_path == "logs/kre-gating.log"
                    for row in db.session.new)
            return original(username, event, detail, **kwargs)

        monkeypatch.setattr(dispatch, "record_audit", spy)
        runtime = SimpleNamespace(detected_version="9.0")
        _flags, accepted = dispatch._apply_kre_option_gating(
            execution, runtime, {"kre_options": {"unsupported": "1"}}, tmp_path)
        assert accepted is False
        assert observed["state"] is ExecutionState.FAILED
        assert observed["evidence_pending"] is True
        assert Artifact.query.filter_by(
            execution_id=execution_id, rel_path="logs/kre-gating.log").count() == 1


def test_runtime_secret_associations_share_the_caller_transaction(app):
    import json

    from testorchestrator.execution import RuntimeConnection, SecretRef
    from testorchestrator.secrets_store import record_pending_association
    from testorchestrator.system.routes import _record_runtime_secret_associations

    with app.app_context():
        secret = SecretRef(name="audit-runtime-secret", kind="runtime",
                           encrypted=b"encrypted")
        db.session.add(secret)
        db.session.commit()

        runtime = RuntimeConnection(name="audit runtime", runner_id="runner-1")
        runtime.id = "runtime-1"
        runtime.credential_ref = secret.name
        runtime.license_refs = '["audit-runtime-license"]'
        _record_runtime_secret_associations(runtime)
        db.session.rollback()
        db.session.expire_all()
        secret = db.session.get(SecretRef, secret.id)
        assert json.loads(secret.scope_json or "{}").get("pending", []) == []

        record_pending_association(secret.name, runtime.id, runtime.runner_id,
                                   commit=False)
        db.session.rollback()
        db.session.expire_all()
        secret = db.session.get(SecretRef, secret.id)
        assert "runtime-1" not in (secret.scope_json or "")


def test_retention_prune_audit_observes_uncommitted_expiry_mutation(app, monkeypatch):
    from testorchestrator.models import ReportDefinition, ReportRun, ReportSchedule
    from testorchestrator.reporting import scheduled

    with app.app_context():
        definition = ReportDefinition(name="audit retention", owner_username="admin")
        db.session.add(definition)
        db.session.flush()
        schedule = ReportSchedule(definition_id=definition.id,
                                  owner_username="admin", interval_minutes=60,
                                  next_run_at=utcnow())
        db.session.add(schedule)
        db.session.flush()
        run = ReportRun(schedule_id=schedule.id, definition_id=definition.id,
                        owner_username="admin", status="complete")
        db.session.add(run)
        db.session.commit()
        run_id = run.id

        original = scheduled.record_audit
        observed = {}

        def spy(username, event, detail="", **kwargs):
            if event == "report_schedule.retention_pruned":
                row = db.session.get(ReportRun, run_id)
                observed["modified_in_transaction"] = db.session.is_modified(row)
                observed["status"] = row.status
            return original(username, event, detail, **kwargs)

        monkeypatch.setattr(scheduled, "record_audit", spy)
        pruned = scheduled._prune_schedule_runs(
            schedule, {"keep": 0, "age": 0}, None, utcnow())
        assert pruned == 1
        assert observed["status"] == "expired"
        assert observed["modified_in_transaction"] is True


def _counting_db_commit(monkeypatch):
    real_commit = db.session.commit
    calls = []

    def counted_commit():
        calls.append(1)
        return real_commit()

    monkeypatch.setattr(db.session, "commit", counted_commit)
    return calls


def test_framework_discovery_inventory_shares_one_audit_commit(
        client, app, monkeypatch, tmp_path):
    import json

    from testorchestrator.execution import (DiscoveredItem, FrameworkProject,
                                            GitBinding, Project)
    from testorchestrator.portal import routes as portal_routes
    from tests.conftest import login

    root = tmp_path / "checkout"
    (root / "tests").mkdir(parents=True)
    (root / "pytest.ini").write_text(
        "[pytest]\ntestpaths = tests\npython_files = test_*.py\n")
    (root / "tests/test_one.py").write_text("def test_one(): pass\n")
    with app.app_context():
        project = Project(name="Audit framework discovery")
        db.session.add(project)
        db.session.flush()
        binding = GitBinding(project_id=project.id, name="repo",
                             url="https://example.invalid/repo.git",
                             worktree_path=str(root), status="synced",
                             last_synced_sha="sha1")
        db.session.add(binding)
        db.session.flush()
        fp = FrameworkProject(name="pytest inventory", framework="pytest",
                              binding_id=binding.id, project_id=project.id)
        fp.test_roots_json = json.dumps(["tests"])
        db.session.add(fp)
        db.session.commit()
        fp_id = fp.id
    login(client, "admin")
    commits = _counting_db_commit(monkeypatch)
    response = client.post(f"/framework-projects/{fp_id}/discover",
                           follow_redirects=False)
    assert response.status_code == 302
    assert len(commits) == 1
    with app.app_context():
        fp = db.session.get(FrameworkProject, fp_id)
        assert fp.discovery_status == "ok"
        assert DiscoveredItem.query.filter_by(framework_project_id=fp_id).count() >= 1
        assert AuditEvent.query.filter_by(
            event="framework_project.discovered").count() == 1


def test_plan_entry_delete_is_audited_in_one_transaction(
        client, app, monkeypatch):
    from testorchestrator.tm.models import (TMPlan, TMPlanEntry, TMProject,
                                            TMTestCase)
    from tests.conftest import login

    with app.app_context():
        project = TMProject(code="ADP", name="Audit delete plan",
                            owner="admin", created_by="admin")
        db.session.add(project)
        db.session.commit()
        project_id = project.id
    login(client, "admin")
    client.post(f"/tm/projects/{project_id}/cases/new", data={
        "title": "delete me", "importance": "high",
        "execution_type": "manual", "step_action": "act",
        "step_expected": "expected"}, follow_redirects=True)
    client.post(f"/tm/projects/{project_id}/plans/new",
                data={"name": "Audit deletion"}, follow_redirects=True)
    with app.app_context():
        plan = TMPlan.query.filter_by(project_id=project_id).one()
        case = TMTestCase.query.filter_by(project_id=project_id).one()
        plan_id, case_id = plan.id, case.id
    client.post(f"/tm/projects/{project_id}/plans/{plan_id}/entries/add",
                data={"case_ids": [case_id]}, follow_redirects=True)
    with app.app_context():
        entry_id = TMPlanEntry.query.filter_by(plan_id=plan_id).one().id

    commits = _counting_db_commit(monkeypatch)
    response = client.post(
        f"/tm/projects/{project_id}/plans/{plan_id}/entries/{entry_id}/remove",
        data={"reason": "obsolete plan coverage"}, follow_redirects=False)
    assert response.status_code == 302
    assert len(commits) == 1
    with app.app_context():
        assert db.session.get(TMPlanEntry, entry_id) is None
        row = AuditEvent.query.filter_by(event="tm.plan.entry_removed").one()
        assert row.event_code == "tm.object_deleted"
        assert row.reason == "obsolete plan coverage"


def test_background_audit_export_job_shares_request_audit_commit(
        client, app, monkeypatch):
    from testorchestrator import logexport, settings as settings_mod
    from testorchestrator.logexport import LogExportJob
    from tests.conftest import login

    with app.app_context():
        settings_mod.set("logs_export_inline_max", 0)
        db.session.commit()
    login(client, "admin")
    starts = []
    monkeypatch.setattr(logexport, "start_export_job",
                        lambda job_id: starts.append(job_id))
    commits = _counting_db_commit(monkeypatch)
    response = client.get("/system/audit/export", follow_redirects=False)
    assert response.status_code == 302
    assert len(commits) == 1
    assert len(starts) == 1
    with app.app_context():
        job = LogExportJob.query.one()
        assert job.id == starts[0]
        assert job.status == "queued"
        assert AuditEvent.query.filter_by(event="logs.export").count() >= 1


def test_artifact_retry_storage_result_shares_one_audit_commit(
        client, app, monkeypatch, tmp_path):
    import hashlib
    import json

    from testorchestrator.execution import (Artifact, ArtifactStore,
                                            Execution, ExecutionState,
                                            Project)
    from tests.conftest import login

    source_root = tmp_path / "report"
    source_root.mkdir()
    payload = b"artifact bytes"
    (source_root / "logs").mkdir()
    (source_root / "logs/run.log").write_bytes(payload)
    with app.app_context():
        project = Project(name="Audit artifact retry")
        db.session.add(project)
        db.session.flush()
        execution = Execution(project_id=project.id,
                              state=ExecutionState.COMPLETED,
                              created_by="admin",
                              report_dir=str(source_root))
        db.session.add(execution)
        db.session.flush()
        artifact = Artifact(
            execution_id=execution.id, kind="log", rel_path="logs/run.log",
            sha256=hashlib.sha256(payload).hexdigest(), size=len(payload),
            storage_state="failed")
        db.session.add(artifact)
        store_root_config = tmp_path / "approved-artifacts"
        store_root_config.mkdir()
        store = ArtifactStore(
            project_id=project.id, name="local audit store", kind="local",
            config_json=json.dumps({"root": str(store_root_config)}),
            active=True)
        db.session.add(store)
        db.session.commit()
        artifact_id = artifact.id
    login(client, "admin")
    monkeypatch.setitem(app.config, "TO_ARTIFACT_ROOTS",
                        [str(tmp_path)])
    commits = _counting_db_commit(monkeypatch)
    response = client.post(f"/artifacts/{artifact_id}/retry",
                           follow_redirects=False)
    assert response.status_code == 302, response.data.decode(errors="replace")
    assert len(commits) == 1
    with app.app_context():
        artifact = db.session.get(Artifact, artifact_id)
        assert artifact.storage_state == "stored"
        assert artifact.storage_ref
        assert AuditEvent.query.filter_by(event="artifact.store_retry").count() == 1


def test_retry_api_audit_rows_share_one_mutation_commit(app, monkeypatch):
    from testorchestrator import dispatch
    from testorchestrator.execution import (Execution, ExecutionState,
                                            Project, Suite)

    with app.app_context():
        project = Project(name="Audit retry API")
        db.session.add(project)
        db.session.flush()
        suite = Suite(project_id=project.id, name="Retry audit suite")
        db.session.add(suite)
        db.session.flush()
        execution = Execution(project_id=project.id, suite_id=suite.id,
                              state=ExecutionState.COMPLETED,
                              created_by="api:audit-token")
        db.session.add(execution)
        db.session.commit()
        execution_id = execution.id

        commits = _counting_db_commit(monkeypatch)
        retried = dispatch.retry_execution(
            "api:audit-token", execution,
            extra_audit_event="api.execution.retried")
        assert len(commits) == 1
        assert retried.id != execution_id
        retry_audit = AuditEvent.query.filter_by(
            event="execution.retry_queued").one()
        api_audit = AuditEvent.query.filter_by(
            event="api.execution.retried").one()
        assert execution_id in (api_audit.detail or "")
        assert retried.id in (api_audit.detail or "")
        assert retry_audit.sequence_no is not None
        assert api_audit.sequence_no is not None


def test_generated_file_delete_failure_can_be_reported_after_audit_commit(
        app, monkeypatch):
    from types import SimpleNamespace

    from testorchestrator.tm import document_jobs
    from testorchestrator.tm.storage_svc import TMStorageError

    document = SimpleNamespace(storage_destination="local",
                               storage_path="generated/report.pdf")
    failures = []

    def failing_delete(_document, _purpose):
        raise TMStorageError("destination unavailable")

    def spy_report(operation, destination, purpose, exc):
        failures.append((operation, destination, purpose, exc))

    monkeypatch.setattr(document_jobs, "delete_object", failing_delete)
    monkeypatch.setattr(document_jobs, "record_storage_failure", spy_report)
    assert document_jobs.remove_generated_file(
        document, report_failure=False) is False
    assert failures == []
    assert isinstance(document._storage_delete_error, TMStorageError)

    assert document_jobs.remove_generated_file(
        document, report_failure=True) is False
    assert len(failures) == 1
    assert failures[0][:3] == ("generated-file-delete", "local", "document")


def test_cancel_api_audit_row_shares_one_mutation_commit(app, monkeypatch):
    from testorchestrator import dispatch
    from testorchestrator.execution import (Execution, ExecutionState,
                                            Project)

    with app.app_context():
        project = Project(name="Audit cancel API")
        db.session.add(project)
        db.session.flush()
        execution = Execution(project_id=project.id,
                              state=ExecutionState.QUEUED,
                              created_by="api:audit-token")
        db.session.add(execution)
        db.session.commit()
        execution_id = execution.id

        commits = _counting_db_commit(monkeypatch)
        assert dispatch.request_cancel(
            execution_id, "api:audit-token", "stop",
            extra_audit=("api.execution.cancelled", execution_id)) is True
        assert len(commits) == 1
        assert db.session.get(Execution, execution_id).state == \
            ExecutionState.CANCEL_REQUESTED
        assert AuditEvent.query.filter_by(
            event="execution.cancel_requested").count() == 1
        assert AuditEvent.query.filter_by(
            event="api.execution.cancelled").count() == 1
