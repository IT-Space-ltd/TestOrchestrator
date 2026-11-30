# PostgreSQL test environment — plan for owner review (item 3, nothing built)

## Location
Dedicated multipass VM **`to-pg`** (same pattern as to-evidence-linux /
to-worker). Considered and rejected: docker on the host (the host has no
docker daemon and adding one is a larger footprint than a small VM);
reusing to-evidence-linux (contaminates the evidence instance — PG
testing involves repeated create/drop of databases).

## Version
Ubuntu 26.04's distro `postgresql` package — whatever exact version that
ships (recorded at provisioning, pinned in the ledger). Rationale: the
distro default is what most customers installing on the same platform
will use; version-specific behavior is pinned by the recorded version,
not by assumption. If the distro ships 18.x we test 18.x; the suite
must not depend on minor-version behavior.

## Resources
2 GiB RAM, 10 GiB disk, 1 CPU — host has ~86 GiB free, comfortably
within budget. Stopped when idle per the one-VM-at-a-time norm (PG
suite runs need it alongside at most one other VM; full e2e on PG needs
evidence+worker+pg = three, which is justified ONLY for the RC
dual-backend evidence leg and will be flagged when it happens).

## How the suites reach it
1. `TO_PG_DSN` env var (e.g.
   `postgresql+psycopg://to_test:pw@10.97.0.x/to_test`). No DSN → PG
   tests skip honestly (never silently pass).
2. Serial suite: a session-scoped fixture creates a fresh database per
   run (`to_test_<pid>`), drops it after — no cross-run state.
3. Migration tests: alembic upgrade head / downgrade base against the
   real instance, both directions, per P-b.
4. Full-suite-on-PG is a separate invocation
   (`TO_DATABASE_URI=... pytest tests/`), not interleaved into the
   sqlite run — the same test code exercises both backends.
5. Network: host reaches the VM over the multipass bridge; pg_hba
   scoped to the bridge subnet only, password auth, no exposure beyond.
6. e2e-ui on PG: the evidence VM installer gets TO_DATABASE_URI pointed
   at to-pg — the full matrix reruns in that shape for RC evidence
   (P-g).

## Cost/schedule note
Provisioning is ~30 minutes once; per-run overhead is seconds (fresh
database creation). No CI cost — nothing external.

## Owner-review amendments 2026-12-01 (item 1 — pre-build)

### Two version lanes
- **Minimum supported**: PostgreSQL 13 — the oldest version still widely
  deployed in conservative customer environments; the product must not
  require anything newer without a documented reason. If any product
  SQL/migration fails on 13, that is a SUPPORT-MATRIX DEFECT to fix or
  an explicitly documented floor raise — owner decides, never silent.
- **Current lane**: the distro default on Ubuntu 26.04 (exact version
  recorded at provisioning). Both lanes get the migration chain tests;
  the full suite runs on the current lane, the migration+core cluster
  on the minimum lane.
- Implementation: two databases on ONE to-pg VM if the distro allows a
  second-version install side by side; otherwise a second small VM
  (to-pg-min) — decided at provisioning, ledgered either way.

### Client tooling versions
`pg_dump`/`pg_restore` versions recorded at provisioning and pinned in
the ledger. Backup design constraint: dump/restore must work with the
client matching the server major version — the installer evidence must
record which client shipped/pinned.

### Product instance on PG for RC evidence + e2e-ui
For the RC leg: to-evidence-linux installs with TO_DATABASE_URI pointed
at to-pg (documented install-time configuration path — part of P-d).
The corrected-order e2e matrix reruns in that shape; the rollback/
backup-restore exercise repeats against pg_dump artifacts. Three VMs
(evidence+worker+pg) for that leg only — flagged here in advance.

### Credentials + TLS tests
- wrong password / unknown user / missing database → loud boot-time
  failure, never a silent fallback to sqlite (this is already the P-a
  posture; tests pin it)
- pg_hba host restriction honored: connection from a disallowed host
  fails; TLS-required connection (`sslmode=require`) succeeds when the
  server offers TLS and fails loudly when it does not — self-signed
  server cert handling documented (sslmode=verify-full needs a CA the
  operator controls; require/verify-ca matrix tested)

### Schema-leak check
A test that enumerates the actual database schema after migration and
asserts: no leftover temporary schemas/tables from migrations or the
test harness (search_path hygiene), no objects outside the product
schema set, no test-schema leakage when the suite runs against a shared
instance. Runs in both lanes.
