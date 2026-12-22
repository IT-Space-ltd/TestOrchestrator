"""Delta-3 final acceptance evidence and negative proofs."""

import importlib.util
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from testorchestrator.audit_catalogue import BASE_MANDATORY_REASON_CODES
from testorchestrator.audit_foundation import (AuditReasonRequired,
                                               require_valid_reason)

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE_PATH = ROOT / "docs" / "tm" / "evidence" / "delta3-scale-performance.json"


def _scale_module():
    spec = importlib.util.spec_from_file_location(
        "gx_scale_acceptance", ROOT / "scripts" / "gx_scale_acceptance.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def tm_enabled(app):
    """Enable Drumlin without leaking process-global module cache state across scratch apps."""
    from testorchestrator import modules
    with app.app_context():
        modules.invalidate_cache()
        modules.set_enabled(modules.MODULE_TM, True, "test",
                            "enable test management")
        modules.invalidate_cache()
    yield
    with app.app_context():
        modules.invalidate_cache()
        modules.set_enabled(modules.MODULE_TM, False, "test",
                            "restore test management default")
        modules.invalidate_cache()


def _wait_for_row_completion(app, model, run_id, running_state):
    """Poll one background verification without holding a session open."""
    import time
    from testorchestrator.extensions import db
    for _ in range(80):
        with app.app_context():
            row = db.session.get(model, run_id)
        state = running_state(run_id) or {}
        if row is not None and state.get("status") != "running":
            return row
        time.sleep(0.05)
    return None


def _wait_for_audit_verification(app, run_id):
    from testorchestrator.audit_integrity import running_verification
    from testorchestrator.models import AuditIntegrityRun
    return _wait_for_row_completion(
        app, AuditIntegrityRun, run_id, running_verification)


def _wait_for_operational_verification(app, run_id):
    from testorchestrator.logs import OperationalLogIntegrityRun
    from testorchestrator.op_log_integrity import (
        running_verification as running_operational_verification)
    return _wait_for_row_completion(
        app, OperationalLogIntegrityRun, run_id,
        running_operational_verification)


def _ensure_empty_operational_chain_starts():
    """Create migration-equivalent empty security-chain heads in create_all fixtures."""
    from testorchestrator import logs
    from testorchestrator.extensions import db
    from testorchestrator.logs import (CHAIN_START_EVENT_CODE,
                                       OperationalLog, OperationalLogArchive)
    for category in sorted(logs.CHAINED_CATEGORIES):
        has_start = OperationalLog.query.filter_by(
            category=category, event_code=CHAIN_START_EVENT_CODE).first()
        has_sequence_evidence = OperationalLog.query.filter(
            OperationalLog.category == category,
            OperationalLog.sequence_no.isnot(None)).first()
        has_archive = OperationalLogArchive.query.filter_by(
            category=category, status="verified").first()
        if (has_start is None and has_sequence_evidence is None
                and has_archive is None):
            sequence = logs.allocate_sequence()
            db.session.add(logs.new_chain_start_row(
                category, sequence, [], bootstrap_reason="migration-bootstrap"))


def _wait_for_browser_audit_run(app, run_ids_before):
    """Return the first newly persisted browser-triggered audit verification."""
    import time
    from testorchestrator.audit_integrity import running_verification
    from testorchestrator.extensions import db
    from testorchestrator.models import AuditIntegrityRun
    for _ in range(80):
        with app.app_context():
            new_rows = [row for row in AuditIntegrityRun.query.all()
                        if row.id not in run_ids_before]
        row = new_rows[0] if new_rows else None
        state = running_verification(row.id) if row is not None else {}
        if row is not None and state.get("status") != "running":
            return row
        time.sleep(0.05)
    return None


def _copy_texts_under(root_name):
    rows = []
    for pattern in ("*.html", "*.md"):
        for path in (ROOT / root_name).rglob(pattern):
            if ".print." in path.name:
                continue
            rows.append((path, path.read_text(encoding="utf-8")))
    return rows


def _product_copy_texts():
    rows = []
    for root_name in ("testorchestrator/templates", "Manuals-Doc",
                      "docs/validation-pack"):
        rows.extend(_copy_texts_under(root_name))
    return rows


def _certification_claim_offenders(copy_texts, certification_claim):
    offenders = []
    for path, text in copy_texts:
        for match in certification_claim.finditer(text):
            fragment = match.group(0).lower()
            if "does not claim" in fragment or "no certification" in fragment:
                continue
            offenders.append((path, match.group(0)))
    return offenders


def test_mandatory_reason_baseline_is_enumerated_and_refused_without_reason():
    """Acceptance 5/GX-AUD-03: the complete fixed mandatory-reason baseline refuses blank input."""
    expected = {
        "tm.object_deleted",
        "tm.object_status_changed",
        "tm.baseline_deleted",
        "tm.attachment_deleted",
        "result.corrected",
        "result.deleted",
        "user.role_changed",
        "user.membership_changed",
        "user.deleted",
        "user.deactivated",
        "settings.module_switched",
        "settings.changed",
        "settings.secret_changed",
        "settings.storage_changed",
        "settings.retention_changed",
        "system.retention_swept",
        "audit.configuration_changed",
        "user.pseudonymised",
        "security.admin_override",
    }
    assert set(BASE_MANDATORY_REASON_CODES) == expected
    for code in sorted(BASE_MANDATORY_REASON_CODES):
        with pytest.raises(AuditReasonRequired):
            require_valid_reason(code, "")
        with pytest.raises(AuditReasonRequired):
            require_valid_reason(code, "short")


def test_migration_maintenance_window_is_stated_before_install_and_update():
    """GX-MIG-04: administrators see the reference maintenance window before either upgrade path starts it."""
    from testorchestrator.audit_integrity import (
        AUDIT_MIGRATION_MAINTENANCE_MESSAGE,
        AUDIT_MIGRATION_MAINTENANCE_WINDOW_MINUTES,
        AUDIT_MIGRATION_REFERENCE_ROWS)
    assert AUDIT_MIGRATION_MAINTENANCE_WINDOW_MINUTES == 15
    assert AUDIT_MIGRATION_REFERENCE_ROWS == 5_000_000
    assert "15-minute window" in AUDIT_MIGRATION_MAINTENANCE_MESSAGE
    assert "5,000,000-audit-row" in AUDIT_MIGRATION_MAINTENANCE_MESSAGE
    cli_text = (ROOT / "testorchestrator" / "cli.py").read_text(encoding="utf-8")
    migration_call = cli_text.index('result = _run_toctl(["db-upgrade"], env)')
    message_call = cli_text.index("print(f\"[install] {AUDIT_MIGRATION_MAINTENANCE_MESSAGE}\")")
    assert message_call < migration_call
    update_text = (ROOT / "testorchestrator" / "__init__.py").read_text(encoding="utf-8")
    assert "click.echo(AUDIT_MIGRATION_MAINTENANCE_MESSAGE)" in update_text


@pytest.mark.parametrize("manipulation", ("update", "delete", "insert"))
def test_direct_audit_database_manipulation_reports_first_failing_sequence(
        app, manipulation):
    """Acceptance 1/GX-INT-05/07: outside-table update, delete and insert are all detected exactly."""
    from sqlalchemy import text
    from testorchestrator.audit_foundation import write_audit_record
    from testorchestrator.audit_integrity import evaluate_audit_chain
    from testorchestrator.extensions import db
    from testorchestrator.models import AuditEvent

    with app.app_context():
        first = write_audit_record(
            "admin", "system.operation", "direct manipulation baseline",
            object_type="acceptance", object_id="direct-first")
        second = write_audit_record(
            "admin", "system.operation", "direct manipulation successor",
            object_type="acceptance", object_id="direct-second")
        db.session.commit()
        if manipulation == "update":
            db.session.execute(text("DROP TRIGGER audit_audit_events_no_update"))
            db.session.execute(text(
                "UPDATE audit_events SET detail_full = 'outside tamper' "
                "WHERE id = :id"), {"id": first.id})
            expected_sequence = first.sequence_no
        elif manipulation == "delete":
            db.session.execute(text("DROP TRIGGER audit_audit_events_no_delete"))
            db.session.execute(text(
                "DELETE FROM audit_events WHERE id = :id"), {"id": first.id})
            expected_sequence = first.sequence_no
        else:
            expected_sequence = int(second.sequence_no) + 1
            db.session.execute(text("""
                INSERT INTO audit_events (
                    occurred_at, username, event, detail, detail_full,
                    sequence_no, actor_key, event_code, previous_hash,
                    record_hash, is_legacy
                ) VALUES (
                    :occurred_at, 'outside-operator', 'direct.insert',
                    'inserted outside the application', 'inserted outside the application',
                    :sequence_no, 'outside-operator', 'tm.object_changed',
                    'bogus-previous-hash', 'bogus-record-hash', :is_legacy
                )
            """), {"occurred_at": datetime.now(timezone.utc),
                   "sequence_no": expected_sequence, "is_legacy": False})
        db.session.commit()
        evaluation = evaluate_audit_chain()
        assert evaluation.status == "failed"
        assert evaluation.first_failing_sequence == expected_sequence


def test_restore_preserves_audit_history_and_automatic_verification_passes(app):
    """Acceptance 4/GX-INT-08: configuration restore leaves the chain intact and restore verification passes."""
    from testorchestrator import backup as backup_mod
    from testorchestrator.audit_foundation import write_audit_record
    from testorchestrator.audit_integrity import process_due_audit_integrity
    from testorchestrator.extensions import db
    from testorchestrator.models import AuditEvent, AuditIntegrityRun

    with app.app_context():
        original = write_audit_record(
            "admin", "system.operation", "pre-restore audit history footprint",
            object_type="acceptance", object_id="restore-history")
        db.session.commit()
        original_id = original.id
        original_hash = original.record_hash
        payload = backup_mod.decrypt_backup(
            backup_mod.create_backup(app, "backup-passphrase-123"),
            "backup-passphrase-123")
        backup_mod.apply_restore(app, payload, "replace", "admin")
        preserved = db.session.get(AuditEvent, original_id)
        assert preserved is not None
        assert preserved.record_hash == original_hash
        assert "pre-restore audit history footprint" in preserved.detail_full
        process_due_audit_integrity()
        restore_runs = AuditIntegrityRun.query.filter_by(
            trigger_source="restore").all()
        assert restore_runs
        assert any(row.status == "verified" for row in restore_runs)


def test_audit_search_scale_indexes_and_legacy_actor_fallback(client, app, tm_enabled):
    """Acceptance 11 search implementation: final covering indexes exist and pre-chain actor fallback remains searchable."""
    from sqlalchemy import inspect
    from testorchestrator.extensions import db
    from testorchestrator.models import AuditEvent, User
    from testorchestrator.tm.api_models import TMAPIToken
    from testorchestrator.tm.models import utcnow

    with app.app_context():
        expected_indexes = {
            "ix_audit_events_occurred_id",
            "ix_audit_events_actor_identity_id",
            "ix_audit_events_actor_identity_date_id",
            "ix_audit_events_event_code_id_occurred",
            "ix_audit_events_object_type_id_occurred_id",
            "ix_audit_events_project_source_outcome_id",
            "ix_audit_events_request_occurred_id",
        }
        if db.engine.dialect.name == "sqlite":
            from sqlalchemy import text
            index_rows = db.session.execute(text(
                "SELECT name, sql FROM sqlite_master "
                "WHERE type = 'index' AND tbl_name = 'audit_events'")).mappings().all()
            index_sql = {row["name"]: row["sql"] or "" for row in index_rows}
            index_names = set(index_sql)
            for name in (
                    "ix_audit_events_actor_identity_id",
                    "ix_audit_events_actor_identity_date_id"):
                normalised = re.sub(r"[\s`\"\[\]]", "", index_sql[name]).lower()
                assert "coalesce(nullif(actor_key,''),username)" in normalised
        else:
            index_names = {row["name"] for row in inspect(db.engine).get_indexes("audit_events")}
        assert expected_indexes <= index_names
        legacy = AuditEvent(
            occurred_at=datetime.now(timezone.utc), username="legacyoperator",
            event="case.update", detail="legacy operator row",
            detail_full="legacy operator row", actor_key="", event_code="")
        db.session.add(legacy)
        admin = User.query.filter_by(username="admin").one()
        secret = TMAPIToken.new_secret()
        db.session.add(TMAPIToken(
            user_id=admin.id, name="delta3-acceptance",
            token_hash=TMAPIToken.digest(secret),
            expires_at=utcnow() + timedelta(days=1)))
        db.session.commit()
        legacy_id = legacy.id
    response = client.get(
        "/tm/api/v1/audit/events?actor=legacyoperator&sort=date&direction=desc",
        headers={"Authorization": f"Bearer {secret}"})
    assert response.status_code == 200, response.get_json()
    assert legacy_id in {row["id"] for row in response.get_json()["items"]}


def test_audit_integrity_run_permission_matrix_browser_and_rest(client, app, tm_enabled):
    """Section 9: Test Managers can run audit verification; testers cannot; seal settings stay admin-only."""
    from testorchestrator.extensions import db
    from testorchestrator.models import AuditIntegrityRun, User
    from testorchestrator.tm.api_models import TMAPIToken
    from testorchestrator.tm.models import utcnow
    from testorchestrator.tm.permissions import MATRIX
    from tests.conftest import login

    assert MATRIX["audit.review"] == {"admin", "test_manager"}
    assert MATRIX["audit.exceptions.resolve"] == {"admin", "test_manager"}
    assert MATRIX["audit.export"] == {"admin", "test_manager"}
    assert MATRIX["audit.integrity.run"] == {"admin", "test_manager"}
    assert MATRIX["audit.history"] == {
        "admin", "test_manager", "test_designer", "tester", "viewer"}

    def make_token(username):
        user = User.query.filter_by(username=username).one()
        secret = TMAPIToken.new_secret()
        db.session.add(TMAPIToken(
            user_id=user.id, name=f"delta3-{username}",
            token_hash=TMAPIToken.digest(secret),
            expires_at=utcnow() + timedelta(days=1)))
        return secret

    with app.app_context():
        tester_user = User.query.filter_by(username="tester").one()
        tester_user.tm_access = True
        tester_user.tm_role = "tester"
        manager_headers = {"Authorization": f"Bearer {make_token('test_manager')}"}
        tester_headers = {"Authorization": f"Bearer {make_token('tester')}"}
        db.session.commit()
        # create_all fixtures bypass the migration-managed empty security-chain
        # heads present in production fresh/upgrade databases.
        _ensure_empty_operational_chain_starts()
        db.session.commit()

    assert client.post("/tm/api/v1/audit/integrity/verifications",
                       headers=tester_headers).status_code == 403
    started = client.post("/tm/api/v1/audit/integrity/verifications",
                          headers=manager_headers)
    assert started.status_code == 202, started.get_json()
    run_id = started.get_json()["id"]

    assert _wait_for_audit_verification(app, run_id) is not None
    fetched = client.get(f"/tm/api/v1/audit/integrity/verifications/{run_id}",
                         headers=manager_headers)
    assert fetched.status_code == 200
    assert fetched.get_json()["status"] == "verified"
    assert client.get("/tm/api/v1/audit/integrity/verifications",
                      headers=manager_headers).status_code == 200
    assert client.get(f"/tm/api/v1/audit/integrity/verifications/{run_id}",
                      headers=tester_headers).status_code == 403
    assert client.post("/tm/api/v1/audit/integrity/seals",
                       headers=manager_headers).status_code == 403
    assert client.post("/tm/api/v1/audit/integrity/config",
                       headers=manager_headers,
                       json={"external_file_path": "", "reason": "must stay admin only"}
                       ).status_code == 403

    assert client.post("/tm/api/v1/operational-log/integrity/verifications",
                       headers=tester_headers).status_code == 403
    operational_started = client.post(
        "/tm/api/v1/operational-log/integrity/verifications",
        headers=manager_headers)
    assert operational_started.status_code == 202, operational_started.get_json()
    operational_run_id = operational_started.get_json()["id"]
    assert _wait_for_operational_verification(
        app, operational_run_id) is not None
    operational_fetched = client.get(
        f"/tm/api/v1/operational-log/integrity/verifications/{operational_run_id}",
        headers=manager_headers)
    assert operational_fetched.status_code == 200
    operational_payload = operational_fetched.get_json()
    assert operational_payload["failure_message"] == ""
    assert operational_payload["status"] == "verified", operational_payload
    assert client.get("/tm/api/v1/operational-log/integrity/verifications",
                      headers=manager_headers).status_code == 200
    assert client.get(
        f"/tm/api/v1/operational-log/integrity/verifications/{operational_run_id}",
        headers=tester_headers).status_code == 403
    assert client.post("/tm/api/v1/operational-log/integrity/seals",
                       headers=manager_headers).status_code == 403
    assert client.post("/tm/api/v1/operational-log/retention",
                       headers=manager_headers,
                       json={"policies": {}, "reason": "must stay admin only"}
                       ).status_code == 403

    assert client.post("/tm/api/v1/operational-log/exports",
                       headers=tester_headers,
                       json={"format": "jsonl", "filters": {}}).status_code == 403
    assert client.post("/tm/api/v1/operational-log/exports",
                       headers=manager_headers,
                       json={"format": "pdf", "filters": {}}).status_code == 400
    assert client.post("/tm/api/v1/operational-log/exports",
                       headers=manager_headers,
                       json={"format": "jsonl",
                             "filters": {"unexpected": "x"}}).status_code == 400
    assert client.post("/tm/api/v1/operational-log/exports",
                       headers=manager_headers,
                       json={"format": "jsonl", "filters": []}).status_code == 400
    operational_export = client.post(
        "/tm/api/v1/operational-log/exports", headers=manager_headers,
        json={"format": "jsonl", "filters": {"category": "config"}})
    assert operational_export.status_code == 200, operational_export.get_json()
    assert operational_export.mimetype == "application/x-ndjson"
    assert ".jsonl" in operational_export.headers.get("Content-Disposition", "")
    for line in operational_export.get_data(as_text=True).splitlines():
        assert json.loads(line)["category"] == "config"
    openapi = client.get("/tm/api/v1/openapi.json", headers=manager_headers)
    assert openapi.status_code == 200
    openapi_paths = openapi.get_json()["paths"]
    assert "/operational-log/exports" in openapi_paths
    assert "/operational-log/exports/{job_id}" in openapi_paths
    assert "/operational-log/exports/{job_id}/download" in openapi_paths

    login(client, "test_manager")
    page = client.get("/tm/audit-reviews")
    assert page.status_code == 200
    assert b"Run verification in background" in page.data
    with app.app_context():
        run_ids_before = {row.id for row in AuditIntegrityRun.query.all()}
    assert client.post("/tm/audit-reviews/integrity/verify").status_code == 302
    browser_row = _wait_for_browser_audit_run(app, run_ids_before)
    assert browser_row is not None
    assert browser_row.created_by_key == "test_manager"

    assert b"Operational-log integrity verification" in page.data
    assert client.post(
        "/tm/audit-reviews/operational-integrity/verify").status_code == 302
    operational_export_page = client.get("/system/logs/export?format=jsonl")
    assert operational_export_page.status_code == 200
    assert operational_export_page.mimetype == "application/x-ndjson"
    assert ".jsonl" in operational_export_page.headers.get(
        "Content-Disposition", "")
    assert client.get("/system/audit").status_code == 403
    assert client.get("/system/logs").status_code == 403

    login(client, "tester")
    assert client.get("/tm/audit-reviews").status_code == 403
    assert client.post("/tm/audit-reviews/integrity/verify").status_code == 403
    assert client.post(
        "/tm/audit-reviews/operational-integrity/verify").status_code == 403
    assert client.get("/system/logs/export?format=jsonl").status_code == 403

    login(client, "admin")
    assert client.get("/system/audit").status_code == 200
    assert client.get("/system/logs").status_code == 200


def test_scale_harness_small_end_to_end(tmp_path, app):
    """Small deterministic rehearsal of the same generator used for the shipped scale artifact."""
    scale = _scale_module()
    args = SimpleNamespace(
        workdir=str(tmp_path / "work"), chain_rows=1200, search_rows=1800,
        migration_rows=1800, write_samples=3, search_samples=1)
    evidence = scale.run_scale_evidence(args)
    from testorchestrator import modules
    with app.app_context():
        assert modules.states()[modules.MODULE_TM] is False
    modules.invalidate_cache()
    performance = evidence["performance"]
    migration = evidence["migration_rehearsal"]
    assert performance["audit_write"]["samples"] == 3
    assert performance["audit_write"]["p95_ms"] > 0
    assert performance["verification"]["status"] == "verified"
    assert performance["verification"]["checked_count"] >= 1200
    assert performance["audit_search"]["row_count"] >= 1800
    assert performance["audit_search"]["slowest_seconds"] >= 0
    assert migration["generated_legacy_rows"] == 1800
    assert migration["legacy_rows_marked"] is True
    assert migration["chain_start_rows"] == 1
    assert migration["verification_status"] == "verified"
    assert migration["verification_checked_count"] >= 1


def test_shipped_scale_evidence_meets_acceptance_thresholds():
    """Acceptance 11/GX-MIG-04/GX-REV-10: committed measurements are complete and passing."""
    scale = _scale_module()
    evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    assert evidence["schema_version"] == scale.EVIDENCE_SCHEMA_VERSION
    assert evidence["result"] == "pass"
    assert evidence["findings"] == []
    assert scale.evidence_findings(evidence) == []
    assert evidence["performance"]["audit_write"]["p95_ms"] <= 50.0
    assert evidence["performance"]["verification"]["duration_seconds"] < 600.0
    assert evidence["performance"]["audit_search"]["slowest_seconds"] < 5.0
    assert evidence["migration_rehearsal"]["row_count"] >= 5_000_000


def test_delta3_out_of_scope_negative_static_proof():
    """Final negative proof: no outbound mail channel, custom-role editor or certification claim."""
    production_py = [
        path.read_text(encoding="utf-8")
        for root_name in ("testorchestrator", "migrations")
        for path in (ROOT / root_name).rglob("*.py")
        if "__pycache__" not in path.parts
    ]
    outbound_mail = re.compile(
        r"\b(?:smtplib|flask_mail|sendmail|send_email|mail\.send)\b",
        re.IGNORECASE)
    assert not any(outbound_mail.search(text) for text in production_py)

    custom_role_surface = re.compile(
        r"@[A-Za-z_]+\.route\([^\n]*(?:custom-role|permission-editor|role-editor)|"
        r"__tablename__\s*=\s*[\"']custom_roles[\"']",
        re.IGNORECASE)
    assert not any(custom_role_surface.search(text) for text in production_py)

    copy_texts = _product_copy_texts()
    certification_claim = re.compile(
        r"(?:FDA|21\s*CFR|Part\s+11|Annex\s+11|GAMP)[^.;\n]{0,80}"
        r"(?:certified|certification|compliant)|"
        r"(?:certified|certification|compliant)[^.;\n]{0,80}"
        r"(?:FDA|21\s*CFR|Part\s+11|Annex\s+11|GAMP)",
        re.IGNORECASE)
    assert _certification_claim_offenders(
        copy_texts, certification_claim) == []
