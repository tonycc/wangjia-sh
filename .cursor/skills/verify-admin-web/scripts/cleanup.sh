#!/usr/bin/env bash
# Tear down only processes this verification run started. Keeps artifacts.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "$SCRIPT_DIR/lib.sh"

if [ "${1:-}" = "--help" ] || [ "${1:-}" = "-h" ]; then
  cat <<EOF
Usage: cleanup.sh

Stops PIDs recorded with STARTED_*=1 in state.env, releases the lock,
and never deletes artifacts under artifacts/.
EOF
  exit 0
fi

cd "$REPO_ROOT"
load_state

stop_pid() {
  local label="$1"
  local pid="$2"
  if [ -z "${pid:-}" ]; then
    return 0
  fi
  if ! kill -0 "$pid" 2>/dev/null; then
    log "$label pid $pid already gone"
    return 0
  fi
  log "stopping $label pid $pid"
  kill "$pid" 2>/dev/null || true
  local i=0
  while [ "$i" -lt 20 ] && kill -0 "$pid" 2>/dev/null; do
    sleep 0.25
    i=$((i + 1))
  done
  if kill -0 "$pid" 2>/dev/null; then
    log "force-killing $label pid $pid"
    kill -9 "$pid" 2>/dev/null || true
  fi
}

if [ "${STARTED_ADMIN:-0}" = "1" ]; then
  stop_pid "admin-web" "${ADMIN_PID:-}"
else
  log "admin-web was adopted; leaving it running"
fi

if [ "${STARTED_LOCAL_STACK:-0}" = "1" ]; then
  stop_pid "start-local stack" "${LOCAL_STACK_PID:-}"
  # start-local may have child uvicorn/celery; only kill the recorded wrapper.
  # Do not docker compose down — those deps are shared with the developer.
else
  log "API/local stack was adopted; leaving it running"
fi

release_lock
# Keep state.env for postmortem but mark cleaned
if [ -f "$STATE_FILE" ]; then
  printf "CLEANED_AT=%s\n" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >>"$STATE_FILE"
fi

log "cleanup done — artifacts preserved under $ARTIFACTS_DIR/${RUN_ID:-}"
if [ -n "${RUN_ID:-}" ] && [ -d "$ARTIFACTS_DIR/$RUN_ID" ]; then
  ls -la "$ARTIFACTS_DIR/$RUN_ID" || true
fi
