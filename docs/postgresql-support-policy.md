# PostgreSQL support policy (2.8.0)

## Supported range
- **Minimum: PostgreSQL 13** — the oldest version still widely deployed in
  conservative customer environments. Verified lane: 13.23 (PGDG).
- **Current: distro default** — verified lane: 18.6 (Ubuntu 26.04 repo).
- Anything failing on the minimum lane is a support-matrix defect to fix,
  or an explicitly documented floor raise — owner decides, never silent.

## Verified at this checkpoint (evidence: docs/pg-test-environment-actuals.md)
- Full alembic migration chain to head on BOTH lanes (43 tables) — after
  the external_identities FK-type defect fix (commit 73178084).
- TLS: sslmode=require negotiates TLSv1.3 on both lanes; verify-ca works
  with the server certificate distributed as rootcert; wrong-CA negative
  control correctly rejected. verify-full additionally requires the
  connection hostname to match the certificate SAN — deployments must use
  a hostname covered by the cert, not a bare IP.
- Cross-version backup/restore: pg_dump from the 13 lane restores cleanly
  into 18 (upgrade-direction path), schema at head, 43 tables.
- Full serial suite on PG 18 lane: see pg-test-environment-actuals.md
  for exact counts at each checkpoint.

## Authentication
- scram-sha-256 required for remote connections; PG13's md5 default must
  be overridden (password_encryption=scram-sha-256 before setting the
  role password). hba entries scoped to the deployment subnet, never
  0.0.0.0/0.

## Honest limits
- sqlite remains the default/single-instance backend; PostgreSQL is the
  supported multi-user backend. Existing SQLite installations migrate
  through the administrator-controlled migration workflow and an explicit,
  restart-bound activation step. There is no silent live backend flip.
- Test-suite PG execution uses per-test schemas in a shared test database
  (test-environment facility, never product code).

## In-place migration edit substantiation (external_identities, 73178084)
Distribution history: the defective revision never shipped in any release
— introduced during 2.8.0 development, no release tag contains it; the
only databases carrying it are dev/test instances. Populated pre-fix
sqlite upgrade test (built by the actual pre-fix commit, seeded, upgraded
with post-fix code): rows survive intact at head stamp; SQL comparisons
(user_id = <int>) still match through sqlite type affinity. INTENTIONAL
DIVERGENCE RECORDED: pre-fix sqlite files keep the VARCHAR declaration
AND text-affinity storage — Python-side readback yields str not int for
any rows written before the fix. Accepted because: the table is empty on
every known instance (verified), SSO linking is not in production use in
any released version, and sqlite affinity keeps SQL behavior correct.
New rows in post-fix code write through the Integer model, which sqlite
stores as integer regardless of the legacy declaration.

## Identity-linking lifecycle verification on pre-fix sqlite (owner item 2)
Focused lifecycle test on a populated pre-fix database (VARCHAR-declared
external_identities.user_id, text-affinity storage) driven through the
real ORM service path — not row preservation alone:
1. pre-fix-written identity resolves correctly via find_user_by_identity
   (db.session.get(User, ei.user_id) round-trips through SQL affinity);
2. post-fix provisioning writes + resolves correctly (id match true);
3. storage inspection: BOTH pre-fix and post-fix rows store as TEXT in a
   VARCHAR-declared file — affinity converts integers on write and
   comparisons on read, keeping SQL behavior correct in both directions.
Conclusion: the affinity claim is substantiated at the lifecycle level —
the declared-type divergence is real and permanent for pre-fix sqlite
files, but operationally benign for all application access paths, which
go through SQLAlchemy/SQL. Python-side raw sqlite3 readback remains the
documented exception (no product code path does this).
