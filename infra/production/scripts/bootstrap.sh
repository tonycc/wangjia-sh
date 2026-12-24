#!/usr/bin/env bash
set -euo pipefail

if [[ "$(id -un)" != "wangjia-deploy" ]]; then
  echo "ERROR: bootstrap.sh must be run as wangjia-deploy" >&2
  exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}
ENV_FILE="$DEPLOY_DIR/.env.production"
RELEASE_FILE="$DEPLOY_DIR/.release.env"
TEMPLATE_FILE="$DEPLOY_DIR/.env.production.example"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"

for command_name in docker curl jq openssl nginx; do
  command -v "$command_name" >/dev/null || {
    echo "ERROR: required command is missing: $command_name" >&2
    exit 1
  }
done
docker compose version >/dev/null
nginx -t >/dev/null

owner=$(stat -c '%U' "$DEPLOY_DIR")
if [[ "$owner" != "wangjia-deploy" ]]; then
  echo "ERROR: $DEPLOY_DIR must be owned by wangjia-deploy" >&2
  exit 1
fi

"$SCRIPT_DIR/check-env.sh" "$ENV_FILE" "$TEMPLATE_FILE"
"$SCRIPT_DIR/check-model-derivation-host.sh" "$ENV_FILE"
[[ -f "$RELEASE_FILE" ]] || {
  echo "ERROR: missing $RELEASE_FILE" >&2
  exit 1
}
chmod 600 "$ENV_FILE" "$RELEASE_FILE"

compose=(docker compose --project-name wangjia-prod --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$RELEASE_FILE")
"${compose[@]}" pull
"${compose[@]}" run --rm --no-deps --entrypoint /opt/blender/blender \
  model-derivation-worker --version
DEPLOY_DIR="$DEPLOY_DIR" "$SCRIPT_DIR/object-storage.sh" check OBJECT_STORAGE_COS
"${compose[@]}" up -d

for endpoint in healthz readyz; do
  ready=0
  for _attempt in $(seq 1 60); do
    if curl --fail --silent --show-error "http://127.0.0.1/$endpoint" >/dev/null; then
      ready=1
      break
    fi
    sleep 2
  done
  if [[ "$ready" -ne 1 ]]; then
    echo "ERROR: /$endpoint did not become ready" >&2
    exit 1
  fi
done

get_env_value() {
  local key=$1
  local line
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "${line%%=*}" == "$key" ]]; then
      printf '%s' "${line#*=}"
      return 0
    fi
  done < "$ENV_FILE"
  return 1
}

SMOKE_USERNAME=$(get_env_value ADMIN_LOCAL_USERNAME || printf 'admin') \
SMOKE_PASSWORD=$(get_env_value ADMIN_LOCAL_PASSWORD) \
SMOKE_CLIENT_ID=platform-admin-web \
  "$SCRIPT_DIR/smoke-test.sh"
COMPOSE_PROJECT_NAME=wangjia-prod DEPLOY_DIR="$DEPLOY_DIR" "$SCRIPT_DIR/switch-plan-web.sh"

echo "Production bootstrap completed."
