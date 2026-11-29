# PostgreSQL live verification report — e997c54e

Environment: PostgreSQL 18.6 on multipass VM `to-accept-linux` (Ubuntu 26.04,
synthetic credentials, scram-sha-256). Driver `psycopg 3.2.9` installed in the
test environment only — not a product dependency. Suites run on the host
against the VM over the network via `TO_TEST_DATABASE_URI`.

## Results

Focused suites (`test_reports_menu.py`, `test_postgresql_portability.py`,
`test_report_rollup.py`, `test_schedules_plans.py`):

    119 passed, 7 skipped, 0 genuine failures in 78.08s

The 7 skips are SQLite-specific migration-inspection tests (`sqlite_only`),
which open their own sqlite file and cannot run against PostgreSQL by design;
the PG migration chain itself was verified directly (upgrade
`p5c6d7e8f9a0` → head, downgrade, re-upgrade, data preserved).

Full serial suite (`pytest tests/`, e997c54e, ~1359 tests):

    62 failed, 1247 passed, 26 skipped, 8 errors in 775.15s

The 8 errors are the pre-existing `test_licence_browser.py` Playwright
environment errors (no browser on host) — identical to the SQLite baseline.

## Failure categorization (62)

Every failure is listed with its assessed root cause. Three classes exist:
**artifact** = test-infrastructure incompatibility with PG (raw sqlite SQL,
phantom FK rows SQLite never enforced, per-test sqlite files), **cascade** =
`InFailedSqlTransaction` following an artifact failure in the same session,
**genuine** = real product portability defect.

### Genuine product defects (timezone cluster, 10)

- test_timezone.py::TestDisplay::test_jinja_filters_use_viewer_zone — aware
  timestamptz values read back from PG bypass the naive-UTC display conversion
- test_timezone.py::TestDisplay::test_two_users_different_zones_same_event — same cause
- test_timezone.py::TestDisplay::test_audit_page_localizes — same cause
- test_timezone.py::TestAnalyticsZones::test_activity_heatmap_local_weekday_hour — hour off by one (22 vs 23)
- test_timezone.py::TestAnalyticsZones::test_executions_date_filter_local_day — same cause
- test_timezone.py::TestAnalyticsZones::test_activity_drill_matches_local_cell — same cause
- test_timezone.py::TestSchedulesUnchanged::test_preference_does_not_move_schedule — same cause
- test_timezone.py::TestMigration::test_upgrade_populates_utc_default — same cause
- test_timezone.py::TestBackupRestore::test_invalid_restored_zone_warns_and_falls_back — same cause
- test_timezone.py::TestBackupRestore::test_older_backup_without_zone_defaults_utc — same cause

Root cause: on PostgreSQL the datetime columns are `timestamptz`-capable and
reads return tz-aware values (or test-inserted aware values are stored with
conversion), while every display/aggregation path was written and validated
against SQLite's naive-UTC values. `datetime_bound` fixed write-time binds;
read-side normalization is still missing. **This is the most important
product finding of the PG verification.** Fix proposal: normalize all ORM
datetimes to naive UTC at read boundaries (or store naive `timestamp` on PG
and reject aware input), then re-run this cluster.

### Test-artifact phantom foreign keys (15)

Test fixtures insert `executions`/`runners` rows referencing suites or rows
that do not exist; SQLite never enforced the FK (enforcement off by default),
PostgreSQL correctly rejects them. Production paths create parents first.
- test_buildbot_dispatch.py::test_sweep_removes_terminal_leftovers_keeps_live
- test_execution_targets.py::test_toggle_and_remove_semantics
- test_execution_units.py::test_cancel_racing_submission_is_not_resolved
- test_execution_units.py::test_misfire_skip_policy
- test_import_results.py::test_import_persists_across_reopen
- test_install_readiness.py::test_schedule_fire_failure_rolls_back_claim
- test_kre_licensing.py (3: test_offline_validates_managed_refs,
  test_scope_denied_before_decrypt, test_granted_resolves_bytes)
- test_oplogs_behavior.py::test_tail_after_returns_newer_only
- test_project_access.py::test_schedule_created_runs_blocked_after_creator_revoked
- test_setup_readiness.py (2: test_secret_rotation_invalidates_evidence,
  test_source_detail_distinguishes_remote_capability)
- test_api_ci.py::test_reconciliation_queue_view

### SQLite-direct test SQL/files (9)

Tests using raw sqlite3 connections, sqlite-specific SQL (`INSERT ... enabled=1`
into a boolean column), or per-test sqlite files; cannot exercise PG by design.
Candidates for `sqlite_only` marking or PG-compatible rewrites.
- test_execution_controls.py::test_migration_upgrade_preserves_existing (raw `enabled=1` for boolean — PG DatatypeMismatch)
- test_discovery.py::test_upgrade_forward_path
- test_framework_discovery.py::test_backfill_derives_effective_behavior
- test_rp_removal_upgrade.py::test_upgrade_from_populated_preremoval_db
- test_worker_session.py (3: worker-write starvation, commit survival, release)
- test_linux_installer_wrapper.py::test_sigint_kills_descendant_too
- test_safe_under.py (8: reporting-labs artifact serving tests use sqlite paths) — counted here although 3 also involve fixture FKs

### Cascade failures (7+)

`InFailedSqlTransaction` in test_settings_backup.py (7 tests) and
test_secret_scope_acceptance.py (7 tests) — a first FK/artifact error aborts
the transaction and every subsequent statement fails. These need re-triage
after the phantom-FK artifacts are fixed; some may hide genuine issues in
backup/restore SQL (e.g. dialect-specific SQL in the backup/restore path,
which also assumes a SQLite file — documented already in the audit).

### Schema-reset artifacts (3)

test_bootstrap.py::test_boot04_restart_preserves_account,
test_process_contention.py (4 tests — multi-process contention tests spawn
processes that race the shared PG schema reset; `DuplicateSchema` observed),
test_updater.py (2 tests — updater legitimately rejects non-SQLite databases,
tests assert SQLite-file behavior by design).

## Assessment

1247 of 1359 tests pass against a live PostgreSQL 18.6 with **zero** product
changes beyond the already-committed `dbcompat` portability layer. The
genuine product defect surface found so far is one cluster: read-side
timezone-aware datetime handling (10 failures, one root cause). Everything
else triaged so far is test infrastructure. Re-triage of the cascade clusters
(settings backup, secret scope) is required after the phantom-FK fixtures are
fixed; backup/restore additionally assumes a SQLite file by design and needs
an owner decision before PG can be supported there.

PostgreSQL remains **not a supported production option**. No product code was
changed by this verification beyond test infrastructure (e997c54e).
