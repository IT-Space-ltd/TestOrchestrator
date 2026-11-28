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

1. **JSON extraction is SQLite-oriented.** `func.json_extract` is used in
   `testorchestrator/reporting/queries.py` and `testorchestrator/dispatch.py`
   against text snapshot columns. PostgreSQL JSON extraction/type semantics
   differ and need a dialect-aware implementation or explicit JSON/JSONB
   migration design.
2. **Lock/busy handling is SQLite-shaped.** Schedule claiming catches
   `OperationalError` and inspects strings containing `locked`/`busy`.
   PostgreSQL concurrency failures use different error classes/SQLSTATEs.
   Atomic `UPDATE ... WHERE` claiming is portable, but retry/error handling
   needs dialect-aware tests.
3. **Updater/database-path logic assumes SQLite URI shape.** The updater
   extracts a filesystem path from `sqlite:///`, which is not meaningful for
   PostgreSQL.
4. **Timezone behavior differs.** Some code compensates for SQLite dropping
   timezone info. PostgreSQL `timestamptz` behavior must be verified rather
   than assumed equivalent.
5. **Migration data copies need live verification.** The saved-report filter
   folding migration is intentionally portable text JSON, but DateTime,
   boolean defaults, constraint naming, indexes, and foreign keys still need
   execution against PostgreSQL.
6. **Installer dependency decision is unresolved.** A PostgreSQL driver is a
   new dependency and requires the same owner-approved pinned/hash/license/
   installer-size treatment as export dependencies. Current leading candidate
   for evaluation is psycopg 3 (`postgresql+psycopg`), not bundled PostgreSQL.
7. **Buildbot state is not audited yet.** Item 45 remains separate and is the
   least-known surface; application-database support must not be represented
   as full migration-wizard support.

## Required verification before claiming support

- Choose and owner-approve a pinned PostgreSQL driver.
- Run Alembic upgrade/downgrade against owner-selected PostgreSQL versions.
- Run the full pytest suite with `TO_DATABASE_URI` pointing at PostgreSQL.
- Specifically verify report filters using snapshot JSON, trigger/tag filters,
  comparison reports, timezone windows, concurrent schedule claiming, saved
  report definitions/share links/schedules, and migration downgrade behavior.
- Audit and test Buildbot state migration separately before any wizard work.
