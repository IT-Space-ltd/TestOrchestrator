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

## Connection pooling and performance settings (item 47 documentation)

Current state: the application uses Flask-SQLAlchemy defaults — SQLite with
`NullPool`-style per-thread connections plus the WAL/busy-timeout PRAGMAs in
`extensions.py`. No pool sizing is configured today. Before PostgreSQL is a
supported option, these settings need owner-reviewed values (they are not
changed yet because their correct values depend on the driver and deployment
shape, both unverified here):

- `SQLALCHEMY_POOL_SIZE` / `SQLALCHEMY_MAX_OVERFLOW` — web workers plus the
  dispatch worker each hold connections; PostgreSQL `max_connections` must
  cover `(web workers + dispatch workers) x (pool_size + overflow)` per host.
- `SQLALCHEMY_POOL_RECYCLE` — required for PostgreSQL because idle
  connections are reaped server-side (`idle_in_transaction_session_timeout`,
  NAT timeouts); SQLite does not need it. A starting value of 1800s is
  conventional but must be verified against the chosen driver's behavior.
- `SQLALCHEMY_POOL_PRE_PING` — recommended for PostgreSQL so stale
  connections are detected before use rather than surfacing as mid-request
  errors; costs one round-trip per checkout.

## Report rollup and retention (item 47 implementation notes)

Implemented in 2.8.0: `report_run_rollups` stores one derived row per
resolved logical run (keyed by chain root) with the final attempt's finished
instant, outcome, duration, framework attribution, and pre-aggregated case
counts including same-project partition units. The worker tick refreshes it
incrementally from a `(finished_at, id)` watermark; chain resolution walks
retry links in both directions so a late retry recomputes exactly one row.
Rows are derived data — execution/result tables remain authoritative and no
history is ever deleted by the rollup. Completeness invariant: because the
background tick can lag, the report read path synchronously catches the
rollup up (bounded batches) and falls back to live chain resolution when
catch-up cannot complete — a report can never silently miss executions that
finished after the watermark. Steady-state cost is one freshness probe plus
the indexed rollup read; chain-resolution cost is paid once per chain during
catch-up, never per report read.

Semantics deliberately unchanged: day bucketing still happens at query time
in the viewer's timezone, so rollup rows store instants rather than
pre-bucketed days (a UTC-pre-bucketed table cannot reproduce viewer-local
calendar days). The trend report uses the rollup only when every active
filter dimension is rollup-compatible (project/window/framework); any other
filter falls back to the live chain-resolution path. Exact-output parity is
pinned by tests including retries, partition units, framework filtering,
project scoping, and viewer-timezone bucketing.

Retention: **not implemented** — pruning execution history is destructive
and requires owner-approved policy (what to keep, per-project overrides,
export-before-prune evidence). The rollup makes future retention safe to
design because aggregated evidence survives in rollup form, but no deletion
of any kind is performed today.
