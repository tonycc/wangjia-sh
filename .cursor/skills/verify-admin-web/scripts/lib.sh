#!/usr/bin/env bash
# Shared helpers for verify-admin-web. Sourced by launch/doctor/cleanup.
set -euo pipefail

VERIFY_SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_ROOT="$(cd "$VERIFY_SKILL_DIR/../../.." && pwd)"
RUN_DIR="$VERIFY_SKILL_DIR/.run"
STATE_FILE="$RUN_DIR/state.env"
LOCK_FILE="$RUN_DIR/lock"
ARTIFACTS_DIR="$VERIFY_SKILL_DIR/artifacts"

API_HOST="${AI_INTERIOR_LOCAL_API_HOST:-127.0.0.1}"
API_PORT="${AI_INTERIOR_LOCAL_API_PORT:-8001}"
API_BASE_URL="http://${API_HOST}:${API_PORT}"
ADMIN_URL="${VERIFY_ADMIN_URL:-http://127.0.0.1:5173}"
ADMIN_PORT="${VERIFY_ADMIN_PORT:-5173}"

SEED_ACCOUNT="${VERIFY_SEED_ACCOUNT:-admin@wangjia.ai}"
SEED_PASSWORD="${VERIFY_SEED_PASSWORD:-admin123}"

log() {
  printf "==> %s\n" "$*"
}

die() {
  printf "ERROR: %s\n" "$*" >&2
  exit 1
}

ensure_run_dir() {
  mkdir -p "$RUN_DIR" "$ARTIFACTS_DIR"
}

load_state() {
  if [ -f "$STATE_FILE" ]; then
    # shellcheck disable=SC1090
    set -a
    # shellcheck source=/dev/null
    . "$STATE_FILE"
    set +a
  fi
}

write_state() {
  ensure_run_dir
  cat >"$STATE_FILE" <<EOF
RUN_ID=${RUN_ID}
API_BASE_URL=${API_BASE_URL}
ADMIN_URL=${ADMIN_URL}
STARTED_API=${STARTED_API:-0}
STARTED_ADMIN=${STARTED_ADMIN:-0}
STARTED_LOCAL_STACK=${STARTED_LOCAL_STACK:-0}
API_PID=${API_PID:-}
ADMIN_PID=${ADMIN_PID:-}
LOCAL_STACK_PID=${LOCAL_STACK_PID:-}
LAUNCHED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
EOF
}

acquire_lock() {
  ensure_run_dir
  if [ -f "$LOCK_FILE" ] && [ "${VERIFY_FORCE:-0}" != "1" ]; then
    local existing_run existing_started age_s=0
    existing_run="$(awk -F= '/^RUN_ID=/{print $2}' "$LOCK_FILE" 2>/dev/null || true)"
    existing_started="$(awk -F= '/^HOLDER_STARTED=/{print $2}' "$LOCK_FILE" 2>/dev/null || true)"
    if [ -n "${existing_started:-}" ]; then
      # macOS date: -j -f; Linux: -d. Best-effort age gate (6h).
      local started_epoch now_epoch
      started_epoch="$(date -j -f "%Y-%m-%dT%H:%M:%SZ" "$existing_started" "+%s" 2>/dev/null || date -d "$existing_started" "+%s" 2>/dev/null || echo 0)"
      now_epoch="$(date "+%s")"
      if [ "$started_epoch" -gt 0 ]; then
        age_s=$((now_epoch - started_epoch))
      fi
    fi
    if [ "$age_s" -gt 0 ] && [ "$age_s" -lt 21600 ]; then
      die "another verification run holds $LOCK_FILE (RUN_ID=${existing_run:-unknown}, age=${age_s}s). Set VERIFY_FORCE=1 only after cleanup, or wait."
    fi
    log "stale or expired lock found; replacing"
  fi
  : "${RUN_ID:=$(date +%Y%m%dT%H%M%S)-$$}"
  cat >"$LOCK_FILE" <<EOF
RUN_ID=$RUN_ID
HOLDER_STARTED=$(date -u +%Y-%m-%dT%H:%M:%SZ)
EOF
}

release_lock() {
  rm -f "$LOCK_FILE"
}

http_code() {
  local url="$1"
  curl -s -o /dev/null -w "%{http_code}" --max-time 5 "$url" || printf "000"
}

api_ready() {
  local body
  body="$(curl -s --max-time 5 "${API_BASE_URL}/readyz" || true)"
  printf "%s" "$body" | grep -q '"status":"ready"'
}

admin_ready() {
  local code html
  code="$(http_code "${ADMIN_URL}/")"
  [ "$code" = "200" ] || return 1
  html="$(curl -s --max-time 5 "${ADMIN_URL}/" || true)"
  printf "%s" "$html" | grep -Eq 'id="app"|/src/main\.ts|vite'
}

port_listening() {
  local port="$1"
  lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1
}

login_probe() {
  local resp code
  resp="$(curl -s -w "\n%{http_code}" --max-time 10 \
    -X POST "${API_BASE_URL}/api/v1/auth/login" \
    -H "Content-Type: application/json" \
    -d "{\"account\":\"${SEED_ACCOUNT}\",\"password\":\"${SEED_PASSWORD}\",\"client_id\":\"supply-web\"}" \
    || true)"
  code="$(printf "%s" "$resp" | tail -n 1)"
  [ "$code" = "200" ] || return 1
  printf "%s" "$resp" | sed '$d' | grep -q '"access_token"'
}

wait_until() {
  local label="$1"
  local attempts="${2:-60}"
  local sleep_s="${3:-2}"
  shift 3
  local i=0
  while [ "$i" -lt "$attempts" ]; do
    if "$@"; then
      log "$label: ready"
      return 0
    fi
    i=$((i + 1))
    sleep "$sleep_s"
  done
  die "$label: timed out after $((attempts * sleep_s))s"
}
