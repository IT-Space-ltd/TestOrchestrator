# Owner instance — canonical startup configuration (2026-12-01)

Owner batch item 4. The owner instance is a dev-mode scratch instance for
review. This document is the single source of truth for how it is run;
the launcher script enforces it.

## Canonical configuration

| setting | value |
|---|---|
| launcher | `scripts/run-owner-instance.sh` (repo) |
| app definition | `/tmp/dev-app.py` (scratch, NOT in repo — see limitation) |
| instance dir | `/tmp/to-demo-instance` (scratch; data preserved across restarts) |
| required env | `TO_INSTANCE_DIR=/tmp/to-demo-instance` — **mandatory** |
| python | `<repo>/.venv/bin/python` (system python lacks deps) |
| listen | `0.0.0.0:8090` via waitress |
| database | sqlite at `$TO_INSTANCE_DIR/testorchestrator.db` |
| mode | dev-mode (create_all-initialized schema, working-tree code) |

## Failure modes this document exists to prevent (both observed)
1. **Missing `TO_INSTANCE_DIR`** — the app silently falls back to the repo's
   own `instance/` dir, which carries an old unrelated database. Symptom:
   confusing schema errors (missing columns). The launcher refuses to start
   without the variable set.
2. **System python** — `python3 /tmp/dev-app.py` dies with
   `ModuleNotFoundError: flask`. The launcher uses the venv interpreter.
3. **pkill self-match** — `pkill -f dev-app.py` in the same shell command as
   the relaunch kills the launching shell itself (the command string
   contains the pattern). The launcher stops by pidfile.

## Data preservation rules
- Never reset or reseed. The launcher never deletes the instance dir.
- Restarts are additive-only: schema repairs must go through migrations or
  explicitly ledgered additive repair, never drops.
