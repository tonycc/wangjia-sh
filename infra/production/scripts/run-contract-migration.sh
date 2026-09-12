#!/usr/bin/env bash
# STYLE-COVER-001-P3：独立 contract migration（删列）步骤。
# 执行时机、preflight 门禁与回滚策略见 runbook：
#   docs/release/runbooks/tencent-lighthouse-production-deployment.md
#
# 部署顺序约束（P1-1）：R2 应用部署阶段的预切换迁移只允许升到 expand head
# （260827_layout_solver_ver，docker-compose.yml migration-expand 服务，
# 固定不可覆盖；注意：该版本号为本脚本首次引入时的基线，
# 脚本实际执行时会迁移到 CONTRACT_REVISION 指定的具体版本。
# 本脚本执行的删列 contract migration（CONTRACT_REVISION=260823_drop_legacy_cover_fk）
#   1. 不再读取 legacy 列的新应用实例已全部接管流量；
#   2. 所有旧应用实例已排空（不再查询 cover_reference_asset_id）；
#   3. P2 backfill 报告 remaining=0 且 hash 对账一致。
# 任何时点都不能让旧代码读取已删除列。
#
# 身份与门禁（P1-b）：
#   - 校验入参 SHA 与 .release.env 中实际发布身份一致；
#   - 校验运行中的 api 容器镜像确为该不可变镜像；
#   - 通过 preflight 门禁（legacy 无残留）后才执行删列。
set -Eeuo pipefail

if [[ $# -ne 2 ]]; then
  echo "Usage: $0 <image-owner> <git-sha>" >&2
  exit 1
fi

IMAGE_OWNER=$1
GIT_SHA=$2
IMAGE_REGISTRY=${IMAGE_REGISTRY:-ghcr.io}
COMPOSE_PROJECT_NAME=${COMPOSE_PROJECT_NAME:-wangjia-prod}
CONTRACT_REVISION="260823_drop_legacy_cover_fk"

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}
ENV_FILE="$DEPLOY_DIR/.env.production"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"
CURRENT="$DEPLOY_DIR/.release.env"

[[ -f "$COMPOSE_FILE" ]] || { echo "ERROR: missing $COMPOSE_FILE" >&2; exit 1; }
[[ -f "$CURRENT" ]] || { echo "ERROR: no active release ($CURRENT); deploy the new app first" >&2; exit 1; }

if [[ ! "$GIT_SHA" =~ ^[0-9a-f]{7,40}$ ]]; then
  echo "ERROR: git SHA must contain 7-40 lowercase hexadecimal characters" >&2
  exit 1
fi

get_release_value() {
  local key=$1 line
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "${line%%=*}" == "$key" ]]; then
      printf '%s' "${line#*=}"
      return 0
    fi
  done < "$CURRENT"
  return 1
}

# --- 发布身份校验（P1-b）：入参 SHA 必须与当前 release 一致 -----------------
EXPECTED_API_IMAGE="$IMAGE_REGISTRY/$IMAGE_OWNER/wangjia-sh-api:$GIT_SHA"
RELEASE_API_IMAGE=$(get_release_value API_IMAGE || true)
if [[ -z "$RELEASE_API_IMAGE" ]]; then
  echo "ERROR: $CURRENT has no API_IMAGE" >&2
  exit 1
fi
if [[ "$RELEASE_API_IMAGE" != "$EXPECTED_API_IMAGE" ]]; then
  echo "ERROR: release identity mismatch." >&2
  echo "  requested: $EXPECTED_API_IMAGE" >&2
  echo "  released : $RELEASE_API_IMAGE" >&2
  exit 1
fi

compose=(docker compose --project-name "$COMPOSE_PROJECT_NAME" --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$CURRENT")

# --- 运行容器镜像校验（P1-b）：实际运行的 api 容器必须是该不可变镜像 ---------
RUNNING_API_IMAGE=$("${compose[@]}" ps -q api 2>/dev/null | xargs -r docker inspect -f '{{.Config.Image}}' 2>/dev/null | head -n1 || true)
if [[ -z "$RUNNING_API_IMAGE" ]]; then
  echo "ERROR: api container is not running; deploy the new app and drain old instances first" >&2
  exit 1
fi
if [[ "$RUNNING_API_IMAGE" != "$EXPECTED_API_IMAGE" ]]; then
  echo "ERROR: running api container image mismatch." >&2
  echo "  requested: $EXPECTED_API_IMAGE" >&2
  echo "  running  : $RUNNING_API_IMAGE" >&2
  exit 1
fi

# --- 排空确认（P1-b：必须先于最终 preflight） ---------------------------------
# 旧实例或在途旧请求在 preflight 与 migration 之间仍可能提交新 legacy 封面，使检查
# 失效。故先排空确认，再紧邻 migration 重跑 preflight，确保检查基于最新状态。
echo "WARNING: about to drop legacy cover FK/column via revision $CONTRACT_REVISION." >&2
echo "Verified release identity and running image: $EXPECTED_API_IMAGE" >&2
read -r -p "Type 'drained' to confirm old instances are drained: " confirm
if [[ "$confirm" != "drained" ]]; then
  echo "Aborted: old instances not confirmed drained." >&2
  exit 1
fi

# --- 最终 preflight 门禁（紧邻 migration 重跑，基于排空后最新状态） ----------
echo "Running final contract preflight (post-drain, immediately before migration)..." >&2
"${compose[@]}" run --rm --no-deps --entrypoint uv api \
  run python scripts/contract_preflight.py --require-clean

# 使用固定、不可覆盖的 migration-contract 服务执行删列（经 contract profile 显式启用）
"${compose[@]}" --profile contract run --rm migration-contract
echo "Contract migration $CONTRACT_REVISION completed."
