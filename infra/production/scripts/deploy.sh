#!/usr/bin/env bash
# 生产部署主脚本：部署 API、admin-web、Celery worker/beat，及可选模型派生 Worker。
# 详细使用步骤、前置条件与回滚策略见 runbook：
#   docs/release/runbooks/tencent-lighthouse-production-deployment.md
set -Eeuo pipefail

if [[ $# -ne 2 ]]; then
  echo "Usage: $0 <image-owner> <git-sha>" >&2
  exit 1
fi

IMAGE_OWNER=$1
GIT_SHA=$2
IMAGE_REGISTRY=${IMAGE_REGISTRY:-ghcr.io}
COMPOSE_PROJECT_NAME=${COMPOSE_PROJECT_NAME:-wangjia-prod}
if [[ ! "$IMAGE_OWNER" =~ ^[A-Za-z0-9_.-]+$ ]]; then
  echo "ERROR: invalid image owner" >&2
  exit 1
fi
if [[ ! "$GIT_SHA" =~ ^[0-9a-f]{7,40}$ ]]; then
  echo "ERROR: git SHA must contain 7-40 lowercase hexadecimal characters" >&2
  exit 1
fi
if [[ ! "$IMAGE_REGISTRY" =~ ^[A-Za-z0-9.-]+(:[0-9]{1,5})?$ ]]; then
  echo "ERROR: invalid image registry" >&2
  exit 1
fi
if [[ ! "$COMPOSE_PROJECT_NAME" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
  echo "ERROR: invalid Compose project name" >&2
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

on_error() {
  status=$?
  trap - ERR
  rm -f "$CANDIDATE"
  if [ "$application_switch_started" -eq 1 ]; then
    echo "Deployment failed; rolling back" >&2
    DEPLOY_DIR="$DEPLOY_DIR" COMPOSE_PROJECT_NAME="$COMPOSE_PROJECT_NAME" \
      "$SCRIPT_DIR/rollback.sh" || true
  fi
  exit "$status"
}
trap on_error ERR

"$SCRIPT_DIR/check-env.sh" "$ENV_FILE" "$TEMPLATE_FILE"
"$SCRIPT_DIR/check-model-derivation-host.sh" "$ENV_FILE"
[[ -f "$COMPOSE_FILE" ]] || {
  echo "ERROR: missing $COMPOSE_FILE" >&2
  exit 1
}

umask 077
printf '%s\n' \
  "API_IMAGE=$IMAGE_REGISTRY/$IMAGE_OWNER/wangjia-sh-api:$GIT_SHA" \
  "ADMIN_WEB_IMAGE=$IMAGE_REGISTRY/$IMAGE_OWNER/wangjia-sh-admin-web:$GIT_SHA" \
  "MODEL_DERIVATION_IMAGE=$IMAGE_REGISTRY/$IMAGE_OWNER/wangjia-sh-model-derivation:$GIT_SHA" \
  "MODEL_DERIVATION_ENABLED=true" \
  > "$CANDIDATE"
chmod 600 "$CANDIDATE"

if [[ "$(grep -c ":$GIT_SHA$" "$CANDIDATE")" -ne 3 ]]; then
  echo "ERROR: candidate images do not use the requested SHA" >&2
  exit 1
fi
compose=(docker compose --project-name "$COMPOSE_PROJECT_NAME" --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$CANDIDATE")
"${compose[@]}" pull --policy missing --quiet api admin-web model-derivation-worker
"${compose[@]}" run --rm --no-deps --entrypoint /opt/blender/blender \
  model-derivation-worker --version
"${compose[@]}" up -d postgres redis minio
# 现有库只有在 run-contract-migration.sh 已经完成删列后才能越过旧 expand head；
# run_production_expand.py 会先 fail-closed 检查，再升到固定 revision 并校验语义类别。
"${compose[@]}" run --rm migration-expand

if [[ -f "$CURRENT" ]]; then
  cp "$CURRENT" "$PREVIOUS"
  chmod 600 "$PREVIOUS"
fi
application_switch_started=1
"${compose[@]}" up -d --no-deps --wait --wait-timeout 600 \
  api admin-web celery-worker celery-beat model-derivation-worker
API_HOST_PORT=$(get_env_value API_HOST_PORT || printf '8000')
ADMIN_HOST_PORT=$(get_env_value ADMIN_HOST_PORT || printf '8080')
SMOKE_BASE_URL=${SMOKE_BASE_URL:-"http://127.0.0.1:$API_HOST_PORT"} \
SMOKE_ADMIN_BASE_URL=${SMOKE_ADMIN_BASE_URL:-"http://127.0.0.1:$ADMIN_HOST_PORT"} \
  "$SCRIPT_DIR/smoke-test.sh"

mv "$CANDIDATE" "$CURRENT"
trap - ERR
echo "Deployment completed for $GIT_SHA."
