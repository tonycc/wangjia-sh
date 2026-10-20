#!/usr/bin/env bash
# Start (or adopt) the local API + admin-web stack for verification.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "$SCRIPT_DIR/lib.sh"

if [ "${1:-}" = "--help" ] || [ "${1:-}" = "-h" ]; then
  cat <<EOF
Usage: launch.sh

Acquires the verification lock, ensures API readiness (via start-local
--no-model-derivation when needed), starts admin-web when needed, and writes
.state.env. Ready = readyz OK + admin HTTP 200.
EOF
  exit 0
fi

cd "$REPO_ROOT"
RUN_ID="${VERIFY_RUN_ID:-$(date +%Y%m%dT%H%M%S)-$$}"
acquire_lock

STARTED_API=0
STARTED_ADMIN=0
STARTED_LOCAL_STACK=0
API_PID=
ADMIN_PID=
LOCAL_STACK_PID=

if api_ready; then
  log "API already ready at ${API_BASE_URL}; adopting (will not kill on cleanup)"
else
  log "starting local stack (no model-derivation) via scripts/start-local.sh"
  # start-local stays in foreground; run in background and track our wrapper pid
  (
    cd "$REPO_ROOT"
    npm run start:local -- --no-model-derivation
  ) >"$RUN_DIR/start-local.log" 2>&1 &
  LOCAL_STACK_PID=$!
  STARTED_LOCAL_STACK=1
  wait_until "API readyz" 90 2 api_ready
fi

if admin_ready; then
  log "admin-web already ready at ${ADMIN_URL}; adopting (will not kill on cleanup)"
else
  log "starting admin-web (npm run dev:admin)"
  (
    cd "$REPO_ROOT"
    npm run dev:admin
  ) >"$RUN_DIR/admin-web.log" 2>&1 &
  ADMIN_PID=$!
  STARTED_ADMIN=1
  wait_until "admin-web" 60 2 admin_ready
fi

write_state
mkdir -p "$ARTIFACTS_DIR/$RUN_ID"

cat <<EOF

verify-admin-web launch OK
  RUN_ID:     $RUN_ID
  API:        $API_BASE_URL  (started=${STARTED_LOCAL_STACK})
  Admin:      $ADMIN_URL     (started=${STARTED_ADMIN})
  Artifacts:  $ARTIFACTS_DIR/$RUN_ID
  State:      $STATE_FILE

Next: .cursor/skills/verify-admin-web/scripts/doctor.sh
EOF
