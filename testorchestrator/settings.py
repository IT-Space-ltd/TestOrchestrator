"""Application settings store (v1.8 §6 schema).

Key/value JSON persisted in the database — survives upgrades, restarts,
reinstalls that preserve data (BOOT04). Passwords and private-key bytes are
never stored here; ``certificate_reference``/``certificate_public_metadata``
only hold paths and public certificate fields.
"""

import json

from .extensions import db


class Setting(db.Model):
    __tablename__ = "settings"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.Text, nullable=False)


DEFAULTS = {
    # Durable setup flag: bootstrap completes only after the Admin password
    # is replaced. Never reset by upgrades/restarts/restores.
    "setup_completed": False,
    # Module registry (spec §6): exactly two switchable modules. Test
    # Orchestrator defaults on — an upgrade is visually and functionally
    # unchanged; Test Management defaults off until an administrator
    # enables it explicitly (CMP-01).
    "module_to_enabled": True,
    "module_tm_enabled": False,
    # Default workspace for users without a per-user override (WS-03):
    # "to" | "tm" | "last" (last used workspace per user).
    "default_workspace": "to",
    # TM project short-code format rules (§9) — a regular expression the
    # code must fully match; embedded in identifiers, never reused.
    "tm_project_code_pattern": "^[A-Z0-9]{2,10}$",
    # Local access (default https://localhost, HTTPS port 443 omitted in URLs).
    "local_host": "localhost",
    # External/LAN-facing address: disabled until bootstrap completes AND an
    # Admin explicitly enables it. IP literal or DNS hostname only.
    "external_enabled": False,
    "external_host": "",
    "bind_addresses": ["127.0.0.1", "::1"],
    "allowed_hosts": ["localhost", "127.0.0.1", "::1"],
    "advertised_base_url": "https://localhost",
    # Ports (v1.8 §4): public HTTPS 443, public HTTP 8080 (redirect-only),
    # private Waitress loopback 18080.
    "https_port": 443,
    "http_port": 8080,
    "http_mode": "redirect",  # redirect | disabled | development-insecure
    "internal_app_host": "127.0.0.1",
    "internal_app_port": 18080,
    # Certificate setup: "" (unset) | "local" | "imported".
    "certificate_mode": "",
    "certificate_reference": "",
    "certificate_public_metadata": {},
    # Staged-apply bookkeeping: bump on every committed network change.
    "network_config_version": 0,
    # Snapshot of the last successfully applied config for rollback.
    "previous_good_config": {},
    # Integration endpoints (handoff §5–§9, §11). Empty = not configured;
    # adapters report an actionable not-configured status, never a fake
    # success. Values are endpoints/references — secrets live in SecretRef.
    # Buildbot orchestration (docs/orchestration-replacement.md) — the
    # sole orchestrator. The REST API is bound to loopback — the adapter
    # is its only client. Seeded from TO_BUILDBOT_* env at first boot
    # (installer writes web.env); buildbot-config remains a dev path.
    "buildbot_endpoint": "",
    "buildbot_username": "to-api",
    "buildbot_credential_ref": "",
    # Master directory (master.cfg/state.sqlite/targets.json/secrets.
    # json/staging/artifacts) and the pidfile used to signal reconfig —
    # backend-managed, set by the installer/provisioner.
    "buildbot_home": "",
    "buildbot_pidfile": "",
    "buildbot_pb_port": 9989,
    "buildbot_www_port": 8010,
    # Reporting settings (Admin -> Reporting page). reporting-labs is
    # the sole enhanced backend in 2.0; native-KRE reporting always on.
    "reportinglabs_enabled": True,
    # Legacy pre-2.9 operational-log retention input. It is retained only
    # so upgrades can carry and review old values; current removal policy is
    # the per-category archive-first configuration in op_log_retention.
    "logs_retention_days": 30,
    # Operational-log archive destination and stable product-instance identity.
    # Empty archive path selects the instance-local log-archives directory;
    # administrators may point it at a mounted durable filesystem path.
    "operational_log_archive_path": "",
    "operational_log_instance_id": "",
    # Generated scheduled-report file retention (worker-tick pruning).
    # keep_count: newest files kept per schedule; max_age_days: files older
    # are pruned; total_cap_bytes: hard disk-use ceiling — reaching it stops
    # new generation with an admin warning, never deletes files for space.
    "report_files_keep_count": 30,
    "report_files_max_age_days": 90,
    "report_files_total_cap_bytes": 2147483648,
    # Evidence retention defaults (M9 §storage-7): days after an
    # execution finishes before its artifact FILES / its metadata
    # row expire. 0 = keep forever. Projects may override per-key.
    "retention_artifact_days": 0,
    "retention_metadata_days": 0,
    # CSV export (Admin -> Audit / Operational Logs). Exports never
    # silently truncate — above logs_export_max_rows the request fails
    # and the admin narrows filters. Files expire + mode 0600.
    "logs_export_inline_max": 10000,
    "logs_export_max_rows": 250000,
    "logs_export_ttl_minutes": 60,
    # Optional structured output (docs/external-logging.md) — disabled
    # until configured; env TO_LOGS_JSON_* overrides for installers.
    "logs_json_enabled": False,
    "logs_json_dir": "",
    "logs_json_max_bytes": 10485760,
    "logs_json_max_files": 5,
    "logs_json_buffer_max_events": 10000,
    "logs_stdout_enabled": False,
    # Audit-chain integrity (Delta-3): administrator-configured separate
    # append-only file destination for seal anchoring. Empty means honestly
    # unconfigured; object-lock storage is integration-dependent and not
    # implied. The remaining keys are scheduler bookkeeping, not user tuning.
    "audit_seal_external_path": "",
    "audit_last_daily_seal_date": "",
    "audit_last_scheduled_verification_date": "",
    "audit_integrity_schema_version": "",
    "audit_verify_after_restore_pending": False,
    # Clock-drift monitoring (Delta-3): empty source honestly means
    # "time not monitored". The source is an NTP host or host:port; the
    # threshold is configurable with the specified 5-second default.
    "time_monitor_source": "",
    "time_drift_threshold_seconds": 5.0,
    # Alarm centre (Delta-3): acknowledgement suppression lifetime,
    # delayed external-anchor unreachable alarm, disk-use alarm threshold
    # and the GX-REV-05 unreviewed-age input used until review coverage
    # owns its dedicated settings page.
    "alarm_acknowledgement_period_hours": 24.0,
    "alarm_external_seal_unreachable_hours": 24.0,
    "alarm_log_storage_threshold_percent": 90.0,
    "alarm_unreviewed_audit_age_days": 35.0,
    # Dedicated audit-review settings (the alarm value above is kept in
    # sync for the pre-existing combined alarm-settings surface).
    "audit_review_procedure_reference": "",
    "audit_review_alarm_age_days": 35.0,
    "audit_review_critical_filters": [
        "deletions", "role_membership", "result_corrections",
        "configuration", "module_switches", "signin_failures",
        "audit_exports", "restores", "retention", "administrator_overrides"],
    "git_export_repo": "",
    "git_export_credential_ref": "",
    "git_export_ref": "main",
    # PostgreSQL migration target metadata. The password itself is never
    # stored here; it lives in SecretRef postgresql-target. These settings
    # describe only the administrator-configured migration destination.
    "pg_target_host": "",
    "pg_target_port": 5432,
    "pg_target_database": "",
    "pg_target_username": "",
    "pg_target_sslmode": "require",
    "pg_target_sslrootcert": "",
}


def is_missing_table_error(exc) -> bool:
    """True only for an undefined-table backend error.

    PostgreSQL uses SQLSTATE 42P01; SQLite has no SQLSTATE, so match its
    stable "no such table" message. Do not treat arbitrary "does not exist"
    text as missing-table — a missing column in a partially migrated schema
    is a different defect and must not be silently hidden.
    """
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", "") or getattr(orig, "pgcode", "")
    if sqlstate == "42P01":
        return True
    msg = str(exc).lower()
    return "no such table" in msg or "undefinedtable" in msg


def get(key, default=None):
    row = db.session.get(Setting, key)
    if row is None:
        return DEFAULTS.get(key, default)
    return _decode_setting(key, row.value)


def set(key, value) -> None:  # noqa: A001 - deliberate settings API name
    row = db.session.get(Setting, key)
    if row is None:
        row = Setting(key=key)
        db.session.add(row)
    row.value = json.dumps(value)


def all_settings() -> dict:
    """All settings with schema defaults applied (read-only snapshot)."""
    merged = dict(DEFAULTS)
    for row in Setting.query.all():
        merged[row.key] = _decode_setting(row.key, row.value)
    return merged


def _decode_setting(key: str, raw: str):
    """Decode one stored settings value.

    Every value is JSON per the store contract. Exactly one exception is
    tolerated: pre-repair PostgreSQL migration builds wrote the
    ``pg_migration_operation`` marker as a bare hex token without JSON
    encoding. That row is target-only bookkeeping produced by the
    migration copy itself — accepting its raw form lets already-migrated
    installations boot and recover instead of crashing every request.
    Any other undecodable value still raises, so genuine settings
    corruption is never silently masked.
    """
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        if key == "pg_migration_operation":
            return raw
        raise


def update(values: dict, *, commit: bool = True) -> None:
    for key, value in values.items():
        if key not in DEFAULTS:
            raise KeyError(f"unknown setting: {key}")
        set(key, value)
    if commit:
        db.session.commit()


def setup_completed() -> bool:
    return bool(get("setup_completed"))


def mark_setup_complete() -> None:
    set("setup_completed", True)
    db.session.commit()
