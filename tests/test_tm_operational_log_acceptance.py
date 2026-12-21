"""Final GX operational-log acceptance closeout regression tests."""

import hashlib
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from testorchestrator import logs, modules
from testorchestrator.extensions import db
from testorchestrator.logs import (CHAIN_START_EVENT_CODE, OperationalLog,
                                   OperationalLogArchive, ZERO_HASH)
from testorchestrator.models import User
from testorchestrator.op_log_retention import (confirm_retention_review,
                                               run_retention_once,
                                               save_retention_configuration,
                                               set_legal_hold)
from testorchestrator.tm.api_models import TMAPIToken
from testorchestrator.tm.models import utcnow


@pytest.fixture(autouse=True)
def _tm_on(app):
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, True, "test")
        modules.invalidate_cache()
        logs._emits_since_prune = 0
    yield
    with app.app_context():
        modules.set_enabled(modules.MODULE_TM, False, "teardown")
        modules.invalidate_cache()
        logs._emits_since_prune = 0


def _api_token(username="admin"):
    user = User.query.filter_by(username=username).one()
    secret = TMAPIToken.new_secret()
    db.session.add(TMAPIToken(
        user_id=user.id, name="operational-log-acceptance-test",
        token_hash=TMAPIToken.digest(secret),
        expires_at=utcnow() + timedelta(days=1)))
    db.session.commit()
    return {"Authorization": f"Bearer {secret}"}


def _migration_module():
    migration_path = (Path(__file__).resolve().parent.parent /
                      "migrations/versions/d14e5f6a7b82_gx_operational_log.py")
    spec = importlib.util.spec_from_file_location(
        "gx_operational_log_migration_acceptance", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def _complete_empty_security_chain_starts():
    added = 0
    for category in sorted(logs.CHAINED_CATEGORIES):
        has_start = OperationalLog.query.filter_by(
            category=category, event_code=CHAIN_START_EVENT_CODE).first()
        has_sequence_evidence = OperationalLog.query.filter(
            OperationalLog.category == category,
            OperationalLog.sequence_no.isnot(None)).first()
        has_archive = OperationalLogArchive.query.filter_by(
            category=category, status="verified").first()
        if has_start is not None or has_sequence_evidence is not None or has_archive is not None:
            continue
        legacy_rows = (OperationalLog.query
                       .filter(OperationalLog.category == category,
                               OperationalLog.sequence_no.is_(None),
                               OperationalLog.record_hash == "")
                       .order_by(OperationalLog.id.asc()).all())
        sequence = logs.allocate_sequence()
        db.session.add(logs.new_chain_start_row(
            category, sequence, legacy_rows,
            bootstrap_reason="migration-bootstrap"))
        added += 1
    db.session.commit()
    return added


def test_fresh_and_upgrade_retention_seed_contract(app):
    migration = _migration_module()
    with app.app_context():
        migration._seed_retention_policies(
            db.session.connection(), upgrade_existing=False, legacy_days=30)
        db.session.commit()
        rows = {row.category: row for row in logs.OperationalLogRetentionPolicy.query}
        assert rows["audit-trail"].retention_days is None
        assert rows["audit-trail"].floor_days == 0
        for category in logs.CATEGORIES:
            assert rows[category].retention_days == 365
            assert rows[category].reviewed is True
            assert rows[category].floor_days == (
                365 if category in logs.CHAINED_CATEGORIES else 30)

        logs.OperationalLogRetentionPolicy.query.delete()
        db.session.commit()
        migration._seed_retention_policies(
            db.session.connection(), upgrade_existing=True, legacy_days=30)
        db.session.commit()
        rows = {row.category: row for row in logs.OperationalLogRetentionPolicy.query}
        assert rows["system"].retention_days == 30
        assert rows["system"].reviewed is False
        assert rows["auth"].retention_days == 30
        assert rows["auth"].floor_days == 365
        assert rows["audit-trail"].retention_days is None

        admin = User.query.filter_by(username="admin").one()
        confirm_retention_review(
            actor_key="admin", actor_user=admin,
            reason="acceptance upgrade retention review")
        db.session.commit()
        rows = {row.category: row for row in logs.OperationalLogRetentionPolicy.query}
        assert rows["system"].retention_days == 30
        assert rows["auth"].retention_days == 365
        assert all(row.reviewed for row in rows.values())


def test_open_archive_legal_hold_and_chain_continuation_acceptance(app, tmp_path, monkeypatch):
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        old_instant = datetime.now(timezone.utc) - timedelta(days=60)
        legacy = OperationalLog(
            occurred_at=old_instant, component="system", category="system",
            severity="critical", source="portal",
            message="legacy pre-chain acceptance row", details="")
        db.session.add(legacy)
        db.session.flush()
        with monkeypatch.context() as time_patch:
            time_patch.setattr(logs, "_now", lambda: old_instant)
            first = logs.emit("system", "first expired critical acceptance row",
                              severity="critical", category="system")
            second = logs.emit("system", "second expired critical acceptance row",
                               severity="critical", category="system")
        chain_start = OperationalLog.query.filter_by(
            category="system", event_code=CHAIN_START_EVENT_CODE).one()

        save_retention_configuration(
            {"system": 30}, str(tmp_path / "archive"), actor_key="admin",
            actor_user=admin, reason="acceptance archive retention")
        db.session.commit()
        set_legal_hold(True, actor_key="admin", actor_user=admin,
                       reason="acceptance preservation hold")
        db.session.commit()
        held = run_retention_once(trigger="acceptance-hold")
        assert held["legal_hold"] is True
        assert held["removed_rows"] == 0
        assert db.session.get(OperationalLog, first.id) is not None

        set_legal_hold(False, actor_key="admin", actor_user=admin,
                       reason="acceptance preservation release")
        db.session.commit()
        summary = run_retention_once(trigger="acceptance")
        assert summary["errors"] == []
        assert summary["removed_rows"] == 4
        archive = OperationalLogArchive.query.filter_by(
            category="system", status="verified").one()
        assert archive.first_sequence == chain_start.sequence_no
        assert archive.last_sequence == second.sequence_no
        assert archive.row_count == 4
        assert {int(value) for value in archive.row_ids_csv.split(",")} == {
            legacy.id, chain_start.id, first.id, second.id}

        data_path = Path(archive.data_path)
        manifest_path = Path(archive.manifest_path)
        data_lines = data_path.read_text(encoding="utf-8").splitlines()
        payloads = [json.loads(line) for line in data_lines]
        assert payloads[0]["archive_format"] == logs.ARCHIVE_FORMAT
        assert payloads[0]["event_id"] == f"op-legacy-{legacy.id}"
        assert payloads[0]["sequence_no"] is None
        assert payloads[0]["message"] == "legacy pre-chain acceptance row"
        assert payloads[-1]["event_id"] == f"op-{second.sequence_no}"
        assert payloads[-1]["sequence_no"] == second.sequence_no
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["format_version"] == logs.ARCHIVE_FORMAT
        assert manifest["row_count"] == 4
        assert manifest["row_ids_csv"] == archive.row_ids_csv
        assert manifest["data_sha256"] == hashlib.sha256(
            data_path.read_bytes()).hexdigest()
        assert len(manifest["row_sha256"]) == 4
        assert manifest["last_chain_hash"] == second.record_hash
        assert Path(str(data_path) + ".sha256").read_text(
            encoding="ascii").startswith(manifest["data_sha256"])
        assert Path(str(manifest_path) + ".sha256").read_text(
            encoding="ascii").startswith(archive.manifest_sha256)

        continuation = logs.emit("system", "post-archive critical acceptance row",
                                 severity="critical", category="system")
        assert continuation.previous_hash == archive.last_chain_hash
        _complete_empty_security_chain_starts()
        evaluation = logs.evaluate_operational_chain()
        assert evaluation.status == "verified", evaluation


def test_sequence_carrying_external_output_store_and_forward_acceptance(app, tmp_path, monkeypatch):
    from testorchestrator import log_output
    from testorchestrator import settings as settings_mod

    output_dir = tmp_path / "nested"
    monkeypatch.setenv("TO_LOGS_JSON_DIR", str(output_dir))
    real_write_file = log_output._write_file

    def failing_write_file(line, cfg):
        raise OSError("simulated structured-output outage")

    monkeypatch.setattr(log_output, "_write_file", failing_write_file)
    log_output.reset_config_cache()
    log_output.reset_stats()
    try:
        with app.app_context():
            settings_mod.set("logs_json_enabled", True)
            db.session.commit()
            log_output.reset_config_cache()
            row = logs.emit("auth", "acceptance structured output row",
                            category="auth")
            state = log_output.status()
            assert state["dropped"] == 0
            assert state["buffered"] == 2
            assert state["persistent_last_error"]

            monkeypatch.setattr(log_output, "_write_file", real_write_file)
            retried = log_output.flush_buffer()
            assert retried["forwarded"] == 2
            assert log_output.status()["buffered"] == 0
            assert log_output.status()["last_success_at"] is not None
            lines = (output_dir / "events.jsonl").read_text(
                encoding="utf-8").splitlines()
            events = [json.loads(line) for line in lines]
            assert [event["event_name"] for event in events] == [
                CHAIN_START_EVENT_CODE, "operational.auth_event"]
            assert events[0]["sequence_no"] == row.sequence_no - 1
            assert events[1]["sequence_no"] == row.sequence_no
            assert events[1]["event_id"] == f"op-{row.sequence_no}"
            assert events[1]["sequence_no"] == row.sequence_no
            assert all(event["schema_version"] == "to.log.event/1.0"
                       for event in events)
            settings_mod.set("logs_json_enabled", False)
            db.session.commit()
    finally:
        log_output.reset_config_cache()
        log_output.reset_stats()


def test_rest_method_parity_and_openapi_completeness_acceptance(client, app, tmp_path):
    with app.app_context():
        admin_headers = _api_token("admin")
        non_admin_headers = _api_token("test_manager")
        visible = logs.emit("config", "acceptance REST visible entry",
                            category="config", correlation_id="acceptance-rest")

    assert client.get("/tm/api/v1/operational-log/events",
                      headers=non_admin_headers).status_code == 403
    events = client.get(
        "/tm/api/v1/operational-log/events?event_code=operational.config_event",
        headers=admin_headers)
    assert events.status_code == 200
    event = next(item for item in events.get_json()["items"]
                 if item["sequence_no"] == visible.sequence_no)
    assert event["event_id"] == f"op-{visible.sequence_no}"
    assert event["outcome"] == "success"
    assert event["correlation_id"] == "acceptance-rest"
    assert event["instance_id"]
    assert event["record_hash"]
    retention = client.get("/tm/api/v1/operational-log/retention",
                           headers=admin_headers)
    assert retention.status_code == 200
    policies = retention.get_json()["policies"]
    assert policies["system"]["retention_days"] == 365
    assert policies["auth"]["floor_days"] == 365
    assert policies["audit-trail"]["retention_days"] is None

    saved = client.put(
        "/tm/api/v1/operational-log/retention", headers=admin_headers,
        json={"policies": {"system": 30, "audit-trail": 400,
                           "auth": 400, "config": 400, "storage": 400,
                           "audit-system": 400},
              "archive_path": str(tmp_path / "archive"),
              "reason": "acceptance REST retention"})
    assert saved.status_code == 200, saved.get_json()
    assert saved.get_json()["policies"]["auth"]["floor_days"] == 400
    saved_post = client.post(
        "/tm/api/v1/operational-log/retention", headers=admin_headers,
        json={"policies": {"system": 30, "audit-trail": 400,
                           "auth": 400, "config": 400, "storage": 400,
                           "audit-system": 400},
              "archive_path": str(tmp_path / "archive"),
              "reason": "acceptance REST retention POST alias"})
    assert saved_post.status_code == 200, saved_post.get_json()
    assert saved_post.get_json()["policies"]["auth"]["retention_days"] == 400
    reviewed = client.post(
        "/tm/api/v1/operational-log/retention/review", headers=admin_headers,
        json={"reason": "acceptance REST review"})
    assert reviewed.status_code == 200
    assert reviewed.get_json()["review_pending"] is False

    initial_hold = client.get("/tm/api/v1/operational-log/legal-hold",
                              headers=admin_headers)
    assert initial_hold.status_code == 200
    assert initial_hold.get_json()["enabled"] is False
    enabled = client.put(
        "/tm/api/v1/operational-log/legal-hold", headers=admin_headers,
        json={"enabled": True, "reason": "acceptance REST legal hold"})
    assert enabled.status_code == 200
    assert enabled.get_json()["enabled"] is True
    disabled = client.post(
        "/tm/api/v1/operational-log/legal-hold", headers=admin_headers,
        json={"enabled": False, "reason": "acceptance REST hold release"})
    assert disabled.status_code == 200
    assert disabled.get_json()["enabled"] is False

    run = client.post("/tm/api/v1/operational-log/retention/run",
                      headers=admin_headers, json={})
    assert run.status_code == 200
    assert {"legal_hold", "removed_rows", "errors"} <= set(run.get_json())
    assert client.get("/tm/api/v1/operational-log/archives",
                      headers=admin_headers).status_code == 200
    output = client.get("/tm/api/v1/operational-log/external-output",
                        headers=admin_headers)
    assert output.status_code == 200
    assert {"buffered", "last_success_at", "persistent_last_error"} <= set(
        output.get_json())

    openapi = client.get("/tm/api/v1/openapi.json", headers=admin_headers)
    assert openapi.status_code == 200
    document = openapi.get_json()
    expected_methods = {
        "/operational-log/events": {"get"},
        "/operational-log/integrity": {"get"},
        "/operational-log/integrity/seals": {"get", "post"},
        "/operational-log/integrity/verifications": {"get", "post"},
        "/operational-log/integrity/verifications/{run_id}": {"get"},
        "/operational-log/retention": {"get", "post", "put"},
        "/operational-log/retention/review": {"post"},
        "/operational-log/retention/run": {"post"},
        "/operational-log/legal-hold": {"get", "post", "put"},
        "/operational-log/archives": {"get"},
        "/operational-log/external-output": {"get"},
    }
    for path, methods in expected_methods.items():
        assert path in document["paths"], path
        assert methods <= {method.lower() for method in document["paths"][path]}
    retention_post = document["paths"]["/operational-log/retention"]["post"]
    retention_schema = retention_post["requestBody"]["content"]["application/json"]["schema"]
    assert retention_schema["$ref"] == "#/components/schemas/OperationalLogRetentionConfig"
    hold_put = document["paths"]["/operational-log/legal-hold"]["put"]
    hold_schema = hold_put["requestBody"]["content"]["application/json"]["schema"]
    assert hold_schema["$ref"] == "#/components/schemas/OperationalLogLegalHoldConfig"
    for schema in ("OperationalLogEvent", "OperationalLogArchive",
                   "OperationalLogRetentionStatus", "OperationalLogSeal",
                   "OperationalLogIntegrityRun", "OperationalLogIntegrity"):
        assert schema in document["components"]["schemas"]


def test_shared_event_catalogue_and_unknown_code_refusal_acceptance(app):
    from testorchestrator.audit_catalogue import (
        OPERATIONAL_EVENT_CATALOGUE, OPERATIONAL_EVENT_SEVERITY_GUIDANCE)

    assert set(OPERATIONAL_EVENT_CATALOGUE) == set(
        OPERATIONAL_EVENT_SEVERITY_GUIDANCE)
    assert OPERATIONAL_EVENT_CATALOGUE[CHAIN_START_EVENT_CODE]
    assert OPERATIONAL_EVENT_SEVERITY_GUIDANCE[CHAIN_START_EVENT_CODE] == "info"
    assert OPERATIONAL_EVENT_SEVERITY_GUIDANCE["operational.retention_failed"] == "critical"
    with app.app_context():
        with pytest.raises(ValueError, match="unknown operational event"):
            logs.emit("system", "bad catalogue event",
                      event_code="operational.invented_by_caller")


def test_final_chain_documentation_and_retention_copy_are_honest():
    root = Path(__file__).resolve().parent.parent
    external = (root / "docs/external-logging.md").read_text(encoding="utf-8")
    admin = (root / "Manuals-Doc/Admin-Manual.md").read_text(encoding="utf-8")
    user = (root / "Manuals-Doc/User-Manual.md").read_text(encoding="utf-8")
    rest_api = (root / "docs/tm/TM_REST_API.md").read_text(encoding="utf-8")
    project_template = (root / "testorchestrator/templates/portal/project_detail.html").read_text(
        encoding="utf-8")

    def compact(text):
        return " ".join(text.split())

    external_compact = compact(external)
    admin_compact = compact(admin)
    rest_compact = compact(rest_api)
    for text in (external_compact, admin_compact, rest_compact):
        assert "operational.chain_started" in text
        assert "ordinary zero-linked row" in text
        assert "legacy-range hash" in text
        assert "external anchoring not configured" in text
    for text in (external_compact, admin_compact, rest_compact):
        assert "complete destruction of an ordinary-category chain" in text
    assert "op-<sequence>" in rest_compact
    assert "logs_max_rows" not in admin
    assert "web, dispatch, buildbot" not in admin
    assert "archive-first" in admin
    user_compact = compact(user)
    assert "hash-chained" in user_compact or "hash chain" in user_compact
    assert "logs_days" not in project_template
    assert "administrator-managed per-category archive-first retention" in project_template
