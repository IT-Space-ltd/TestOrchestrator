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
  supported multi-user backend. There is no runtime backend switcher —
  backend selection is deployment-time configuration.
- Test-suite PG execution uses per-test schemas in a shared test database
  (test-environment facility, never product code).
