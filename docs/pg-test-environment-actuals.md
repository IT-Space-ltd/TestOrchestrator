# PostgreSQL test environment — provisioned actuals (2026-12-01)

Provisioned per docs/pg-test-environment.md (owner-confirmed plan). VM `to-pg`
at 10.97.0.144, Ubuntu 26.04, 2 GiB RAM / 10 GiB disk / 1 CPU. Actual free
after install: 6.3 GiB disk, ~1.9 GiB RAM.

## Version lanes — both verified from the host

| lane | version | source | port | client tools |
|---|---|---|---|---|
| current | PostgreSQL **18.6** (Ubuntu 18.6-0ubuntu0.26.04.1) | distro default | 5432 | pg_dump/pg_restore 18.6 |
| minimum | PostgreSQL **13.23** (13.23-2.pgdg26.04+2) | PGDG resolute-pgdg | 5433 | pg_dump/pg_restore 13.23 |

Side-by-side clusters on one VM via Debian packaging (pg_createcluster), as
the plan preferred — no second VM needed.

## Access control
- pg_hba on both clusters: `host all to_test 10.97.0.0/24 scram-sha-256` —
  bridge subnet only, password auth, nothing wider. `listen_addresses='*'`
  with hba as the real gate (honest note: interface-level binding would be
  tighter; the VM has no other non-loopback interface besides the bridge).
- role `to_test` login createdb, per-run databases created by the suite.
- incident honestly recorded: PG13's default password_encryption produced an
  md5 hash that the scram hba rule rejected — fixed by re-setting the
  password with scram-sha-256 encryption (no weakening of the hba rule).
- verified from host: correct password connects on both lanes; wrong
  password rejected loudly.

## Provisioning incidents (honest)
1. A sed edit of postgresql.conf initially used double quotes, which
   postgresql rejects — the cluster failed to start. Fixed with correct
   single-quote syntax; recorded because silent config drift is exactly the
   class of thing this environment exists to catch.
2. PG13 cluster did not auto-create on package install — created explicitly
   with pg_createcluster on port 5433.

## Resource use
multipass `to-pg`: 1 cpu, 1956 MB RAM, 6.3 GiB disk free post-install.
Host disk free: see session reports (~74 GiB before provisioning).

## Not yet done (next steps per plan)
- migration chain tests on both lanes; full suite on the current lane;
  migration+core cluster on the minimum lane
- credentials/TLS test matrix (sslmode require/verify-ca/verify-full)
- schema-leak check implementation
- product instance on PG for RC evidence + e2e-ui (three-VM leg, flagged)

## Migration-chain defect found and fixed (checkpoint 73178084)
- external_identities.user_id was String(32) FK to Integer users.id —
  sqlite-tolerated, fatal on BOTH PG lanes (chain halted mid-way).
  Fixed to Integer in migration + model. Chain now completes on PG 18.6
  AND PG 13.23: 43 tables, head f3a4b5c6d7e8, correct integer type.
  Live-PG regression test added (honest skip without TO_TEST_DATABASE_URI).
- Correction to earlier record: the first PG18 run counted log lines
  without reading the failure tail — both lanes had failed identically.
## TLS matrix (both lanes)
- sslmode=require: TLSv1.3 on 18 and 13. verify-ca: works with server
  cert as rootcert; wrong-CA negative control correctly rejected.
  verify-full additionally needs connection hostname in the cert SAN.
## Backup/restore
- pg_dump (PG13 lane) -> pg_restore into PG18: clean, head stamp, 43
  tables — upgrade-direction path proven.
## INCIDENT: multipassd crash
- During the first full-suite-on-PG run, the multipass daemon crashed
  (OOM-pressure host), orphaning the to-pg qemu and killing the bridge
  network. PG unreachable; the partial run (~35%) was discarded — its
  failure details were never emitted (pytest -q prints at end). The
  daemon cannot be restarted without sudo; PG lane evidence is BLOCKED
  on `sudo snap restart multipass.multipassd` (or systemctl equivalent).
