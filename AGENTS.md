# TestOrchestrator — agent notes

## Project direction

- Flask (Python) test orchestration + test management product. UI is
  server-rendered Jinja templates; no SPA framework.
- Branch for the 2.9.0 Test Management work: `feature/2.9.0`. Every
  completed task is committed with a detailed body and pushed.
- GitHub pushes use the plaintext HTTPS credential in `~/.git-credentials`
  (never print it): `git -c credential.helper=store push origin feature/2.9.0`.

## Build, run, verify

- Python virtualenv: `.venv/` — always use `.venv/bin/python`.
- TM regression core: `.venv/bin/python -m pytest tests/test_tm_*.py tests/test_modules.py tests/test_workspaces.py -q`
- Full suite: `.venv/bin/python -m pytest tests/ -q` (heavyweight, minutes)
- Demo/dev run: `.venv/bin/python -m flask --app testorchestrator run --port 18080`
- Migrations: alembic via `flask db upgrade`; new revisions must be
  additive-only and apply cleanly on a fresh database.

## Autonomous task automation

- `.devin/TestOrchestrator-Task.md` is the authoritative sequential
  remaining-work queue for the Test Management module. Work one row per
  run; mutate rows only through `.devin/taskfile.sh`.
- Do not run independent tests or subagents in parallel. Heavyweight
  commands (pytest suites) must use `.devin/run-capped.sh` — it
  fail-closed enforces `MemoryMax=4G`.
- Task rows are phase-separated: implementation agents may run py_compile
  and individual focused test files, then set `status=verify`;
  `.devin/taskloop.sh` runs `.devin/verify-task.sh` (syntax gate, jinja
  parse, fresh-DB migration chain, TM test suite, final SonarLint static
  analysis gate) only after the agent exits. Verification passes move rows
  to `finalize`; failures invoke a repair agent with the exact log. Do not
  bypass this workflow.
- SonarLint batch static analysis is versioned in `tools/sonar_scan.py` and
  is an external-verification-only JVM workload — never run the scan inside
  an implementation agent. It auto-detects the newest installed SonarLint
  VSCode language-server extension under `~/.devin/extensions`, prefers a
  legacy bundled `analyzers/sonarpython.jar` or the version-matched cached
  on-demand Python analyzer, and otherwise lets the server manage the
  on-demand analyzer download. It scans Python under `testorchestrator/` and
  `tests/`, and ignores `__pycache__`. The generated
  root-level `migrations/versions/` tree is outside those scan roots by
  design; alembic migration shape is verified separately by the fresh-chain
  gate. Exact manual debugging usage, always under the memory cap:
  `.devin/run-capped.sh .venv/bin/python tools/sonar_scan.py scan --workspace . --progress`
  followed by `.venv/bin/python tools/sonar_scan.py gate --workspace . --results .devin/verification/sonar-results.json --baseline tools/sonar-baseline.json`.
  The normal verification path is the combined
  `.devin/run-capped.sh .venv/bin/python tools/sonar_scan.py check --workspace . --progress`.
  The gate uses `data.impactSeverity` (SonarLint's zero-based
  INFO/MINOR/MAJOR/CRITICAL/BLOCKER ordinal), fails operational scan errors,
  and fails unbaselined Major-or-higher findings in changed Python files.
  `tools/sonar-baseline.json` is the versioned explicit baseline for justified
  pre-existing minor/low findings only; it never suppresses Major-or-higher
  findings. T27's own initial verification intentionally passes `--all-files`
  because that row establishes and remediates the whole-codebase baseline.
- Every task commit must include a detailed body: implementation changes,
  affected areas, exact verification, remaining caveats. Update
  CHANGELOG.md (2.9.0 unreleased section) for every task — this is
  mandatory, but entries must be concise release-note style: a few lines
  per feature area, like the 2.8.x sections. Test counts, verification
  logs, migration revision names and implementation caveats belong in the
  commit body, never in the changelog. Never use internal milestone/spec
  names (Delta-1, Delta-2, or requirement IDs like REP-20/ITG-06) in
  changelog entries — write plain feature names users understand. Update
  docs/tm/DELTA1-IMPLEMENTATION-TRACKER.md statuses.
- Start the loop with `.devin/taskloop.sh --all` (sequential; stops when
  no runnable row remains).

## Test Management module conventions

- Spec sources: `docs/tm/TestManagement_Functional_Specification.md` and
  `docs/tm/TestManagement_Specification_Delta_1.md` — read the referenced
  sections before implementing; do not improvise beyond them.
- Code lives in `testorchestrator/tm/` (models, feature route modules,
  templates in `testorchestrator/tm/templates/tm/`).
- The fixed permission matrix is in `testorchestrator/tm/permissions.py`;
  never weaken it. Non-member access to private projects answers 404.
- The TM blueprint already prefixes `/tm` — routes inside TM modules must
  NOT repeat the prefix (this bug bit twice).
- Versioning is immutable: approved test cases / requirements past Draft
  create new versions rather than mutating; executions are immutable
  records with latest-wins semantics.
