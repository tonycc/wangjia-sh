#!/usr/bin/env bash
set -euo pipefail

SOURCE=
PROJECT=
CONFIRM_EMPTY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --source)
      SOURCE=${2:-}
      shift 2
      ;;
    --project)
      PROJECT=${2:-}
      shift 2
      ;;
    --confirm-empty)
      CONFIRM_EMPTY=1
      shift
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      exit 1
      ;;
  esac
done

if [[ -z "$SOURCE" || -z "$PROJECT" || "$CONFIRM_EMPTY" -ne 1 ]]; then
  echo "Usage: $0 --source <dump-file-or-cos-key> --project <restore-project> --confirm-empty" >&2
  exit 1
fi
if [[ "$PROJECT" == "wangjia-prod" ]]; then
  echo "ERROR: restore target cannot be \"wangjia-prod\"" >&2
  exit 1
fi
if [[ ! "$PROJECT" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
  echo "ERROR: invalid restore project name" >&2
  exit 1
fi

for volume in "${PROJECT}_pgdata" "${PROJECT}_redisdata"; do
  if docker volume inspect "$volume" >/dev/null 2>&1; then
    echo "ERROR: target volume already exists and will not be overwritten: $volume" >&2
    exit 1
  fi
done

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}
ENV_FILE="$DEPLOY_DIR/.env.production"
RELEASE_FILE="$DEPLOY_DIR/.release.env"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"
work_dir=$(mktemp -d)
cleanup() {
  rm -rf "$work_dir"
}
trap cleanup EXIT INT TERM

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

for key in POSTGRES_USER POSTGRES_DB BACKUP_SOURCE_ID; do
  value=$(get_env_value "$key")
  printf -v "$key" '%s' "$value"
  export "$key"
done

# 恢复项目会启动 API 与 Worker，必须使用独立的空 Bucket，绝不能指向生产主 Bucket。
if [[ -z "${RESTORE_OBJECT_STORAGE_COS_BUCKET:-}" ]]; then
  echo "ERROR: RESTORE_OBJECT_STORAGE_COS_BUCKET is required" >&2
  exit 1
fi
for key in OBJECT_STORAGE_COS_BUCKET DESIGN_MODEL_COS_BUCKET COS_BACKUP_BUCKET; do
  if [[ "$RESTORE_OBJECT_STORAGE_COS_BUCKET" == "$(get_env_value "$key")" ]]; then
    echo "ERROR: restore bucket must differ from $key" >&2
    exit 1
  fi
done
# shell 环境变量优先于 --env-file，以下改写同时作用于 Compose 与 object-storage.sh。
export OBJECT_STORAGE_COS_BUCKET=$RESTORE_OBJECT_STORAGE_COS_BUCKET
if [[ -n "${RESTORE_OBJECT_STORAGE_COS_SECRET_ID:-}" ]]; then
  export OBJECT_STORAGE_COS_SECRET_ID=$RESTORE_OBJECT_STORAGE_COS_SECRET_ID
  export OBJECT_STORAGE_COS_SECRET_KEY=${RESTORE_OBJECT_STORAGE_COS_SECRET_KEY:?}
fi
export DEPLOY_DIR

dump_file="$work_dir/postgres.dump"
restore_source_id=${RESTORE_SOURCE_ID:-$BACKUP_SOURCE_ID}
if [[ -f "$SOURCE" ]]; then
  cp "$SOURCE" "$dump_file"
else
  case "$SOURCE" in
    */*) restore_source_id=${SOURCE%%/*} ;;
  esac
  OBJECT_STORAGE_WORK_DIR="$work_dir" "$SCRIPT_DIR/object-storage.sh" \
    download COS_BACKUP "$SOURCE" /work/postgres.dump
fi
test -s "$dump_file"
"$SCRIPT_DIR/object-storage.sh" mirror COS_BACKUP OBJECT_STORAGE_COS \
  --source-prefix "$restore_source_id/minio/" --require-source --require-empty --verify

export API_HOST_PORT=${RESTORE_API_HOST_PORT:-18000}
export ADMIN_HOST_PORT=${RESTORE_ADMIN_HOST_PORT:-18080}
export PLAN_WEB_API_HOST_PORT=${RESTORE_PLAN_WEB_API_HOST_PORT:-18010}
export PLAN_WEB_HOST_PORT=${RESTORE_PLAN_WEB_HOST_PORT:-18081}
compose=(docker compose --project-name "$PROJECT" --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$RELEASE_FILE")
"${compose[@]}" up -d --wait postgres redis
"${compose[@]}" cp "$dump_file" postgres:/tmp/restore.dump
"${compose[@]}" exec -T postgres \
  pg_restore --clean --if-exists --no-owner \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" /tmp/restore.dump
"${compose[@]}" exec -T postgres rm -f /tmp/restore.dump

# restore 恢复到 head（备份可能已处于 contract revision，不能用固定 expand 祖先目标）
# migration-head 经 restore profile 显式启用（P1-2）
"${compose[@]}" --profile restore run --rm migration-head
"${compose[@]}" up -d --no-deps --wait --wait-timeout 180 \
  api admin-web celery-worker celery-beat model-derivation-worker
SMOKE_BASE_URL="http://127.0.0.1:$API_HOST_PORT" \
SMOKE_ADMIN_BASE_URL="http://127.0.0.1:$ADMIN_HOST_PORT" \
  "$SCRIPT_DIR/smoke-test.sh"
COMPOSE_PROJECT_NAME="$PROJECT" "$SCRIPT_DIR/switch-plan-web.sh"

echo "Restore project $PROJECT passed smoke verification."
