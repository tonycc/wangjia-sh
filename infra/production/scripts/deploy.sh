#!/usr/bin/env bash
set -Eeuo pipefail

if [[ $# -ne 2 ]]; then
  echo "Usage: $0 <image-owner> <git-sha>" >&2
  exit 1
fi

IMAGE_OWNER=$1
GIT_SHA=$2
if [[ ! "$IMAGE_OWNER" =~ ^[A-Za-z0-9_.-]+$ ]]; then
  echo "ERROR: invalid image owner" >&2
  exit 1
fi
if [[ ! "$GIT_SHA" =~ ^[0-9a-f]{7,40}$ ]]; then
  echo "ERROR: git SHA must contain 7-40 lowercase hexadecimal characters" >&2
  exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}
ENV_FILE="$DEPLOY_DIR/.env.production"
TEMPLATE_FILE="$DEPLOY_DIR/.env.production.example"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"
CURRENT="$DEPLOY_DIR/.release.env"
PREVIOUS="$DEPLOY_DIR/.release.previous.env"
CANDIDATE="$DEPLOY_DIR/.release.env.tmp"

application_switch_started=0

on_error() {
  status=$?
  trap - ERR
  rm -f "$CANDIDATE"
  if [ "$application_switch_started" -eq 1 ]; then
    echo "Deployment failed; rolling back" >&2
    DEPLOY_DIR="$DEPLOY_DIR" "$SCRIPT_DIR/rollback.sh" || true
  fi
  exit "$status"
}
trap on_error ERR

"$SCRIPT_DIR/check-env.sh" "$ENV_FILE" "$TEMPLATE_FILE"
[[ -f "$COMPOSE_FILE" ]] || {
  echo "ERROR: missing $COMPOSE_FILE" >&2
  exit 1
}

umask 077
printf '%s\n' \
  "API_IMAGE=ghcr.io/$IMAGE_OWNER/wangjia-sh-api:$GIT_SHA" \
  "ADMIN_WEB_IMAGE=ghcr.io/$IMAGE_OWNER/wangjia-sh-admin-web:$GIT_SHA" \
  > "$CANDIDATE"
chmod 600 "$CANDIDATE"

if [[ "$(grep -c ":$GIT_SHA$" "$CANDIDATE")" -ne 2 ]]; then
  echo "ERROR: candidate images do not use the requested SHA" >&2
  exit 1
fi
if [[ -f "$CURRENT" ]]; then
  cp "$CURRENT" "$PREVIOUS"
  chmod 600 "$PREVIOUS"
fi

compose=(docker compose --project-name wangjia-prod --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$CANDIDATE")
"${compose[@]}" pull
"${compose[@]}" up -d postgres redis minio
"${compose[@]}" run --rm migration

application_switch_started=1
"${compose[@]}" up -d --no-deps api admin-web celery-worker celery-beat
"$SCRIPT_DIR/smoke-test.sh"

mv "$CANDIDATE" "$CURRENT"
trap - ERR
echo "Deployment completed for $GIT_SHA."
