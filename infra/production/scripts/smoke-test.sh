#!/usr/bin/env bash
set -euo pipefail

: "${SMOKE_USERNAME:?SMOKE_USERNAME is required}"
: "${SMOKE_PASSWORD:?SMOKE_PASSWORD is required}"
: "${SMOKE_CLIENT_ID:?SMOKE_CLIENT_ID is required}"

BASE_URL=${SMOKE_BASE_URL:-http://127.0.0.1}
ADMIN_BASE_URL=${SMOKE_ADMIN_BASE_URL:-$BASE_URL}
RETRY_ATTEMPTS=${SMOKE_RETRY_ATTEMPTS:-30}
RETRY_DELAY_SECONDS=${SMOKE_RETRY_DELAY_SECONDS:-2}

if [[ ! "$RETRY_ATTEMPTS" =~ ^[1-9][0-9]*$ ]]; then
  echo "SMOKE_RETRY_ATTEMPTS must be a positive integer" >&2
  exit 2
fi
if [[ ! "$RETRY_DELAY_SECONDS" =~ ^[0-9]+$ ]]; then
  echo "SMOKE_RETRY_DELAY_SECONDS must be a non-negative integer" >&2
  exit 2
fi

login_response=$(mktemp)
access_token=

wait_for_url() {
  local url=$1
  local attempt=1

  until curl --fail --silent --show-error "$url" >/dev/null; do
    if [[ "$attempt" -ge "$RETRY_ATTEMPTS" ]]; then
      echo "Smoke readiness check failed after $RETRY_ATTEMPTS attempts: $url" >&2
      return 1
    fi
    echo "Waiting for smoke endpoint ($attempt/$RETRY_ATTEMPTS): $url" >&2
    sleep "$RETRY_DELAY_SECONDS"
    attempt=$((attempt + 1))
  done
}

cleanup() {
  status=$?
  trap - EXIT INT TERM
  if [[ -n "$access_token" ]]; then
    curl --fail --silent --show-error \
      -X POST \
      -H "Authorization: Bearer $access_token" \
      "$BASE_URL/api/v1/auth/logout" >/dev/null 2>&1 || true
  fi
  rm -f "$login_response"
  exit "$status"
}
trap cleanup EXIT INT TERM

wait_for_url "$BASE_URL/healthz"
wait_for_url "$BASE_URL/readyz"
wait_for_url "$ADMIN_BASE_URL/admin/"

login_payload=$(jq -n \
  --arg username "$SMOKE_USERNAME" \
  --arg password "$SMOKE_PASSWORD" \
  --arg client_id "$SMOKE_CLIENT_ID" \
  --arg tenant_id "${SMOKE_TENANT_ID:-}" \
  '{username:$username,password:$password,client_id:$client_id}
   + if $tenant_id == "" then {} else {tenant_id:$tenant_id} end')

smoke_curl() {
  local output=$1
  shift
  if ! curl --fail --silent --show-error --output "$output" "$@"; then
    echo "Smoke request failed: $(cat "$output")" >&2
    exit 1
  fi
}

smoke_curl "$login_response" \
  -H "Content-Type: application/json" \
  --data "$login_payload" \
  "$BASE_URL/api/v1/auth/login"

access_token=$(jq -er '.access_token' "$login_response")
auth_header="Authorization: Bearer $access_token"
smoke_curl "$login_response" -H "$auth_header" "$BASE_URL/api/v1/identity/me"
if [[ "$SMOKE_CLIENT_ID" == "platform-admin-web" ]]; then
  smoke_curl "$login_response" \
    -H "$auth_header" \
    "$BASE_URL/api/v1/identity/me/sessions"
else
  smoke_curl "$login_response" \
    -H "$auth_header" \
    "$BASE_URL/api/v1/admin/dashboard/summary"
fi

echo "Production smoke test passed."
