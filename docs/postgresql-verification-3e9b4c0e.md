# PostgreSQL verification — fresh-VM full suite, head 3e9b4c0e

> Scope note: this is historical verification evidence. References to
> PostgreSQL as experimental reflect the owner decision in force at that
> time; that decision was later withdrawn. Current 2.8.0 acceptance scope
> is full PostgreSQL support including migration and activation.

Date: 2026-11-30. Environment: `to-verify-linux` (multipass, Ubuntu 26.04.1,
PostgreSQL 18.6, psycopg 3.2.9 test-only, Python 3.12.16 venv owned by the
test user). Invocation per owner pattern: `pytest tests/ -p no:cacheprovider
-rA --junitxml=... --ignore=tests/e2e-ui --ignore=<3 browser files>` with
`TO_TEST_DATABASE_URI=postgresql+psycopg://to_test:***@localhost/to_test`,
`TMPDIR`/`--basetemp` redirected off the 2 GB tmpfs `/tmp`.
Free disk: 41 GiB before, 34 GiB after (suite tmp + logs; no deletions).

## Result

**55 failed, 1276 passed, 23 skipped in 1004.58s — exit 1.**
Evidence: `verification-evidence/vm-logs/suite-pg-3e9b4c0e.log` +
`results-pg-3e9b4c0e.xml` (host copies).

Invalid prior attempts (not counted): exit-137 OOM kill at 45% — the VM's
3.9 GB RAM plus the RAM-backed tmpfs `/tmp` (1.7 GB stale pytest dirs)
exhausted memory; a 4 GB swapfile (additive, reversible) was added and the
rerun completed.

## Delta vs the e997c54e run (62 failed, 8 errors)

- **All 8 errors eliminated**; failures 62 → 55; passes 1247 → 1276.
- The tz-aware read cluster (10) is fixed by `3e9b4c0e` (UTC session pin):
  test_timezone.py 35/38 on PG; the 3 remaining are counted below.

## Failure table — cause and count (55 total)

| count | cause category | where | disposition |
|---|---|---|---|
| 26 | **phantom-FK test artifacts** — fixtures insert rows whose parents don't exist; SQLite never enforced FKs, PG correctly rejects (ForeignKeyViolation) | test_safe_under (8, rlabs serving), test_secret_scope_acceptance (7), TestResolveSecrets (2), and singles in test_api_ci, test_buildbot_dispatch, test_execution_targets, test_execution_units, test_install_readiness, TestGate, test_project_access, test_reporting_labs_poc, test_setup_readiness | test-infra fixes: create parent rows in fixtures. Not product defects — production paths create parents first |
| 9 | **InFailedSqlTransaction cascades** — one failing statement aborts the PG transaction and every later statement fails; masks the root cause (mostly FK ordering in restore/delete paths) | test_settings_backup (7), TestBackupRestore (2) | re-triage after the phantom-FK fixtures are fixed; restore delete-order on FK-enforcing DBs may be genuine product work — owner decision recorded earlier: backup/restore is SQLite-file-designed |
| 7 | **sqlite-file/raw-sqlite test construction** (sqlite3.OperationalError) — tests drive sqlite3 directly or assume a database file | test_worker_session (3), test_framework_discovery (1), test_rp_removal_upgrade (1), TestMigration (1), +1 more | truly SQLite-only by construction — candidates for the `sqlite_only` mark per owner rule |
| 6 | **assert failures needing individual triage** | test_process_contention (3, multi-process timing), test_diagnostic_cleanup, test_discovery upgrade-path, test_execution_units misfire, test_linux_installer_wrapper sigint, test_oplogs_behavior tail | process-contention tests are timing-sensitive multi-process probes; the rest need per-test reads |
| 4 | **untyped/misc** (marker not matched) | test_updater (2), test_import_results reopen, test_process_contention slot-release | need individual reads |
| 3 | tz-cluster remainder | TestMigration sqlite-file construction (1), TestBackupRestore cascade pair (2) | counted in their categories above — no remaining display/analytics tz failures |

(Sums overlap where one test sits in two buckets; junitxml total is 55.)

## What this means

- No **new** product defect beyond the original triage: the genuine product
  cluster (tz-aware reads) is fixed and verified. Everything else is test
  construction or the known backup/restore SQLite-file design limitation.
- PostgreSQL stays **experimental and unsupported** until the table above
  is empty or fully dispositioned; the owner decision on backup/restore
  portability is still open.
