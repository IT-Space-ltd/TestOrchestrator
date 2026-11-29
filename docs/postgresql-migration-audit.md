# PostgreSQL migration audit — application database (2.8.0 item 44)

Status: audit started. No PostgreSQL driver/dependency has been added and no
PostgreSQL server is available in this environment.

## Existing entry point

`TO_DATABASE_URI` already controls `SQLALCHEMY_DATABASE_URI`; SQLite remains
the default. This means a PostgreSQL SQLAlchemy URI can be configured, but it
is not yet a supported or verified production option.

## Static compatibility findings

Positive findings:

- Persistent application access is SQLAlchemy/Alembic-based rather than raw
  SQLite SQL in most product paths.
- No duplicate literal Alembic index names were found in the current migration
  tree; this avoids one common PostgreSQL schema-wide index-name failure.
- The SQLite PRAGMA hook in `testorchestrator/extensions.py` is type-gated to
  `sqlite3.Connection` and should not fire for PostgreSQL connections.
- No product use of `sqlite_master` was found outside tests.

Blocking/high-risk findings:

1. **JSON extraction was SQLite-oriented.** Fixed without a new dependency:
   `testorchestrator/dbcompat.py::json_text` now emits SQLite `json_extract`
   or PostgreSQL JSONB `->`/`->>` extraction according to the active
   SQLAlchemy dialect. Reporting snapshot filters and dispatch parallel-capacity
   extraction use it. Static PostgreSQL compilation is pinned in
   `tests/test_postgresql_portability.py`; live query plans/casts still require
   a real server.
2. **Lock/busy handling was SQLite-shaped.** Fixed without a new dependency:
   schedule claiming now uses `is_lock_contention_error`, which recognizes
   PostgreSQL SQLSTATEs 40001/40P01/55P03 in addition to legacy SQLite
   locked/busy text. Unrelated database errors still raise instead of being
   swallowed. Live concurrency behavior still requires PostgreSQL tests.
3. **Updater/database-path logic assumed SQLite URI shape.** Fixed without a
   new dependency: SQLAlchemy URL parsing now extracts only file-backed SQLite
   database paths. The updater rejects an external/non-SQLite application
   database with a clear unsupported-backup error instead of treating the URI
   as a filename. A correct external-database backup/restore design remains
   unresolved and must not be improvised as a file copy.
4. **Timezone behavior differs.** Partially fixed without a new dependency:
   `datetime_bound` centralizes the SQLite-naive-UTC vs PostgreSQL-aware
   `timestamptz` bind difference. It is applied to every SQL datetime-window
   bind found in the audit: report execution/audit/utilization windows,
   logical-run selection, schedule-reliability audit events, the execution
   API `since` parameter, dashboard trends, project since-filters, portal
   lease sweeping, dispatch lease reconciliation, outbox availability,
   schedule/report-schedule due scans, the live operations-log tail, and
   operational/audit log export filters. Datetime values written to the
   database are unchanged because writes are correct in both dialects.
   Python-side arithmetic normalizes naive SQLite reads as UTC via the
   existing `_aw` helpers. Residual risk: comparisons must still be verified
   on a live server, especially mixed legacy rows and timezone-aware
   indexing behavior.
5. **Log-export high-water mark assumes monotonic insertion ids.** On
   PostgreSQL, sequence allocation order and commit order can differ across
   concurrent transactions, so `id <= max_id` can exclude a row that committed
   after the snapshot point but carries a lower id. This is a completeness
   risk, not a duplication risk. The correct fix is transaction-scoped
   snapshot semantics or a database-verified ordering design; it is documented
   here rather than silently carried over, and needs live concurrency tests.
6. **Migration data copies need live verification.** The saved-report filter
   folding migration is intentionally portable text JSON, but DateTime,
   boolean defaults, constraint naming, indexes, and foreign keys still need
   execution against PostgreSQL.
7. **Installer dependency decision is unresolved.** A PostgreSQL driver is a
   new dependency and requires the same owner-approved pinned/hash/license/
   installer-size treatment as export dependencies. Current leading candidate
   for evaluation is psycopg 3 (`postgresql+psycopg`), not bundled PostgreSQL.
8. **Buildbot state is not audited yet.** Item 45 remains separate and is the
   least-known surface; application-database support must not be represented
   as full migration-wizard support.

## Required verification before claiming support

- Choose and owner-approve a pinned PostgreSQL driver.
- Run Alembic upgrade/downgrade against owner-selected PostgreSQL versions.
- Run the full pytest suite with `TO_DATABASE_URI` pointing at PostgreSQL.
- Specifically verify report filters using snapshot JSON, trigger/tag filters,
  comparison reports, timezone windows, concurrent schedule claiming, saved
  report definitions/share links/schedules, and migration downgrade behavior.
  Pay particular attention to JSONB cast cost/query planning, invalid legacy
  JSON handling, index use, timezone-aware comparisons, and updater/backup
  semantics.
- Audit and test Buildbot state migration separately before any wizard work.
