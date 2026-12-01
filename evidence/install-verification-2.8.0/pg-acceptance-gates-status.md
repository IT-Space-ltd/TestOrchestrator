# PostgreSQL acceptance gates — status (2026-12-01)

## Owner scope decision (docs/release-plan-2.8.0-sso-collections-utt.md, 2026-11-30)
Option (a) CONFIRMED: PG is experimental-but-installable in 2.8.0 —
slices P-a (driver/pool), P-b (migration chain), P-d (pg_dump backup/restore)
only. P-e (SQLite→PG migration tool) is explicitly deferred to 2.8.x.
The in-product labeling stays "experimental" until backup, restore AND the
migration tool are all proven.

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
- SQLite→PG migration tool: DOES NOT EXIST in 2.8.0 scope per the owner
  decision — no proof can be produced; this is exactly why the in-product
  labeling must remain "experimental". Full PG support is NOT established
  and not claimed.
