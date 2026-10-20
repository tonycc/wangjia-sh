#!/usr/bin/env bash
# Read-only readiness check for verify-admin-web.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "$SCRIPT_DIR/lib.sh"

if [ "${1:-}" = "--help" ] || [ "${1:-}" = "-h" ]; then
  cat <<EOF
Usage: doctor.sh

Checks API readyz, admin shell, port listeners, and seed-account login.
Requires an active lock/state unless VERIFY_ALLOW_ADHOC=1.
EOF
  exit 0
fi

cd "$REPO_ROOT"
load_state

if [ ! -f "$LOCK_FILE" ] && [ "${VERIFY_ALLOW_ADHOC:-0}" != "1" ]; then
  die "no verification lock at $LOCK_FILE — run launch.sh first (or VERIFY_ALLOW_ADHOC=1)"
fi

failures=0

check() {
  local name="$1"
  shift
  if "$@"; then
    printf "OK   %s\n" "$name"
  else
    printf "FAIL %s\n" "$name"
    failures=$((failures + 1))
  fi
}

check "API readyz (${API_BASE_URL}/readyz)" api_ready
check "admin-web shell (${ADMIN_URL}/)" admin_ready
check "port ${API_PORT} listening" port_listening "$API_PORT"
check "port ${ADMIN_PORT} listening" port_listening "$ADMIN_PORT"
check "seed login (${SEED_ACCOUNT} / supply-web)" login_probe

if [ -n "${RUN_ID:-}" ]; then
  printf "INFO RUN_ID=%s artifacts=%s/%s\n" "$RUN_ID" "$ARTIFACTS_DIR" "$RUN_ID"
fi

if [ "$failures" -gt 0 ]; then
  die "doctor failed ($failures check(s))"
fi

log "doctor passed — instance is worth driving"
