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

if [[ ! "$COMPOSE_PROJECT_NAME" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
  echo "ERROR: invalid Compose project name" >&2
  exit 1
fi

if [[ ! -f "$PREVIOUS" ]]; then
  echo "ERROR: no previous release is available" >&2
  exit 1
fi

compose=(docker compose --project-name "$COMPOSE_PROJECT_NAME" --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$PREVIOUS")
if ! "${compose[@]}" up -d --no-deps api admin-web celery-worker celery-beat; then
  echo "ERROR: previous application may be incompatible with the current schema; manual intervention is required" >&2
  exit 1
fi

cp "$PREVIOUS" "$ROLLBACK_TMP"
chmod 600 "$ROLLBACK_TMP"
mv "$ROLLBACK_TMP" "$CURRENT"
echo "Application images rolled back; database schema and data volumes were not changed."
