#!/usr/bin/env bash
# Canonical owner-instance launcher — see
# evidence/owner-acceptance-2.8.0/OWNER-INSTANCE-STARTUP.md
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
INSTANCE_DIR="/tmp/to-demo-instance"
PIDFILE="/tmp/to-owner-instance.pid"
LOG="/tmp/dev-app.log"

case "${1:-start}" in
  start)
    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
      echo "already running (pid $(cat "$PIDFILE"))"; exit 0
    fi
    [ -d "$INSTANCE_DIR" ] || { echo "refusing: $INSTANCE_DIR missing (never reseed)"; exit 1; }
    TO_INSTANCE_DIR="$INSTANCE_DIR" setsid nohup \
      "$REPO/.venv/bin/python" /tmp/dev-app.py > "$LOG" 2>&1 < /dev/null &
    echo $! > "$PIDFILE"
    sleep 5
    curl -sf -o /dev/null --max-time 8 http://127.0.0.1:8090/login \
      && echo "owner instance up at http://127.0.0.1:8090" \
      || { echo "started but not yet answering — check $LOG"; exit 2; }
    ;;
  stop)
    [ -f "$PIDFILE" ] && kill "$(cat "$PIDFILE")" 2>/dev/null && rm -f "$PIDFILE" && echo stopped || echo "not running"
    ;;
  status)
    [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null && echo "running (pid $(cat "$PIDFILE"))" || echo "not running"
    ;;
  *) echo "usage: $0 [start|stop|status]"; exit 64;;
esac
