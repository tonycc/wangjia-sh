#!/usr/bin/env bash
# 按 .env.production 的 PLAN_WEB_ENABLED 启动或停用户型编辑网站。
# 在平台切换并提交 release 之后单独执行：网站失败不影响管理端和小程序。
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}
COMPOSE_PROJECT_NAME=${COMPOSE_PROJECT_NAME:-wangjia-prod}
ENV_FILE="$DEPLOY_DIR/.env.production"
RELEASE_FILE="$DEPLOY_DIR/.release.env"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"

get_file_env_value() {
  local file=$1
  local key=$2
  local line
  while IFS= read -r line || [[ -n "$line" ]]; do
    line=${line%$'\r'}
    if [[ "${line%%=*}" == "$key" ]]; then
      printf '%s' "${line#*=}"
      return 0
    fi
  done < "$file"
  return 1
}

compose=(docker compose --project-name "$COMPOSE_PROJECT_NAME" --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$RELEASE_FILE" --profile plan-web)
services=(plan-web-api plan-web)

enabled=$(get_file_env_value "$ENV_FILE" PLAN_WEB_ENABLED || true)
image=$(get_file_env_value "$RELEASE_FILE" PLAN_WEB_IMAGE || true)
if [[ "$enabled" != "true" || -z "$image" ]]; then
  "${compose[@]}" rm --stop --force "${services[@]}"
  if [[ "$enabled" == "true" ]]; then
    echo "WARNING: this release does not include plan-web; the site has been stopped." >&2
  else
    echo "Plan web is disabled."
  fi
  exit 0
fi

fail() {
  echo "ERROR: $1; the platform release is not affected" >&2
  "${compose[@]}" logs --tail=120 --no-color "${services[@]}" >&2 || true
  exit 1
}

"${compose[@]}" up -d --no-deps --wait --wait-timeout 300 "${services[@]}" \
  || fail "plan-web did not become healthy"
# 未登录应返回 401；返回 404 说明接口没有开启。
status=$("${compose[@]}" exec -T plan-web-api curl --silent --output /dev/null \
  --write-out '%{http_code}' http://localhost:8000/api/v1/plan-web/me) \
  || fail "plan-web-api is unreachable"
[[ "$status" == "401" ]] || fail "plan-web-api returned $status instead of 401"
echo "Plan web is running."
