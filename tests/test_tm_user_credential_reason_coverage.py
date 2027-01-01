"""Focused mandatory-reason coverage for user and credential lifecycles."""

import json

from testorchestrator import audit_foundation as foundation
from testorchestrator import secrets_store
from testorchestrator.audit_foundation import expanded_changes, write_audit_record
from testorchestrator.execution import Project, SecretRef
from testorchestrator.extensions import db
from testorchestrator.models import AuditActorIdentity, AuditEvent, Role, User
from tests.conftest import login

REASON = "documented lifecycle change"
REASON_2 = "second documented lifecycle change"
OVERSIZED_REASON = ("lifecycle governance justification " * 28).strip()
REASON_ERROR = b"at least 10 characters"


def _post_missing_blank_short(client, path, base_data):
    for reason in (None, "   ", "short"):
        data = dict(base_data)
        if reason is None:
            data.pop("reason", None)
        else:
            data["reason"] = reason
        response = client.post(path, data=data, follow_redirects=True)
        assert response.status_code == 200
        assert REASON_ERROR in response.data


def _break_audit_allocation(monkeypatch):
    def fail_allocation():
        raise RuntimeError("forced audit sequence failure")

    monkeypatch.setattr(foundation, "allocate_sequence", fail_allocation)


def _changes_by_field(audit_row):
    return {item["field"]: item for item in expanded_changes(audit_row)}


def _post_expect_audit_failure(client, path, data):
    response = client.post(path, data=data)
    assert response.status_code == 500
    assert b"audit record could not be written" in response.data
    return response


def _user_row(app, username, *, role=Role.TESTER, active=True):
    with app.app_context():
        row = User(
            username=username,
            display_name=f"{username} display",
            role=role,
            is_active=active,
        )
        row.password_hash = "test-only-hash"
        db.session.add(row)
        db.session.commit()
        return row.id


def _project_row(app, project_id, name):
    with app.app_context():
        row = Project(id=project_id, name=name)
        db.session.add(row)
        db.session.commit()
        return row.id


def _secret_row(app, name="runtime-credential", *, kind="runtime",
                migration_pending=False):
    with app.app_context():
        secrets_store.store_secret(
            app, name, kind, "stored-secret-value",
            {"description": "lifecycle test"}, internal=True, commit=False)
        row = SecretRef.query.filter_by(name=name).one()
        row.migration_pending = migration_pending
        db.session.commit()
        return row.name


def _user_form(username="created-user", **overrides):
    data = {
        "username": username,
        "display_name": "Created User",
        "role": "tester",
        "timezone": "UTC",
        "temporary_password": "Temporary-12345",
        "reason": REASON,
    }
    data.update(overrides)
    return data


def test_admin_pages_render_reason_inputs_and_non_admin_is_denied(app, client):
    login(client, "tester")
    for path in ("/system/users", "/system/secrets"):
        assert client.get(path).status_code == 403
    for path in (
            "/system/users",
            "/system/users/1/reset",
            "/system/users/1/deactivate",
            "/system/users/1/delete",
            "/system/users/1/pseudonymise",
            "/system/users/1/access",
            "/system/secrets/example/scope",
            "/system/secrets/example/delete"):
        assert client.post(path, data={}).status_code == 403
    assert client.get("/system/users/1/access").status_code == 403

    _secret_row(app, migration_pending=True)
    login(client, "admin")
    users = client.get("/system/users")
    assert users.status_code == 200
    assert b"Create user" in users.data
    assert b"Reset password" in users.data
    assert users.data.count(b'name="reason"') >= 17

    with app.app_context():
        tester_id = User.query.filter_by(username="tester").one().id
    access = client.get(f"/system/users/{tester_id}/access")
    assert access.status_code == 200
    assert b'name="reason"' in access.data
    assert b"Save project access" in access.data

    secrets = client.get("/system/secrets")
    assert secrets.status_code == 200
    assert b"Authorization scope" in secrets.data
    assert secrets.data.count(b'name="reason"') >= 3


def test_create_user_validation_reason_assignment_and_audit_content(app, client):
    _project_row(app, "project-a", "Project A")
    login(client, "admin")
    assert client.get("/system/users").status_code == 200
    base = _user_form(project_ids=["project-a", "missing-project"])
    _post_missing_blank_short(client, "/system/users", base)
    with app.app_context():
        assert User.query.filter_by(username="created-user").first() is None

    for invalid in (
            _user_form(username="invalid-short",
                       temporary_password="short"),
            _user_form(username="invalid-zone", timezone="Nowhere/Fake"),
            _user_form(username="")):
        response = client.post("/system/users", data=invalid,
                               follow_redirects=True)
        assert response.status_code == 200
    with app.app_context():
        assert User.query.filter_by(username="invalid-short").first() is None
        assert User.query.filter_by(username="invalid-zone").first() is None

    oversized = client.post("/system/users", data=_user_form(
        username="created-oversized", reason=OVERSIZED_REASON,
        project_ids=["project-a", "missing-project"]), follow_redirects=True)
    assert oversized.status_code == 200
    assert b"first login requires a password" in oversized.data
    with app.app_context():
        row = User.query.filter_by(username="created-oversized").one()
        assert row.assigned_project_ids() == ["project-a"]
        assert row.must_change_password is True
        audit = AuditEvent.query.filter_by(event="user.created").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.event_code == "user.created"
        assert audit.reason == OVERSIZED_REASON
        assert audit.object_type == "user"
        assert audit.object_id == str(row.id)
        assert "Temporary-12345" not in (audit.detail_full or "")
        assert "Temporary-12345" not in (audit.changes_json or "")
        changes = _changes_by_field(audit)
        assert changes["username"]["new"] == "created-oversized"
        assert changes["display_name"]["new"] == "Created User"
        assert changes["role"]["new"] == "tester"
        assert changes["timezone"]["new"] == "UTC"
        assert changes["forced_signin_change"]["new"] is True
        assert changes["project_access"]["new"] == ["project-a"]

    admin_created = client.post("/system/users", data=_user_form(
        username="created-admin", role="admin", project_ids=["project-a"],
        reason=REASON_2), follow_redirects=True)
    assert admin_created.status_code == 200
    with app.app_context():
        admin_row = User.query.filter_by(username="created-admin").one()
        assert admin_row.role == Role.ADMIN
        assert admin_row.assigned_project_ids() == []

    duplicate_count = None
    with app.app_context():
        duplicate_count = User.query.count()
    duplicate = client.post("/system/users", data=_user_form(
        username="created-admin"), follow_redirects=True)
    assert duplicate.status_code == 200
    assert b"Username already exists" in duplicate.data
    with app.app_context():
        assert User.query.count() == duplicate_count


def test_create_user_audit_failure_rolls_back_account(app, client, monkeypatch):
    login(client, "admin")
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(client, "/system/users", _user_form())
    with app.app_context():
        assert User.query.filter_by(username="created-user").first() is None
        assert AuditEvent.query.filter_by(event="user.created").count() == 0


def test_reset_user_reason_validation_persistence_and_audit_content(app, client):
    login(client, "admin")
    with app.app_context():
        target = User.query.filter_by(username="tester").one()
        target_id = target.id
        original_hash = target.password_hash
        original_version = target.session_version
    base = {"temporary_password": "Reset-Temporary-12345"}
    _post_missing_blank_short(client, f"/system/users/{target_id}/reset", base)
    with app.app_context():
        target = db.session.get(User, target_id)
        assert target.password_hash == original_hash
        assert target.session_version == original_version

    invalid = client.post(f"/system/users/{target_id}/reset", data={
        "temporary_password": "short", "reason": REASON}, follow_redirects=True)
    assert invalid.status_code == 200
    with app.app_context():
        assert db.session.get(User, target_id).password_hash == original_hash

    response = client.post(f"/system/users/{target_id}/reset", data={
        "temporary_password": "Reset-Temporary-12345",
        "reason": OVERSIZED_REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"sessions were revoked" in response.data
    with app.app_context():
        target = db.session.get(User, target_id)
        assert target.password_hash != original_hash
        assert target.must_change_password is True
        assert target.session_version == original_version + 1
        audit = AuditEvent.query.filter_by(event="user.reset").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.event_code == "user.changed"
        assert audit.reason == OVERSIZED_REASON
        assert audit.object_type == "user"
        assert audit.object_id == str(target_id)
        assert "Reset-Temporary-12345" not in (audit.detail_full or "")
        assert "Reset-Temporary-12345" not in (audit.changes_json or "")
        changes = _changes_by_field(audit)
        assert changes["forced_signin_change"]["old"] is False
        assert changes["forced_signin_change"]["new"] is True
        assert changes["login_revision"]["old"] == original_version
        assert changes["login_revision"]["new"] == original_version + 1

    second = client.post(f"/system/users/{target_id}/reset", data={
        "temporary_password": "Reset-Temporary-67890",
        "reason": REASON_2}, follow_redirects=True)
    assert second.status_code == 200
    with app.app_context():
        assert db.session.get(User, target_id).session_version == \
            original_version + 2
    assert client.post("/system/users/999999/reset", data={
        "temporary_password": "Reset-Temporary-12345",
        "reason": REASON}).status_code == 404


def test_reset_user_audit_failure_rolls_back_password_and_session(app, client,
                                                                  monkeypatch):
    login(client, "admin")
    with app.app_context():
        target = User.query.filter_by(username="tester").one()
        target_id = target.id
        original_hash = target.password_hash
        original_version = target.session_version
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(client, f"/system/users/{target_id}/reset", {
        "temporary_password": "Reset-Temporary-12345", "reason": REASON})
    with app.app_context():
        target = db.session.get(User, target_id)
        assert target.password_hash == original_hash
        assert target.session_version == original_version
        assert target.must_change_password is False


def test_deactivate_user_reason_last_admin_and_audit_content(app, client):
    login(client, "admin")
    target_id = _user_row(app, "deactivate-target")
    _post_missing_blank_short(
        client, f"/system/users/{target_id}/deactivate", {})
    with app.app_context():
        assert db.session.get(User, target_id).is_active is True

    response = client.post(f"/system/users/{target_id}/deactivate", data={
        "reason": OVERSIZED_REASON}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        target = db.session.get(User, target_id)
        assert target.is_active is False
        assert target.session_version == 2
        audit = AuditEvent.query.filter_by(
            event="user.deactivated").order_by(AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.event_code == "user.deactivated"
        assert audit.reason == OVERSIZED_REASON
        assert audit.object_type == "user"
        assert audit.object_id == str(target_id)
        changes = _changes_by_field(audit)
        assert changes["is_active"]["old"] is True
        assert changes["is_active"]["new"] is False

    second_admin = _user_row(app, "second-admin", role=Role.ADMIN)
    admin_response = client.post(f"/system/users/{second_admin}/deactivate",
                                 data={"reason": REASON_2},
                                 follow_redirects=True)
    assert admin_response.status_code == 200
    with app.app_context():
        assert db.session.get(User, second_admin).is_active is False
        assert AuditEvent.query.filter_by(
            event="user.deactivated", object_id=str(second_admin)).count() == 1

    with app.app_context():
        current_admin_id = User.query.filter_by(username="admin").one().id
    protected = client.post(f"/system/users/{current_admin_id}/deactivate",
                            data={"reason": REASON}, follow_redirects=True)
    assert protected.status_code == 200
    assert b"Cannot deactivate the last active Admin" in protected.data
    with app.app_context():
        assert db.session.get(User, current_admin_id).is_active is True
    assert client.post("/system/users/999999/deactivate", data={
        "reason": REASON}).status_code == 404


def test_deactivate_user_audit_failure_restores_active_account(app, client,
                                                               monkeypatch):
    login(client, "admin")
    target_id = _user_row(app, "deactivate-rollback")
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(
        client, f"/system/users/{target_id}/deactivate", {"reason": REASON})
    with app.app_context():
        target = db.session.get(User, target_id)
        assert target.is_active is True
        assert target.session_version == 1


def test_delete_user_reason_self_hard_delete_and_audit_content(app, client):
    login(client, "admin")
    target_id = _user_row(app, "delete-target", role=Role.ADMIN)
    _post_missing_blank_short(client, f"/system/users/{target_id}/delete", {})
    with app.app_context():
        assert db.session.get(User, target_id) is not None

    with app.app_context():
        current_admin_id = User.query.filter_by(username="admin").one().id
    self_refused = client.post(f"/system/users/{current_admin_id}/delete",
                               data={"reason": REASON}, follow_redirects=True)
    assert self_refused.status_code == 200
    assert b"Cannot delete your own account" in self_refused.data
    with app.app_context():
        assert db.session.get(User, current_admin_id) is not None

    response = client.post(f"/system/users/{target_id}/delete", data={
        "reason": OVERSIZED_REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"delete-target deleted" in response.data
    with app.app_context():
        assert db.session.get(User, target_id) is None
        audit = AuditEvent.query.filter_by(event="user.deleted").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.event_code == "user.deleted"
        assert audit.reason == OVERSIZED_REASON
        assert audit.object_type == "user"
        assert audit.object_id == str(target_id)
        changes = _changes_by_field(audit)
        assert changes["user"]["old"] == "delete-target"
        assert changes["user"]["new"] == ""
    assert client.post("/system/users/999999/delete", data={
        "reason": REASON}).status_code == 404


def test_delete_user_with_audit_footprint_deactivates_and_audits(app, client):
    target_id = _user_row(app, "footprint-target")
    with app.app_context():
        target = db.session.get(User, target_id)
        write_audit_record(
            target.username, "user.created", "pre-existing footprint",
            actor_user=target, object_type="user", object_id=str(target_id))
        db.session.commit()

    login(client, "admin")
    response = client.post(f"/system/users/{target_id}/delete", data={
        "reason": REASON_2}, follow_redirects=True)
    assert response.status_code == 200
    assert b"deactivated instead of hard-deleted" in response.data
    with app.app_context():
        target = db.session.get(User, target_id)
        assert target is not None
        assert target.is_active is False
        assert target.session_version == 2
        audit = AuditEvent.query.filter_by(
            event="user.deactivated", object_id=str(target_id)).order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.event_code == "user.deactivated"
        assert audit.reason == REASON_2
        assert "retained and deactivated" in (audit.detail_full or "")
        changes = _changes_by_field(audit)
        assert changes["is_active"]["old"] is True
        assert changes["is_active"]["new"] is False


def test_delete_user_audit_failure_restores_account(app, client, monkeypatch):
    login(client, "admin")
    target_id = _user_row(app, "delete-rollback")
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(
        client, f"/system/users/{target_id}/delete", {"reason": REASON})
    with app.app_context():
        assert db.session.get(User, target_id) is not None
        assert AuditEvent.query.filter_by(event="user.deleted").count() == 0


def test_pseudonymise_user_reason_identity_rewrite_and_audit_preservation(
        app, client):
    target_id = _user_row(app, "erase-me")
    with app.app_context():
        target = db.session.get(User, target_id)
        original = write_audit_record(
            target.username, "user.created", "identity to erase",
            actor_user=target, object_type="user", object_id=str(target_id))
        db.session.commit()
        original_audit_id = original.id

    login(client, "admin")
    _post_missing_blank_short(
        client, f"/system/users/{target_id}/pseudonymise", {})
    with app.app_context():
        assert db.session.get(User, target_id).is_active is True
        identity = AuditActorIdentity.query.filter_by(
            audit_event_id=original_audit_id).one()
        assert identity.username == "erase-me"
        assert identity.pseudonymised is False

    response = client.post(f"/system/users/{target_id}/pseudonymise", data={
        "reason": OVERSIZED_REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Pseudonymised 1 audit identity snapshot" in response.data
    with app.app_context():
        target = db.session.get(User, target_id)
        assert target.is_active is False
        assert target.session_version == 2
        identity = AuditActorIdentity.query.filter_by(
            audit_event_id=original_audit_id).one()
        assert identity.username == f"erased-user-{target_id}"
        assert identity.actor_key == f"erased-user-{target_id}"
        assert identity.display_name == f"Pseudonymised user {target_id}"
        assert identity.pseudonymised is True
        original_audit = db.session.get(AuditEvent, original_audit_id)
        assert original_audit.username == "erase-me"
        assert original_audit.actor_user_id == target_id
        audit = AuditEvent.query.filter_by(
            event="user.pseudonymised").order_by(AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.event_code == "user.pseudonymised"
        assert audit.reason == OVERSIZED_REASON
        assert audit.object_type == "user"
        assert audit.object_id == str(target_id)
    assert client.post("/system/users/999999/pseudonymise", data={
        "reason": REASON}).status_code == 404


def test_pseudonymise_user_without_snapshots_and_audit_failure_rollback(
        app, client, monkeypatch):
    target_id = _user_row(app, "erase-no-rows")
    login(client, "admin")
    response = client.post(f"/system/users/{target_id}/pseudonymise", data={
        "reason": REASON_2}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Pseudonymised 0 audit identity snapshot" in response.data
    with app.app_context():
        assert db.session.get(User, target_id).is_active is False
        audit = AuditEvent.query.filter_by(
            event="user.pseudonymised", object_id=str(target_id)).one()
        assert audit.reason == REASON_2

    rollback_id = _user_row(app, "erase-rollback")
    with app.app_context():
        target = db.session.get(User, rollback_id)
        seeded = write_audit_record(
            target.username, "user.created", "identity rollback seed",
            actor_user=target, object_type="user", object_id=str(rollback_id))
        db.session.commit()
        seeded_id = seeded.id
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(
        client, f"/system/users/{rollback_id}/pseudonymise", {"reason": REASON})
    with app.app_context():
        target = db.session.get(User, rollback_id)
        assert target.is_active is True
        assert target.session_version == 1
        identity = AuditActorIdentity.query.filter_by(
            audit_event_id=seeded_id).one()
        assert identity.username == "erase-rollback"
        assert identity.pseudonymised is False


def test_save_user_access_reason_filtering_redirects_and_audit_content(
        app, client):
    _project_row(app, "project-a", "Project A")
    _project_row(app, "project-b", "Project B")
    login(client, "admin")
    with app.app_context():
        target_id = User.query.filter_by(username="tester").one().id
    assert client.get(f"/system/users/{target_id}/access").status_code == 200
    _post_missing_blank_short(client, f"/system/users/{target_id}/access", {})
    with app.app_context():
        assert db.session.get(User, target_id).assigned_project_ids() == []

    response = client.post(f"/system/users/{target_id}/access", data={
        "project_ids": ["project-b", "missing-project", "project-a"],
        "reason": OVERSIZED_REASON, "next": "users"})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/system/users")
    with app.app_context():
        target = db.session.get(User, target_id)
        assert target.assigned_project_ids() == ["project-a", "project-b"]
        audit = AuditEvent.query.filter_by(
            event="user.project_access").order_by(AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.event_code == "user.membership_changed"
        assert audit.reason == OVERSIZED_REASON
        assert audit.object_type == "user"
        assert audit.object_id == str(target_id)
        changes = _changes_by_field(audit)
        assert changes["project_access"]["old"] == []
        assert changes["project_access"]["new"] == ["project-a", "project-b"]

    narrowed = client.post(f"/system/users/{target_id}/access", data={
        "project_ids": ["project-b"], "reason": REASON_2})
    assert narrowed.status_code == 302
    assert narrowed.headers["Location"].endswith(
        f"/system/users/{target_id}/access")
    with app.app_context():
        assert db.session.get(User, target_id).assigned_project_ids() == [
            "project-b"]
        audit = AuditEvent.query.filter_by(
            event="user.project_access").order_by(AuditEvent.id.desc()).first()
        assert audit.reason == REASON_2
        changes = _changes_by_field(audit)
        assert changes["project_access"]["old"] == ["project-a", "project-b"]
        assert changes["project_access"]["new"] == ["project-b"]


def test_save_user_access_admin_noop_not_found_and_audit_failure(
        app, client, monkeypatch):
    login(client, "admin")
    with app.app_context():
        admin_id = User.query.filter_by(username="admin").one().id
        tester_id = User.query.filter_by(username="tester").one().id
    noop = client.post(f"/system/users/{admin_id}/access", data={},
                       follow_redirects=True)
    assert noop.status_code == 200
    assert b"Administrators access all projects" in noop.data
    with app.app_context():
        assert AuditEvent.query.filter_by(event="user.project_access").count() == 0
    assert client.post("/system/users/999999/access", data={
        "reason": REASON}).status_code == 404

    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(client, f"/system/users/{tester_id}/access", {
        "project_ids": ["missing-project"], "reason": REASON})
    with app.app_context():
        assert db.session.get(User, tester_id).assigned_project_ids() == []


def test_update_secret_scope_reason_validation_protections_and_audit(
        app, client):
    _secret_row(app, migration_pending=True)
    login(client, "admin")
    assert client.get("/system/secrets").status_code == 200
    path = "/system/secrets/runtime-credential/scope"
    scope = {
        "grants": [{"project_ids": ["project-a"], "runtime_ids": [],
                    "runner_ids": []}],
        "pending": [],
    }
    encoded = json.dumps(scope)
    _post_missing_blank_short(client, path, {"scope": encoded})
    with app.app_context():
        row = SecretRef.query.filter_by(name="runtime-credential").one()
        assert row.migration_pending is True
        assert json.loads(row.scope_json)["grants"] == []

    invalid_json = client.post(path, data={
        "scope": "not-json", "reason": REASON}, follow_redirects=True)
    assert invalid_json.status_code == 200
    assert b"Scope must be valid JSON" in invalid_json.data
    invalid_shape = client.post(path, data={
        "scope": json.dumps({"grants": {}, "pending": []}),
        "reason": REASON}, follow_redirects=True)
    assert invalid_shape.status_code == 200
    assert b"Scope rejected" in invalid_shape.data

    response = client.post(path, data={
        "scope": encoded, "reason": OVERSIZED_REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Authorization scope" in response.data
    with app.app_context():
        row = SecretRef.query.filter_by(name="runtime-credential").one()
        assert row.migration_pending is False
        assert json.loads(row.scope_json) == scope
        audit = AuditEvent.query.filter_by(
            event="secret.scope_updated").order_by(AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.event_code == "settings.secret_changed"
        assert audit.reason == OVERSIZED_REASON
        assert audit.object_type == "secret"
        assert audit.object_id == "runtime-credential"
        assert "stored-secret-value" not in (audit.detail_full or "")
        assert "stored-secret-value" not in (audit.changes_json or "")
        changes = _changes_by_field(audit)
        assert json.loads(changes["scope"]["old"])["grants"] == []
        assert json.loads(changes["scope"]["new"]) == scope

    empty_scope = json.dumps({"grants": [], "pending": []})
    second = client.post(path, data={
        "scope": empty_scope, "reason": REASON_2}, follow_redirects=True)
    assert second.status_code == 200
    with app.app_context():
        row = SecretRef.query.filter_by(name="runtime-credential").one()
        assert json.loads(row.scope_json)["grants"] == []

    _secret_row(app, name="buildbot-api", kind="buildbot")
    managed = client.post("/system/secrets/buildbot-api/scope", data={
        "scope": encoded, "reason": REASON}, follow_redirects=True)
    assert managed.status_code == 200
    assert b"System-managed credentials have no editable scope" in managed.data
    missing = client.post("/system/secrets/missing-credential/scope", data={
        "scope": encoded, "reason": REASON}, follow_redirects=True)
    assert missing.status_code == 200
    assert b"does not exist" in missing.data


def test_update_secret_scope_audit_failure_restores_prior_scope(app, client,
                                                                monkeypatch):
    _secret_row(app, migration_pending=True)
    login(client, "admin")
    with app.app_context():
        before = SecretRef.query.filter_by(
            name="runtime-credential").one().scope_json
    scope = json.dumps({"grants": [], "pending": [
        {"runtime_id": "runtime-1", "runner_id": "runner-1"}]})
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(
        client, "/system/secrets/runtime-credential/scope",
        {"scope": scope, "reason": REASON})
    with app.app_context():
        row = SecretRef.query.filter_by(name="runtime-credential").one()
        assert row.scope_json == before
        assert row.migration_pending is True


def test_delete_secret_reason_protections_missing_rows_and_audit(app, client):
    _secret_row(app)
    login(client, "admin")
    path = "/system/secrets/runtime-credential/delete"
    _post_missing_blank_short(client, path, {})
    with app.app_context():
        assert SecretRef.query.filter_by(
            name="runtime-credential").first() is not None

    response = client.post(path, data={"reason": OVERSIZED_REASON},
                           follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert SecretRef.query.filter_by(
            name="runtime-credential").first() is None
        audit = AuditEvent.query.filter_by(event="secret.deleted").order_by(
            AuditEvent.id.desc()).first()
        assert audit is not None
        assert audit.event_code == "settings.secret_changed"
        assert audit.reason == OVERSIZED_REASON
        assert audit.object_type == "secret"
        assert audit.object_id == "runtime-credential"
        assert "stored-secret-value" not in (audit.detail_full or "")
        assert "stored-secret-value" not in (audit.changes_json or "")
        changes = _changes_by_field(audit)
        assert changes["presence"]["old"] == "present"
        assert changes["presence"]["new"] == ""

    audit_count = None
    with app.app_context():
        audit_count = AuditEvent.query.filter_by(event="secret.deleted").count()
    missing = client.post("/system/secrets/missing-credential/delete", data={
        "reason": REASON_2}, follow_redirects=True)
    assert missing.status_code == 200
    with app.app_context():
        assert AuditEvent.query.filter_by(event="secret.deleted").count() == audit_count

    _secret_row(app, name="buildbot-api", kind="buildbot")
    managed = client.post("/system/secrets/buildbot-api/delete", data={
        "reason": REASON}, follow_redirects=True)
    assert managed.status_code == 200
    assert b"System-managed credentials cannot be deleted" in managed.data
    with app.app_context():
        assert SecretRef.query.filter_by(name="buildbot-api").first() is not None


def test_delete_secret_audit_failure_restores_encrypted_row(app, client,
                                                            monkeypatch):
    _secret_row(app)
    login(client, "admin")
    with app.app_context():
        before = SecretRef.query.filter_by(name="runtime-credential").one()
        encrypted_before = bytes(before.encrypted)
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(
        client, "/system/secrets/runtime-credential/delete", {"reason": REASON})
    with app.app_context():
        row = SecretRef.query.filter_by(name="runtime-credential").one()
        assert bytes(row.encrypted) == encrypted_before
