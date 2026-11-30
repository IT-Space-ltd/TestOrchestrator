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
