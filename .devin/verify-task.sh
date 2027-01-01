#!/usr/bin/env bash
# External heavyweight verification for one task row, started by taskloop
# after the implementation agent exits. TestOrchestrator adaptation:
# Python syntax gate, focused new tests, the TM/module test suite, and the
# alembic migration chain on a fresh database.
set -u

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ID=${1:-}
if [ -z "$ID" ]; then
    echo "usage: $0 <task-id> [log-file]" >&2
    exit 64
fi
LOG=${2:-$ROOT/.devin/verification/$ID.log}
mkdir -p "$(dirname -- "$LOG")"

if [ "${TO_RUN_CAPPED_ACTIVE:-0}" != 1 ]; then
    : >"$LOG"
    exec "$ROOT/.devin/run-capped.sh" "$0" "$ID" "$LOG"
fi

cd "$ROOT" || exit 70
exec >>"$LOG" 2>&1

echo "verification for $ID started: $(date -Is)"
echo "repository: $ROOT"

PY=$ROOT/.venv/bin/python
if [ ! -x "$PY" ]; then
    echo "FAIL: missing virtualenv python at $PY"
    exit 70
fi

run_step() {
    echo
    echo "==> $*"
    "$@"
    rc=$?
    if [ "$rc" -eq 0 ]; then
        echo "<== PASS: $*"
    else
        echo "<== FAIL($rc): $*"
    fi
    return "$rc"
}

# 1. fast syntax gate on every changed python file
mapfile -t changed_py < <({
    git diff --name-only --diff-filter=d HEAD --
    git ls-files --others --exclude-standard
} | grep -E '\.py$' | sort -u)
if [ "${#changed_py[@]}" -gt 0 ]; then
    run_step "$PY" -m py_compile "${changed_py[@]}" || exit 1
else
    echo "no changed python files — syntax gate skipped"
fi

# 2. jinja templates of changed areas parse (catches unclosed tags)
run_step "$PY" - <<'PYEOF' || exit 1
import sys
from jinja2 import Environment
env = Environment()
bad = []
import glob
for f in glob.glob("testorchestrator/tm/templates/**/*.html", recursive=True):
    try:
        env.parse(open(f).read())
    except Exception as e:
        bad.append(f"{f}: {e}")
if bad:
    print("\n".join(bad))
    sys.exit(1)
print("jinja parse ok")
PYEOF

# 3. migration chain on a fresh database (alembic applies cleanly end to end)
run_step "$PY" - <<'PYEOF' || exit 1
import os, subprocess, sys, tempfile
tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "chain.db")
env = dict(os.environ)
env["TO_INSTANCE_DIR"] = tmp
env["TO_DATABASE_URI"] = "sqlite:///" + db
r = subprocess.run([sys.executable, "-m", "flask", "--app",
                    "testorchestrator", "db", "upgrade"],
                   capture_output=True, text=True, env=env, timeout=300)
if r.returncode != 0:
    print(r.stdout[-2000:])
    print(r.stderr[-2000:])
    sys.exit(1)
print("migration chain ok")
PYEOF

# 4. the TM/module/workspace test suite plus behavioural flows — the project's regression core
run_step "$PY" -m pytest tests/test_tm_*.py tests/bdd/test_bdd_*.py tests/test_modules.py \
    tests/test_workspaces.py -q || exit 1

# T149A additionally owns the full-suite coverage baseline. That instrumented
# measurement covers a broader and less release-clean pytest surface than the
# strict regression core above. The explicit failure allowance is therefore a
# measurement-only mode: exact failure/error counts and output remain in the
# JUnit/log evidence, the allowance never certifies those tests as passing, and
# operational coverage, combine, report or inventory-completeness failures still
# fail this gate. The baseline tool's measured pytest scope excludes only
# tests/e2e-ui, the separately installed acceptance suite that targets an
# external installed service rather than this checkout in-process. The baseline
# tool anchors sources to the editable workspace, excludes generated payload
# copies and requires the complete declared first-party file inventory.
if [ "$ID" = "T149A" ]; then
    run_step "$PY" tools/coverage_baseline.py baseline --workspace "$ROOT" \
        --label full-2026-12-31 --overwrite --allow-test-failures || exit 1
fi

# 5. SonarLint language-server static analysis. This is deliberately last:
# it starts a JVM and is too heavyweight for implementation agents. Rows
# with no Python changes cannot introduce Python diagnostics, so the scan is
# skipped there. T27 itself is the whole-codebase baseline/remediation row,
# so its first gate evaluation covers every scanned file rather than only the
# files touched while installing the gate.
if [ "$ID" = "T27" ] || [ "${#changed_py[@]}" -gt 0 ]; then
    sonar_args=(tools/sonar_scan.py check --workspace "$ROOT" --progress)
    if [ "$ID" = "T27" ]; then
        sonar_args+=(--all-files)
    fi
    run_step "$PY" "${sonar_args[@]}" || exit 1
else
    echo "no changed python files — SonarLint scan skipped"
fi

echo
echo "verification for $ID PASSED: $(date -Is)"
