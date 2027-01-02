# Test coverage extension plan — 2.9.0

Point-in-time analysis at source commit
`aa74a98d63797b9a7105d21c8611f58d83e768a1` (2026-12-31). This is the input
contract for the follow-on coverage implementation work: it records what was
measured, what is only a candidate gap until a full-suite baseline is run,
which defect-proven areas must be extended first, and the exact pytest-bdd /
coverage scaffolding decision.

## 1. Target and scope

The user requirement is **at least 85% coverage of every function**, using both
pytest-bdd behavioural flows and plain unit tests. For this plan the mechanical
measurement is coverage.py's per-function `percent_covered` with branch coverage
enabled: a function reaches the numeric target when its combined line/branch
coverage is at least 85%. A line-only 85% is not enough when important branches
remain untested. Branch percentages are still reported separately because a
weighted numeric pass does not by itself close a defect-critical behavioral row.

Coverage is a means to expose missing behavioral assertions, not the objective.
New tests must assert externally meaningful behavior, defect regression shapes,
validation failures, permission/visibility outcomes, persistence and rollback
semantics. Tests that merely execute code or monkeypatch away the behavior being
measured do not satisfy this plan.

### First-party scope

The coverage implementation should measure all first-party Python except tests,
caches, vendored dependencies and generated installer payload copies:

| Scope | Static inventory | Measurement status in this analysis |
|---|---:|---|
| `testorchestrator/` application package | 231 files / 6,484 functions / 67,991 statements | measured by the stratified sample below |
| `scripts/` operational install/build/support scripts | 19 files / 205 functions | outside the mandated `testorchestrator/` sample; must be added |
| `packaging/windows/bb-worker-payload-src/` worker payload source | 3 files / 29 functions | outside the sample; contains defect-critical tray/service logic |
| `migrations/versions/` alembic operations | 135 files / 331 functions | outside the sample; fresh-chain execution is necessary but subprocess coverage must be captured explicitly |
| `build-scripts/` release builders | 4 files / 55 functions | outside the sample; contains release-artifact defect logic |
| `Manuals-Doc/` manual build/generation code | 7 files / 63 functions | outside the sample; contains the locale-dependent manual-build defect area |
| `tools/` first-party verification/support tools | 5 files / 119 functions, including the T149A baseline tool itself | lowest-priority first-party tooling scope |
| root entrypoints `run_worker.py`, `toctl.py`, `wsgi.py` | 38 lines, no function definitions | must appear in the full module inventory even at 0%; no independent function target |

The explicit exclusions are `tests/` themselves, `.venv/`, `3rdparty/`,
`packaging/windows/app-payload/` and `packaging/windows/bb-worker-payload/`
generated copies, `build/`, `dist/`, `instance/`, and `__pycache__/`. Generated
payload copies must not be measured instead of their editable source.

## 2. Honest current measurement

### Method actually used

No coverage tooling existed in the project: neither `coverage` nor `pytest-cov`
nor `pytest-bdd` was installed or pinned, and there was no `.coveragerc`,
coverage output or pytest-bdd feature tree. For this analysis only,
`coverage==7.18.0` was installed into the local virtualenv. No project dependency
file was changed.

The implementation-phase boundary prohibits running the full suite in this
agent, so the task's fallback was used: a **representative stratified sample**
rather than a claimed full-suite measurement. Twenty-four focused test files
were executed strictly sequentially, each as its own memory-capped
`coverage run --branch --source=testorchestrator -m pytest <one-file> -q`
invocation, and the resulting data files were combined. The strata were chosen
around regression-defect areas plus broad product areas:

- defect/hardening strata: licence activation persistence, repository-relative
  paths, backup/restore, Windows upgrade link migration, worker tray state,
  Cheroot TLS aborts, SQLite migration downgrade, audit integrity, audit-reason
  confirmation UI, portable storage keys, manual-document encoding, report-export
  packaging, installer upgrade defense, network settings, SSH checks, backup
  regressions, settings backup, execution targets and service control;
- broad functional strata: TM REST API, specification, execution, framework
  discovery, reporting.

Sample outcome: **284 passed, 2 failed, 2 skipped** in 24 files, about 282
seconds of pytest runtime. The two failures were both in
`tests/test_execution_targets.py` (`test_toggle_and_remove_semantics` and
`test_approve_hostkey_pins_displayed_fingerprint`): the old tests post without
the now-mandatory audit reason and receive HTTP 400/unchanged state. This is
not counted as a product failure in this analysis — the focused mandatory-reason
suite passed — but it is direct evidence that stale non-TM tests still encode the
pre-mandatory-reason contract and must be repaired as part of the coverage work.

### Aggregate sample result over `testorchestrator/`

| Metric | Result |
|---|---:|
| Combined line+branch coverage | **31.74%** |
| Statement coverage | **36.03%** (24,495 / 67,991) |
| Branch coverage | **18.11%** (3,873 / 21,388) |
| Modules at or above 85% combined coverage in the sample | **35 / 231** |
| Modules below 85% combined coverage in the sample | **196 / 231** |
| Functions at or above 85% | **922 / 6,484** (14.22%) |
| Functions below 85% | **5,562 / 6,484** (85.78%) |
| Functions with zero sample coverage | **4,596 / 6,484** (70.88%) |

The complete distilled inventories are versioned beside this document:

- [`test-coverage-inventory-2026-12-31-modules.csv`](test-coverage-inventory-2026-12-31-modules.csv) —
  one row per `testorchestrator/` module, with combined line+branch, statement
  and branch percentages, missing-line ranges, function counts, below-target
  counts and zero-coverage counts.
- [`test-coverage-inventory-2026-12-31-functions.csv`](test-coverage-inventory-2026-12-31-functions.csv) —
  one row per coverage.py-reported function (6,484 rows), with start line,
  combined/statement/branch percentages and missing-line ranges.
- [`test-coverage-extension-items-2026-12-31.csv`](test-coverage-extension-items-2026-12-31.csv) —
  the actionable extension queue: 225 grouped rows partitioning all 5,562
  below-target sample functions exactly once. Each row names the module and
  target functions, the behavior that needs assertions, the required test type
  (unit, pytest-bdd, or both), and the motivating defect or measurement
  evidence. Defect-area classification is a priority-routing cue, not a claim
  that every function in the row caused the cited defect. The CSV is the
  mechanical below-85 queue; the P0 prose rows in section 4 additionally require
  defect-behavior tests for a small number of numerically passing functions whose
  branch evidence is still shallow.

### How to read these numbers honestly

This sample is a **lower-bound, directional baseline**, not a final statement of
whole-suite coverage. Because only 24 focused files were run, a module can show
zero here even when another existing test file covers it. Conversely, anything
already at or above 85% in this subset is genuinely at least that high under a
larger additive run. Therefore:

1. Treat every below-85 row in the CSVs as a **candidate gap requiring full-suite
   baseline confirmation or targeted extension**, not as proof that no test exists.
2. Treat the defect-driven rows below as real coverage gaps even when a focused
   regression now exists: the defect register is proof that the pre-fix test suite
   missed the behavior, and branch data shows many regressions cover only the
   happy path added during the fix.
3. Do not delete or defer an item merely because the sample is low. Re-baseline
   with the full suite as soon as the coverage tooling is added, then split rows
   into confirmed gaps versus already-covered functions.
4. Do not game the denominator. Defensive/unreachable branches may be justified
   individually, with the reason recorded beside the item; broad exclusions are
   not acceptable.

Package-level sample aggregation:

| Package | Combined sample coverage | Files | Statements | Functions | Below 85% | Zero coverage |
|---|---:|---:|---:|---:|---:|---:|
| `testorchestrator` root modules | 37.8% | 87 | 21,899 | 2,047 | 1,625 | 1,260 |
| `testorchestrator/adapters` | 24.0% | 11 | 968 | 102 | 97 | 92 |
| `testorchestrator/api` | 17.6% | 2 | 294 | 29 | 26 | 26 |
| `testorchestrator/auth` | 33.8% | 3 | 182 | 13 | 12 | 9 |
| `testorchestrator/discovery` | 78.4% | 14 | 1,603 | 158 | 94 | 12 |
| `testorchestrator/main` | 40.7% | 2 | 280 | 28 | 24 | 22 |
| `testorchestrator/portal` | 19.6% | 4 | 3,833 | 289 | 274 | 252 |
| `testorchestrator/reporting` | 7.4% | 8 | 3,089 | 278 | 269 | 262 |
| `testorchestrator/system` | 33.8% | 4 | 3,023 | 209 | 182 | 155 |
| `testorchestrator/tm` | 29.1% | 96 | 32,820 | 3,331 | 2,959 | 2,506 |

## 3. Scaffolding decision for the implementation row

### Dependencies

`pytest-bdd` is not currently a dependency and there are no `*.feature` files.
Use pytest-bdd rather than inventing a local Gherkin runner. The exact minimum
addition to `requirements-dev.txt` is:

```text
coverage==7.18.0
pytest-bdd==9.0.1
gherkin-official==43.1.2
parse==1.22.4
parse-type==0.6.6
six==1.17.0
```

Rationale and age check on 2026-12-31:

- `coverage==7.18.0` was uploaded 2026-11-29. The newer 7.18.1 was uploaded
  2026-12-27 and is intentionally rejected by the seven-day minimum-age rule.
- `pytest-bdd==9.0.1` was uploaded 2026-10-31 and supports `pytest>=7`; the
  project already pins `pytest==9.2.0`.
- `gherkin-official==43.1.2` was uploaded 2026-12-19, so it is older than seven
  days. `parse==1.22.4`, `parse-type==0.6.6` and `six==1.17.0` are older still.
- `Mako==1.4.3`, `MarkupSafe==3.0.4`, `typing_extensions==4.16.0`,
  `packaging==26.4`, `pluggy==1.7.0`, `iniconfig==2.3.1` and `pytest==9.2.0`
  are already pinned in the runtime/dev requirement set and must not be duplicated
  unless the resolver proves a version conflict.

### pytest-bdd layout convention

Use a dedicated tree so behavioural flows are discoverable without disturbing the
existing flat unit-test layout:

```text
tests/bdd/
  features/
    licence_activation.feature
    audit_reasons.feature
    repository_sync.feature
    backup_restore.feature
    tm_manual_project.feature
    ...
  test_bdd_licence_activation.py
  test_bdd_audit_reasons.py
  test_bdd_repository_sync.py
  ...
```

Conventions:

- Feature files use business language and independent scenarios; one defect or
  user-visible behavior per scenario, with regression-evidence comments linking
  the defect ID.
- Step modules live in `tests/bdd/test_bdd_*.py`, call `scenarios("features/...")`
  or bind individual scenarios, and reuse the existing `tests/conftest.py`
  harness (`app`/`fresh_app`, `client`, `login_as`, the `login` helper and
  pytest's `tmp_path`) rather than creating a parallel app harness.
- Shared steps go in `tests/bdd/steps_common.py` only after duplication is real;
  do not create a large generic step library up front.
- Browser-free Flask test client flows are the default. Existing Playwright
  browser tests remain the place for layout/JavaScript/browser-matrix assertions;
  pytest-bdd is not a replacement for that tier.
- Plain pytest unit tests remain in the existing flat `tests/test_*.py` files or
  in new focused files for function-level logic, error branches, migrations,
  filesystem/object-store behavior and subprocess contracts.
- All tests integrate into the permanent suite. No xfail/skip is acceptable for
  a behavior that the product supports; environmental skips must state the exact
  missing platform capability.

### Coverage configuration decision

Add a small `.coveragerc` rather than relying on command-line repetition. Implemented
logical shape:

```ini
[run]
branch = True
parallel = True
source =
    .
    testorchestrator
    scripts
    packaging/windows/bb-worker-payload-src
    build-scripts
    Manuals-Doc
    Manuals-Doc/capture
    migrations/versions
    tools
    tools/ingest-client
omit =
    */__pycache__/*
    tests/*
    .venv/*
    3rdparty/*
    packaging/windows/app-payload/*
    packaging/windows/bb-worker-payload/*
    */payload/*
    build/*
    dist/*
    instance/*
    .devin/*

[report]
show_missing = True
skip_covered = False
```

The committed file contains equivalent absolute/relative glob variants for the
exclusions. The root `.` source is required for the three root entrypoints;
the explicit non-package subdirectories are required because coverage.py only
discovers unexecuted files recursively below packages or directly inside an
explicitly named directory. Coverage.py re-resolves relative package sources in
each subprocess's current directory, so `tools/coverage_baseline.py` does not
use the committed relative file verbatim for measurement: it renders a
measurement-local rcfile with every source anchored to the absolute workspace
path. That prevents a child process running inside a copied installer payload
from measuring the copy as though it were editable source. The inventory
distiller additionally filters any file outside the workspace or outside the
declared first-party scopes and fails unless every declared source file is
present exactly once, including zero-coverage files.

The coverage wheel installs its `a1_coverage.pth` startup hook, so subprocesses
can participate when `COVERAGE_PROCESS_START` is present. Combine the parallel
data with `coverage combine`, then produce both human and machine output. The
illustrative manual shape below was the original design reference; the supported
full baseline path is the repeatable tool in the next subsection because that
tool anchors sources and validates inventory completeness rather than using the
relative rcfile verbatim:

```bash
COVERAGE_PROCESS_START=.coveragerc \
  .devin/run-capped.sh .venv/bin/python -m coverage run -m pytest tests/ -q --ignore=tests/e2e-ui
.devin/run-capped.sh .venv/bin/python -m coverage combine
.devin/run-capped.sh .venv/bin/python -m coverage json --pretty-print -o coverage-function-data.json
.devin/run-capped.sh .venv/bin/python -m coverage report -m
```

### Implemented repeatable baseline command

T149A implements the repeatable path in `tools/coverage_baseline.py`.  The normal
operator/verification command is:

```bash
.devin/run-capped.sh .venv/bin/python tools/coverage_baseline.py baseline \
  --workspace . --label full-YYYY-MM-DD
```

Use `--overwrite` only when intentionally replacing a same-label generated
baseline.  The command validates the pinned coverage.py 7.18.0 executable and
that `.coveragerc` still has branch and parallel measurement enabled for every
first-party source scope plus the explicit test, vendored-dependency, cache,
build-output and generated-payload exclusions. It renders a measurement-local
rcfile whose sources are absolute workspace paths, exports
`COVERAGE_PROCESS_START`, `COVERAGE_RCFILE` and a measurement-local
`COVERAGE_FILE`, runs `coverage run -m pytest tests/ -q --ignore=tests/e2e-ui`,
combines every parallel data file (including child Python processes started
through the installed `a1_coverage.pth` hook), and writes a raw coverage JSON
report, a human report, pytest JUnit XML, a measurement log and a manifest under
`.devin/verification/coverage-baseline-<label>/`.  The manifest records the
exact commands, return codes, pytest test/failure/error/skip counts,
startup-hook state and parallel data-file evidence rather than asking the
reader to infer whether subprocess coverage was active.  The ignore is deliberate
scope definition, not suppression: `tests/e2e-ui` is the separate installed-package Playwright
acceptance suite documented in its own README. It targets an already
installed service through HTTP in an isolated environment, so it cannot measure
this checkout's Python execution and its private acceptance harness must not be
imported as the ordinary suite's top-level `conftest` module. Browser tests that
launch this checkout in-process remain inside the coverage-measured suite.
The default is strict: a nonzero pytest exit fails measurement.  The explicit
allowance mode permits only pytest exit 1 (ordinary test failures), never usage,
collection interruption, internal-error or no-tests exits.  The external
baseline gate uses `--allow-test-failures` because the coverage-instrumented
broad suite is larger than the strict regression core and is a measurement
workload, not a release-clean certification suite.  The allowance never means
the failing tests passed: exact counts remain explicit in the JUnit evidence,
measurement log and final documentation, and unrelated host or product failures
must not be mislabeled as belonging to one already-known stale-contract family.
Coverage execution, data-combination and report-generation failures remain hard
errors in both modes.

The command then distills two machine-readable inventories in the same CSV
shape as the original sample pair. Distillation is fail-closed inventory
validation, not a trusting export: rows outside the workspace (including
ephemeral installer payload copies) and rows outside the declared first-party
scope are excluded, duplicate canonical module rows are errors, all 407 current
first-party source files must appear exactly once even when uncovered, and the
aggregate totals are recomputed from the filtered canonical rows rather than
inherited from a contaminated raw report:

- `docs/test-coverage-inventory-<label>-modules.csv`
- `docs/test-coverage-inventory-<label>-functions.csv`

It reconciles the original sample-derived extension queue against the fresh
function inventory and writes:

- `docs/test-coverage-extension-items-<label>.csv` — the refreshed actionable
  grouped queue;
- `docs/test-coverage-reconciliation-<label>.csv` — one auditable row per
  original target function with sample/full percentages and status;
- `docs/test-coverage-baseline-<label>.json` — machine-readable reconciliation
  totals and row/target status counts.

Rows whose only motivating evidence is exactly the stratified-sample candidate
note are closed only when every named target reaches at least 85% combined
line/branch coverage in the full-suite inventory.  Partially covered sample-only
rows are retained with their target list narrowed to unresolved functions.
Rows carrying defect, security, permission, journey or other behavioral
evidence are never deleted merely because the numeric target is now met; they
remain actionable as behavior rows.  Missing or renamed functions are explicit
inventory mismatches, not silent closures.  This baseline workload is
heavyweight and belongs in external verification, not inside implementation
agents.

coverage.py 7.18 already emits per-function entries in its JSON report; the CSVs
attached to this plan were derived directly from that JSON without changing
coverage semantics. The first implementation step should repeat the distillation
on the full-suite data and replace these sample CSVs or add a clearly dated full
baseline pair.

## 4. Priority zero — regression-defect-proven extension list

The final regression programme's defect register is in
`~/regression-2.9.0-final/REPORT.md`, section 7. Defects are ordered first
because they are empirical proof of missing or ineffective coverage. “Sample
coverage” values below are the directional values measured above, not full-suite
truth.

### P0-1. Licence activation, parsing and transaction persistence

- **Target functions/behavior:** `testorchestrator/licensing.py:parse`,
  `stored`, `add`, `seed_from_file`, `current_status`, `usable`;
  `system/routes.py:licence_admin`; public activation and installer-seed paths.
- **Sample evidence:** licensing module 79.7%; `parse` 60.8% / 56% branch,
  `stored` 66.7%, `add` 83.3% / 50% branch, `seed_from_file` 73.7%,
  `current_status` 78.3% / 62% branch, `usable` 0%. The route function is 100%
  in the sample because the new focused regression ran, but helper branches are
  not adequately covered.
- **Untested behaviors:** malformed/tampered/wrong-key licence branches, multiple
  stored licence selection, expired/not-yet-valid state rendering, audit failure
  rollback, seed-file duplicates/invalid rows, empty/corrupt stored state, and
  persistence across process/application restart.
- **Required test type:** pytest-bdd admin activation flow for valid, expired,
  not-yet-valid and rejected licences; plain unit tests for cryptographic parse
  and status/selection branches and forced audit-write rollback.
- **Regression evidence:** D-WIN-013 — admin activation flashed success while
  never committing the licence. This is exactly the class of defect that branch
  coverage must prevent from regressing.

### P0-2. Mandatory audit reasons, audit writes and audit failure handling

- **Target functions/behavior:** `audit_foundation.require_submitted_reason`,
  `submitted_reason`, `write_audit_record`, `_write_audit_record`,
  `audit_write_failed`, `_monotonic_audit_time`;
  `system/routes.py:audit_reason_policy_save`, `approve_hostkey`,
  `issue_bb_secret`, runner toggle/remove forms; every destructive or security
  relevant form using mandatory reasons.
- **Sample evidence:** `write_audit_record` 33.3% / 0% branch, `audit_write_failed`
  0%, `audit_reason_policy_save` 0%, `approve_hostkey` 69.2% / 50% branch,
  `issue_bb_secret` 88.9% but only 50% branch. `require_submitted_reason` now
  executes in the focused UI suite, but failure/alarm branches remain shallow.
- **Untested behaviors:** missing/blank/oversized reasons, embedded legacy reason
  extraction, policy save validation, clock anomaly ordering, audit-write failure
  rollback/alarm behavior, and every form's render-submit-persist cycle rather
  than isolated helper calls.
- **Required test type:** pytest-bdd flows for worker password issue and SSH
  host-key approval through the unmodified UI; plain unit tests for reason-policy
  parsing, audit-time monotonicity and forced write failures. Repair the stale
  `test_execution_targets.py` posts as part of this row so the old contract no
  longer fails for the wrong reason.
- **Regression evidence:** D-LNX-004 and D-LNX-005 (mandatory-reason inputs absent
  from real UI forms), D-WIN-002 (false backwards-clock audit anomalies), and the
  two failing stale execution-target tests measured here.

### P0-3. Portable repository identity, Git synchronization and discovery failure

- **Target functions/behavior:** `repo_paths.repo_path_spellings` and
  `clean_repo_path`; `gitsync.sync_binding`, `discover_project`, `list_test_cases`,
  `list_test_suites`; `portal/routes.py:sync_binding`; framework-project root
  normalization; dispatch snapshot path capture; reporting/release/traceability
  canonical comparisons.
- **Sample evidence:** `repo_path_spellings` and `clean_repo_path` are 0%;
  `gitsync.sync_binding` 0%, `discover_project` 57.1% / 50% branch,
  `list_test_cases` 83.3% / 75% branch, `list_test_suites` 73.3%;
  `portal/routes.py:sync_binding` 0%; `dispatch._snapshot_suite_path` 0%;
  `reporting/queries._apply_collection_filter` 0%.
- **Untested behaviors:** legacy backslash reuse and normalization, direct and
  parent/subdirectory bindings, canonical containment rejection, discovery failure
  state preservation, sync route error/audit outcomes, execution snapshots and
  release/report matching across mixed separators.
- **Required test type:** pytest-bdd Git binding/sync flow with a Katalon-style
  repository and a legacy Windows-row scenario; plain unit tests for canonical
  helper spellings, containment, adapters, discovery exception paths and dispatch
  snapshot serialization.
- **Regression evidence:** D-WIN-014 (repo-relative Windows backslashes), the
  related but distinct D-WIN-003 storage-key separator family, and D-LNX-008
  (`NameError` masked discovery failure and risked inventory loss).

### P0-4. Backup archive scope, validation and restore transaction behavior

- **Target functions/behavior:** `backup.collect_tm_files`,
  `tm_storage_manifest`, `create_backup`, `_validate_tm_section_completeness`,
  `_validate_tm_file_completeness`, `decrypt_backup`,
  `_prepare_tm_sections_for_restore`, `_restore_tm_files`, `apply_restore`;
  `system/routes.py:backup_create`, `backup_restore_stage`,
  `backup_restore_apply`.
- **Sample evidence:** backup module improved to 80.0% after the backup strata,
  but key branches remain below target: `tm_storage_manifest` 60%,
  `create_backup` 78.9% / 50% branch, section completeness 57.1%, file
  completeness 72%, `apply_restore` 68.8%. Route functions are only partly
  sufficient: `backup_create` is 75% and `backup_restore_apply` 66.1% combined,
  while `backup_restore_stage` reaches 89.3% combined but only 75% branch — the
  latter passes the mechanical floor yet still lacks enough defect-behavior
  branch evidence to close this row.
- **Untested behaviors:** all 69 TM sections present exactly once, local/default
  attachment payload embedding, external destination warnings, malformed checksums,
  incomplete TM payload refusal, passphrase failure, pre-v2 compatibility,
  restore-mode replacement/merge semantics, active-admin protection, maintenance
  token lifecycle, and post-restore evidence report completion.
- **Required test type:** pytest-bdd administrator backup/restore round trip and
  incomplete-archive refusal; plain unit tests for manifest/file validation,
  encryption/decryption failure branches, safe path handling and section ordering.
- **Regression evidence:** D-WIN-005 — backup/restore omitted Drumlin module data
  and attachment payload completeness. Backup scope defects are silent data-loss
  defects, so happy-path archive creation is insufficient.

### P0-5. Upgrade, rename migration, alembic rollback and PostgreSQL migration

- **Target functions/behavior:** `scripts/provision_buildbot.py` link rewriting
  and upgrade orchestration; `install_identity.plan_path_rename`,
  `execute_path_renames`, `plan_linux_rename`, `execute_linux_rename`,
  `unregister_legacy_systemd_units`; `pgmigrate` copy/recovery/progress functions;
  alembic `upgrade()`/`downgrade()` operations in `migrations/versions/`.
- **Sample evidence:** `install_identity` 64.4%; `execute_linux_rename`,
  `execute_path_renames`, `plan_path_rename` are 0%, `unregister_legacy_systemd_units`
  15.8%. `pgmigrate` is 10.5% with most copy/recovery functions at 0%. Scripts and
  migration files are not yet inside the measured source set.
- **Untested behaviors:** absolute/relative symlink and junction migration,
  already-migrated idempotence, path replacement in tac/run-spec/dispatcher JSON,
  rollback after partial migration, sequence restoration, batch copy type adaptation,
  interrupted target recovery, downgrade constraint rebuilds, PostgreSQL/SQLite
  differences, and secret/settings preservation.
- **Required test type:** plain unit/integration tests dominate because these are
  filesystem/database subprocess contracts; add a small pytest-bdd operator upgrade
  scenario only for the visible “unassisted upgrade succeeds” behavior.
- **Regression evidence:** D-WIN-004 and D-WIN-010 (unassisted upgrade and migrated
  absolute `master.cfg` symlink) and D-LNX-009 (SQLite rollback constraint failure).
  These defects cross process and schema boundaries, so route-level tests cannot
  cover them.

### P0-6. Windows tray/service state and Cheroot TLS lifecycle

- **Target functions/behavior:** `packaging/windows/bb-worker-payload-src/worker-tray.py`
  process inventory, `_worker_process_state`, `_has_worker_process`, `_state`,
  `is_running`, `_schtasks`, menu/status refresh; `frontend.serve`,
  `serve_production`, `_AbortResilientHTTPConnection._close_kernel_socket`;
  service-control helpers.
- **Sample evidence:** worker-tray is outside the current coverage source even
  though its focused tests pass. `frontend` is 60%; `_close_kernel_socket` is 100%
  in the focused sample, while `serve` is 64.2% / 50% branch and `serve_production`
  is 0%.
- **Untested behaviors:** accessible/inaccessible process image branches, exact
  install path matching, lookalike rejection, scheduler fallback, stdin detachment,
  theme/DPI-independent status refresh, unexpected socket errors, redirect listener
  shutdown, repeated partial TLS handshakes and worker continuation.
- **Required test type:** plain unit tests for Toolhelp/scheduler/socket state
  branches with platform fakes; pytest-bdd operator-facing worker-state scenario
  for running/stopped/scheduler-denied behavior where the harness can represent it;
  live socket integration tests retained as plain pytest.
- **Regression evidence:** D-WIN-006 (tray misreported a running worker across
  sessions) and D-WIN-011 (aborted TLS connections permanently killed the web tier).

### P0-7. Network settings, certificate import/generation, naming and provenance

- **Target functions/behavior:** `system/routes.py:save_address`, `save_ports`,
  `generate_certificate`, `import_certificate`, network apply/rollback helpers;
  `network.effective_allowed_hosts`, `port_needs_privilege`; `certs.import_pem`,
  `san_covers_host`, metadata parsing; `/api/v1/ping` deployed-version/build
  fallback; server header and certificate identity naming.
- **Sample evidence:** `save_address` reaches 88.5% combined but only 67%
  branch after the network sample, so the numeric floor does not close the
  defect-behavior row; `certs` module 42.7%, with `import_pem` and
  `san_covers_host` 0%; `network` module 92.4% but still has small uncovered
  branches. Certificate and provenance route branches need full-suite
  confirmation.
- **Untested behaviors:** invalid address/port combinations, rollback/apply
  failure, SAN wildcard/IP matching, malformed PEM chains and keys, legacy-name
  regression, release.json fallback when source-tree metadata is unavailable and
  preservation of existing customer certificates during upgrade.
- **Required test type:** pytest-bdd administrator network/certificate configuration
  flows; plain unit tests for SAN/PEM/address parsing and ping metadata fallbacks.
- **Regression evidence:** D-LNX-001/D-WIN-009 (network save HTTP 500),
  D-LNX-002/D-WIN-008 (empty deployed provenance), D-LNX-003/D-WIN-007
  (legacy naming in generated certificates/headers).

### P0-8. Release artifact and package completeness

- **Target functions/behavior:** `build-scripts/build_linux.py`,
  `build_windows.py`, `_common.py`, `scripts/build_bundle.py`,
  `scripts/build_linux_installer.py`, `scripts/validate_package.py`; include/exclude
  policy evaluation, manifest generation, corresponding-source copying, example
  extension/build asset inclusion and packaged-test consistency.
- **Sample evidence:** these files were outside the `testorchestrator/` measurement.
  `tests/test_report_export_packaging.py` passed but exercises only a narrow contract.
- **Untested behaviors:** required source archives survive broad `*.tar.gz` exclusions,
  manifest/payload/installed trees agree, Windows payload completeness gate cannot
  falsely block or pass, documented example assets are included, and packaged tests
  match the shipped mandatory-reason behavior.
- **Required test type:** plain unit tests for pure include/exclude/path policy;
  integration tests for manifest construction; one pytest-bdd release-build scenario
  only where the scenario adds readable operator value. Do not require a full installer
  build for every unit branch.
- **Regression evidence:** D-LNX-010 (fpdf2 corresponding-source archive omitted),
  D-WIN-001 (Windows payload-completeness gate blocked the first build), D-LNX-006
  and D-LNX-007 (packaged assets/test consistency).

### P0-9. Manual document build locale independence

- **Target functions/behavior:** `Manuals-Doc/build_manual_pdfs.py` Markdown
  reading, HTML writing, outline-title extraction, release metadata and `pdfinfo`
  decoding; static UTF-8 encoding guards.
- **Sample evidence:** focused `tests/test_tm_manual_docs.py` passed 12/12, but
  the manual builder is outside the measured coverage source and therefore has no
  honest percentage here.
- **Untested behaviors:** forced non-UTF-8 locale child process, UTF-8-only punctuation
  and emoji, PDF outline extraction failure, missing tool handling, write-error
  behavior and locale-independent release metadata.
- **Required test type:** plain unit/subprocess tests; a pytest-bdd flow is not
  useful for this non-interactive builder beyond a single release-documentation
  scenario if one is already present.
- **Regression evidence:** D-WIN-012 — cp1252 locale defaults failed on UTF-8
  manuals.

## 5. Priority one — broad functional areas after defect rows

Execute these only after the P0 defect families have real branch coverage. The
module/function CSVs are the complete detailed inventory; this table groups the
work into coherent vertical slices so tests can share fixtures and scenarios.

| Priority slice | Candidate sample evidence | Target behavior | Required test type |
|---|---|---|---|
| Core automation portal and dispatch | `portal/routes.py` 17.6%, `dispatch.py` 13.6%, most dispatch functions below target | project/binding creation, inventory synchronization, execution launch/cancel/collect, result ingestion, stale inventory handling, idempotent retries | pytest-bdd operator flows for binding→sync→dispatch→result; unit tests for state machines, path handling, parsing, error recovery |
| Reporting and exports | `reporting/` package 7.4%; `builder`, `chart_render`, `exports`, `rollup` all 0% in sample; `queries.py` 9.4% | report query correctness, permission scoping, rollup/count semantics, CSV/DOCX/XLSX/PDF export content, chart rendering, empty/large data behavior | unit tests for query/render/export functions; pytest-bdd report generation/download flows |
| TM specification and versioning | `tm/spec_routes.py` about half-covered in sample but many branches/functions low; models high but not target-complete | suite tree, case CRUD, immutable versioning, review workflow, deletion protection, bulk operations, search criteria | pytest-bdd spec authoring/review/versioning journeys; unit tests for model/version transition validation |
| TM manual execution and assignments | `tm/exec_routes.py` 56.9% in sample with many evidence/signature/bulk branches low | build/platform selection, step evidence, immutable results/corrections, dependency enforcement, bulk entry, assignment workload | pytest-bdd J1-style execution journey; unit tests for result ordering, validation, file/evidence rollback |
| TM copying, import/export, XML and document generation | `requirement_copy` 8.8%, `plan_copy` 9.1%, `xml_import` 10.8%, `xml_export` 9.3%, `document_builders` 8.5% | dry-run/copy dependency matching, origin tracking, CSV/XML round-trip, malformed input refusal, large document jobs | pytest-bdd copy/import/export/document flows; unit tests for mapping, validation, cycle/dependency logic |
| TM requirements, ERS, link bridge and intake | `ers_svc` 10.2%, `intake_svc` 10.7%, `link_reports` 0% sample candidate | requirement versions/coverage, external sync preview/apply, automated result publication, release readiness, broken-link behavior | pytest-bdd J2/J3/J6 journeys; unit tests for idempotence, mapping, conflict and stale-link semantics |
| TM REST API surface | `tm/api_routes.py` 41.2%, 375/503 functions below target in sample | token auth, error shape, permission scoping, validation, pagination/filtering, audit-reason enforcement, OpenAPI truthfulness | plain unit/API-client tests for every endpoint family; pytest-bdd only for representative end-to-end API consumer workflows |
| Storage, attachments and object stores | `storage.py` 25.7%, `tm/storage_svc.py` 40.1%, Azure/S3/GCS branches mostly 0% in sample | portable object keys, checksum-verified copy/migration, deletion safety, backend errors, approved root containment, resumability | unit tests with fake backends/filesystem; pytest-bdd attachment upload/migration/restore flow |
| Authentication, SSO, LDAP, SAML/OIDC and permissions | `auth` package 33.8%, `sso_routes` 11.3%, `ldap_client` 7.1%, `saml_sp` 0% sample candidate | login throttling, external identity mapping, linking/lockout, role translation, CSRF/session behavior, fixed permission matrix and private-project 404s | pytest-bdd sign-in/external identity journeys where fake IdP/directory exists; unit tests for mapping, token/crypto, permission negative cases |
| Operational logs, validation, alarms and audit review | several zero/low modules including validation/API sections in `tm/api_routes.py` | audit sealing/verification, export/retention/legal hold, installation verification, baselines, periodic review, alarms and signatures | unit tests for integrity/crypto/retention state; pytest-bdd administrator review/validation flows |
| Framework adapters and discovery edge cases | `discovery` sample high at 78.4% due focused file, but adapters package only 24.0% | every framework adapter's discovery parsing, missing metadata, path normalization, collection idempotence and failure preservation | mostly plain unit tests per adapter; one pytest-bdd sync flow per representative framework family |
| Installer/service/platform operational scripts | outside measurement | install/upgrade/service start-stop/status, Linux/Windows differences, idempotence and failure diagnostics | plain subprocess/unit tests; pytest-bdd operator lifecycle scenarios only for stable high-level paths |

## 6. pytest-bdd behavioral flow backlog

The first feature files should encode these user-visible flows, in this order:

1. **Licence activation:** valid, expired, not-yet-valid and tampered licences;
   success state persists across restart; audit failure refuses activation.
2. **Mandatory reasons:** worker password reissue and SSH host-key approval render
   reason inputs, reject omission and persist audited outcomes.
3. **Repository synchronization:** bind/sync a repository, enumerate POSIX logical
   paths, reconcile a legacy backslash row and preserve inventory on discovery
   failure.
4. **Backup/restore:** create a complete TM backup, restore it, reject an
   incomplete/corrupt archive and preserve evidence/report state.
5. **Manual TM project end to end:** functional-spec journey J1 — create project,
   suites/cases, import, plan/build/assignments, execute with evidence, report and
   export.
6. **Link bridge:** functional-spec journeys J2, J3 and J6 — link later, publish
   automated results, combined readiness, stale automation becomes Broken without
   data loss.
7. **Module/workspace switching:** functional-spec journeys J4/J5 with permission
   negative cases.
8. **Network/certificate administration:** save valid/invalid network settings,
   generate/import certificate, preserve/rollback safely.
9. **Copy/exchange:** dry-run then copy across projects, CSV/XML round-trip and
   malformed-input refusal.
10. **Report/export:** generate permission-scoped reports and download exported
    formats with correct content.

Each scenario must cite the defect ID or acceptance journey motivating it in a
comment. Step implementation should use real database state and real Flask routes;
mock only external systems (SSH, IdP, object storage, Buildbot) at their boundary.

## 7. Execution rules for the implementation row

1. Add the exact dependency/scaffolding changes first, then run a full-suite
   coverage baseline under the memory cap before pruning candidate rows. Keep the
   sample CSVs as historical evidence; do not overwrite them with incompatible
   semantics.
2. Work P0 rows in the order shown. Within each row, write the failing behavioral
   or unit test first where practical, then extend implementation only when the
   test exposes a real product gap. Coverage extension must not become a product
   refactor row.
3. After each vertical slice, run only the focused test file(s) in the
   implementation agent. Heavy full measurements go through the memory-capped
   verification path.
4. A row is complete only when every named function reaches 85% combined
   line/branch coverage in the measured data or has a written per-function
   justification (for example a platform-specific defensive branch genuinely not
   reachable on the supported test host). “Covered by accident” without an
   assertion does not count.
5. Keep permission and visibility negative tests mandatory. In particular,
   private-project non-member access remains 404 and fixed TM roles are never
   weakened to make a test convenient.
6. If the scope cannot finish in one implementation row honestly, continue in
   priority order and queue continuation rows. Do not flatten the requirement by
   measuring only easy helper modules.
7. The complete below-target inventory is the function CSV; the executable
   work queue is the extension-items CSV. Do not manually copy either into
   prose. Refresh both from full-suite measurements as rows are completed so
   the plan remains data-driven, while retaining this dated sample as the
   original baseline evidence.

## 8. Known measurement caveats and open work

- The 2026-12-31 sample is not a full-suite measurement and must not be quoted as
  final coverage. It is retained because it is honest, reproducible and already
  exposes branch gaps in defect-critical code.
- In the original sample, `scripts/`, `build-scripts/`, `Manuals-Doc/`, worker
  payload source, alembic operations and `tools/` had no percentages. Their
  function counts are in section 1 so they are not silent scope gaps; the
  repeatable full baseline is required to measure them together with the root
  entrypoints.
- Subprocess coverage requires `COVERAGE_PROCESS_START` and `coverage combine`;
  without that, migration/build subprocess tests falsely appear uncovered.
- Monkeypatching can hide real code from the measurement even when tests pass.
  In particular, the conftest autouse `_test_licence` monkeypatch stubs
  `licensing.usable`, which is why that function reports 0% in the sample despite
  licence-focused tests passing. T149 must add direct tests for such functions or
  selectively disable the broad stub; similar monkeypatch-hidden coverage must be
  reviewed rather than treated as proof of missing runtime behavior.
- JavaScript/browser behavior is outside coverage.py. Browser regressions remain
  separate evidence; pytest-bdd flows should use server-side assertions unless a
  browser behavior is the actual target.
- The two stale `test_execution_targets.py` failures observed during sampling are
  the first test-consistency repair item. Do not silence them by deleting the
  tests; update them to the mandatory-reason contract and retain their original
  toggle/host-key behavior assertions.

## 9. Implementation progress

### 2026-12-31 — first licence slice

The first implementation slice added the planned development dependencies,
`.coveragerc`, the `tests/bdd/` feature layout and inclusion of pytest-bdd
behavioural files in external regression verification. Licence administration
is the first defect-driven vertical slice: behavioural scenarios cover valid
activation with restart/audit persistence, expired and not-yet-valid states,
tampered-code rejection and audit-failure atomic refusal; focused unit tests
cover parsing rejection branches, corrupt stored-state shapes, duplicates,
installer seeds, stored-row re-verification, real usability and the licence
compatibility route.

Focused sequential branch measurement over the new licence tests plus the
existing activation-persistence regression file reports every P0-1 target
function (`parse`, `stored`, `add`, `seed_from_file`, `current_status`,
`usable`, `licence_admin` and `licence_resume`) at 100% combined line/branch
coverage. The licensing module measures 99%; `_load_production_key` measures
90.9%, with only the defensive absent-production-key-file branch untaken.
That remains above the 85% floor and is not a silent gap. This focused
measurement is not the full-suite baseline required above; T149A owns that
baseline and T149B-T149T carry the remaining prioritized implementation
slices. No claim of whole-program coverage completion is made here.

Finalize validation independently reran the focused measurement over the two
new licence test files plus the existing activation-persistence regression
file: 30 passed in 25.07s. `testorchestrator/licensing.py` measured 99.479%
combined coverage (100% statements, 97.826% branches); all P0-1 target
functions and the two licence administration route functions measured 100%,
with only the defensive absent-production-key-file branch partial in
`_load_production_key` (90.909% function coverage, still above the floor).
External heavyweight verification passed with the behavioural files included
in the permanent regression core: 1221 passed, 7 skipped in 1061.36s, plus
syntax, template-parse, fresh-migration and zero-finding static-analysis
gates recorded in `.devin/verification/T149.log`.

### 2027-01-01 — repeatable first-party baseline repair

The first full-baseline implementation exposed a scope defect during semantic
review: coverage.py re-resolved the relative `testorchestrator` source inside a
subprocess whose working directory was a generated installer payload copy, so
the ephemeral copy entered the inventory alongside the editable package. The
baseline tool now renders a measurement-local rcfile with every source anchored
to the absolute workspace path, extends discovery to the non-package
`Manuals-Doc/capture` and `tools/ingest-client` trees plus the root entrypoints
through the root source, and keeps tests, vendored dependencies, caches, build
output and generated payload trees explicitly omitted.

Inventory distillation is now fail-closed: only declared editable first-party
files are eligible, files outside the workspace or scope are excluded with
counts recorded in the machine report, duplicate canonical module rows are
errors, and every declared source file must be present exactly once even at 0%
coverage. Aggregate totals are recomputed from the filtered canonical rows.
Implementation feedback was limited to the permitted focused infrastructure
suite plus a focused coverage measurement smoke; that smoke distilled exactly
407 canonical modules and 7,286 functions with all seven `Manuals-Doc` files
and all three root entrypoints present and no `/tmp` payload-copy or `tests/`
rows. The full-suite baseline percentages and reconciliation artifacts remain
the responsibility of the external heavyweight verification run and are not
claimed here.

External heavyweight verification completed this repair on 2027-01-01. The
`full-2026-12-31` label names the 2026-12-31 sample queue being reconciled; the
machine report's `generated_at` field is the authoritative measurement time.
The strict regression core first passed cleanly: 1,234 passed, 7 skipped and
214 warnings in 953.46 seconds, following the repair of the licence-persistence
test's hard-coded 2027 future window (production licensing already used the
correct half-open validity instants).

The coverage-instrumented broad suite then ran `tests/` with only the external
installed-package `tests/e2e-ui` acceptance tree excluded. It completed 3,153
tests in 3,007.98 seconds: 3,076 passed, 25 failed, 36 skipped and 16 errored.
This is deliberately measurement evidence, not a clean full-suite certification.
The 16 errors were host-environment Playwright startup errors because the
Chromium headless-shell executable was not installed. The 25 failures spanned
unresolved broad-suite contracts and behaviors: artifact-store/database/report
form mutations now rejected without mandatory audit reasons, scheduler
audit-event behavior, time-sensitive licence and timezone expectations,
monkeypatch signature drift in migration and process-contention tests,
normalizer renewal-cap/ownership behavior, the stale plan-removal route
inventory and the installer-payload source assertion. Those
failures mean the percentages are honest lower-bound execution evidence: code
after a failing assertion did not run, so a below-target result is an actionable
measurement gap rather than proof by itself that no passing test could ever
cover it. They are preserved in the JUnit XML and measurement log rather than
hidden or reassigned without evidence.

Subprocess measurement was active through the installed `a1_coverage.pth`
startup hook. Sixty-seven parallel data files existed before combine; coverage
combined 32 files and skipped 35. Focused infrastructure tests additionally prove a real child Python process contributes the opposite
branch through `COVERAGE_PROCESS_START`. Distillation produced exactly 407
canonical editable-source modules and 7,286 functions with no duplicate module
rows, no `/tmp` installer-payload-copy rows and no test rows. Raw coverage rows
for `deploy/buildbot/master.cfg` and `migrations/env.py` were observed but
excluded as outside the declared scopes in section 1; the machine report records
that exclusion explicitly instead of silently dropping it. Recomputed canonical
coverage is 76.7778% combined line/branch (79.5774% statements, 67.6125%
branches) over 77,419 statements and 23,648 branches.

Reconciliation consumed all 225 original sample-derived rows and all 5,562
original target entries. It closed 5 pure sample-candidate rows because every
target reached the numeric target, retained 17 defect/behavior rows even when
numerically covered, refreshed 220 actionable grouped rows, found 2,720 targets
at or above 85% and 2,842 below target in this baseline, and found zero missing
target names. The refreshed row queue remains a reconciliation of the original
sample-derived queue, not a claim that the whole coverage programme is complete;
the newly measured non-package inventories are the input evidence for the
outside-sample scopes already assigned to later slices. No mass test-writing or
whole-program coverage completion is claimed by this infrastructure row.

### 2027-01-01 — P0-2 mandatory-audit-reason first implementation slice

T149B implemented the defect-critical core of the mandatory-audit-reason row
rather than claiming the entire two-module item. The new focused unit tests in
`tests/test_tm_audit_reason_coverage.py` cover form/JSON reason extraction,
missing/blank/short/oversized and non-string reasons, administrator-added
mandatory codes and pre-migration fallback, legacy embedded `reason:` detail
compatibility, catalogue/outcome validation, monotonic clock decision logic,
audit-write alarm and operational-log fallback behavior, write-failure atomic
refusal, audit reason-policy add/remove/idempotent validation, external
seal-anchor validation and the runner toggle/remove/security-action permission
boundaries. The stale `tests/test_execution_targets.py` contract was repaired
by adding the now-mandatory reasons to the original toggle/remove/host-key
posts while preserving the original runtime-binding, active-execution and
fingerprint-pinning assertions.

The pytest-bdd journeys required by this slice live in
`tests/bdd/features/execution_target_audit_reasons.feature` and
`tests/bdd/test_bdd_execution_target_audit_reasons.py`. They render the real
infrastructure forms, verify that the mandatory reason control is visible,
submit and persist worker-password reissue and SSH host-key approval with their
audit reasons, and prove missing/blank reasons atomically preserve the existing
password or unpinned host key. No product implementation change was needed:
the slice confirms the existing mandatory-reason behavior and repairs stale
test expectations.

Implementation feedback was sequential and memory-capped. The four focused
coverage-instrumented files passed 45 tests in total:
`tests/test_tm_audit_reason_coverage.py` 16 passed,
`tests/bdd/test_bdd_execution_target_audit_reasons.py` 4 passed,
`tests/test_execution_targets.py` 13 passed and
`tests/test_tm_audit_integrity.py` 12 passed. After combining those sequential
coverage runs, the core measured functions were: `mandatory_reason_codes`,
`submitted_reason`, `require_valid_reason`, `require_submitted_reason`,
`extract_embedded_reason`, `write_audit_record`, `audit_write_failed`,
`_monotonic_audit_time`, `validate_event_code` and `_validated_outcome` at
100% combined line/branch coverage; `_write_audit_record` at 91.43% with only
the defensive first-write bootstrap ordering guard at lines 1310-1311
unexecuted; and route functions `audit_reason_policy_save`,
`audit_integrity_config_save`, `toggle_runner`, `remove_runner`,
`approve_hostkey` and `issue_bb_secret` all at 100%. This is focused evidence
for the implemented slice, not a refreshed full-suite baseline.

The original P0-2 CSV item also contains broad audit-object/change-capture
helpers and many unrelated administration forms. Those were too large for one
honest implementation row and are explicitly queued as T149B1-T149B4 before
T149C: audit-foundation helper/correlation coverage; API token, webhook,
integration/reporting and operational-log forms; user and credential-store
lifecycle forms; and alarm/time/restart/module/workspace-settings forms. No
whole-P0-2 coverage completion is claimed by this slice.

Independent final verification PASSED at 2027-01-01T04:20:10+01:00:
py_compile of the 3 changed Python files, all-template Jinja parsing and the
fresh-SQLite migration chain passed; the memory-capped regression core passed
1254 tests with 7 skipped and 230 warnings in 964.59 seconds; and the
memory-capped SonarLint gate scanned 535 files with 0 file errors and
0 diagnostics, with the 3 changed Python files in scope. That gate is
regression/static-analysis evidence and does not replace the focused branch
measurement above. Execution evidence is Linux-hosted Flask test-client,
unit and pytest-bdd coverage rather than a live multi-browser, packaged
installer or native Windows rehearsal.

## T149B1 audit-foundation change capture/correlation helpers

Finalized slice: the remaining audit-foundation helper coverage row now has
behavior-first coverage in `tests/test_tm_audit_foundation_helpers.py` for
scalar/container/enum/portable and oversized change serialization, malformed
stored change payloads, sequence-counter bootstrap/allocation failure behavior,
request/session/token correlation, mapper/table/primary-key/project inference,
capture-error merging, composite-key fallbacks, source inference, chain-start
failure handling and legacy/current actor-footprint retention checks. The
implementation also corrected sequence-counter bootstrap dialect detection to
use the active SQLAlchemy session bind; the PostgreSQL branch is asserted
through its emitted conflict-safe insert shape in a unit test, not through a
live PostgreSQL service.

Sequential memory-capped implementation feedback passed `py_compile` for the
two changed Python files and `git diff --check`. Focused coverage-instrumented
checks were run strictly sequentially: the new helper file 17 passed in
10.92 seconds, `tests/test_tm_audit_reason_coverage.py` 16 passed in
12.88 seconds, `tests/test_tm_audit_foundation.py` 49 passed in 48.60 seconds
and `tests/test_tm_audit_integrity.py` 12 passed in 11.50 seconds. Combining
those four focused coverage runs measured all 26 row-named helper functions at
100% combined line/branch coverage. The evidence set also included overlapping
T149B reason/write/validation targets and adjacent audit helpers; all
44 distinct audit functions in the measurement set were at 100% combined
line/branch coverage, so no uncovered per-function remainder needed
justification in this slice. `testorchestrator/audit_foundation.py` measured
97.81% as a whole in this focused evidence set.

Independent final verification PASSED at 2027-01-01T06:04:07+01:00:
py_compile of the 2 changed Python files, all-template Jinja parsing and the
fresh-SQLite migration chain passed; the memory-capped regression core passed
1271 tests with 7 skipped and 230 warnings in 985.62 seconds; and the
memory-capped SonarLint gate scanned 536 files with 0 file errors and
0 diagnostics, with the 2 changed Python files in scope. That gate is
regression/static-analysis evidence and does not replace the focused branch
measurement above.

This row does not close the whole original P0-2 item:
administration/API-token/webhook/integration, user/credential lifecycle and
operational settings forms remain queued as T149B2-T149B4 before T149C.
Caveats: PostgreSQL evidence is unit insert-statement-shape coverage rather
than live vendor rehearsal; the focused measurement is not a refreshed
full-suite baseline; and execution evidence is Linux-hosted Flask
test-client/unit coverage rather than a live multi-browser, packaged installer
or native Windows rehearsal.

## T149B2 administration integration/reporting/log forms

Finalized slice: behavior-first coverage in
`tests/test_tm_system_integration_reason_coverage.py` exercises administrator
rendering and non-administrator refusal, missing/blank/short reason refusal
before mutation, valid-reason audited persistence, validation failures and
forced audit-write rollback for API-token creation/revocation, webhook
creation/enablement/deletion, integration settings, reporting settings,
operational-log retention and legal-hold changes. The API-token flow pins
one-time bearer disclosure without persisting the plaintext in the token row
or audit payload; webhook coverage includes signing-secret creation and
removal, unsigned endpoints, enable/disable state transitions and
not-found/idempotent boundaries. Operational-log coverage includes category
retention floors, review-state persistence, archive-path configuration and
legal-hold enable/disable transitions with their audit and operational-log
records.

The implementation repaired the missing form controls and fail-closed server
enforcement for API-token creation/revocation and webhook
creation/toggle/delete. Those mutations now validate the administrator reason
before changing state and write structured audit rows with stable object
identity and scalar old/new change data in the same database transaction; an
audit-write failure rolls back the credential, endpoint or signing-secret
change. The integrations page uses the shared confirmation-step reason
component rather than permanent inline reason inputs. Integration, reporting,
retention and legal-hold forms already had the underlying reason enforcement;
this row pins their behavior rather than redesigning them. No schema migration
was required.

Focused evidence is sequential and memory-capped. During implementation the
new file passed 19 tests in 13.60 seconds, the reconciled pre-existing
`tests/test_tm_security_review.py` token-disclosure regression file passed
8 tests, and the shared confirmation-step regression file
`tests/test_tm_reason_confirmation_ui.py` passed 9 tests; Python compilation
and whitespace checks also passed. Finalize re-ran the new file without
coverage instrumentation against the normal compiled SQLAlchemy installation:
19 passed in 13.93 seconds. The focused branch measurement also passed
19 tests in 21.76 seconds and reports all ten row-named targets —
`_submitted_configuration_reason`, `create_api_token`, `revoke_api_token`,
`create_webhook`, `toggle_webhook`, `delete_webhook`, `integrations_save`,
`reporting_save`, `operational_log_retention_save` and
`operational_log_legal_hold_save` — at 100% combined line/branch coverage,
so no per-function uncovered remainder requires justification. This is a
focused branch measurement, not a refreshed full-suite baseline. Coverage
tracing currently trips SQLAlchemy 2.1.10's compiled Cython cache-key path on
this host (`TypeError: 'InternalTraversal' object is not callable` before the
application fixture finishes), so the measurement copy used a temporary
PYTHONPATH shadow of the same installed SQLAlchemy source tree with only its
optional `.so` files removed. That substitution measures this application's
Python route branches; it is not evidence about SQLAlchemy's compiled internals,
and the normal uninstrumented test/regression evidence used the real compiled
installation.

Independent final verification PASSED at 2027-01-01T07:51:15+01:00:
py_compile of the 3 changed Python files, all-template Jinja parsing and the
fresh-SQLite migration chain passed; the memory-capped regression core passed
1290 tests with 7 skipped and 230 warnings in 986.58 seconds; and the
memory-capped SonarLint gate scanned 537 files with 0 file errors and
0 diagnostics, with the 3 changed Python files in scope. That gate is
regression/static-analysis evidence and does not replace the focused branch
measurement above.

This row does not close the whole original P0-2 item: user/credential
lifecycle and remaining operational administration forms stay queued as
T149B3-T149B4 before T149C. Caveats: execution evidence is Linux-hosted
Flask-test-client/unit coverage rather than a live multi-browser, packaged
installer or native Windows rehearsal, and the focused measurement is not a
full-suite baseline.

## T149B3 user and credential-store lifecycle forms

Implementation slice: behavior-first coverage in
`tests/test_tm_user_credential_reason_coverage.py` exercises administrator
rendering and non-administrator refusal, missing/blank/short reason refusal
before mutation, accepted oversized/free-text valid reasons, audited
persistence and forced audit-write rollback for local-user creation,
administrator password reset, deactivation, deletion, lawful-erasure
pseudonymisation, project-access assignment, credential authorization-scope
updates and credential deletion. The user lifecycle assertions include duplicate
and invalid-form boundaries, administrator versus non-administrator project
assignment behavior, self-delete protection, last-active-admin deactivation
protection, audit-footprint deletion conversion into deactivation, hard deletion
of footprint-free accounts, exact stable object correlation and safe scalar
old/new change content. Pseudonymisation coverage proves identity snapshots are
rewritten while the original audit row, stable actor id and audit-trail username
projection remain evidentiary records. Credential coverage includes malformed
JSON and scope-shape refusal, system-managed credential protection, missing-row
idempotence, migration-review clearing, exact scope old/new content and proof
that plaintext credential material never enters audit detail or change payloads.

The implementation repaired the missing shared confirmation-step reason
controls and server enforcement for local-user creation and password reset.
Both mutations now validate the administrator reason before changing state and
write structured object-correlated audit rows atomically with the user change;
forced audit-write failure rolls back the new account or the password/session
invalidation change. Audit change labels deliberately use non-secret semantic
names (`forced_signin_change` and `login_revision`) because the redaction
rules correctly treat field names containing password/session vocabulary as
secret-shaped. Deactivation audit rows now record the actual prior active
state rather than a hard-coded `True`, and credential deletion uses a
`presence` change field so the secret redactor does not erase the lifecycle
metadata. Administrator Manual workflow text now documents the create/reset
reason step; screenshots were not recaptured in this coverage row. No schema
migration was required.

Focused evidence is sequential and memory-capped. The new file passed
18 tests in 16.06 seconds; `tests/test_tm_ui_system_users.py` passed 6 tests,
`tests/test_tm_reason_confirmation_ui.py` passed 9 tests,
`tests/test_infra.py` passed 10 tests and `tests/test_project_access.py`
passed 17 tests. The two browser end-to-end user-creation flows were updated
for the confirmation-step contract and current create-form selectors, but were
not run because browser end-to-end execution is outside this implementation
phase; both files compile. Python compilation passed for the changed Python
files. A focused coverage-instrumented run of the new file passed 18 tests in
22.95 seconds. Seven row-named targets — `create_user`, `reset_user`,
`deactivate_user`, `pseudonymise_user`, `save_user_access`,
`update_secret_scope_route` and `delete_secret` — measured 100% combined
line/branch coverage. `delete_user` measured 93.02% combined coverage
(93.94% statements, 90% branches). Its only uncovered branch is the inner
last-active-admin hard-delete refusal: the self-delete refusal necessarily
runs first, and any other active administrator performing the request is
itself another active administrator counted by the protection query. That
branch is therefore defensive identity-state protection rather than a
behavioral gap reachable through the unmodified permission/session rules.
Coverage tracing on this host trips SQLAlchemy 2.1.10 compiled Cython
cache-key code, so the measurement used the temporary pure-Python shadow of
the same installed SQLAlchemy source tree established for the preceding row;
the normal uninstrumented focused run used the real compiled installation.
This focused measurement is not a refreshed full-suite baseline.

The directly impacted `tests/test_timezone.py` file was also run as a check:
36 tests passed and 2 pre-existing time-sensitive analytics tests failed on
fixed 2026 dates in the now-current 2027 clock, matching the unresolved
time-sensitive broad-suite failures already recorded by the full-suite
baseline row. Those failures are unrelated to the user-creation reason
change; the create-user timezone tests in that file passed.

This row does not close the whole original P0-2 item: remaining operational
administration forms stay queued as T149B4 before T149C. Caveats: execution
evidence is Linux-hosted Flask-test-client/unit coverage rather than a live
multi-browser, packaged installer or native Windows rehearsal, and the
focused measurement is not a full-suite baseline. External heavyweight
verification PASSED on 2027-01-01T09:30:03+01:00: Python compilation of the
seven changed Python files, all-template Jinja parsing and a fresh-SQLite
migration chain passed; the memory-capped regression core passed 1308 tests
with 7 skipped and 291 warnings in 1167.18 seconds; and the memory-capped
SonarLint scan covered 538 files with 0 file errors, 0 diagnostics and a
7-changed-Python-file gate scope.

## T149B4 operational administration forms

Implementation slice: behavior-first coverage in
`tests/test_tm_operational_reason_coverage.py` exercises administrator
rendering and non-administrator refusal, missing/blank/short reason refusal
before mutation, valid-reason audited persistence, validation boundaries and
forced audit-write rollback for system alarm settings, clock-drift monitoring,
controlled service restart, module toggles and per-user workspace/preference
settings. Alarm coverage pins numeric/range validation, persisted aliases and
exact object-correlated old/new values. Time-monitoring coverage pins host/port
and drift-threshold validation plus disable/re-enable behavior. Module-toggle
coverage pins unknown-module/no-op/last-module protection, active-execution
explicit-choice behavior and the audited cancel-and-disable branch.
Workspace-settings coverage pins module-off behavior, invalid preference
refusal, both-workspace removal protection, exact access/role/default/
notification changes and missing-user refusal. Restart coverage uses only
controlled service-manager fakes and temporary files: it covers invalid-form
and reason refusal, unmanaged/invalid/active/duplicate guards, audited
successful dispatch, launch failure cleanup, audit-write failure before file
or service mutation, and generated helper syntax/command content for user,
system and Windows `schtasks` scopes without restarting or requiring host
services.

The implementation repaired the controlled service-restart mutation. The route
now validates its POST form, requires a free-text reason of at least ten
characters before any marker/helper file or service-manager mutation, writes a
structured object-correlated audit row for the service set, and keeps that
audit write ordered before dispatch. File-write or launch failure/exception
rolls back the uncommitted audit transaction and removes both request
artifacts, while a forced audit-sequence failure prevents marker/helper
creation and launch entirely. The System health restart control now uses the
shared audited confirmation step instead of a bare browser confirm, and the
isolated managed-restart rehearsal script submits the same mandatory reason.
Per-user workspace settings already enforced the reason and transaction
boundary; their audit row now carries the stable module-membership event
code.
Module-toggle enforcement already existed, but the active-execution cancellation audit used the legacy
committing writer: cancellation is now staged without committing and the
last-module refusal rolls the session back, so execution cancellation, its
audit row and the module state change share the toggle transaction. Alarm and
clock-monitoring forms already had the underlying enforcement and are pinned
behaviorally rather than redesigned. No schema migration was required.

Focused evidence is sequential and memory-capped. Python compilation passed
for the changed Python files and `git diff --check` is clean. The new focused
file passed 23 tests in 19.28 seconds against the normal compiled SQLAlchemy
installation. The directly impacted shared confirmation UI file passed
9 tests, the time-handling regression file passed 15 tests and the user-access
UI regression file passed 3 tests. The pre-existing service-control test file
was updated to submit the now-mandatory reason but, as a non-`test_tm_*.py`
file, is reserved for external regression verification in this phase.

The focused coverage-instrumented implementation run passed 23 tests in
29.83 seconds.
Finalize independently reproduced the measurement with the same temporary
pure-Python SQLAlchemy shadow: 23 passed in 29.28 seconds.
`system_alarm_settings_save`, `time_monitoring_config_save`,
`restart_services`, `module_toggle` and `save_user_tm_settings` measured
100% combined line/branch coverage. The invalid-form guard is exercised
through a localized forced form-validation failure that does not weaken the
global test security configuration; controlled filesystem-write and
service-manager exception rollback paths are behaviorally covered as well.
No host service was mutated for any measurement.
Coverage tracing on this host trips SQLAlchemy 2.1.10 compiled Cython
cache-key code, so the measurement used the temporary pure-Python shadow of
the same installed SQLAlchemy source tree established for the preceding rows;
normal uninstrumented test evidence used the real compiled installation.
This focused measurement is not a refreshed full-suite baseline.

This completes the decomposed P0-2 mandatory-reason form queue for this row's
scope. External heavyweight verification PASSED at 2027-01-01T11:21:29+01:00:
Python compilation passed for the three changed Python files, the all-template
Jinja parse and fresh-SQLite migration-chain gates passed, the memory-capped
regression core passed 1331 tests with 7 skipped and 291 warnings in
1039.02 seconds, and the memory-capped SonarLint scan covered 539 files with
0 file errors, 0 diagnostics and a 3-changed-Python-file gate scope. During
finalize the Administrator Manual was updated to document the restart control's
mandatory audited reason and service-manager boundary. Caveats: execution
evidence is Linux-hosted Flask-test-client/unit coverage rather than a live
multi-browser, packaged installer or native Windows/service-manager rehearsal;
the focused measurement is not a refreshed full-suite baseline; and no real
host service was restarted by the coverage tests.

## T149C portable repository identity, Git synchronization and discovery failure behavior

Implementation slice: behavior-first coverage in
`tests/test_tm_repository_identity_coverage.py` (39 tests) plus the pytest-bdd
operator journey `tests/bdd/test_bdd_repository_sync.py` /
`tests/bdd/features/repository_sync.feature` (3 scenarios) exercise the P0-3
repository-identity and synchronization surface. Unit coverage pins legacy
backslash spelling reuse and normalization in `repo_paths`, direct and
parent/subdirectory binding listing, canonical containment rejection
(symlink escapes are warned and never inventoried), synchronization
backend-failure honesty (status failed, last-good SHA preserved), HTTPS/SSH
binding credential shapes, export-remote credential resolution, execution
snapshot suite-path precedence and normalization, mixed-separator
collection-filter and release-scope matching, malformed/oversized/empty XML
boundaries, dynamic-suite hint verification, removal-policy
preserved-non-selectable versus deleted-unreferenced reconciliation with
idempotent markers and collection-entry survival, Katalon project-root
detection errors, subdirectory discovery with stale-SHA skip and honest
removal warnings, framework-project warning failure state and
kept/added/removed reconciliation with stable row identity, export evidence
whitelisting/checksum verification, report publication through the public
locked entry point (success, idempotent digest skip, invalid-branch and
not-opted-in refusals, push-failure preservation) and synchronized report
deletion outcomes. The pytest-bdd journeys cover durable audited sync
queueing for an allowed operator, permission refusal without queueing, and
unknown-binding rejection.

The implementation repaired two real defects the coverage exposed. The
export-remote credential was resolved from the wrong settings key
(`git_export_credential` instead of the registered
`git_export_credential_ref`), so a configured credential-store reference was
never applied to authenticated pushes. The synchronization queue route wrote
a bare legacy audit row; it now writes a structured object-correlated audit
record with the binding identity, project lineage and the queued state
change, consistent with the other audited mutations. No schema migration was
required.

Focused evidence is sequential and memory-capped. Python compilation passed
for the changed Python files. The new unit file passed 39 tests in 11.07
seconds and the pytest-bdd file passed 3 scenarios in 2.75 seconds against
the normal compiled SQLAlchemy installation. The focused branch measurement
combined six sequentially measured files — the new unit file,
`tests/test_tm_repo_relative_paths.py` (14 passed),
`tests/test_tm_gitsync_failure_preservation.py` (4 passed), the pytest-bdd
file, plus the pre-existing focused single files
`tests/test_gitsync_remote.py` (7 passed) and `tests/test_report_pub.py`
(12 passed) that already behaviorally cover the definition export/push/
restore and report-publication functions in this row's scope. Every named
target function either measured at least 85% combined line/branch coverage or
has the explicit defensive-remainder justification below:
`dispatch._snapshot_suite_path`,
`portal/routes.py:sync_binding`, both `repo_paths` helpers,
`reporting/queries._apply_collection_filter` and 32 of the 42 named
`gitsync` functions measure 100%. `push_export` measures 89.47% (only the
no-remote-configured refusal line untested in this set), the restore helpers
measure 85.71-91.67%, `sync_framework_project` 96.47%, `delete_report`
97.01% and `parse_collection_detail` 100%. The single remainder below the
floor is `_xml_root` at 84.62%: its only uncovered line is the defensive
`malformed: empty` fallthrough after the iterparse loop, which is logically
unreachable because every XML document either yields a root start event or
raises a parse error — an empty or rootless document raises before the loop
can complete. That line is pure defensive dead-fallthrough protection, not a
behavioral gap. Coverage tracing trips SQLAlchemy 2.1.10 compiled Cython
cache-key code on this host, so the measurement used the documented
temporary pure-Python shadow of the same installed SQLAlchemy source tree;
normal uninstrumented test evidence used the real compiled installation.
This focused measurement is not a refreshed full-suite baseline.

External heavyweight verification PASSED at 2027-01-01T13:13:14+01:00 after
one repair pass. The first regression attempt exposed only
`tests/test_tm_changelog.py::test_290_incremental_entries_are_grouped_for_release_readers`:
the unreleased changelog had reached the 60-top-level-entry reader limit. The
repair consolidated the two related Git-repository fix entries into one
release-note item without changing product behavior, and the final passing
verification then compiled the four changed Python files, passed the
all-template Jinja parse and fresh-SQLite migration-chain gates, passed the
memory-capped regression core with 1373 tests passed, 7 skipped and 291
warnings in 1096.82 seconds, and completed the memory-capped SonarLint scan
of 541 files with 0 file errors, 0 diagnostics and a 4-changed-Python-file
gate scope.

Caveats: evidence is Linux-hosted unit/Flask-test-client/pytest-bdd coverage
rather than live multi-browser, packaged-installer or native Windows
rehearsal; the focused measurement is not a refreshed full-suite baseline.

## T149D backup archive completeness, validation and restore transaction behavior

Implementation slice: behavior-first coverage in
`tests/test_tm_backup_restore_coverage.py` (37 tests) plus the pytest-bdd
operator journeys `tests/bdd/test_bdd_backup_restore.py` /
`tests/bdd/features/backup_restore.feature` (4 scenarios) exercise the P0-4
backup and restore surface. The pre-existing compact Test Management object
graph used by `tests/test_tm_backup_restore.py` was extracted unchanged into
`tests/backup_restore_helpers.py` so the original round-trip tests, the new
unit coverage and the behavioral journeys seed the same projects, suites,
cases, plans, builds, executions, attachment, generated document and baseline
payloads. No product code or schema migration changed.

The unit coverage pins complete table-catalogue inclusion, unmapped-table and
unsortable dependency-graph refusal, stable payload identity, KDF refusal,
file-entry reading, collection of local attachment/document/baseline bytes
and explicit non-embedding of externally stored objects, storage-manifest
missing/error states, backup creation passphrase and payload-size boundaries,
archive magic/version/header/payload-size and checksum rejection, unexpected
or missing payload file names, malformed/truncated/hash-mismatched file
entries, incomplete or unexpected Test Management sections, incomplete file
payloads, oversized/non-JSON decrypted payloads, setup-token lifecycle and
digest/expiry validation, staged-path traversal/cleanup behavior, schedule
re-arm outcomes, restored-row key/schedule/timezone normalization, partial
and pre-coverage backup section handling, safe local payload path refusal and
writing, metadata checksum/size matching and byte validation. Restore tests
cover unknown-section evidence, corrupt format-version refusal before
mutation, row/evidence rollback after local-file metadata failure, preserved
original failure when rollback auditing itself fails, non-rollback integrity
marker failure, restore-mode validation, last-backup metadata handling,
fresh-install backup page availability, administrator create mismatch/error
auditing, cancellation cleanup, invalid staging forms, authorization and
staged-token failures, active-execution deferral, retained staged files after
restore failure, acting-administrator absence after restore and missing
report redirection. The pytest-bdd journeys cover an administrator
downloading a complete Test Management backup, restoring a validated backup
with post-restore evidence, corrupt-archive rejection before mutation, and
non-administrator refusal across backup administration actions.

Focused evidence is sequential and memory-capped. Python compilation passed
for the changed Python files. Coverage-instrumented focused runs passed the
new unit file with 37 tests in 38.74 seconds,
`tests/test_tm_backup_restore.py` with 8 tests in 15.57 seconds,
`tests/test_settings_backup.py` with 16 tests in 24.53 seconds and the
pytest-bdd file with 4 scenarios in 8.10 seconds. Their four sequential
coverage data files were combined for the target measurement. All 33 named
`testorchestrator/backup.py` target functions and all five named backup route
functions in `testorchestrator/system/routes.py` measure 100% combined
line/branch coverage in that focused set, so no uncovered target remainder
requires justification. Coverage tracing trips SQLAlchemy 2.1.10 compiled
Cython cache-key code on this host, so the measurement used the documented
temporary PYTHONPATH shadow of the same installed SQLAlchemy source tree with
only its optional `.so` files removed; this measures this application's
Python branches and is not evidence about SQLAlchemy internals. This focused
measurement is not a refreshed full-suite baseline.

External heavyweight verification PASSED at 2027-01-01T15:09:14+01:00 after
one static-analysis repair pass. The first verification regression command
already passed 1414 tests with 7 skipped and 300 warnings in 1125.60 seconds,
but the initial SonarLint gate failed 13 Major test-shape findings in the new
coverage file (11 `python:S5778` exception-test-shape findings and 2
`python:S9073` composite-assertion findings). Those test-shape defects were
refactored without weakening behavior assertions. The final passing
verification compiled the four changed Python files, passed the all-template
Jinja parse and fresh-SQLite migration-chain gates, passed the memory-capped
regression core with 1414 tests passed, 7 skipped and 300 warnings in
1155.61 seconds, and completed the memory-capped SonarLint scan of 544 files
with 0 file errors, 0 diagnostics and a 4-changed-Python-file gate scope.

Caveats: evidence is Linux-hosted unit/Flask-test-client/pytest-bdd coverage
rather than live multi-browser, packaged-installer or native Windows
rehearsal; backup/restore behavior outside the focused archive transaction
surface remains covered only by pre-existing regression tests and the
external TM regression-core gate rather than a refreshed whole-suite baseline.

## T149E upgrade, install identity, PostgreSQL migration and updater recovery behavior

Implementation slice: behavior-first coverage in
`tests/test_tm_upgrade_migration_coverage.py` (121 tests) plus the pytest-bdd
operator journey `tests/bdd/test_bdd_operator_upgrade.py` /
`tests/bdd/features/operator_upgrade.feature` (1 scenario) exercise the P0-5
upgrade and database-migration surface. The downgrade-guard coverage uses real
temporary Alembic chains, SQLite stamp tables, unreadable database URI files
and subprocess timeout/failure shapes to pin chain parsing, current/newer/
older/unverifiable install verdicts and active-backend selection. Install
identity coverage exercises dynamic Windows ProgramData pairing, canonical
Linux payload/data/config rename planning, custom-layout exclusion, conflict
refusal before mutation, same-parent moves with compatibility symlinks and
legacy systemd unregistration dry-run/no-root/race behavior. Updater coverage
uses real RSA-signed bundles and tar archives for digest/signature/platform
validation, payload staging, checkpoint persistence, backup retention, drain
timeout/success, health-check failure, live-directory retirement, corrupt or
empty archive refusal before extraction, archived/foreign SQLite WAL sibling
handling and checkpoint resume refusal/reporting. PostgreSQL migration
coverage exercises target validation and encrypted-password storage, URL
redaction/fingerprinting, connection success/failure sanitization, target
shape classification, Alembic initialization and post-upgrade head mismatch,
value/datetime adaptation, deterministic content hashing, integrity mismatch
reporting, row-copy progress, sequence reset, write-lock refusal, migration
worker state transitions, start guards, interruption recovery classifications,
activation, abandonment and restart completion. The six administrator database
migration routes are covered for administrator/non-administrator access,
missing confirmation, success/failure redirection, audit persistence and
password non-disclosure. The pytest-bdd journey covers unassisted Buildbot
reprovisioning after the product-rename data-tree move: a broken absolute
legacy `master.cfg` link is canonicalized before `upgrade-master`, and a
persisted run specification is rewritten to the renamed home.

No product code or schema migration changed. Two stale pre-existing focused
tests were reconciled with current behavior rather than weakening assertions:
`tests/test_pg_migration_defects.py` now matches the settings update API's
commit keyword, and `tests/test_database_status.py` supplies the mandatory
administrator reason required for a successful audited target save.

Focused evidence is sequential and memory-capped. Python compilation passed
for the four changed Python test files. The new unit file passed uninstrumented
against the normal compiled SQLAlchemy installation with 121 tests in 42.50
seconds (12 pre-existing SQLAlchemy reflection warnings). Twelve focused files
were then measured sequentially with branch coverage: the new file
(121 passed in 52.43 seconds), `tests/test_downgrade_guard.py` (6 passed in
0.48 seconds), `tests/test_downgrade_guard_pg.py` (6 passed in 0.46 seconds),
`tests/test_pg_migration.py` (13 passed, 1 skipped in 14.42 seconds),
`tests/test_pg_migration_defects.py` (6 passed in 6.07 seconds),
`tests/test_database_status.py` (5 passed in 5.76 seconds),
`tests/test_migration_idempotency.py` (5 passed in 24.43 seconds),
`tests/test_tm_sqlite_migration_downgrade.py` (3 passed in 7.23 seconds),
`tests/test_tm_windows_upgrade_link_migration.py` (4 passed in 1.78 seconds),
`tests/test_updater.py` (9 passed in 4.61 seconds),
`tests/test_update_workflow.py` (5 passed in 5.79 seconds) and
`tests/bdd/test_bdd_operator_upgrade.py` (1 passed in 1.68 seconds): 184
passed and 1 skipped in total. Their explicitly enumerated coverage data files
were combined for the target measurement; this focused measurement is not a
refreshed full-suite baseline.

All 90 row-named target functions measure at least 85% combined line/branch
coverage, so no uncovered target remainder requires justification. Eighty
targets measure 100%. The remaining passing targets are
`read_active_stamp` 89.47%, `unregister_legacy_systemd_units` 92.11%,
`initialize_schema` 92.45%, `_table_content_hash` 90.91%,
`content_integrity_check` 85.71%, `_copy_table` 86.67%,
`_reset_integer_sequences` 90.00%, `_copy_data` 95.83%,
`_migration_worker` 91.67% and `recover_interrupted_migration` 88.89%.
Coverage tracing trips SQLAlchemy 2.1.10 compiled Cython cache-key code on
this host, so the measurement used the documented temporary PYTHONPATH shadow
of the same installed SQLAlchemy source tree with only its optional `.so`
files removed; this measures this application's Python branches and is not
evidence about SQLAlchemy internals. The normal uninstrumented focused test
run used the real compiled installation.

External heavyweight verification PASSED 2027-01-01T16:21:57+01:00:
py_compile of the four changed Python test files, all-template Jinja parse and
fresh-SQLite migration chain passed; the memory-capped TM regression core
passed 1536 tests with 7 skipped and 312 warnings in 1176.55 seconds; and
memory-capped SonarLint scanned 546 files with 0 file errors and 0
diagnostics, with the quality gate scoped to the four changed Python files.

Caveats: evidence is Linux-hosted unit/Flask-test-client/pytest-bdd coverage
rather than a packaged installer, native Windows service/scheduler, live
systemd or live PostgreSQL-server rehearsal. PostgreSQL copy and recovery
branches are exercised through controlled SQLite-backed test doubles and
monkeypatched engine boundaries where a real server is unavailable; the
operator journey uses local Buildbot tooling in a temporary tree rather than a
production upgrade.

## T149F service state detection, scheduler/systemd invocation and TLS listener lifecycle

Implementation slice: behavior-first coverage in
`tests/test_tm_service_tls_coverage.py` (43 tests) plus the pytest-bdd
service-health journey `tests/bdd/test_bdd_service_health.py` /
`tests/bdd/features/service_health.feature` (2 scenarios), measured together
with the pre-existing Cheroot frontend integration, TLS-abort resilience and
service-control regression files. The new unit coverage pins explicit frontend
opt-out parsing, configured host-set construction, plain/port/IPv6 Host
matching, 421 gating without application dispatch, redirect target and query
construction, certificate-watch behavior across unchanged, missing, corrupt
and valid replacement states, listener-stop error continuation, HTTPS/redirect
IPv6-to-IPv4 bind fallback, absent-redirect tolerance, listener and watcher
thread construction, production settings/default/environment port selection,
Waitress startup, backend failure re-raise, frontend shutdown and process
exit. Service-control coverage pins user/system systemctl command shapes,
not-installed short-circuiting, active/unknown/inactive state preservation,
verbose schtasks last-run extraction, missing invocation identity, MainPID
fallbacks, per-service error conversion and invocation mapping. The pytest-bdd
journey proves an administrator sees distinct active, inactive and
not-installed service states on the health page while a non-administrator is
forbidden. Only operating-system service-manager subprocesses, network
socket-server implementations and the process-exit boundary are substituted;
certificate material is real generated TLS material and the pre-existing
socket integration tests exercise live Cheroot listeners and TLS aborts.

No product code or schema migration changed. Sequential memory-capped
implementation feedback passed `py_compile` for both new Python test files,
the uninstrumented unit file with 43 tests in 7.00 seconds and the
uninstrumented pytest-bdd file with 2 tests in 1.99 seconds. The final
focused measurement then ran five files sequentially with branch coverage:
the new unit file (43 passed in 9.71 seconds),
`tests/test_frontend_cheroot.py` (11 passed in 23.11 seconds),
`tests/test_tm_cheroot_tls_resilience.py` (4 passed in 4.22 seconds),
`tests/test_service_control.py` (17 passed in 7.47 seconds) and the new
pytest-bdd file (2 passed in 3.32 seconds). Their coverage data files were
combined for the target measurement. All 15 row-named target functions —
ten in `testorchestrator/frontend.py` and five service-control helpers in
`testorchestrator/system/routes.py` — measure 100% combined line/branch
coverage, so no uncovered target remainder requires justification. The
measurement artifacts are under `.devin/verification/t149f-coverage/`.
This slice did not need the temporary pure-Python SQLAlchemy shadow used by
earlier rows; the instrumented focused files completed against the normal
installed dependencies. This focused measurement is not a refreshed
full-suite baseline.

External heavyweight verification PASSED at 2027-01-01T17:34:12+01:00:
`py_compile` for both new Python test files, all-template Jinja parsing and a
fresh-SQLite migration chain all passed; the memory-capped regression core
passed 1581 tests with 7 skipped and 312 warnings in 1172.54 seconds; and the
memory-capped SonarLint check scanned 548 files with 0 file errors and 0
diagnostics, with the quality-gate scope limited to the 2 changed Python
files. This evidence remains Linux-hosted and focused-measurement based rather
than a packaged-installer, native Windows or live-systemd rehearsal.

Caveats: evidence is Linux-hosted unit/Flask-test-client/pytest-bdd and
local-socket coverage rather than a packaged installer, native Windows
scheduled-task/service-manager or live systemd rehearsal. The service-manager
subprocess contract is pinned with controlled command fakes, while live
TLS accept/abort behavior remains covered by the existing local Cheroot
socket integration tests.

## T149G network settings, certificate, provenance and naming coverage

Implementation slice: `tests/test_tm_network_cert_coverage.py` adds 53
behavior-first unit tests; `tests/bdd/test_bdd_network_certificate.py` and
`tests/bdd/features/network_certificate.feature` add 6 administrator
pytest-bdd scenarios. Shared real RSA certificate builders live in
`tests/certificate_helpers.py`. The focused measurement also runs
pre-existing `tests/test_network.py`, `tests/test_certs.py`,
`tests/test_cert_akid.py` and `tests/test_tm_minor_regressions.py`.

The tests pin invalid/URL-like address rejection, unknown candidates,
disabling external access, missing mandatory reasons, interface-address
filtering, effective allowed hosts, privileged ports, invalid and conflicting
port combinations, insecure HTTP mode wording, first-save rollback recovery,
apply/rollback audit and failure handling, wildcard/IP SAN matching,
malformed and encrypted PEM input, private-key validation, mismatched keys,
chain completeness and separate-intermediate behavior, certificate
preservation on rejected imports, public CA export, upgrade-backup inclusion of existing certificate material,
`/api/v1/ping` provenance, release metadata fallback and diagnostics, product
naming facts, and Administrator/Operator permission boundaries.

Two real network-administration defects were fixed while writing the tests:
network mutation routes now capture the pre-change listener/certificate
configuration before committing a candidate, so first-save rollback restores
that earlier configuration rather than the candidate itself; standalone apply
and rollback requests now validate CSRF and the submitted mandatory audit
reason before invoking mutation helpers.

Focused implementation evidence:

- changed Python files compile with `py_compile`;
- `tests/test_tm_network_cert_coverage.py`: 53 passed;
- `tests/bdd/test_bdd_network_certificate.py`: 6 passed;
- pre-existing focused measurements: `tests/test_network.py` 24 passed,
  `tests/test_certs.py` 10 passed, `tests/test_cert_akid.py` 1 passed and
  `tests/test_tm_minor_regressions.py` 11 passed;
- six sequential memory-capped coverage-instrumented focused files passed
  105 tests total in the pre-finalize collection; the finalize correction
  described below preserved the same final count while replacing one duplicate
  collection artifact with the genuine sixth scenario.

Coverage evidence: all 29 measured behavior-scope functions — the 23
canonical row-named inventory targets plus `deploy_info.deployed_revision`,
`netconf.network_config_snapshot`/`apply_config`/`rollback_config`,
`system/routes.save_address` and `system/routes.download_ca` — measure 100%
focused combined line/branch coverage in
`.devin/verification/t149g-coverage/target-summary.csv`. No uncovered
in-scope remainder needs justification. The SQLAlchemy-shadow measurement
limitation documented in earlier rows applies only to the
coverage-instrumented runs.

External heavyweight verification PASSED 2027-01-01T19:00:17+01:00:
py_compile of the six changed Python files, all-template Jinja parse,
fresh-SQLite migration chain, memory-capped regression core 1640 passed/7
skipped/348 warnings in 1236.98s, and memory-capped SonarLint over 551 files
with 0 file errors/0 diagnostics, gate scope six changed Python files.

Finalize review found one test-collection honesty defect in the original
implementation evidence: a pytest-bdd step helper whose Python name started
with `tester` was collected as a sixth test even though the feature then had
only five scenarios. Finalize added the missing administrator journey for a
rejected import preserving existing certificate material and renamed the
helper, so the six collected tests are now exactly the six feature scenarios.
Product code and coverage-target behavior were unchanged. Post-correction
checks passed py_compile and `tests/bdd/test_bdd_network_certificate.py` with
6 tests in 5.79s; collect-only shows exactly the six scenario tests. The
full heavyweight regression was not rerun for this test-only correction, so
the 1640-count external result is the pre-correction suite count in which one
duplicate unasserted collection artifact was replaced by one real scenario
test.

Limits: Linux-hosted Flask-test-client/unit evidence rather than a packaged
installer, native Windows service, live network listener or browser/pixel
rehearsal; focused measurement rather than a refreshed full-suite baseline;
no schema migration or permission-model change.

## T149H release artifact and package-completeness coverage

Implementation slice: `tests/test_tm_release_packaging_coverage.py` adds 98
behavior-first test functions producing 125 collected cases across the six
outside-sample release/package modules: `build-scripts/_common.py`,
`build-scripts/build_linux.py`, `build-scripts/build_windows.py`,
`scripts/build_bundle.py`, `scripts/build_linux_installer.py` and
`scripts/validate_package.py`. The tests build real temporary file trees,
archives, wheel ZIPs, checksum files, payload manifests and installer-shaped
layouts. They substitute only network access, package-manager/pip download
execution and the final compiler/installer subprocess boundaries; they do not
require a complete Linux or Windows installer build for every pure branch.

The coverage pins shared release logging, command output/error tails, pinned
requirement lookup, cached/downloaded artifact verification, virtualenv and
get-pip bootstrap behavior, NSIS discovery and user-space fallback, Linux
worker runtime staging, pinned wheel closure and license extraction, worker
bundle layout, exact corresponding-source archive generation, safe archive
extraction, release finalization and checksums, Linux package validation and
main-entrypoint failure/success selection. Windows coverage pins embedded
Python staging, wheel extraction, application-source include/refusal policy,
validation-test evidence copying, embedded `.pth` generation, installation
manifests and symlinks, payload release identity, vendored reporting assets,
worker download asset uniqueness, Buildbot runtime staging, package-name
normalization including namespace packages, payload-completeness gate pass and
aggregated refusal behavior, GPL approval, worker-version alignment and
main-entrypoint failure codes. Bundle coverage pins the broad-archive
exclusion policy while explicitly preserving required corresponding-source and
worker archives, documented example inclusion, standard/frozen required-file
swaps, frozen-build freshness, archive/installer payload-root agreement,
uncopied-manifest refusal, installation-manifest/hash generation and stale or
incomplete payload refusal. Installer-wrapper and offline-package validation
coverage pins embedded payload generation, executable output modes, worker
asset identity/version gates and offline dependency/reporting probes.

One real release-completeness defect was fixed: the standard non-frozen
bundle hard gate now retains the documented embedded Python runtime
requirement, while the frozen gate still replaces that interpreter with
`dist/testorchestrator/toctl`. Previously the standard archive could pass its
required-file gate without the offline runtime. No schema migration,
permission surface or interactive product behavior changed.

The release builders are non-interactive operator tooling, so the conditional
pytest-bdd option in the plan did not add readable operator value as an extra
journey. The same externally visible outcomes are instead asserted through
behavioral main-entrypoint tests with real filesystem artifacts. This is the
same conditional use permitted by the row rather than a missing user-interface
journey.

Focused implementation evidence: memory-capped `py_compile` passed for the
changed Python files; the uninstrumented focused file passed all 125 cases;
the sequential memory-capped branch-coverage measurement passed all 125 cases
in 0.85 seconds. The distilled measurement at
`.devin/verification/t149h-coverage/target-summary.csv` contains all 69 static
target functions in the six row-owned modules at or above 85% combined
line/branch coverage. Fifty-eight functions measure 100%; the lowest in-scope
function is `_local_makensis` at 85.71%, so no target remainder requires a
host-limit justification. Module-level `scripts/build_linux_installer.py`
remains lower only because its direct `__main__` epilogue is process-launch
glue, while the actual `build` function measures 100%.

During independent verification, the first heavyweight run exposed a release
reader grouping failure in the initially too-detailed changelog entry; the
entry was consolidated into concise release-note form. A later run exposed 11
Major `python:S5778` exception-test-shape findings in the new test file; the
exception assertions were restructured without weakening behavior. The final
external heavyweight verification PASSED at 2027-01-01T21:10:37+01:00:
`py_compile` passed for `scripts/build_bundle.py` and
`tests/test_tm_release_packaging_coverage.py`, all-template Jinja parsing
passed, the fresh-SQLite migration chain passed, the memory-capped regression
core passed 1765 tests with 7 skipped and 349 warnings in 1274.10 seconds,
and memory-capped SonarLint scanned 552 files with 0 file errors and 0
diagnostics, with the gate scope covering the two changed Python files.

Caveats: the evidence is Linux-hosted unit/main-entrypoint coverage rather
than a complete Linux or Windows installer build, native Windows NSIS/service
rehearsal or refreshed full-suite coverage baseline. Network,
package-manager, pip-download and compiler edges are substituted rather than
live-downloaded or code-signed. The focused branch measurement covers the
row-owned release/package functions and is not a whole-program completion
claim. No known in-scope functional gap remains.

## T149I manual document build locale and failure coverage

Implementation slice: `tests/test_tm_manual_documentation_coverage.py` adds 11
behavior-first tests for the outside-sample `Manuals-Doc/build_manual_pdfs.py`
builder. The tests use real temporary Markdown, release metadata, generated
HTML and pypdf PDF files. They substitute only the two external tool boundaries
that are inappropriate for unit coverage: the Playwright browser-rendering
child process and the `pdfinfo` executable. The forced-locale test executes the
builder in a child Python process with `LC_ALL=C`, `PYTHONCOERCECLOCALE=0` and
`PYTHONUTF8=0`; that child still performs real Markdown rendering, release
metadata loading and PDF-outline rewriting while its substituted browser
boundary writes a real destination-shaped PDF.

The coverage pins UTF-8 punctuation and emoji in source and generated print
HTML, unresolved-internal-link refusal before writing, write-error propagation,
TOC title extraction, outline insertion for valid destinations and short
coordinate-fallback destinations, skipping of untitled/missing-page
destinations, refusal when no usable outline exists, outline-write failure
preserving the original PDF, release-metadata decoding,
browser/pdfinfo invocation identity, missing-`pdfinfo` failure before a success
result and browser failure stopping before the second manual. A pytest-bdd
journey is not useful for this non-interactive builder beyond these behavioral
unit/subprocess tests, matching the conditional test-type decision in P0-9.

Before implementation, a memory-capped focused measurement of the pre-existing
`tests/test_tm_manual_docs.py` file passed 12 tests and measured this row's
previously unmeasured functions at `render` 77.78%, `toc_titles` 72.73%,
`add_pdf_outlines` 0% and `build` 0% combined line/branch coverage. After the
new slice, the memory-capped coverage-instrumented focused file passed 11
tests in 11.80 seconds, and coverage combination merged two parallel data
files, including the forced-locale child Python process.
`.devin/verification/t149i-coverage/target-summary.csv` reports
`render`, `toc_titles` and `build` at 100% combined line/branch coverage and
`add_pdf_outlines` at 97.56%. The single unexecuted branch in
`add_pdf_outlines` is the defensive continuation for a page object without an
indirect reference; valid PDF page objects in the generated input shape are
indirect, so this remainder is a defensive malformed-PDF guard rather than a
host-reachable behavioral gap. No product-code change, schema migration,
permission change or additional user journey was needed.

External heavyweight verification PASSED at 2027-01-01T22:14:26+01:00:
`py_compile` passed for the changed Python files, all-template Jinja parsing
passed, the fresh-SQLite migration chain passed, the memory-capped regression
core passed 1776 tests with 7 skipped and 349 warnings in 1273.29 seconds,
and memory-capped SonarLint scanned 553 files with 0 file errors and 0
diagnostics; at the time of verification the gate scope contained three
changed Python files because the workspace still carried the already finalized
but not yet committed T149H packaging slice.

Finalize review corrected only documentation wording: the two-element short
PDF destination case exercises the builder's coordinate-fallback outline path
rather than being skipped. No test or product-code correction was needed after
external verification.

Caveats: this is Linux-hosted unit/subprocess evidence. The Playwright
browser-rendering child process and `pdfinfo` executable are substituted at
external-tool boundaries, so the slice is not a visual manual-PDF rehearsal,
real-browser rendering rehearsal or refreshed full-suite coverage baseline.
No known in-scope functional gap remains.

## T149J custom report builder coverage

Implementation slice: the original P1 reporting/export row spans eleven
modules and cannot honestly complete in one implementation row. The first
CSV-order module, `testorchestrator/reporting/builder.py`, is completed here;
the remaining chart-rendering, export, query, rollup, scheduling and TM report
surfaces are queued as T149J1 rather than silently dropped.

`tests/test_tm_reporting_builder_coverage.py` adds 13 behavior-first tests for
builder section normalization and bounding, duplicate/unknown/admin-only drops,
administrator and non-administrator option visibility, reconstruction of every
supported Plotly figure contract, source report/CSV pairing, metadata-column
removal, per-source caching, composite row ordering and union columns, bounded
100-row previews with complete bounded export rows, spreadsheet-formula escaping,
timezone/filter/selected-section metadata and fallback behavior when every
requested section is invalid or disallowed. The composition tests substitute
only the source report query/CSV collaborator functions so builder behavior can
be asserted against controlled representation shapes; chart construction itself
uses the real chart builders. This is a unit-row item in the extension CSV, so
no additional pytest-bdd journey is claimed for this slice; user-visible report
route surfaces remain in the continuation scope.

The composite-row tests deliberately pin the existing export contract: every
selected section contributes its backing source rows to the canonical rows,
with the controlled `section` value preventing numbers from different sections
from being silently merged. Selecting both a metric/chart section and its
matching table therefore produces separately labelled backing rows rather than
deduplicating them; the matching table selection remains necessary for a
visible table in the report page. No product code changed in this slice.

Focused implementation evidence: memory-capped `py_compile` passed for the
builder module and test file; the uninstrumented focused file passed 13 tests
in 0.25 seconds; the memory-capped coverage-instrumented focused measurement
passed 13 tests in 0.56 seconds and combined one coverage data file.
`.devin/verification/t149j-builder-coverage/target-summary.csv` reports all 13
row-named `reporting/builder.py` target functions at 100% combined line/branch
coverage with no missing lines or branches, leaving no uncovered target
remainder to justify for this module. This focused measurement is not a
refreshed full-suite baseline and makes no claim about the remaining P1
reporting/export modules queued in T149J1.

External heavyweight verification PASSED at 2027-01-01T23:24:39+01:00:
`py_compile` passed for the changed Python file, all-template Jinja parsing
passed, the fresh-SQLite migration chain passed, the memory-capped regression
core passed 1789 tests with 7 skipped and 349 warnings in 1351.11 seconds, and
memory-capped SonarLint scanned 554 files with 0 file errors and 0 diagnostics;
the gate scope contained one changed Python file.

Finalize review found no implementation gap and made no test or product-code
correction after external verification. Caveats: this is Linux-hosted unit
coverage, not a route/browser rehearsal or refreshed full-suite baseline. The
composition tests substitute source report query/CSV collaborators with
controlled representation shapes while using real chart builders and real
CSV/metadata assembly. Only the first of the eleven original reporting/export
modules is complete; the remaining surfaces are explicitly queued as T149J1,
so no whole-area completion is claimed.

## T149J1 server-side report chart rendering coverage

Implementation slice: T149J1 owns the reporting/export remainder after the
custom report builder. That remainder is still too large for one honest row, so
this slice completes only the next CSV-order module,
`testorchestrator/reporting/chart_render.py`. Core report artifact handling,
export formats, queries, rollups, scheduling and the browser/TM report surfaces
remain queued as T149J2 rather than being silently dropped or superficially
claimed.

`tests/test_tm_reporting_chart_render_coverage.py` adds 34 behavior-first tests
for the server-side Plotly rasterizer. Coverage includes markup sanitization,
text measurement/ellipsizing and label wrapping, Plotly color and numeric
coercion, explicit/reversed axis ranges, readable ticks, wrapped legends, dash
segments, vertical/horizontal grouped and stacked bars with signed values and
null gaps, dense scatter marker suppression and dashed/solid line gaps,
colorscale interpolation and heatmap ragged-cell/scale/label behavior, box
quartiles/outliers, pie slice color fallback and nonpositive slice handling,
empty-data images, malformed/unsupported/mixed/oversized figure refusal,
null figure slots, unexpected-renderer error wrapping, deterministic PNG bytes
and explicit missing/unreadable/invalid/host-fallback packaged-font failures.
The tests use real Pillow raster output and real font/PNG artifacts. Only the
renderer entrypoint is substituted in one error-propagation test, and filesystem
or font-loader boundaries are substituted only to exercise documented failure
translation. The extension CSV classifies this item as unit coverage, so no
pytest-bdd journey is claimed for this non-interactive renderer slice.

Focused implementation evidence: `py_compile` passed for the new test file;
the uninstrumented focused file passed 34 tests in 2.61 seconds; the
memory-capped coverage-instrumented focused measurement passed 34 tests in
3.68 seconds and combined one coverage data file.
`.devin/verification/t149j1-chart-render-coverage/target-summary.csv` reports
all 75 row-named `reporting/chart_render.py` target functions at or above 85%
combined line/branch coverage. Seventy-two measure 100%; the lowest is
`_ticks` at 89.66%, so no uncovered target remainder requires justification.
The module-level focused measurement is 99.56% combined line/branch coverage.
This measurement is not a refreshed full-suite baseline.

External heavyweight verification PASSED at 2027-01-02T01:05:00+01:00:
`py_compile` passed for the changed Python file, all-template Jinja parsing
passed, the fresh-SQLite migration chain passed, the memory-capped regression
core passed 1823 tests with 7 skipped and 349 warnings in 1308.31 seconds,
and memory-capped SonarLint scanned 555 files with 0 file errors and 0
diagnostics; the gate scope was one changed Python file. Finalize review
found no implementation gap and made no code correction, so the heavyweight
verification was not rerun.

Caveats: this is Linux-hosted unit/raster evidence for the export renderer,
not a browser pixel-comparison rehearsal against plotly.js and not coverage of
report routes, export-file assembly, query correctness, rollups or scheduling.
No product code, schema migration or permission surface changed in this slice.
Only the second CSV-order reporting/export module is complete; the remaining
surfaces are explicitly queued as T149J2, so no whole-area completion is
claimed.

## T149J2 local evidence-report core coverage

Implementation slice: T149J2 owns the reporting/export remainder after the
server-side chart rasterizer. That remainder is still too large for one honest
row, so this slice completes only the next CSV-order module,
`testorchestrator/reporting/core.py`. Export-file assembly, queries, rollups,
scheduling and the browser/TM report surfaces remain queued as T149J3 rather
than being silently dropped or superficially claimed.

`tests/test_tm_reporting_core_coverage.py` adds 15 behavior-first tests for
local evidence-report safety and collection semantics. Coverage includes
component-wise containment for existing and not-yet-existing nested paths,
rejection of the root itself plus relative, sibling-prefix and absolute-path
escapes, missing-root assessment, native `report.html` entry preference,
first-HTML fallback, empty-root missing status, and partial status when result
rows, registered artifacts or unregistered evidence exist without report HTML.
The tests also pin persisted report-status refresh without outcome mutation,
failed-collection status commit/no-commit behavior, idempotent missing-artifact
registration on empty and absent roots, preservation of already registered
rows, artifact kind/checksum/size/MIME/mapped metadata, inclusion of
`kre-*.log` workspace logs with unrelated logs excluded, and report bundle
roots for top-level versus nested report entries. No product code, schema
migration or permission surface changed. The extension CSV classifies this
item as unit coverage, so no pytest-bdd journey is claimed for this
non-interactive evidence-core slice.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the
new test file; the uninstrumented memory-capped focused file passed 15 tests
in 7.92 seconds; the memory-capped coverage-instrumented focused measurement
passed 15 tests in 12.50 seconds and combined one coverage data file.
`.devin/verification/t149j2-core-coverage/target-summary.csv` reports all five
row-named `reporting/core.py` target functions — `safe_under`, `assess`,
`refresh_failed`, `register_missing_artifacts` and `entry_dir` — at 100%
combined line/branch coverage with no missing lines or branches, leaving no
uncovered target remainder to justify for this module slice. The focused
measurement intentionally runs only this new file; pre-existing route and
archive tests remain part of the external regression core rather than this
target summary. This measurement is not a refreshed full-suite baseline.

External heavyweight verification PASSED at 2027-01-02T02:02:16+01:00:
`py_compile` passed for the new test file, all-template Jinja parsing passed,
the fresh-SQLite migration chain passed, the memory-capped regression core
passed 1838 tests with 7 skipped and 349 warnings in 1239.93 seconds, and
memory-capped SonarLint scanned 556 files with 0 file errors and 0
diagnostics; the gate scope was one changed Python file. Finalize review found
no implementation gap and made no code correction, so heavyweight verification
was not rerun.

Caveats: this is Linux-hosted unit/database evidence using real temporary
evidence trees, not a live Katalon run, browser rehearsal or packaged-install
rehearsal. The focused target measurement is not a refreshed full-suite
baseline. Only the third CSV-order reporting/export module is complete in this
row; export formats, query correctness, rollups, scheduling and TM report
surfaces are explicitly queued as T149J3, so no whole-area completion is
claimed.

## T149J3 report export format coverage

Implementation slice: T149J3 owns the reporting/export remainder after the
local evidence-report core. That remainder is still too large for one honest
row, so this slice completes only the next CSV-order module,
`testorchestrator/reporting/exports.py`. Query correctness, rollups,
scheduling and the browser/TM report surfaces remain queued as T149J4 rather
than being silently dropped or superficially claimed.

`tests/test_tm_reporting_exports_coverage.py` adds 28 behavior-first tests for
canonical CSV table extraction, PNG data-url/base64 decoding and byte budgets,
single-frame/dimension/parser validation and metadata-stripping re-encode,
chart count and total-size refusal, packaged-font missing/unreadable/invalid
resource failure translation, PDF filter snapshots, empty/wide/paginated
tables, chart failure notes and multi-image layout, DOCX XML-safe text,
empty/populated tables, chart width selection, XLSX formula escaping, scalar
numeric coercion, supported Plotly bar/scatter reconstruction, malformed and
inconsistent figure refusal, horizontal/vertical orientation normalization,
native chart source generation, keyed and ordered PNG fallback selection,
omitted-chart accounting and explicit chart-representation mismatch refusal.
The tests use real Pillow PNG input, real fpdf PDF output, real python-docx
documents and real openpyxl workbooks. Only image-probe/parser failure and
font-read failure boundaries are substituted to exercise documented failure
translation; ordinary success and corruption behavior uses real artifacts. No
product code, schema migration, route behavior or permission surface changed.
The extension CSV classifies this item as unit coverage, so no pytest-bdd
journey is claimed for this non-interactive export slice.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the
new test file; the uninstrumented memory-capped focused file passed 28 tests
in 2.05 seconds; the memory-capped coverage-instrumented focused measurement
passed 28 tests in 2.18 seconds and combined one coverage data file.
`.devin/verification/t149j3-exports-coverage/target-summary.csv` reports 14 of
the 15 row-named `reporting/exports.py` target functions at 100% combined
line/branch coverage. `_plotly_trace_values` measures 92.86%; its only
remainder is the defensive empty-category guard at line 528, which is
logically unreachable after the earlier non-empty `x`/`y` shape guard, so all
targets meet the 85% row threshold and no unexamined remainder remains. The
module-level focused measurement is 97.37% combined line/branch coverage. The
focused measurement intentionally runs only this new file; pre-existing route
and export tests remain part of the external regression core rather than this
target summary. This measurement is not a refreshed full-suite baseline.

External heavyweight verification PASSED at 2027-01-02T03:30:53+01:00:
`py_compile` passed for the new test file, all-template Jinja parsing passed,
the fresh-SQLite migration chain passed, the memory-capped regression core
passed 1866 tests with 7 skipped and 349 warnings in 1262.50 seconds, and
memory-capped SonarLint scanned 557 files with 0 file errors and 0
diagnostics; the gate scope was one changed Python file. Finalize review found
no implementation gap and made no code correction, so heavyweight verification
was not rerun.

Caveats: this is Linux-hosted unit/document artifact evidence, not a browser
pixel comparison, packaged-install rehearsal or live e-mail/report-route
rehearsal. Only the fourth CSV-order reporting/export module is complete in
this row; query correctness, rollups, scheduling and TM report surfaces are
explicitly queued as T149J4, so no whole-area completion is claimed.

## T149J4 scoped report query coverage

Implementation slice: T149J4 owns the reporting/export remainder after report
export formats. That remainder is still too large for one honest row, so this
slice completes only the next CSV-order module,
`testorchestrator/reporting/queries.py`. Rollups, scheduling and the browser/TM
report surfaces remain queued as T149J5 rather than being silently dropped or
superficially claimed.

`tests/test_tm_reporting_queries_coverage.py` adds 17 behavior-first tests for
viewer-local custom report windows and invalid-range fallback, durable
collection-key canonicalization and malformed-key refusal, explicit/legacy/
unknown framework attribution, null/exact optional query filters, immutable
plan/environment/user/source identity matching, absent and dual-zone report
generation display, exact rollup-filter compatibility, case-status severity and
display-name fallbacks, real grouped failure-result rows without scope widening,
resource scope wildcard/intersection behavior, permission-scoped and ordered
release traceability items, direct/inferred/ambiguous/unresolved traceability
links, utilization-row reuse/creation/omission, window-clipped busy time,
unassigned attempts and unknown resource IDs. Database-backed tests use real
SQLAlchemy rows for the optional-column, grouped-result and release-item query
behavior; narrow value/aggregation helpers use controlled object shapes. The
extension CSV classifies this item as unit coverage, so no pytest-bdd journey is
claimed for this non-interactive query slice.

The behavior-first pass exposed and fixed one permission-scope hardening defect
in `_scope_allows`: malformed or non-list runner/runtime `allowed_projects`
JSON was treated like an empty scope and therefore as wildcard access. Invalid
scope data now fails closed while a valid empty list remains the documented
wildcard. No schema migration, route behavior or permission role changed.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the
changed query module and new test file; the uninstrumented memory-capped focused
file passed 17 tests in 2.14 seconds; the memory-capped coverage-instrumented
focused measurement passed 17 tests in 3.59 seconds and combined one coverage
data file. `.devin/verification/t149j4-queries-coverage/target-summary.csv`
reports all 17 row-named `reporting/queries.py` target functions at 100%
combined line/branch coverage with no missing lines or branches, leaving no
uncovered target remainder to justify for this module slice. The focused
measurement intentionally runs only this new file; pre-existing report route,
menu and rollup tests remain part of the external regression core rather than
this target summary. This measurement is not a refreshed full-suite baseline.
`tests/test_tm_changelog.py` passed 4 tests in 0.14 seconds after the release
note update. External heavyweight verification PASSED 2027-01-02T04:22:55+01:00:
py_compile of the changed Python files, all-template Jinja parse, fresh-SQLite
migration chain, memory-capped regression core 1883 passed/7 skipped/349
warnings in 1256.47 seconds, and memory-capped SonarLint over 558 files with 0
file errors/0 diagnostics; the Sonar gate scope was two changed Python files.
Finalize review found no implementation gap and made no code correction, so
heavyweight verification was not rerun.

Caveats: this is Linux-hosted unit/database evidence rather than a browser or
packaged-install rehearsal. Only the fifth CSV-order reporting/export module is
complete in this row; rollups, scheduling and TM report surfaces are explicitly
queued as T149J5, so no whole-area completion is claimed.

## T149J5 report rollup coverage

Implementation slice: T149J5 owns the reporting/export remainder after scoped
report queries. That remainder is still too large for one honest row, so this
slice completes only the next CSV-order module,
`testorchestrator/reporting/rollup.py`. Scheduled reporting and the browser/TM
report surfaces remain queued as T149J6 rather than being silently dropped or
superficially claimed.

`tests/test_tm_reporting_rollup_coverage.py` adds 13 behavior-first tests for
explicit and legacy framework attribution, retry-chain backward/forward
resolution and corrupted-cycle termination, numeric and malformed attempt
ordering inputs, same-project parent/unit result sources, grouped case-status
counts, timezone-normalized and negative duration handling, stale derived-row
removal, idempotent rollup upsert into the final retry state, watermark no-op
and inclusive rewind boundaries, mixed naive/aware database timestamp
comparison, chain deduplication, corrupt-watermark full rebuilds,
same-timestamp batch-cut id ordering, bounded synchronous catch-up and failure
rollback. Database-backed tests use real SQLAlchemy execution, result, project,
settings and rollup rows; no product code, schema migration, route behavior or
permission surface changed. The extension CSV classifies this item as unit
coverage, so no pytest-bdd journey is claimed for this non-interactive rollup
maintenance slice.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the
new test file; the uninstrumented memory-capped focused file passed 13 tests
in 5.50 seconds; the memory-capped coverage-instrumented focused measurement
passed 13 tests in 9.03 seconds and combined one coverage data file.
`tests/test_tm_changelog.py` passed 4 tests in 0.16 seconds after the release
note update. `.devin/verification/t149j5-rollup-coverage/target-summary.csv`
reports 10 of 11 row-named `reporting/rollup.py` target functions at 100%
combined line/branch coverage. `_rollup_case_counts` measures 93.33%, with
only the defensive unknown-status branch unexecuted; raw unsupported enum
values cannot hydrate through the current SQLAlchemy `CaseStatus` type in a
supported database, so every target meets the 85% threshold and the remainder
is explicitly justified rather than behaviorally meaningful. The focused
measurement intentionally runs only this new file; pre-existing rollup and
trend-report parity tests remain part of the external regression core rather
than this target summary. This measurement is not a refreshed full-suite
baseline. External heavyweight verification PASSED 2027-01-02T05:15:36+01:00: py_compile of the new coverage test, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1896 passed/7 skipped/350 warnings in 1222.83 seconds, and memory-capped SonarLint over 559 files with 0 file errors/0 diagnostics; the Sonar gate scope was one changed Python file. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun.

Caveats: this is Linux-hosted unit/database evidence rather than a browser,
packaged-install or live worker-tick rehearsal. Only the sixth CSV-order
reporting/export module is complete in this row; scheduling and TM report
surfaces are explicitly queued as T149J6, so no whole-area completion is
claimed.

## T149J6 scheduled report generation coverage

Implementation slice: T149J6 owns the reporting/export remainder after report
run rollups. That remainder is still too large for one honest row, so this
slice completes only the next CSV-order module,
`testorchestrator/reporting/scheduled.py`. TM chart/report route and workspace
report surfaces remain queued as T149J7 rather than being silently dropped or
superficially claimed.

`tests/test_tm_reporting_scheduled_coverage.py` adds 11 behavior-first tests
for missing, malformed and clamped retention settings; real generated-file disk
accounting that ignores partial files and directories; tolerance of entry and
root filesystem metadata failures; well-formed, non-object, malformed and
non-text saved-report configuration handling; comparison, custom, standard and
unsupported report-type dispatch with owner timezone, filters, secondary filters
and builder-section propagation; generated-download confinement inside the
instance directory; and disk-cap warning creation, once-per-transition auditing
and clearing when usage falls below the cap. Database-backed assertions use real
settings and audit rows, while filesystem-error boundaries use controlled path
objects because ordinary writable temporary trees cannot reliably reproduce
those host failures. No product code, schema migration, route behavior or
permission surface changed. The extension CSV classifies this item as unit
coverage, so no pytest-bdd journey is claimed for this non-interactive scheduling
helper slice.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the
new test file; the uninstrumented memory-capped focused file passed 11 tests
in 2.92 seconds; the memory-capped coverage-instrumented focused measurement
passed 11 tests in 5.81 seconds and combined one coverage data file.
`.devin/verification/t149j6-scheduled-coverage/target-summary.csv` reports all
six row-named `reporting/scheduled.py` target functions at 100% combined
line/branch coverage with no missing lines or branches. The focused measurement
intentionally runs only this new file; pre-existing report-retention and
Reports-menu scheduling tests remain part of the external regression core
rather than this target summary. This measurement is not a refreshed full-suite
baseline. External heavyweight verification PASSED 2027-01-02T06:31:44+01:00: py_compile of the new coverage test, all-template Jinja parse, fresh-SQLite migration chain, memory-capped regression core 1907 passed/7 skipped/350 warnings in 1230.60 seconds, and memory-capped SonarLint over 560 files with 0 file errors/0 diagnostics; the Sonar gate scope was one changed Python file. The first verification attempt exposed one python:S5778 major in the new exception test; the repair refactored that assertion shape before the passing rerun. Finalize review found no implementation gap and made no code correction, so heavyweight verification was not rerun.

Caveats: this is Linux-hosted unit/database evidence with controlled
filesystem-error boundaries rather than a live worker tick, browser or
packaged-install rehearsal. Only the seventh CSV-order reporting/export module
is complete in this row; TM chart/report route and workspace report surfaces
are explicitly queued as T149J7, so no whole-area completion is claimed.

## T149J7 Test Management chart figure coverage

Implementation slice: T149J7 owns the reporting/export remainder after
scheduled report generation. That remainder is still too large for one honest
row, so this slice completes only the next CSV-order module,
`testorchestrator/tm/charts.py`. Project report route computation and
cross-project workspace report surfaces remain queued as T149J8 rather than
being silently dropped or superficially claimed.

`tests/test_tm_charts_coverage.py` adds 10 behavior-first tests for
export-safe layout margins and extra axis merging; empty and zero-only null
figures; fixed latest-result status ordering, colours, labels and numeric count
coercion in the overall pie; positive-total filtering, missing-status zeroes,
fixed horizontal stacked-bar ordering, custom axis titles and dynamic height in
grouped metrics; empty-row and zero-scope burn-up refusal plus cumulative
execution against the dashed total-scope line and inclusive y-axis range; and
milestone rows with absent goals omitted, zero-valued goals retained, paired
completion/goal bars, fixed colours, percent axis and grouped layout. The tests
operate directly on already permission-scoped aggregate representations, which
is the module's documented boundary. No product code, schema migration, route
behavior or permission surface changed. The extension CSV classifies this item
as unit coverage, so no pytest-bdd journey is claimed for these non-interactive
figure builders.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the
new test file; the uninstrumented memory-capped focused file passed 10 tests in
1.29 seconds; the memory-capped coverage-instrumented focused measurement
passed 10 tests in 0.46 seconds and combined one coverage data file;
`tests/test_tm_changelog.py` passed 4 tests in 0.14 seconds after the release
note update.
`.devin/verification/t149j7-charts-coverage/target-summary.csv` reports all
five row-named `testorchestrator/tm/charts.py` target functions at 100%
combined line/branch coverage with no missing lines or branches; the module
itself also measures 100% statements and branches in the focused run. The
focused measurement intentionally runs only this new file and is not a
refreshed full-suite baseline.

External heavyweight verification PASSED at 2027-01-02T07:17:20+01:00: the
gates passed py_compile for the new coverage test, all-template Jinja parsing,
the fresh-SQLite migration chain, the memory-capped regression core with 1917
passed, 7 skipped and 350 warnings in 1288.79 seconds, and memory-capped
SonarLint over 561 files with 0 file errors and 0 diagnostics; the Sonar gate
scope was one changed Python file. Finalize review found no implementation gap
and made no code correction, so heavyweight verification was not rerun.

Caveats: this is Linux-hosted unit evidence over JSON figure representations,
not a browser pixel comparison or packaged-install rehearsal. Only the eighth
CSV-order reporting/export module is complete in this row; project report
route computation and workspace report surfaces are explicitly queued as
T149J8, so no whole-area completion is claimed.

## T149J8 Test Management project report route coverage

Implementation slice: T149J8 completes the reporting/export remainder. The
only unresolved refreshed full-suite row in that remainder was
`testorchestrator/tm/report_routes.py`. The two cross-project workspace
surfaces have no remaining numeric gap in the refreshed reconciliation: all
four `testorchestrator/tm/workspace_report_routes.py` targets measure 100% in
the full-suite inventory, while seven `testorchestrator/tm/workspace_reports.py`
targets measure 100% and `_result_scope_by_project` measures 93.10%. Those rows
carried only stratified-sample candidate evidence, so they are already closed
as `already-covered-full-suite`; no continuation row is queued.

`tests/test_tm_report_routes_coverage.py` adds 17 behavior-first tests for
feature-gated extension, automation and release report availability with
fail-closed extension-registry and link-bridge failures; detached plan entries
and broken suite-parent chains; invalid saved query-metric filter values plus
keyword and custom-field exclusion edges; signature labels; empty and populated
burn-up row generation; build-filtered issue links, visibility filtering and
cross-project fallback suppression in issues-per-case; CSV row shape,
outdated-requirement revision flags, platform-matrix cells and execution-history
inclusion/header combinations; remaining assigned time for executed and
not-run entries; report-kind dispatch; preset lookup, export argument
whitelisting/truncation, request validation, export method/format/delivery
payloads, link-report permission gates and chart PNG downloads. The shared
`tests/tm_report_helpers.py` fixture builds a real permission-visible project,
plan, executions, assignments, signatures and deliberately inconsistent issue
rows rather than substituting the aggregation database. No product code,
schema migration, route behavior or permission surface changed, and custom
report composition remains untouched, preserving the labelled backing-row
semantics pinned by the report-builder slice.

`tests/bdd/test_bdd_tm_report_routes.py` and
`tests/bdd/features/tm_report_routes.feature` add two genuine pytest-bdd
user journeys required by the unit + pytest-bdd classification: a Test Manager
filters query metrics in the browser and receives the same beta-only rows in
the CSV export, and downloads a real PNG chart for an empty milestone chart.
The second journey exercises the response content type, PNG signature and
attachment disposition rather than merely the route status.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the
three new Python test/helper files; the uninstrumented memory-capped unit file
passed 17 tests in 10.44 seconds and the uninstrumented memory-capped pytest-bdd
file passed exactly its two scenario tests in 2.67 seconds; the memory-capped
coverage-instrumented measurements passed 17 unit tests in 18.41 seconds and
two pytest-bdd tests in 4.16 seconds and combined those two focused data files;
`tests/test_tm_changelog.py` passed 4 tests in 0.18 seconds after the release
note update.
`.devin/verification/t149j8-report-routes-coverage/target-summary.csv` reports
all 28 row-named `testorchestrator/tm/report_routes.py` targets at 100%
combined line/branch coverage with no missing lines or branches. The focused
measurement intentionally runs only these new files and is not a refreshed
full-suite baseline.

Coverage tracing currently trips SQLAlchemy's compiled Cython cache-key path
on this host when that extension performs lazy per-class traversal generation
under the tracer (`TypeError: 'InternalTraversal' object is not callable`).
The measurement runner therefore primes representative SQLAlchemy select,
join, filter, grouping, insert, update and delete cache-key generation once
before coverage starts, then runs the real installed SQLAlchemy build normally.
This does not substitute a pure-Python SQLAlchemy tree and does not measure or
change application report behavior; it only avoids the tracer/compiler lazy-
initialization incompatibility. Ordinary uninstrumented tests used the real
installation without that runner.

External heavyweight verification PASSED at 2027-01-02T08:21:02+01:00:
py_compile of the new/changed Python coverage files, all-template Jinja parse,
fresh-SQLite migration chain, memory-capped regression core 1936 passed/7
skipped/350 warnings in 1277.80 seconds, and memory-capped SonarLint over 564
files with 0 file errors/0 diagnostics; the gate scope was 5 changed Python
files. Finalize review found no implementation gap and made no code correction,
so heavyweight verification was not rerun.

Caveats: this is Linux-hosted Flask-test-client/unit and pytest-bdd evidence,
not a browser pixel comparison, packaged-install rehearsal or refreshed
full-suite baseline. Coverage outside the 28 named report-route targets is
still inherited from the pre-existing full-suite evidence; the focused module
percentage is lower because unrelated already-covered report kinds are not the
target of this slice.

## T149K Test Management specification copy-engine coverage

Implementation slice: T149K owns the P1 copy, exchange and documents area in
CSV item order. The full 20-module area is still too large for one honest row,
so this slice completes only the first CSV-order module,
`testorchestrator/tm/copy_engine.py`. Copy jobs/routes, copy support models,
document builders/exports/jobs/routes, CSV import routes, plan and requirement
copying, and the complete XML export/import/mapping/session surface remain
queued as T149K1 rather than being silently dropped or superficially claimed.

`tests/test_tm_copy_engine_coverage.py` adds 25 behavior-first tests for
copy-option defaults and bounded object counts; suite/case name-conflict
resolution and target-parent keying; attachment copy refusal reasons for
disabled copies, missing or invalid stored objects, unavailable backends,
oversize files and disallowed types; custom-field applicability, validation
and target enablement; keyword creation/reuse and unsupported object types;
exact-title coverage matching, ambiguous matches and disabled requirement
support; shared automation bridge activation and duplicate/previously copied
link reuse; version pinning and fallbacks; suite/case dry-run outcomes,
descendant-copy refusal, wrapper suites and preserved hierarchy; atomic-copy
refusal when any selected object would be skipped; project-template copy
planning, default conflicts, execution and reuse; relation endpoint planning,
duplicate detection, cycle refusal and execution reporting; dependency
processing for attachments, custom fields, keywords, coverage and automation
links; terminal reused/skipped rows without inventing target objects; written
file compensation; and immediate/background cancellation without partial
copies. The tests use real projects, versions, templates, keywords, links,
relations and database rows rather than substituting the copy planner or
transactional executor.

One product defect exposed by the new behavior tests was corrected in
`testorchestrator/tm/copy_engine.py`: a missing stored attachment object is
now classified before generic `OSError` handling, so copy reports distinguish
an absent object (`stored file is missing`) from an invalid object reference
instead of unreachable exception ordering masking the specific reason. No
schema migration, route behavior or permission surface changed. The extension
CSV classifies this item as unit coverage, so no pytest-bdd journey is claimed
for the non-interactive planner/executor internals.

Focused implementation evidence: `py_compile` passed for the changed product
and test files; the uninstrumented memory-capped focused file passed 25 tests
in 15.48 seconds. Four focused copy-engine test files were measured
sequentially with branch coverage: `tests/test_tm_copy_engine.py` passed 10
tests in 13.09 seconds, `tests/test_tm_copy_cross_project.py` passed 13 tests
in 19.44 seconds, `tests/test_tm_copy_automation_links.py` passed 3 tests in
3.83 seconds, and `tests/test_tm_copy_engine_coverage.py` passed 25 tests in
24.67 seconds.
`.devin/verification/t149k-copy-engine-coverage/target-summary.csv` reports
all 94 row-named `testorchestrator/tm/copy_engine.py` target functions at or
above 85% combined line/branch coverage: 78 measure 100%, and the lowest is
`SpecCopyPlanner._resolve_case_copy_name` at 86.67%. The focused module
measurement is 98% combined line/branch coverage. This focused measurement is
not a refreshed full-suite baseline.

Coverage tracing currently trips SQLAlchemy's compiled Cython cache-key path
on this host when that extension performs lazy per-class traversal generation
under the tracer (`TypeError: 'InternalTraversal' object is not callable`).
The measurement runner therefore primes representative SQLAlchemy select,
join, filter, grouping, insert, update and delete cache-key generation once
before coverage starts, then runs the real installed SQLAlchemy build normally.
This does not substitute a pure-Python SQLAlchemy tree and does not measure or
change application copy behavior; it only avoids the tracer/compiler lazy-
initialization incompatibility. Ordinary uninstrumented tests used the real
installation without that runner.

External verification outcome: the first heavyweight run completed the
regression core but failed its final static-analysis gate on one
`python:S9073` composite assertion in `tests/test_tm_copy_engine_coverage.py`.
The composite assertion was split without changing any expectation. The final
external verification passed at 2027-01-02T10:15:14+01:00: `py_compile` of the
seven changed Python coverage/product files, all-template Jinja parsing and the
fresh-SQLite alembic migration chain succeeded; the memory-capped regression
core passed 1,961 tests with 7 skipped and 350 warnings in 1,721.69 seconds;
and memory-capped SonarLint scanned 565 files with 0 file errors and 0
diagnostics, with the gate covering 7 changed Python files. Finalize review
found no implementation gap and made no code correction, so heavyweight
verification was not rerun.

Caveats: this is Linux-hosted unit/database evidence with the Flask test
application rather than a browser journey, packaged-install rehearsal or live
background-worker deployment. Only the first of the 20 copy/exchange/document
CSV modules is complete in this row; the remaining 19 modules are explicitly
queued as T149K1, so no whole-area completion is claimed. Focused coverage
measurement is not a refreshed full-suite baseline.

## T149K1 Test Management copy job backend coverage

Implementation slice: T149K1 owns the continuation of the P1 copy, exchange
and documents area after `copy_engine.py`. The full 19-module remainder is
still too large for one honest row, so this slice completes the first coherent
CSV-order backend group: `testorchestrator/tm/copy_jobs.py`,
`testorchestrator/tm/copy_models.py` and
`testorchestrator/tm/copy_progress.py`. Copy wizard/history routes, generated
documents, CSV import, plan and requirement copying, and the XML surface are
explicitly queued as T149K2 rather than being superficially claimed.

`tests/test_tm_copy_jobs_coverage.py` adds 21 behavior-first tests for
background threshold and object-count decisions, durable queued payload and
report metadata, commit boundaries, malformed copy-run JSON refusal,
cancellation marker/database fallback and error tolerance, progress-sidecar
round trips and malformed/unwritable-file fail-closed behavior, worker
rebuild permission and source-visibility rechecks, exact dispatch across
specification/requirement/plan copy kinds, missing or foreign source-plan
refusal, unknown copy kinds, claim ordering and races, real worker rebuilding
and atomic execution of a specification copy, terminal execution-error
preservation, unexpected pre-execution failure marking, operational-log
evidence, disappearing-row tolerance and cancellation-marker cleanup. The
tests use real database rows, projects, users and one real specification copy
execution; controlled executor/builder probes are used only where the worker
orchestration boundary itself is the behavior under test.

No product defect was exposed in this slice. No product code, schema
migration, route behavior or permission surface changed. These three CSV rows
are unit-classified, so no pytest-bdd journey is claimed for the
non-interactive job backend.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the
new/changed Python files; the uninstrumented memory-capped focused file
passed 21 tests in 14.82 seconds; the memory-capped instrumented focused
measurement passed 21 tests in 20.43 seconds.
`.devin/verification/t149k1-copy-jobs-coverage/target-summary.csv` reports
all 22 row-named targets in `copy_jobs.py`, `copy_models.py` and
`copy_progress.py` at 100% combined line/branch coverage; the measured
modules are also at 100%. This focused measurement is not a refreshed
full-suite baseline.

As in T149K, the measurement runner primes representative SQLAlchemy select,
join, filter, grouping, insert, update and delete cache-key generation once
before coverage starts to avoid the host's compiled-Cython lazy-generation
tracer incompatibility. It uses the real installed SQLAlchemy build and does
not substitute application code. Ordinary uninstrumented tests did not need
that runner.

External heavyweight verification PASSED at 2027-01-02T12:14:22+01:00 after
one repair for four `python:S8997` major monkeypatch-scope findings in the new
test. The passing rerun completed `py_compile` for 8 changed Python files,
all-template Jinja parsing, the fresh-SQLite migration chain, the memory-capped
regression core with 1982 passed, 7 skipped and 350 warnings in 1441.96
seconds, and memory-capped SonarLint over 566 files with 0 file errors and 0
diagnostics; the Sonar gate scope was 8 changed Python files. Finalize review
found no implementation gap and made no code correction, so heavyweight
verification was not rerun.

Caveats: evidence is Linux-hosted unit/database behavior with the Flask test
application rather than a live background-worker deployment or packaged
install. The focused measurement is not a refreshed full-suite baseline, and
SQLAlchemy cache-key priming is only the documented host compiled-Cython
tracer workaround while using the real installed SQLAlchemy build. Only the
first three of the 19 T149K1-scope modules are complete; the remaining 16
modules are queued as T149K2, so no whole-area completion is claimed.

## T149K2 Test Management copy route coverage

Implementation slice: T149K2 completes only the first coherent CSV-order
interactive-route module, `testorchestrator/tm/copy_routes.py`. Generated
document builders/exports/jobs/routes, CSV import routes, plan and requirement
copying, and the complete XML export/import/mapping/session surface remain
queued as T149K3 rather than being silently dropped or superficially claimed.

`tests/test_tm_copy_routes_coverage.py` adds 16 behavior-first tests using real
projects, memberships, suites, cases, requirement structures, plans, copy runs
and database rows. Coverage includes specification-tree ancestor and suite-name
filtering; wizard preselection and target preselection; empty selection
validation; same-project default target-suite fallback for case and suite
selections, including invalid candidates; target loading and same-project versus
cross-project status defaults; inactive-target redirection; mandatory dry-run
fingerprints; validation-error preview cleanup; rebuilt validation failures;
background-threshold queueing; atomic execution failure feedback without a copy
report; requirement and plan wizard selection/options/bad-step handling; copy
settings authorization, validation, mandatory audit reason and persisted
defaults; pull-entry kind/source/target validation; report visibility for
involved-project users and creators; foreign-run isolation; CSV formula
escaping; and cancellation behavior for finished, running, unknown, queued and
permission-refused copy runs.

`tests/bdd/test_bdd_tm_copy_routes.py` plus
`tests/bdd/features/tm_copy_routes.feature` adds two browser-free Flask-client
pytest-bdd journeys: a Test Manager pulls a source case through the target-side
entry into the preselected specification wizard, reviews the mandatory dry run,
confirms it and sees the stored report/source mapping; and a designer who can
read the source but only view the target is refused at preview with no copy run
or target object. `tests/tm_copy_route_helpers.py` shares deterministic real
database setup between the unit and journey tests.

No product defect was exposed in this slice. No product code, schema migration,
route behavior or permission surface changed.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the
new/changed Python files. The uninstrumented memory-capped focused unit file
passed 16 tests in 15.32 seconds and the uninstrumented memory-capped
pytest-bdd file passed 2 scenario tests in 2.46 seconds. Branch-coverage
measurement files were run sequentially under the memory cap: the new unit file
passed 16 tests in 22.99 seconds, the pytest-bdd file passed 2 tests in 4.11
seconds, `tests/test_tm_copy_engine.py` passed 10 tests in 14.23 seconds,
`tests/test_tm_copy_cross_project.py` passed 13 tests in 19.41 seconds and
`tests/test_tm_plan_copy.py` passed 16 tests in 20.74 seconds.
`tests/test_tm_changelog.py` passed 4 tests in 0.27 seconds.
`.devin/verification/t149k2-copy-routes-coverage/target-summary.csv` reports
all 31 row-named `testorchestrator/tm/copy_routes.py` target functions at or
above 85% combined line/branch coverage: 28 measure 100%, and the lowest is
`_copy_plan_options` at 93.75%. The focused module measurement is 98.04%
combined line/branch coverage. This focused measurement is not a refreshed
full-suite baseline.

As in the previous copy slices, the measurement runner primes representative
SQLAlchemy select, join, filter, grouping, insert, update and delete cache-key
generation once before coverage starts to avoid the host's compiled-Cython
lazy-generation tracer incompatibility. It uses the real installed SQLAlchemy
build and does not substitute application code. Ordinary uninstrumented tests
did not need that runner.

External heavyweight verification PASSED at 2027-01-02T13:26:54+01:00. The
passing gate compiled the 12 changed Python files, parsed every Jinja template,
applied the fresh-SQLite alembic migration chain, completed the memory-capped
regression core with 2,000 passed, 7 skipped and 350 warnings in 1,448.92
seconds, and scanned 569 files with memory-capped SonarLint producing 0 file
errors and 0 diagnostics; the Sonar gate scope was 12 changed Python files.
Finalize review found no implementation gap and made no code correction, so
heavyweight verification was not rerun.

Caveats: evidence is Linux-hosted unit/database and browser-free Flask-client
journey behavior rather than browser pixel comparison, a live background-worker
deployment or packaged install. The fresh migration-chain gate used SQLite
rather than live PostgreSQL. The focused measurement is not a refreshed
full-suite baseline. SQLAlchemy cache-key priming is only the documented host
compiled-Cython tracer workaround while using the real installed SQLAlchemy
build. Only `copy_routes.py` is complete in this row; the remaining 15
copy/exchange/document modules are explicitly queued as T149K3, so no
whole-area completion is claimed.

## T149K3 Test Management generated-document builder coverage

Implementation slice: T149K3 completes only the first coherent CSV-order
module in the remaining document/import/XML area,
`testorchestrator/tm/document_builders.py`. Document format exporters, document
job/model/route surfaces, CSV import, plan and requirement copying, and the XML
export/import/mapping/session surface remain queued as T149K4 rather than being
superficially claimed.

`tests/test_tm_document_builders_coverage.py` adds six behavior-first tests
using real projects, suites, cases, versions, steps, keywords, custom fields,
attachments, requirement trees, traceability links, typed relations and
electronic-signature rows. Coverage includes multivalue selection normalization;
empty attachment/custom-field/coverage inputs; stored versus pruned attachment
lines; revision-pinned coverage labels; optional estimated-duration and
signature rows; selected-suite exclusion versus whole-project unsuited cases;
suite details, attachment and copy-origin paragraphs; step action/expected
result/attachment composition; hidden custom-field exclusion; invalid suite
refusal; grouped and ungrouped requirement sections; scope and acceptance
criteria; outgoing and inverse typed-relation labels; outdated covering-case
revision disclosure; report filter redaction of reserved control fields;
empty-filter fallback; header/row preservation; and metadata truncation. The
tests exercise the real content builders rather than substituting their HTML,
office-format or route layers.

No product defect was exposed in this slice. No product code, schema migration,
route behavior or permission surface changed. This CSV row is unit-classified,
so no pytest-bdd journey is claimed for the non-interactive content-builder
internals.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the new
test file. The uninstrumented memory-capped focused file passed six tests in
2.24 seconds. Branch-coverage measurement files were run sequentially under the
memory cap: the new focused file passed six tests in 3.59 seconds and the
existing `tests/test_tm_documents.py` measurement passed eight tests in 12.37
seconds. `tests/test_tm_changelog.py` passed four tests in 0.15 seconds.
`.devin/verification/t149k3-document-builders-coverage/target-summary.csv`
reports all 15 row-named `testorchestrator/tm/document_builders.py` targets at
or above 85% combined line/branch coverage: 11 measure 100%, and the lowest is
`_requirement_document_context` at 92.00%. In that focused combined measurement
the module is 97.48% covered and every coverage.py-reported function in it is at
least 85.19%. This focused measurement is not a refreshed full-suite baseline.

As in the previous copy slices, the measurement runner primes representative
SQLAlchemy select, join, filter, grouping, insert, update and delete cache-key
generation once before coverage starts to avoid the host's compiled-Cython
lazy-generation tracer incompatibility. It uses the real installed SQLAlchemy
build and does not substitute application code. Ordinary uninstrumented tests
did not need that runner.

External heavyweight verification PASSED at 2027-01-02T14:24:48+01:00. The
passing gate compiled the 12 changed Python files, parsed every Jinja template,
applied the fresh-SQLite alembic migration chain, completed the memory-capped
regression core with 2,006 passed, 7 skipped and 350 warnings in 1,363.68
seconds, and scanned 570 files with memory-capped SonarLint producing 0 file
errors and 0 diagnostics; the Sonar gate scope was 12 changed Python files.
Finalize review found no implementation gap and made no code correction, so
heavyweight verification was not rerun.

Caveats: evidence is Linux-hosted unit/database behavior with the Flask test
application rather than browser pixel comparison, a live background-worker
deployment or packaged install. The focused measurement combines the new test
file with the existing generated-document test file; it is not a refreshed
full-suite baseline. SQLAlchemy cache-key priming is only the documented host
compiled-Cython tracer workaround while using the real installed SQLAlchemy
build. Only `document_builders.py` is complete in this row; the remaining 14
copy/exchange/document modules are explicitly queued as T149K4, so no
whole-area completion is claimed.

## T149K4 Test Management generated-document export coverage

Implementation slice: T149K4 completes only the next coherent CSV-order module,
`testorchestrator/tm/document_exports.py`. Document job/model/route surfaces,
CSV import, plan and requirement copying, and the XML export/import/mapping/
session surface remain queued as T149K5 rather than being superficially claimed.

`tests/test_tm_document_exports_coverage.py` adds 15 behavior-first tests for
explicit checkbox normalization from both HTML multi-value form data and plain
mappings, unchecked-option absence, default retention when no option payload is
present, document-language fallback, spreadsheet formula-prefix neutralization
and control-character stripping in CSV/Excel cells, preservation of numeric
Excel export values, section-based workbook composition with Markdown rendered
as plain text, branding/generated metadata and print header/footer propagation,
export-table freeze/filter behavior, explicit openpyxl/fpdf dependency failure
messages, deterministic PDF text fitting for empty, fitting, truncated and
impossible strings, real-font PDF generation for a wide table-of-contents
document, propagation of packaged-font validation failures and wrapping of
unexpected font-loading errors. The tests inspect real XLSX workbooks and real
PDF bytes rather than substituting the output builders. No product code, schema
migration, route behavior or permission surface changed. The CSV item is
unit-classified and non-interactive, so no pytest-bdd journey is claimed.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the new
test and measurement scripts. The uninstrumented memory-capped focused file
passed 15 tests in 0.61 seconds; the instrumented memory-capped focused file
passed 15 tests in 1.39 seconds; the existing instrumented
`tests/test_tm_documents.py` file passed 8 tests in 13.53 seconds.
`.devin/verification/t149k4-document-exports-coverage/target-summary.csv`
reports all six row-named `testorchestrator/tm/document_exports.py` targets at
100% combined line/branch coverage. In that combined focused measurement the
module measures 95.19% combined line/branch coverage (97.48% statements and
88.36% branches). This focused measurement is not a refreshed full-suite
baseline. External heavyweight verification PASSED at
2027-01-02T15:17:41+01:00: py_compile of 14 changed Python files,
all-template Jinja parse, fresh-SQLite migration chain, memory-capped
regression core 2021 passed/7 skipped/350 warnings in 1367.61s, and
memory-capped SonarLint over 571 files with 0 file errors/0 diagnostics, gate
scope 14 changed Python files. Finalize review found no implementation gap and
made no code correction, so heavyweight verification was not rerun.

Caveats: this is Linux-hosted unit/document-artifact evidence rather than a
browser pixel comparison, live worker deployment or packaged-install rehearsal.
The fresh migration-chain gate used SQLite rather than live PostgreSQL. The
dependency-import failures use narrowly scoped import hooks to prove the
product's explicit operational error shape; successful XLSX/PDF generation uses
the real installed openpyxl, fpdf2 and packaged-font validation path. Only
`document_exports.py` is complete in this row; the remaining 13
copy/exchange/document modules are explicitly queued as T149K5, so no
whole-area completion is claimed.

## T149K5 Test Management generated-document job and metadata coverage

Implementation slice: T149K5 completes only the next coherent CSV-order
generated-document backend slice, `testorchestrator/tm/document_jobs.py`
together with its directly coupled metadata model
`testorchestrator/tm/document_models.py`. Document routes, CSV import, plan
and requirement copying, and the XML export/import/mapping/session surface
remain queued as T149K6 rather than being superficially claimed.

`tests/test_tm_document_jobs_coverage.py` adds 10 behavior-first tests for
malformed and wrong-shape generated-document payload refusal,
background-threshold defaults, invalid-value fallback and minimum clamping,
local-only generated-document path resolution with portable separator
normalization and root-escape refusal, durable payload user/project existence
plus private-project visibility revalidation, requirement-specification
content rebuilding with preserved timezone, missing/foreign
requirement-specification and unknown-kind refusal, worker claim-race loss,
failed rebuild terminal state with operational-log evidence and partial-byte
cleanup, configured-storage outage recording and terminal failure, successful
worker rebuild of a requirement-specification HTML artifact with real byte
reading, and tolerance of stream-close failure. No product code, schema
migration, route behavior or permission surface changed. Both CSV items are
unit-classified and non-interactive, so no pytest-bdd journey is claimed.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the
new test. The uninstrumented memory-capped focused file passed 10 tests in
8.83 seconds; the instrumented memory-capped focused file passed 10 tests in
10.81 seconds; the existing instrumented `tests/test_tm_documents.py` file
passed 8 tests in 12.38 seconds.
`.devin/verification/t149k5-document-jobs-coverage/target-summary.csv`
reports all seven row-named `testorchestrator/tm/document_jobs.py` and
`testorchestrator/tm/document_models.py` targets at least 93.02% combined
line/branch coverage, six at 100%. `_process_document_candidate` is 93.02%
with only the defensive cleanup-exception/disappearing-row path unexecuted.
In the combined focused measurement `document_jobs.py` measures 91.54% and
`document_models.py` measures 100% combined line/branch coverage. This focused
measurement is not a refreshed full-suite baseline. External heavyweight
verification PASSED at 2027-01-02T16:09:49+01:00: py_compile of 16 changed
Python files, all-template Jinja parse, fresh-SQLite migration chain,
memory-capped regression core 2031 passed/7 skipped/350 warnings in
1342.70s, and memory-capped SonarLint over 572 files with 0 file errors/0
diagnostics, gate scope 16 changed Python files. Finalize review found no
implementation gap and made no code correction, so heavyweight verification
was not rerun.

Caveats: this is Linux-hosted unit/database evidence with the Flask test
application rather than a live worker deployment, browser pixel comparison or
packaged-install rehearsal. The fresh migration-chain gate used SQLite rather
than live PostgreSQL. SQLAlchemy cache-key priming is used only in the
measurement runner to avoid the host compiled-Cython tracer incompatibility
while tests use the real installed SQLAlchemy build. Only
`document_jobs.py` and `document_models.py` are complete in this row; the
remaining 11 copy/exchange/document modules are explicitly queued as T149K6,
so no whole-area completion is claimed.

## T149K6 Test Management generated-document route coverage

Implementation slice: T149K6 completes only the next coherent CSV-order
interactive-route module, `testorchestrator/tm/document_routes.py`. CSV import,
plan and requirement copying, and the XML export/import/mapping/session surface
remain queued as T149K7 rather than being superficially claimed.

`tests/test_tm_document_routes_coverage.py` adds eight behavior-first tests
using real Flask requests, database rows, users, memberships, restricted plans,
audit rows and locally stored generated-document bytes. Coverage includes
administrator document-setting rendering, invalid background-threshold refusal,
mandatory audit-reason enforcement, bounded branding persistence with structured
change audit, non-administrator refusal, specification-document form rendering,
GET export refusal, invalid format and foreign-suite refusal, selected-suite
HTML delivery with safe attachment headers and excluded-suite omission,
generated-document list/detail filtering for ordinary, visible-plan,
hidden-plan, missing-plan and foreign rows, private-project non-member 404s,
incomplete or missing-byte download refusal, configured-storage outage 503 and
operational-log evidence, one-shot delete-failure delivery with cleanup retry
metadata, and retained repeated downloads. `tests/bdd/test_bdd_tm_document_routes.py`
plus `tests/bdd/features/tm_document_routes.feature` adds exactly two
browser-free Flask-client journeys: a Test Manager generates a selected-suite
HTML specification document and receives only the selected case with safe
download headers, and a plan-restricted member sees only the visible generated
document while direct access to the hidden document answers 404.
`tests/tm_document_route_helpers.py` shares deterministic real-database setup.
No product code, schema migration, route behavior or permission surface changed.

Focused implementation evidence: `py_compile` and `pyflakes` passed for the new
test/helper/pytest-bdd files and measurement scripts. The uninstrumented
memory-capped unit file passed 8 tests in 6.57 seconds; the uninstrumented
memory-capped pytest-bdd file passed exactly its 2 scenario tests in 2.73
seconds. Sequential memory-capped instrumented measurements passed the new unit
file with 8 tests in 10.38 seconds, the pytest-bdd file with 2 tests in 3.44
seconds, and existing `tests/test_tm_documents.py` with 8 tests in 12.53
seconds. `tests/test_tm_changelog.py` passed 4 tests in 0.17 seconds.
`.devin/verification/t149k6-document-routes-coverage/target-summary.csv`
reports all seven row-named `testorchestrator/tm/document_routes.py` targets at
100% combined line/branch coverage, with the focused module at 100% statements
and branches in the combined measurement. Measurement primes representative
SQLAlchemy cache-key generation before tracing only to avoid the host
compiled-Cython lazy-generation tracer incompatibility while using the real
installed SQLAlchemy build. This focused measurement is not a refreshed
full-suite baseline. External heavyweight verification PASSED at
2027-01-02T17:10:13+01:00: py_compile of 20 changed Python files,
all-template Jinja parse, fresh-SQLite migration chain, memory-capped
regression core 2041 passed/7 skipped/350 warnings in 1368.43 seconds, and
memory-capped SonarLint over 575 files with 0 file errors/0 diagnostics,
gate scope 20 changed Python files. Finalize review found no implementation
gap and made no code correction, so heavyweight verification was not rerun.

Caveats: this is Linux-hosted unit/database and browser-free Flask-client
evidence rather than browser pixel comparison, a live background-worker
deployment or packaged-install rehearsal. The fresh migration-chain gate used
SQLite rather than live PostgreSQL. SQLAlchemy cache-key priming is only the
documented host compiled-Cython tracer workaround while tests use the real
installed SQLAlchemy build. Only `document_routes.py` is complete in this row;
the remaining 10 copy/exchange/document modules are explicitly queued as
T149K7, so no whole-area completion is claimed.

## T149K7 Test Management CSV import/export route coverage

Implementation slice: T149K7 completes only the next coherent CSV-order
interactive-route module, `testorchestrator/tm/import_routes.py`. Plan and
requirement copying plus the XML export/import/mapping/session surface remain
queued as T149K8 rather than being superficially claimed.

`tests/test_tm_import_routes_coverage.py` adds 23 behavior-first tests using
real Flask requests, database rows, users, memberships, immutable case versions,
keywords, typed relations, repository script links and audit rows. Coverage
includes CSV formula-cell neutralization and keyword escaping; suite, step,
relation, signature and missing-version export serialization; safe download
names; duplicate create/update/skip planning; atomic case creation and update
with generated identifiers, immutable version history, keyword inheritance or
explicit replacement, minute parsing fallback, second-pass relation mapping and
rollback without partial rows; malformed CSV, malformed confirm payloads,
missing uploads, unsupported formats, read-only projects, fixed-permission 403s
and private-project non-member 404s; extension import row normalization,
structured list conversion, parser result validation and fault isolation; and
extension export byte-stream validation, size/type refusal, safe filenames and
failure redirects. `tests/bdd/test_bdd_tm_import_routes.py` plus
`tests/bdd/features/tm_import_routes.feature` adds exactly two browser-free
Flask-client journeys: a Test Manager previews, confirms and exports two
related CSV cases with audit evidence, and a Tester receives 403 in a member
project while a private non-member project answers 404 for both exchange
routes. `tests/tm_import_route_helpers.py` shares deterministic real-database
setup.

The behavior-first pass exposed and fixed one real security/audit defect in
`testorchestrator/tm/import_routes.py`: case export now enforces the fixed
`import_export` capability instead of only project visibility, and successful
CSV or extension case exports write `tm.spec.exported` audit evidence with the
format and suite scope. No schema migration or permission-matrix change was
made.

Focused implementation evidence: `py_compile` passed for the changed product,
test, helper, pytest-bdd and measurement files; `pyflakes` passed for the new
test/helper/pytest-bdd files (the product module retains its pre-existing
deliberately ignored pre-existing `_editable` import). The uninstrumented
memory-capped unit file passed 23 tests in 16.57 seconds and the uninstrumented
pytest-bdd file passed exactly its 2 scenario tests in 2.45 seconds. Sequential
memory-capped instrumented measurements passed the new unit file with 23 tests
in 27.88 seconds, the pytest-bdd file with 2 tests in 4.27 seconds, existing
`tests/test_tm_import.py` with 6 tests in 10.30 seconds and existing
`tests/test_tm_repository_links.py` with 13 tests in 16.58 seconds. Additional
memory-capped regression feedback passed `tests/test_tm_extensions.py` with 18
tests in 15.63 seconds, `tests/test_tm_keywords.py` with 16 tests in 17.54
seconds, `tests/test_tm_case_relations.py` with 15 tests in 12.52 seconds,
`tests/test_tm_delta_case_additions.py` with 5 tests in 5.46 seconds and
`tests/test_tm_changelog.py` with 4 tests in 0.18 seconds.
`.devin/verification/t149k7-import-routes-coverage/target-summary.csv` reports
all 19 row-named `testorchestrator/tm/import_routes.py` targets at 100%
combined line/branch coverage, with the focused module at 99.83% combined
coverage; the only unexecuted branch is the defensive missing-relation-endpoint
branch in `_case_relations_export`. Measurement primes representative SQLAlchemy
cache-key generation before tracing only to avoid the host compiled-Cython
lazy-generation tracer incompatibility while using the real installed SQLAlchemy
build. This focused measurement is not a refreshed full-suite baseline.
External heavyweight verification PASSED at 2027-01-02T19:36:35+01:00:
py_compile of 23 changed Python files, all-template Jinja parse,
fresh-SQLite migration chain, memory-capped regression core 2066 passed/7
skipped/350 warnings in 1468.46 seconds, and memory-capped SonarLint over
578 files with 0 file errors/0 diagnostics, gate scope 23 changed Python
files. Finalize review found no implementation gap and made no code
correction, so heavyweight verification was not rerun.

Caveats: this is Linux-hosted unit/database and browser-free Flask-client
evidence rather than browser pixel comparison, a live background-worker
deployment or packaged-install rehearsal. The fresh migration-chain gate used
SQLite rather than live PostgreSQL. Focused measurement is not a refreshed
full-suite baseline, and SQLAlchemy cache-key priming is only the documented
host compiled-Cython tracer workaround while tests use the real installed
SQLAlchemy build. Only `import_routes.py` is complete in this row; the
remaining nine plan/requirement-copy and XML modules are explicitly queued as
T149K8, so no whole-area completion is claimed.
