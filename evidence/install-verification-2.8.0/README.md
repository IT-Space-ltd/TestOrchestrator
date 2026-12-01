# Install verification — migration-built fresh install + 2.7.0 upgrade (2.8.0)

Owner batch item 3/4: verification that login, operational logs, settings,
ingestion and reporting work on schemas built purely by the alembic migration
chain — no create_all, no manual schema repair.

## Schema drift check
A migration-built instance (`python -m testorchestrator db-upgrade` on an empty
instance dir) and a create_all-built instance were compared table-by-table,
column-by-column: **identical** — zero table diffs, zero column diffs (the
alembic_version bookkeeping table excepted, as expected).

## Fresh-install leg — PASSED (first run 9/9; second run's single FAIL is
correct single-use bootstrap invalidation, itself a security-positive proof)
- `python -m testorchestrator db-upgrade` on empty instance dir: chain runs
  clean to head `f3a4b5c6d7e8` (67 revision files, single head).
- bootstrap login (Admin/Admin) → forced password change → re-login: pass
- operational logs, database status (sqlite visible), SSO admin, trends: all 200
- ingestion end-to-end through the real client zipapp: verdict "new",
  trends row for the push day present

## 2.7.0-upgrade leg — PASSED 8/8
- database built by the 2.7.0 tag's own code (git worktree), stamped
  `p5c6d7e8f9a0` (2.7.0 head), seeded with admin user, project, one COMPLETED
  execution with a test result — using 2.7.0 code only
- current-head `db-upgrade`: 10 migrations applied, stamp `f3a4b5c6d7e8`,
  single alembic head; user/project/execution/test-result rows all preserved
- runtime: pre-upgrade user logs in (no bootstrap re-trigger), all surfaces
  render, pre-upgrade execution visible in trends, ingestion accepted,
  post-upgrade ingestion counted in trends

## Harness notes (honest deviations)
- Instances run with `TO_SECURE_COOKIES=0` because the urllib harness is not a
  browser: browsers exempt localhost Secure cookies, urllib does not. The
  Secure default was verified present on first boot (Set-Cookie inspected).
- Tokens for ingestion were provisioned through the product model layer
  (same mechanism tests/docs use), not the admin UI.
- Instance dirs: /tmp/to-fi-inst (fresh), /tmp/to-upg-inst (upgrade) — scratch,
  distinct from the owner instance; no owner data touched.
