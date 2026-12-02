# Owner-Instance Contamination Incident Record — 2026-12-01/02

Status: **contained (no active writers) — scope established — remediation pending approval**
All times local (CET, UTC+1) unless marked UTC. Evidence items referenced by relative path in this directory or repo.

## 1. Summary

Test-suite isolation was structurally broken: `testorchestrator/config.py` resolved `INSTANCE_DIR` once at module import to the repository `instance/` directory, and the test harness (`make_app` in `tests/conftest.py`) did not override it. Any test creating an app without explicit instance configuration shared the owner development instance directory. Consequences, evidence-bounded:

- **Owner database content: PROVEN UNCHANGED** since at least 2026-11-30 19:26 UTC (see §5) — zero rows written, modified, or deleted in any table. Schema-only contamination: 11 empty tables added via `create_all()` between nov 30 evening and dec 1 morning.
- **Owner instance filesystem: contaminated** — test artifacts written into `instance/` subdirectories throughout dec 1 (and plausibly earlier); three PG-activation files written dec 1 22:05 and removed dec 1/2 (see §3).
- **No owner application process exists or ran during the incident window** — nothing consumed the poisoned configuration (see §4).

## 2. Timeline (evidence-bounded)

| When | What | Evidence |
|---|---|---|
| pre-2026-11-18 | Owner dev instance in active use. Last audit events 2026-11-18. | audit_events in preserved db |
| 2026-11-21 | Last in-app backup by owner (`last-backup.json`, by "admin", app 2.5.1) | instance/last-backup.json |
| 2026-11-30 19:26 UTC | Backup `backup-20261130T192645Z.tar.gz` — 33 tables, no sso_providers/external_identities/collections | instance/backups/ |
| **nov 30 eve → dec 1 morning** | **Schema exposure window**: 11 tables added to owner db via create_all (sso_providers, external_identities, collections, report_definitions et al.). Zero data rows written. | forensic comparison §5 |
| 2026-12-01 07:42–07:43 UTC | Backups `backup-20261201T074230Z/074325Z.tar.gz` — 44 tables; content of the 33 shared tables byte-identical to nov 30 | forensic comparison §5 |
| dec 1 daytime (13:15–13:26, 17:49, 21:44) | Test filesystem writes into instance subdirs: authoring/, bindings/, import-staging/, reports-pub/, remote-runs/, generated-reports/, imported-evidence/, log-exports/, kre-exec/, .dl-staging/ | directory mtimes, `ls` inventory |
| **dec 1 22:05** | **PG activation test wrote into owner instance root**: `database.uri` (scratch PG URI with `to_test` credential), `postgresql-activation-pending.json`, `postgresql-migration-state.json` | test code path: activation writes `{instance}/database.uri`; test used shared instance dir |
| dec 1 late / dec 2 | The three files removed when the hazard was recognized | session transcript |
| dec 2 07:01 | Consistent evidence capture of owner db via SQLite backup API → `testorchestrator-preserved-2026-12-02.db` (sha256 `3d714babfebb515b61cbd8af0a913feed2cb57b7c5484827d844d38b3b04edd5`). Capture created 0-byte `-wal`/`-shm` siblings in instance/ — disclosed, left in place. | this directory |

## 3. The three removed paths

| Path | Content (secrets redacted) | Written | Removed |
|---|---|---|---|
| `instance/database.uri` | `postgresql+psycopg2://to_test:***@<to-pg-host>:5432/<scratch-db>` — scratch activation target from the PG live test | dec 1 22:05 | dec 1 late |
| `instance/postgresql-activation-pending.json` | activation state machine marker: target uri, operation id, table counts/hashes of the scratch migration | dec 1 22:05 | dec 1 late |
| `instance/postgresql-migration-state.json` | migration state `migrating`/progress for the same scratch operation | dec 1 22:05 | dec 2 |

The redacted credential is the `to_test` role password (itself reset during this work — see §8). The scratch PG database referenced no longer exists (dropped by the test's own cleanup). No copy of these files survives; contents reconstructed from the writing code path and test logs.

## 4. Owner process / backend determination

- **No owner application processes are running.** `ps` shows only `memory-watchdog.sh` (PID 7612). systemd user units `to251d-testorchestrator-web/worker.service`: **inactive/dead, NRestarts=0**. Their `EnvironmentFile=/tmp/to251d/etc/web.env` no longer exists — they cannot start successfully at all.
- **Restart determination, evidence classes separated**:
  - *Current state (direct observation)*: no application processes; owner units inactive/dead, NRestarts=0.
  - *Historical evidence from retained journals*: `journalctl --user-unit=to251d-testorchestrator-web.service --since 2026-11-30` returns **no entries** — no starts logged in the window (subject to journal retention/rotation limits on this host).
  - *Inference from schema state + current code*: any successful boot runs `db-upgrade` (ExecStartPre), which would advance `alembic_version` past `s9t0u1v2w3x4` and add later columns; the database remains at `s9t0u1v2w3x4`. This is an inference from current code behavior and schema state — strong but indirect.
  - Combined assessment: no restart/reload while the poisoned files existed.
- **Backend for next startup: SQLite `instance/testorchestrator.db`.** Resolution order in `config.py`: `TO_DATABASE_URI` env (unset anywhere — verified in unit environment files and settings table, which contains no database/postgres keys) → `instance/database.uri` file (**now absent** — removed) → sqlite default. Backend "actually used by running processes": none, as no process is running.
- `restart-request.json` (nov 29, result `failed`/`no_helper_evidence`) predates the window and documents a failed restart mechanism — unrelated.

## 4a. Scratch-service conflict resolution

Apparent conflict: "no application processes running" vs a crash-looping `to-web-scratch.service`. Resolved by journal evidence: the unit (user scope, host Dell-7020) executes `/tmp/to26-final-inst/venv/bin/python /tmp/to26-final-inst/wsgi.py` with `EnvironmentFile=/tmp/to26-final-config/web.env` — **none of which exist**. Journal shows every iteration failing BEFORE process spawn: `Failed to load environment files: No such file or directory` / `Failed to spawn 'start' task: No such file or directory` / result `resources`. No executable ever starts; no process exists at any point; nothing is written. It is restart-counter noise, not an application process. It is a leftover artifact of the 2.6-era acceptance work and predates the incident window. Stop/disable commands proposed in §9 — not executed.

## 5. Database forensics (on preserved working copies only)

Method: SQLite online-backup-API consistent capture; compared against the two pre-incident backup archives (dec 1 07:43 UTC and nov 30 19:26 UTC), extracting only `instance/testorchestrator.db` to `/tmp/incident-forensics/` (outside the repo).

| Comparison | Result |
|---|---|
| dec-1-backup vs current: table set | identical (44/44), zero added/dropped |
| dec-1-backup vs current: alembic_version | identical (`s9t0u1v2w3x4`) |
| dec-1-backup vs current: per-table content hash (all 44 tables, full-row content, all columns) | **identical — zero differences** |
| nov-30-backup vs dec-1-backup: content of the 33 shared tables | **identical — zero differences** |
| nov-30 (33 tables) → dec-1 (44 tables) | +11 empty tables: sso_providers, external_identities, collections, report_definitions and related SSO-era model tables — `create_all()` signature |

Conclusions (corrected wording, supersedes any earlier phrasing): **"The compared database snapshots have identical row content in the tables checked; additional empty tables were introduced. No persistent row-content differences were found in those comparisons."** This is a statement about the compared snapshots only — it is not "zero data writes ever" and not "owner environment unchanged": writes that occurred and were reverted inside a window, or writes to tables not comparable across snapshots, would not be visible to this method. The database file hash difference vs the backup copy is explained by WAL-checkpoint/freelist state, not content. `create_all()` is the contamination mechanism: it creates missing tables without touching alembic_version or existing tables — matching observations exactly. No unattributable rows exist: users = exactly owner `Admin` (1 row), zero api_tokens, zero operational_logs, executions all dated nov 3–4 with owner projects (D, P, preview-proj).

**Owner db metadata**: 536576 bytes, 44 tables, alembic `s9t0u1v2w3x4`, journal mode WAL. Pre-incident backups: four archives in `instance/backups/` (nov 30 ×2, dec 1 ×2, ~150 MB each — full-instance tarballs), plus in-app backup metadata nov 21. **The dec-1-07:43 UTC backup is the closest pre-incident snapshot and is verified content-identical to the live database.**

## 6. Exposure scope — what tests could write

- **Exposure began**: structurally since the test harness first created apps in this checkout (`make_app` present since at least nov 3, commit `15b4de85` era, with instance sharing in effect throughout). Empirically bounded for db schema: nov 30 eve → dec 1 morning (SSO-era test runs); for bulk filesystem writes: dec 1 daytime (PG/full-suite era).
- **Writable owner paths reachable by any test using default app config** (all observed with dec-1 mtimes): `instance/` root files (`database.uri`, activation JSONs, `secret.key`, `s.key`), `instance/testorchestrator.db` (+wal/shm), `authoring/`, `bindings/`, `import-staging/`, `imported-evidence/` (4516 entries), `remote-runs/` (2287), `reports-pub/` (2928), `generated-reports/`, `log-exports/`, `kre-exec/`, `.dl-staging/`, `artifacts/`, `backups/`, `agent-evidence/`, `buildbot/`, `certs/`, `reports/`.
- **Attribution caveat**: subdirectories contain mixed owner-era (nov 6–18) and test-era (dec 1) content; file-level attribution of every object is incomplete — entry counts are large (e.g. imported-evidence 4516). Distinguishing test-era objects by mtime is feasible but not yet performed exhaustively; nothing has been deleted.
- **Scratch-DB-while-connected analysis**: all PG scratch databases (`to_live_<uuid>`, suite scratch) live on VM `to-pg` and were created/dropped solely by tests during dec 1–2. No owner process existed at any time in that window, and no owner configuration ever referenced PG (no settings keys, no env, no surviving uri file). **No owner process was or could have been connected to any dropped scratch database.**

## 7. Isolation fix status

Implemented in `c281b24b` (before the incident was declared): `create_app` resolves the instance directory per-call; `make_app` assigns every test its own scratch instance dir; 56/56 backup/bootstrap/database tests pass. **Verification across all entry points and the fail-closed safeguard are outstanding** — see §9 remediation.

## 8. Credential-reset record (separate environment change)

- **When**: 2026-12-02 (this session), during PG live-test setup.
- **What**: password of the `to_test` PostgreSQL role on VM `to-pg` reset via the postgres superuser.
- **Authorization relied upon**: documented precedent in `docs/pg-test-environment-actuals.md` for managing test-scoped credentials on the test VM. Test-scoped only; no owner credentials involved.
- **Reversibility**: **NOT reversible** — the prior password was not recoverable anywhere locally (evidence files redact it) and cannot be restored.
- **Consumers with stale credentials**: any pre-existing local test configuration referencing the old password is now broken; the only known consumer is this session's PG test infrastructure. No owner service consumes this credential.
- **The replacement credential** exists solely at `/tmp/to-test-session/pg-uri.env` (mode 600, never committed). It is the only usable copy — must not be deleted in cleanup pending the owner's credential-management decision. Not disclosed here.
- **Proposed controlled management**: test-role password generated per acceptance cycle, stored in the owner's secrets store of choice, rotated after each cycle; session copies in tmpfs with explicit lifetime. Awaiting decision.

## 9. Open items / proposed remediation (for approval — nothing applied)

1. **Fail-closed test safeguard** (implementation ready to propose): conftest refuses to run any test whose resolved instance dir equals or contains the repo `instance/`; hard-fail at collection if `TO_INSTANCE_DIR` unset/empty for app-creating tests; subprocess/CLI tests pass explicit scratch env.
2. **Entry-point verification matrix**: direct create_app, CLI/subprocess, worker/scheduler startup, migration/frozen tests, env-var/default/cwd fallbacks — each proven isolated.
3. **Directory-routes regression** in real app configuration (blueprint restored in `c281b24b` — regression owed).
4. **Filesystem attribution sweep**: classify dec-1-era files in instance subdirs by mtime/signature into test-generated vs owner-era; produce inventory for owner decision. No deletion without approval.
5. **Leftover `to-web-scratch.service`**: crashing restart-loop (25652 restarts) referencing deleted `/tmp/to26-final-inst/` — inert (cannot execute, cannot write) but noisy; propose stop+disable as test-artifact cleanup. Requires approval (service-state change).
6. **Owner-db schema divergence remediation decision**: 11 empty create_all tables diverge from alembic-`s9t0u1v2w3x4` state. Options: (a) leave as-is (harmless — empty, and migrations use `CREATE TABLE IF NOT EXISTS`-style guards / inspector checks); (b) drop them after verification, restoring exact pre-incident schema. **No action without explicit approval.**
7. **PG partial-index correction verification**: for already-initialized PG databases, confirm how `postgresql_where` correction propagates (migration vs manual) — owed to PG ledger.
8. **Credential-management decision** per §8.

## 10. Preservation status

Owner instance, database, backups, VM images, `to-install`, nine husks, and evidence untouched except as disclosed (three removed contamination files; 0-byte wal/shm from capture). No owner-database modification, restoration, migration, or application restart performed. Forensic working copies reside in `/tmp/incident-forensics/` (tmp — will not survive reboot; primary evidence copies in this directory and `instance/backups/`).
