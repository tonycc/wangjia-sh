#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}
COMPOSE_PROJECT_NAME=${COMPOSE_PROJECT_NAME:-wangjia-prod}
ENV_FILE="$DEPLOY_DIR/.env.production"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"
CURRENT="$DEPLOY_DIR/.release.env"
PREVIOUS="$DEPLOY_DIR/.release.previous.env"
ROLLBACK_TMP="$DEPLOY_DIR/.release.rollback.tmp"
ROLLBACK_INPUT="$DEPLOY_DIR/.release.rollback.input.tmp"

cleanup() {
  rm -f "$ROLLBACK_INPUT"
}
trap cleanup EXIT INT TERM

get_release_value() {
  local file=$1
  local wanted=$2
  local line
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "${line%%=*}" == "$wanted" ]]; then
      printf '%s' "${line#*=}"
      return 0
    fi
  done < "$file"
  return 1
}

if [[ ! "$COMPOSE_PROJECT_NAME" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
  echo "ERROR: invalid Compose project name" >&2
  exit 1
fi

if [[ ! -f "$PREVIOUS" ]]; then
  echo "ERROR: no previous release is available" >&2
  exit 1
fi

model_image=$(get_release_value "$PREVIOUS" MODEL_DERIVATION_IMAGE || true)
model_enabled=$(get_release_value "$PREVIOUS" MODEL_DERIVATION_ENABLED || true)
if [[ -z "$model_image" ]]; then
  model_image="disabled.local/wangjia-sh-model-derivation:legacy-disabled"
  model_enabled=false
fi
if [[ -z "$model_enabled" ]]; then
  model_enabled=true
fi
if [[ "$model_enabled" != "true" && "$model_enabled" != "false" ]]; then
  echo "ERROR: MODEL_DERIVATION_ENABLED must be true or false" >&2
  exit 1
fi

cp "$PREVIOUS" "$ROLLBACK_INPUT"
if ! get_release_value "$PREVIOUS" MODEL_DERIVATION_IMAGE >/dev/null; then
  printf '%s\n' "MODEL_DERIVATION_IMAGE=$model_image" >> "$ROLLBACK_INPUT"
fi
if ! get_release_value "$PREVIOUS" MODEL_DERIVATION_ENABLED >/dev/null; then
  printf '%s\n' "MODEL_DERIVATION_ENABLED=$model_enabled" >> "$ROLLBACK_INPUT"
fi
chmod 600 "$ROLLBACK_INPUT"

compose=(docker compose --project-name "$COMPOSE_PROJECT_NAME" --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$ROLLBACK_INPUT")
rollback_services=(api admin-web celery-worker celery-beat)
if [[ "$model_enabled" == "true" ]]; then
  rollback_services+=(model-derivation-worker)
else
  "${compose[@]}" stop model-derivation-worker
  "${compose[@]}" rm --stop --force model-derivation-worker
fi
if ! "${compose[@]}" up -d --no-deps --wait --wait-timeout 600 \
  "${rollback_services[@]}"; then
  echo "ERROR: previous application may be incompatible with the current schema; manual intervention is required" >&2
  exit 1
fi

cp "$ROLLBACK_INPUT" "$ROLLBACK_TMP"
chmod 600 "$ROLLBACK_TMP"
mv "$ROLLBACK_TMP" "$CURRENT"
echo "Application images rolled back; database schema and data volumes were not changed."
DEPLOY_DIR="$DEPLOY_DIR" COMPOSE_PROJECT_NAME="$COMPOSE_PROJECT_NAME" \
  "$SCRIPT_DIR/switch-plan-web.sh"
