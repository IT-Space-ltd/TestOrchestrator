#!/usr/bin/env bash
# Checkpoint suites — unambiguous combined result (owner item).
# Serial tests run in .venv EXCLUDING browser files (browser tests are the
# documented environmental split: they error without playwright browsers).
# Browser tests run in pw-venv, their canonical environment.
# Exit nonzero if either leg fails. Usage: run-checkpoint-suites.sh [outdir]
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-/tmp/checkpoint-suites}"
mkdir -p "$OUT"
cd "$REPO"

BROWSER_FILES=(tests/test_reports_browser.py tests/test_licence_browser.py tests/test_infra_controls_browser.py)

echo "== leg 1: serial suite in .venv (browser files excluded — canonical leg 2) =="
IGNORES=""
for f in "${BROWSER_FILES[@]}"; do IGNORES="$IGNORES --ignore=$f"; done
.venv/bin/python -m pytest tests/ -q --ignore=tests/e2e-ui $IGNORES > "$OUT/serial.log" 2>&1
SERIAL_RC=$?
tail -1 "$OUT/serial.log" | sed 's/^/serial: /'

echo "== leg 2: browser suites in pw-venv (canonical environment) =="
/tmp/pw-venv/bin/python -m pytest "${BROWSER_FILES[@]}" -q -rs > "$OUT/browser.log" 2>&1
BROWSER_RC=$?
tail -1 "$OUT/browser.log" | sed 's/^/browser: /'

echo "== combined =="
if [ $SERIAL_RC -eq 0 ] && [ $BROWSER_RC -eq 0 ]; then
  echo "CHECKPOINT-SUITES-GREEN (serial rc=0, browser rc=0; logs in $OUT)"
  exit 0
fi
echo "CHECKPOINT-SUITES-NOT-GREEN serial_rc=$SERIAL_RC browser_rc=$BROWSER_RC (logs in $OUT)"
exit 1
