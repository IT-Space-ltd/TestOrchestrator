"""Focused mandatory-reason coverage for integration/reporting/log forms."""

import hashlib
import re
from datetime import datetime, timezone


from testorchestrator import audit_foundation as foundation
from testorchestrator import op_log_retention
from testorchestrator import secrets_store
from testorchestrator import settings as settings_mod
from testorchestrator.audit_foundation import expanded_changes
from testorchestrator.execution import ApiToken, SecretRef, WebhookEndpoint
from testorchestrator.extensions import db
from testorchestrator.logs import (OperationalLog, OperationalLogLegalHold,
                                   OperationalLogRetentionPolicy)
from testorchestrator.models import AuditEvent
from tests.conftest import login

REASON = "documented administrator change"
REASON_2 = "second documented administrator change"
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


def _token_row(app, name="ci-token", *, revoked=False):
    with app.app_context():
        row = ApiToken(
            name=name, scope="read", allowed_projects="[]",
            token_hash=hashlib.sha256(name.encode()).hexdigest(),
            created_by="admin",
            revoked_at=datetime.now(timezone.utc) if revoked else None)
        db.session.add(row)
        db.session.commit()
        return row.id


def _webhook_row(app, name="notify", *, enabled=True, secret=False):
    with app.app_context():
        row = WebhookEndpoint(
            name=name, url="https://ci.example/hook",
            events="completed,failed", enabled=enabled,
            project_scope="[]", created_by="admin")
        db.session.add(row)
        db.session.flush()
        if secret:
            ref = f"webhook-{row.id[:12]}"
            secrets_store.store_secret(
                app, ref, "webhook", "signing-secret", commit=False)
            row.secret_ref = ref
        db.session.commit()
        return row.id, row.secret_ref


def _retention_form(reason=REASON, **overrides):
    data = {
        "retention_system": "30",
        "retention_dispatch": "",
        "retention_execution": "45",
        "retention_report": "",
        "retention_worker": "",
        "retention_auth": "365",
        "retention_config": "365",
        "retention_storage": "365",
        "retention_audit-system": "365",
        "retention_audit-trail": "",
        "archive_path": "archives/oplog",
        "reason": reason,
    }
    data.update(overrides)
    return data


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


def test_admin_pages_render_reason_inputs_and_non_admin_is_denied(app, client):
    login(client, "tester")
    for path in ("/system/integrations", "/system/reporting",
                 "/system/logs/retention"):
        assert client.get(path).status_code == 403
    for path in (
            "/system/integrations/tokens",
            "/system/integrations/tokens/not-a-token/revoke",
            "/system/integrations/webhooks",
            "/system/integrations/webhooks/not-a-hook/toggle",
            "/system/integrations/webhooks/not-a-hook/delete",
            "/system/integrations/save",
            "/system/reporting/save",
            "/system/logs/retention/save",
            "/system/logs/legal-hold"):
        assert client.post(path, data={}).status_code == 403

    _token_row(app)
    _webhook_row(app)
    login(client, "admin")
    integrations = client.get("/system/integrations")
    assert integrations.status_code == 200
    assert b"CI API tokens" in integrations.data
    assert b"Webhooks" in integrations.data
    assert integrations.data.count(b'name="reason"') >= 6
    assert b'action="/system/integrations/tokens"' in integrations.data

    reporting = client.get("/system/reporting")
    assert reporting.status_code == 200
    assert b'name="reason"' in reporting.data
    assert b"Save settings" in reporting.data

    retention = client.get("/system/logs/retention")
    assert retention.status_code == 200
    assert b"Operational log retention" in retention.data
    assert retention.data.count(b'name="reason"') >= 2


def test_api_token_create_validation_reason_persistence_and_one_time_disclosure(
        app, client):
    login(client, "admin")
    assert client.get("/system/integrations").status_code == 200
    base = {"name": "ci-pipeline", "scope": "run", "expires_days": "45"}
    _post_missing_blank_short(client, "/system/integrations/tokens", base)
    with app.app_context():
        assert ApiToken.query.count() == 0

    for invalid in (
            {"name": "", "scope": "run", "reason": REASON},
            {"name": "ci", "scope": "administer", "reason": REASON}):
        response = client.post("/system/integrations/tokens", data=invalid,
                               follow_redirects=True)
        assert response.status_code == 200
        assert b"Token name and a valid scope" in response.data
    with app.app_context():
        assert ApiToken.query.count() == 0

    response = client.post("/system/integrations/tokens", data={
        **base, "reason": REASON}, follow_redirects=False)
    assert response.status_code == 200
    assert b"This is the only time this credential is shown" in response.data
    match = re.search(rb"to_[0-9a-f]{48}", response.data)
    assert match is not None
    plaintext = match.group(0).decode()
    with app.app_context():
        row = ApiToken.query.one()
        assert row.name == "ci-pipeline"
        assert row.scope == "run"
        assert row.token_hash == hashlib.sha256(plaintext.encode()).hexdigest()
        assert plaintext != row.token_hash
        assert row.expires_at is not None
        audit = AuditEvent.query.filter_by(event="api.token.created").one()
        assert audit.event_code == "user.api_token_created"
        assert audit.reason == REASON
        assert audit.object_type == "api_token"
        assert audit.object_id == row.id
        assert plaintext not in (audit.detail_full or "")
        assert plaintext not in (audit.changes_json or "")


def test_api_token_create_expiry_branches_and_audit_failure_rolls_back(
        app, client, monkeypatch):
    login(client, "admin")
    never = client.post("/system/integrations/tokens", data={
        "name": "never-token", "scope": "read", "never_expires": "1",
        "expires_days": "not-a-number", "reason": REASON})
    assert never.status_code == 200
    with app.app_context():
        row = ApiToken.query.filter_by(name="never-token").one()
        assert row.expires_at is None

    invalid_days = client.post("/system/integrations/tokens", data={
        "name": "default-token", "scope": "read",
        "expires_days": "not-a-number", "reason": REASON})
    assert invalid_days.status_code == 200
    with app.app_context():
        row = ApiToken.query.filter_by(name="default-token").one()
        assert row.expires_at is not None

    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(client, "/system/integrations/tokens", {
        "name": "rollback-token", "scope": "read", "reason": REASON})
    with app.app_context():
        assert ApiToken.query.filter_by(name="rollback-token").first() is None
        assert not any(row.event == "api.token.created" and "rollback-token" in (row.detail_full or "")
                       for row in AuditEvent.query.all())


def test_api_token_revoke_reason_idempotence_not_found_and_audit(
        app, client):
    token_id = _token_row(app)
    login(client, "admin")
    _post_missing_blank_short(
        client, f"/system/integrations/tokens/{token_id}/revoke", {})
    with app.app_context():
        assert db.session.get(ApiToken, token_id).revoked_at is None

    response = client.post(f"/system/integrations/tokens/{token_id}/revoke",
                           data={"reason": REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"revoked" in response.data
    with app.app_context():
        row = db.session.get(ApiToken, token_id)
        assert row.revoked_at is not None
        first_revoked_at = row.revoked_at
        audit = AuditEvent.query.filter_by(event="api.token.revoked").one()
        assert audit.event_code == "user.api_token_revoked"
        assert audit.reason == REASON
        assert audit.object_id == token_id

    again = client.post(f"/system/integrations/tokens/{token_id}/revoke",
                        data={"reason": REASON_2}, follow_redirects=True)
    assert again.status_code == 200
    with app.app_context():
        assert db.session.get(ApiToken, token_id).revoked_at == first_revoked_at
        assert AuditEvent.query.filter_by(event="api.token.revoked").count() == 1
    assert client.post(
        "/system/integrations/tokens/not-a-token/revoke",
        data={"reason": REASON}).status_code == 404


def test_api_token_revoke_audit_failure_restores_active_token(app, client,
                                                              monkeypatch):
    token_id = _token_row(app)
    login(client, "admin")
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(
        client, f"/system/integrations/tokens/{token_id}/revoke",
        {"reason": REASON})
    with app.app_context():
        assert db.session.get(ApiToken, token_id).revoked_at is None


def test_webhook_create_validation_reason_signing_scope_and_audit(app, client):
    login(client, "admin")
    assert client.get("/system/integrations").status_code == 200
    base = {"name": "ci-notify", "url": "https://ci.example/hook",
            "events": " Completed, FAILED ", "sign": "1"}
    _post_missing_blank_short(client, "/system/integrations/webhooks", base)
    with app.app_context():
        assert WebhookEndpoint.query.count() == 0

    for invalid in (
            {"name": "", "url": "https://ci.example/hook", "reason": REASON},
            {"name": "bad", "url": "ftp://ci.example/hook", "reason": REASON}):
        response = client.post("/system/integrations/webhooks", data=invalid,
                               follow_redirects=True)
        assert response.status_code == 200
        assert b"Webhook name and an http(s) URL are required" in response.data
    with app.app_context():
        assert WebhookEndpoint.query.count() == 0

    response = client.post("/system/integrations/webhooks", data={
        **base, "reason": REASON}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        row = WebhookEndpoint.query.filter_by(name="ci-notify").one()
        assert row.events == "completed,failed"
        assert row.enabled is True
        assert row.secret_ref.startswith("webhook-")
        secret = SecretRef.query.filter_by(name=row.secret_ref).one()
        assert secret.kind == "webhook"
        assert b"signing-secret" not in secret.encrypted
        audit = AuditEvent.query.filter_by(
            event="webhook.endpoint.created").one()
        assert audit.event_code == "settings.changed"
        assert audit.reason == REASON
        assert audit.object_type == "webhook_endpoint"
        assert audit.object_id == row.id

    unsigned = client.post("/system/integrations/webhooks", data={
        "name": "unsigned", "url": "http://ci.example/hook", "events": "",
        "reason": REASON_2}, follow_redirects=True)
    assert unsigned.status_code == 200
    with app.app_context():
        row = WebhookEndpoint.query.filter_by(name="unsigned").one()
        assert row.events == "completed,failed,canceled"
        assert row.secret_ref == ""


def test_webhook_create_audit_failure_removes_endpoint_and_secret(app, client,
                                                                  monkeypatch):
    login(client, "admin")
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(client, "/system/integrations/webhooks", {
        "name": "rollback-hook", "url": "https://ci.example/hook",
        "sign": "1", "reason": REASON})
    with app.app_context():
        assert WebhookEndpoint.query.filter_by(name="rollback-hook").first() is None
        assert SecretRef.query.filter(SecretRef.name.like("webhook-%")).count() == 0


def test_webhook_toggle_reason_not_found_both_states_and_audit(app, client):
    endpoint_id, _ = _webhook_row(app)
    login(client, "admin")
    _post_missing_blank_short(
        client, f"/system/integrations/webhooks/{endpoint_id}/toggle", {})
    with app.app_context():
        assert db.session.get(WebhookEndpoint, endpoint_id).enabled is True

    disabled = client.post(
        f"/system/integrations/webhooks/{endpoint_id}/toggle",
        data={"reason": REASON}, follow_redirects=True)
    assert disabled.status_code == 200
    with app.app_context():
        assert db.session.get(WebhookEndpoint, endpoint_id).enabled is False
        audit = AuditEvent.query.filter_by(
            event="webhook.endpoint.disabled").one()
        assert audit.event_code == "settings.changed"
        assert audit.reason == REASON
        changes = _changes_by_field(audit)
        assert changes["enabled"]["old"] is True
        assert changes["enabled"]["new"] is False

    enabled = client.post(
        f"/system/integrations/webhooks/{endpoint_id}/toggle",
        data={"reason": REASON_2}, follow_redirects=True)
    assert enabled.status_code == 200
    with app.app_context():
        assert db.session.get(WebhookEndpoint, endpoint_id).enabled is True
        assert AuditEvent.query.filter_by(
            event="webhook.endpoint.enabled").count() == 1
    assert client.post(
        "/system/integrations/webhooks/not-a-hook/toggle",
        data={"reason": REASON}).status_code == 404


def test_webhook_toggle_audit_failure_restores_prior_state(app, client,
                                                           monkeypatch):
    endpoint_id, _ = _webhook_row(app)
    login(client, "admin")
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(
        client, f"/system/integrations/webhooks/{endpoint_id}/toggle",
        {"reason": REASON})
    with app.app_context():
        assert db.session.get(WebhookEndpoint, endpoint_id).enabled is True


def test_webhook_delete_reason_secret_removal_not_found_and_audit(app, client):
    endpoint_id, secret_ref = _webhook_row(app, secret=True)
    login(client, "admin")
    _post_missing_blank_short(
        client, f"/system/integrations/webhooks/{endpoint_id}/delete", {})
    with app.app_context():
        assert db.session.get(WebhookEndpoint, endpoint_id) is not None
        assert SecretRef.query.filter_by(name=secret_ref).first() is not None

    response = client.post(
        f"/system/integrations/webhooks/{endpoint_id}/delete",
        data={"reason": REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"deleted" in response.data
    with app.app_context():
        assert db.session.get(WebhookEndpoint, endpoint_id) is None
        assert SecretRef.query.filter_by(name=secret_ref).first() is None
        audit = AuditEvent.query.filter_by(
            event="webhook.endpoint.deleted").one()
        assert audit.event_code == "settings.changed"
        assert audit.reason == REASON
        assert audit.object_id == endpoint_id
    assert client.post(
        "/system/integrations/webhooks/not-a-hook/delete",
        data={"reason": REASON}).status_code == 404

    unsigned_id, unsigned_secret = _webhook_row(app, name="unsigned-delete")
    assert unsigned_secret == ""
    unsigned = client.post(
        f"/system/integrations/webhooks/{unsigned_id}/delete",
        data={"reason": REASON_2}, follow_redirects=True)
    assert unsigned.status_code == 200
    with app.app_context():
        assert db.session.get(WebhookEndpoint, unsigned_id) is None
        assert AuditEvent.query.filter_by(
            event="webhook.endpoint.deleted").count() == 2


def test_webhook_delete_audit_failure_restores_endpoint_and_secret(app, client,
                                                                   monkeypatch):
    endpoint_id, secret_ref = _webhook_row(app, secret=True)
    login(client, "admin")
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(
        client, f"/system/integrations/webhooks/{endpoint_id}/delete",
        {"reason": REASON})
    with app.app_context():
        assert db.session.get(WebhookEndpoint, endpoint_id) is not None
        assert SecretRef.query.filter_by(name=secret_ref).first() is not None


def test_integrations_save_reason_hidden_key_validation_and_audited_persistence(
        app, client):
    login(client, "admin")
    assert client.get("/system/integrations").status_code == 200
    base = {"git_export_repo": "/srv/evidence/export.git",
            "git_export_credential_ref": "evidence-push",
            "git_export_ref": "release"}
    _post_missing_blank_short(client, "/system/integrations/save", base)
    with app.app_context():
        assert settings_mod.get("git_export_repo") == ""

    response = client.post("/system/integrations/save", data={
        **base, "buildbot_endpoint": "http://attacker.invalid",
        "reason": REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Integration settings saved" in response.data
    assert b"Coordinator settings are managed internally" in response.data
    with app.app_context():
        assert settings_mod.get("git_export_repo") == "/srv/evidence/export.git"
        assert settings_mod.get("git_export_credential_ref") == "evidence-push"
        assert settings_mod.get("git_export_ref") == "release"
        assert settings_mod.get("buildbot_endpoint") == "http://bb-stub"
        audit = AuditEvent.query.filter_by(
            event="integrations.config.saved").one()
        assert audit.event_code == "settings.changed"
        assert audit.reason == REASON
        changes = _changes_by_field(audit)
        assert changes["git_export_repo"]["new"] == "/srv/evidence/export.git"
        assert "buildbot_endpoint" not in changes


def test_integrations_save_update_validation_failure_and_audit_failure(
        app, client, monkeypatch):
    login(client, "admin")

    def bad_update(values, *, commit=True):
        raise KeyError("git_export_repo")

    original_update = settings_mod.update
    monkeypatch.setattr(settings_mod, "update", bad_update)
    invalid = client.post("/system/integrations/save", data={
        "git_export_repo": "/srv/evidence/export.git", "reason": REASON},
        follow_redirects=True)
    assert invalid.status_code == 200
    assert b"rejected" in invalid.data
    monkeypatch.setattr(settings_mod, "update", original_update)

    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(client, "/system/integrations/save", {
        "git_export_repo": "/srv/evidence/export.git", "reason": REASON})
    with app.app_context():
        assert settings_mod.get("git_export_repo") == ""


def test_reporting_save_validation_reason_persistence_and_audit(app, client):
    login(client, "admin")
    assert client.get("/system/reporting").status_code == 200
    valid = {
        "retention_artifact_days": "30",
        "retention_metadata_days": "180",
        "report_files_max_age_days": "60",
        "report_files_total_cap_bytes": "123456",
        "report_files_keep_count": "12",
    }
    _post_missing_blank_short(client, "/system/reporting/save", valid)
    with app.app_context():
        assert settings_mod.get("retention_artifact_days") == 0

    invalid_number = client.post("/system/reporting/save", data={
        **valid, "retention_artifact_days": "many", "reason": REASON},
        follow_redirects=True)
    assert invalid_number.status_code == 200
    assert b"retention_artifact_days must be a whole number" in invalid_number.data
    invalid_keep = client.post("/system/reporting/save", data={
        **valid, "report_files_keep_count": "many", "reason": REASON},
        follow_redirects=True)
    assert invalid_keep.status_code == 200
    assert b"report_files_keep_count must be a whole number" in invalid_keep.data
    with app.app_context():
        assert settings_mod.get("retention_artifact_days") == 0
        assert settings_mod.get("report_files_keep_count") == 30

    response = client.post("/system/reporting/save", data={
        **valid, "reason": REASON}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Reporting settings saved" in response.data
    with app.app_context():
        assert settings_mod.get("reportinglabs_enabled") is False
        assert settings_mod.get("retention_artifact_days") == 30
        assert settings_mod.get("retention_metadata_days") == 180
        assert settings_mod.get("report_files_max_age_days") == 60
        assert settings_mod.get("report_files_total_cap_bytes") == 123456
        assert settings_mod.get("report_files_keep_count") == 12
        audit = AuditEvent.query.filter_by(event="reporting.config.saved").one()
        assert audit.event_code == "settings.changed"
        assert audit.reason == REASON
        changes = _changes_by_field(audit)
        assert changes["reportinglabs_enabled"]["old"] is True
        assert changes["reportinglabs_enabled"]["new"] is False
        assert changes["report_files_keep_count"]["new"] == 12


def test_reporting_save_audit_failure_rolls_back_settings(app, client,
                                                          monkeypatch):
    login(client, "admin")
    _break_audit_allocation(monkeypatch)
    _post_expect_audit_failure(client, "/system/reporting/save", {
        "retention_artifact_days": "30", "retention_metadata_days": "180",
        "report_files_max_age_days": "60",
        "report_files_total_cap_bytes": "123456",
        "report_files_keep_count": "12", "reason": REASON})
    with app.app_context():
        assert settings_mod.get("retention_artifact_days") == 0
        assert settings_mod.get("report_files_keep_count") == 30


def test_operational_retention_save_reason_floor_review_archive_and_audit(
        app, client):
    login(client, "admin")
    assert client.get("/system/logs/retention").status_code == 200
    _post_missing_blank_short(
        client, "/system/logs/retention/save", _retention_form(reason=""))
    with app.app_context():
        assert OperationalLogRetentionPolicy.query.count() == 0

    below_floor = client.post("/system/logs/retention/save", data=_retention_form(
        retention_system="1"), follow_redirects=True)
    assert below_floor.status_code == 200
    assert b"cannot be below the 30-day floor" in below_floor.data
    with app.app_context():
        assert OperationalLogRetentionPolicy.query.count() == 0

    response = client.post("/system/logs/retention/save",
                           data=_retention_form(), follow_redirects=True)
    assert response.status_code == 200
    assert b"retention configuration saved and reviewed" in response.data
    with app.app_context():
        rows = {row.category: row for row in OperationalLogRetentionPolicy.query.all()}
        assert len(rows) == 10
        assert rows["system"].retention_days == 30
        assert rows["execution"].retention_days == 45
        assert rows["auth"].retention_days == 365
        assert rows["audit-trail"].retention_days is None
        assert all(row.reviewed for row in rows.values())
        assert all(row.review_reason == REASON for row in rows.values())
        assert settings_mod.get("operational_log_archive_path") == "archives/oplog"
        audit = AuditEvent.query.filter_by(
            event="settings.retention_changed").one()
        assert audit.event_code == "settings.retention_changed"
        assert audit.reason == REASON
        assert audit.object_id == "operational-log-retention"


def test_operational_retention_save_validation_exception_and_audit_failure(
        app, client, monkeypatch):
    login(client, "admin")

    def broken_save(*args, **kwargs):
        raise RuntimeError("forced service failure")

    original_save = op_log_retention.save_retention_configuration
    monkeypatch.setattr(op_log_retention, "save_retention_configuration", broken_save)
    refused = client.post("/system/logs/retention/save", data=_retention_form(),
                          follow_redirects=True)
    assert refused.status_code == 200
    assert b"forced service failure" in refused.data
    monkeypatch.setattr(op_log_retention, "save_retention_configuration", original_save)

    _break_audit_allocation(monkeypatch)
    failed = client.post("/system/logs/retention/save", data=_retention_form(),
                         follow_redirects=True)
    assert failed.status_code == 200
    assert b"audit record could not be written" in failed.data
    with app.app_context():
        assert OperationalLogRetentionPolicy.query.count() == 0
        assert settings_mod.get("operational_log_archive_path") == ""


def test_operational_legal_hold_reason_transitions_audit_and_operational_event(
        app, client):
    login(client, "admin")
    assert client.get("/system/logs/retention").status_code == 200
    _post_missing_blank_short(client, "/system/logs/legal-hold", {"enabled": "1"})
    with app.app_context():
        assert db.session.get(OperationalLogLegalHold, 1) is None

    enabled = client.post("/system/logs/legal-hold", data={
        "enabled": "1", "reason": REASON}, follow_redirects=True)
    assert enabled.status_code == 200
    assert b"Legal hold enabled" in enabled.data
    with app.app_context():
        row = db.session.get(OperationalLogLegalHold, 1)
        assert row.enabled is True
        assert row.reason == REASON
        audit = AuditEvent.query.filter_by(
            event="settings.retention_changed").one()
        assert audit.reason == REASON
        changes = _changes_by_field(audit)
        assert changes["enabled"]["old"] is False
        assert changes["enabled"]["new"] is True
        operational = OperationalLog.query.filter_by(
            event_code="operational.legal_hold_changed").one()
        assert operational.severity == "warning"

    disabled = client.post("/system/logs/legal-hold", data={
        "enabled": "0", "reason": REASON_2}, follow_redirects=True)
    assert disabled.status_code == 200
    assert b"Legal hold disabled" in disabled.data
    with app.app_context():
        row = db.session.get(OperationalLogLegalHold, 1)
        assert row.enabled is False
        assert row.reason == REASON_2
        assert AuditEvent.query.filter_by(
            event="settings.retention_changed").count() == 2
        assert OperationalLog.query.filter_by(
            event_code="operational.legal_hold_changed").count() == 2


def test_operational_legal_hold_exception_and_audit_failure_roll_back(
        app, client, monkeypatch):
    login(client, "admin")

    def broken_hold(*args, **kwargs):
        raise RuntimeError("forced legal-hold failure")

    original_hold = op_log_retention.set_legal_hold
    monkeypatch.setattr(op_log_retention, "set_legal_hold", broken_hold)
    refused = client.post("/system/logs/legal-hold", data={
        "enabled": "1", "reason": REASON}, follow_redirects=True)
    assert refused.status_code == 200
    assert b"forced legal-hold failure" in refused.data
    monkeypatch.setattr(op_log_retention, "set_legal_hold", original_hold)

    _break_audit_allocation(monkeypatch)
    failed = client.post("/system/logs/legal-hold", data={
        "enabled": "1", "reason": REASON}, follow_redirects=True)
    assert failed.status_code == 200
    assert b"audit record could not be written" in failed.data
    with app.app_context():
        assert db.session.get(OperationalLogLegalHold, 1) is None
