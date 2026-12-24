#!/usr/bin/env bash
# 生产部署主脚本：部署 API、admin-web、Celery worker/beat、模型派生 Worker，及可选的户型编辑网站。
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
MINIAPP_TENANT_ID_OVERRIDE=${MINIAPP_TENANT_ID:-}
unset MINIAPP_TENANT_ID
if [[ -n "$MINIAPP_TENANT_ID_OVERRIDE" && ! "$MINIAPP_TENANT_ID_OVERRIDE" =~ ^[A-Za-z0-9_.-]+$ ]]; then
  echo "ERROR: invalid MINIAPP_TENANT_ID" >&2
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

get_file_env_value() {
  local file=$1
  local key=$2
  local line
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "${line%%=*}" == "$key" ]]; then
      printf '%s' "${line#*=}"
      return 0
    fi
  done < "$file"
  return 1
}

get_env_value() {
  get_file_env_value "$ENV_FILE" "$1"
}

resolve_model_derivation_image() {
  local default_image="$IMAGE_REGISTRY/$IMAGE_OWNER/wangjia-sh-model-derivation:$GIT_SHA"
  local reused=""

  if [[ -n "${MODEL_DERIVATION_IMAGE:-}" ]]; then
    printf '%s' "$MODEL_DERIVATION_IMAGE"
    return 0
  fi

  if [[ "${MODEL_DERIVATION_REUSE:-}" == "1" ]]; then
    if [[ ! -f "$CURRENT" ]]; then
      echo "ERROR: MODEL_DERIVATION_REUSE=1 requires an existing $CURRENT" >&2
      return 1
    fi
    reused=$(get_file_env_value "$CURRENT" MODEL_DERIVATION_IMAGE || true)
    if [[ -z "$reused" ]]; then
      echo "ERROR: MODEL_DERIVATION_REUSE=1 but $CURRENT has no MODEL_DERIVATION_IMAGE" >&2
      return 1
    fi
    if [[ "$reused" == *":latest" || "$reused" == *":latest/"* ]]; then
      echo "ERROR: reused MODEL_DERIVATION_IMAGE must not use floating latest tag" >&2
      return 1
    fi
    printf '%s' "$reused"
    return 0
  fi

  printf '%s' "$default_image"
}

on_error() {
  status=$?
  trap - ERR
  if [ "$application_switch_started" -eq 1 ]; then
    echo "Deployment failed; dumping recent application logs" >&2
    "${compose[@]}" logs --tail=120 --no-color api celery-worker celery-beat admin-web >&2 || true
    rm -f "$CANDIDATE"
    echo "Deployment failed; rolling back" >&2
    DEPLOY_DIR="$DEPLOY_DIR" COMPOSE_PROJECT_NAME="$COMPOSE_PROJECT_NAME" \
      "$SCRIPT_DIR/rollback.sh" || true
  else
    rm -f "$CANDIDATE"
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

MODEL_IMAGE=$(resolve_model_derivation_image)
if [[ -z "$MODEL_IMAGE" ]]; then
  echo "ERROR: MODEL_DERIVATION_IMAGE resolved empty" >&2
  exit 1
fi
if [[ "$MODEL_IMAGE" == *":latest" || "$MODEL_IMAGE" == *":latest/"* ]]; then
  echo "ERROR: MODEL_DERIVATION_IMAGE must not use floating latest tag" >&2
  exit 1
fi

umask 077
printf '%s\n' \
  "API_IMAGE=$IMAGE_REGISTRY/$IMAGE_OWNER/wangjia-sh-api:$GIT_SHA" \
  "ADMIN_WEB_IMAGE=$IMAGE_REGISTRY/$IMAGE_OWNER/wangjia-sh-admin-web:$GIT_SHA" \
  "PLAN_WEB_IMAGE=$IMAGE_REGISTRY/$IMAGE_OWNER/wangjia-sh-plan-web:$GIT_SHA" \
  "MODEL_DERIVATION_IMAGE=$MODEL_IMAGE" \
  "MODEL_DERIVATION_ENABLED=true" \
  > "$CANDIDATE"
if [[ -n "$MINIAPP_TENANT_ID_OVERRIDE" ]]; then
  printf '%s\n' "MINIAPP_TENANT_ID=$MINIAPP_TENANT_ID_OVERRIDE" >> "$CANDIDATE"
fi
chmod 600 "$CANDIDATE"

if [[ "$(grep -c ":$GIT_SHA$" "$CANDIDATE")" -lt 2 ]]; then
  echo "ERROR: API and Admin Web candidate images must use the requested SHA" >&2
  exit 1
fi
if ! grep -q "^API_IMAGE=.*:$GIT_SHA$" "$CANDIDATE"; then
  echo "ERROR: API_IMAGE must use the requested SHA" >&2
  exit 1
fi
if ! grep -q "^ADMIN_WEB_IMAGE=.*:$GIT_SHA$" "$CANDIDATE"; then
  echo "ERROR: ADMIN_WEB_IMAGE must use the requested SHA" >&2
  exit 1
fi
if ! grep -qxF "MODEL_DERIVATION_IMAGE=$MODEL_IMAGE" "$CANDIDATE"; then
  echo "ERROR: MODEL_DERIVATION_IMAGE was not written correctly" >&2
  exit 1
fi
compose=(docker compose --project-name "$COMPOSE_PROJECT_NAME" --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$CANDIDATE")
# 分开拉取并保留进度。模型镜像含 Blender 层，和 API 绑在同一次 quiet pull 里时，
# 层下载卡住会把整个发布拖到 SSH 超时，日志里也看不出停在哪一层。
echo "Model derivation image: $MODEL_IMAGE"
if [[ -n "$MINIAPP_TENANT_ID_OVERRIDE" ]]; then
  echo "Miniapp target tenant override: $MINIAPP_TENANT_ID_OVERRIDE"
fi
pull_services=(api admin-web model-derivation-worker)
if [[ "$(get_env_value PLAN_WEB_ENABLED || true)" == "true" ]]; then
  pull_services+=(plan-web)
fi
for service in "${pull_services[@]}"; do
  echo "Pulling $service"
  "${compose[@]}" pull --policy missing "$service"
done
"${compose[@]}" run --rm --no-deps --entrypoint /opt/blender/blender \
  model-derivation-worker --version
# readyz 与 smoke 不访问对象存储，切换前用候选镜像实测主 Bucket 的读写列删。
API_IMAGE="$IMAGE_REGISTRY/$IMAGE_OWNER/wangjia-sh-api:$GIT_SHA" DEPLOY_DIR="$DEPLOY_DIR" \
  "$SCRIPT_DIR/object-storage.sh" check OBJECT_STORAGE_COS
"${compose[@]}" up -d postgres redis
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
if ! DEPLOY_DIR="$DEPLOY_DIR" COMPOSE_PROJECT_NAME="$COMPOSE_PROJECT_NAME" \
  "$SCRIPT_DIR/switch-plan-web.sh"; then
  # 平台已提交新版本，重跑发布会用它覆盖 .release.previous.env，之后无法回滚。
  echo "ERROR: do not rerun this deployment; fix plan-web and run ./scripts/switch-plan-web.sh" >&2
  exit 1
fi
