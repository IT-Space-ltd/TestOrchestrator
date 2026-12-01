# PostgreSQL acceptance gates — status (2026-12-01)

## Current owner scope decision (consolidated instructions, superseding 2026-11-30)
Full PostgreSQL support is required in 2.8.0, including the
SQLite→PostgreSQL migration implementation, administrator UI workflow,
explicit activation and end-to-end verification. The earlier
experimental-but-installable/deferred-to-2.8.x decision is withdrawn and
must not be used as acceptance scope. PostgreSQL is not release-accepted
until the migration workflow and all required evidence exist.

## Gate outcomes
- PG13 lane: full alembic migration chain to head (43 tables) — VERIFIED,
  recorded in docs/postgresql-support-policy.md. Full-suite PG13 leg:
  pending the PG18 final suite (serialized for memory safety).
- Schema-leak check: per-test schema cleanup verified non-leaking — count
  stable at 702 across a complete 150-test focused batch run (the 702 are
  historical artifacts of the first OOM-killed run, to be dropped after the
  final suite completes; never product data).
- TLS: sslmode=require/verify-ca verified on both lanes incl. wrong-CA
  negative control (docs/postgresql-support-policy.md); frozen-artifact web
  tier TLS1.2/1.3 + no-plaintext + loopback binding verified in tls-checks.log.
- Backup/restore: product CLI backup+recover roundtrip on the frozen artifact
  (backup-restore-checks.log); pg_dump 13->18 cross-version chain verified
  (policy doc); offline-updater backup deliberately sqlite-scoped.
- SQLite→PG migration tool and UI workflow: REQUIRED for 2.8.0 but NOT
  yet implemented/proven at the time of this evidence snapshot. This is
  an open release blocker, not an accepted deferral. Full PG support is
  NOT established and must not be claimed until the shared CLI/UI migration
  implementation, explicit activation and post-cutover verification pass.
