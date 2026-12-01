# PostgreSQL administrator workflow — evidence and verification plan

## 1. Implementation evidence at `24ae2b5c` (slice) and `dde3a58c` (safety hardening)

**Exact provenance**

- Workflow implementation: `24ae2b5c` on `feature/2.8.0-backlog`.
- Interruption-recovery operation-marker hardening: `dde3a58c`.
- Database: PostgreSQL 18.6 on `to-pg` VM (10.97.0.144), `sslmode=require`,
  user `to_test`, scratch databases only (`to_ui_migration_e2e_001`,
  `to_pytest_live_001`). Owner instance/data untouched.
- Alembic head at verification time: `f3a4b5c6d7e8`; head after the SSO
  directory-connection migration is `g4b5c6d7e8f9` (single head verified).

**Route-level live proof** (test client through real HTTP routes with CSRF,
fresh scratch SQLite source): save → test → initialize → migrate → verify →
activate. Full Alembic chain ran on the target; 42 tables copied;
zero row-count mismatches. **Important honesty note on representativeness:**
the scratch source contained only a handful of rows (1 user, 1 project,
1 suite/entry, 1 collection/entry, 8 settings, 2 secret_refs). Most of the
42 tables were empty in BOTH source and target — a 0=0 count match is not
evidence of correct copying for those tables. Tables with actual copied
content: users, projects, suites, suite_entries, collections,
collection_entries, settings, secret_refs, alembic_version. Relationship
integrity for the populated tables held (suite→project, entries→suite,
collection entries→collection/suite verified by post-restart ORM reads).
A run with representative data across all populated table kinds (executions,
artifacts, external_identities, schedules, api_tokens…) remains owed.

**Restart activation**: fresh process boot resolved the staged
`instance/database.uri` (mode 0600) onto PostgreSQL; `complete_activation_if_needed`
matched the fingerprint, lifted maintenance, state `active`. Sequence
realignment proven: new integer-PK user inserted post-restart received id 2
(copied max was 1). Login, database page, projects page operate on PG.

**Write coordination — current coverage and its limits.** Proven: mutating
API ingestion returns 503 during maintenance; the bootstrap gate covers ALL
mutating HTTP methods on non-exempt endpoints, so workers-dispatch (which
reads the flag in the dispatch loop, dispatch.py), scheduled jobs and
ingestion share the same gate. Exempt endpoints are exactly: login/logout
(session recovery) and the six migration control endpoints
(save/test/initialize/migrate/activate/abandon) plus legacy backup-restore
control — reviewed; none of them writes application data outside the
migration operation itself. **Still owed**: explicit demonstration of the
worker dispatch loop and scheduler actually refraining during maintenance,
and behavior for writes already in flight when maintenance begins (the
SQLite BEGIN IMMEDIATE lock in `_copy_data` blocks them at the database
layer, but the evidence is not yet demonstrated).

**Failure/retry**: mid-copy failure rolls the single PG transaction back;
error text is sanitized (password never persists); empty-after-rollback
targets re-initialize (`already_initialized`) and retry; partial or
uninspectable targets hold maintenance for manual review — never silently
cleaned or reused. Interruption recovery (hardened in `dde3a58c`): the copy
writes a unique operation marker into the target inside the same
transaction; recovery requires the marker match — a same-count UNRELATED
target is classified failed with activation impossible (negative test
`test_interrupted_recovery_unrelated_same_count_target_stays_blocked`).
Residual honesty limit: the marker proves same-operation and committed
transaction, and the in-transaction pre-commit count verification plus FK
enforcement constrain content correctness; full row-content hashing was
considered and deliberately not implemented — same-count-but-wrong-content
inside our own committed copy would indicate a copy bug, not a recovery
misclassification, and would be caught by application-level verification
after activation. This reasoning is documented here per owner instruction.

## 2. Baseline reconciliation: `db313e07` vs `3e9b4c0e`

The two baselines differ materially and are NOT comparable as like-for-like:

- **Different commits**: `db313e07` predates several test and product
  changes that landed before `3e9b4c0e` (tz-aware read fixes, test
  additions). Collected counts differ (1494+1+37 vs 1276+55+23) partly
  because tests were added/removed/renamed between the commits.
- **Different environment**: db313e07 ran in a different VM setup;
  `3e9b4c0e` ran on the fresh `to-verify-linux` VM with TMPDIR redirect.
- **Fixture differences matter most**: several fixtures insert rows without
  parents. SQLite never enforced those FKs; PG correctly rejects them. On
  the earlier run some of these tests did not exist yet or ran with
  different fixture shapes.

Therefore the 55-failure set cannot be dismissed as "test artifacts"
without the per-test demonstration the owner requires. That triage —
phantom-FK fixture fixes without weakening assertions, sqlite_only marks
only for genuinely SQLite-specific purposes, cascade re-triage, and
per-test reads of the remainder — is still owed and unchanged.

## 3. Host-based full-suite run plan (prepared, NOT executed)

Per owner instruction, `to-verify-linux` stays stopped and no VMs are
stopped/started to unblock this.

- **Configuration**: host venv; `TO_TEST_DATABASE_URI` pointing at a NEW
  scratch database `to_suite_run_<date>` on the `to-pg` VM (10.97.0.144),
  created empty and dropped only after evidence capture; per-test schema
  isolation via the existing conftest `search_path` mechanism.
- **Temporaries**: `TMPDIR=/home/szefi/tmp-pytest` and
  `--basetemp=/home/szefi/tmp-pytest/base` (home disk, 84 GiB free) — this
  avoids the 2 GB tmpfs `/tmp` EDQUOT pitfall. Redirecting TMPDIR does NOT
  resolve the memory constraint; it only removes the tmpfs spaceAmplification.
- **Memory budget**: host currently ~3 GiB available. Serial run
  (`-p no:cacheprovider`, no xdist) estimated peak ~1.5–2 GiB for the
  pytest process plus browser-free backend tests. Run will be aborted if
  available memory drops below 1.5 GiB; no swapfile changes.
- **Command shape**: `pytest tests/ -p no:cacheprovider -rA
  --junitxml=evidence/<run>/results.xml --ignore=tests/e2e-ui` plus the
  three browser-dependent file exclusions used in prior runs, with
  `TO_TEST_DATABASE_URI` set; output tee'd to the evidence log.
- **Cleanup scope**: scratch pytest tmp dirs and the scratch PG database
  only. Nothing under the owner instance, `to-install`, VM images or the
  nine husks is touched. Evidence committed under `evidence/pg-suite-<date>/`.
- **Safeguards**: the scratch database name is unique per run; the run
  user has no access to owner data; the suite never starts VMs.

## 4. Still open for PostgreSQL acceptance

1. Execute the triage in §2 and the host-based run in §3; clean required
   full-suite result.
2. Cheroot reload failure reproduction under representative suite
   conditions — kept separate per owner instruction.
3. Representative-data migration proof (populated rows across the majority
   of the 42 tables, incl. executions/artifacts/identities).
4. Worker-dispatch/scheduler/in-flight-write maintenance demonstration.
5. Installed frozen-artifact demonstration of the whole workflow.
