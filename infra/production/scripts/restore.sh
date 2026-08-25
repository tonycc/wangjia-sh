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

for volume in "${PROJECT}_pgdata" "${PROJECT}_miniodata" "${PROJECT}_redisdata"; do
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
MC_IMAGE=${MC_IMAGE:-minio/mc:RELEASE.2025-04-16T18-13-26Z}
work_dir=$(mktemp -d)
mc_config="$work_dir/mc"
mkdir -m 0700 "$mc_config"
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

for key in POSTGRES_USER POSTGRES_DB MINIO_ROOT_USER MINIO_ROOT_PASSWORD \
  OBJECT_STORAGE_BUCKET COS_BACKUP_ENDPOINT COS_BACKUP_BUCKET \
  COS_BACKUP_SECRET_ID COS_BACKUP_SECRET_KEY BACKUP_SOURCE_ID; do
  value=$(get_env_value "$key")
  printf -v "$key" '%s' "$value"
  export "$key"
done

dump_file="$work_dir/postgres.dump"
restore_source_id=${RESTORE_SOURCE_ID:-$BACKUP_SOURCE_ID}
if [[ -f "$SOURCE" ]]; then
  cp "$SOURCE" "$dump_file"
else
  case "$SOURCE" in
    */*) restore_source_id=${SOURCE%%/*} ;;
  esac
  export SOURCE COS_BACKUP_ENDPOINT COS_BACKUP_BUCKET \
    COS_BACKUP_SECRET_ID COS_BACKUP_SECRET_KEY
  docker run --rm --user "$(id -u):$(id -g)" --entrypoint /bin/sh \
    -e MC_CONFIG_DIR=/tmp/.mc \
    -e SOURCE -e COS_BACKUP_ENDPOINT -e COS_BACKUP_BUCKET \
    -e COS_BACKUP_SECRET_ID -e COS_BACKUP_SECRET_KEY \
    -v "$work_dir:/restore" -v "$mc_config:/tmp/.mc" \
    "$MC_IMAGE" -eu -c '
      mc alias set cos "$COS_BACKUP_ENDPOINT" "$COS_BACKUP_SECRET_ID" "$COS_BACKUP_SECRET_KEY" --api S3v4 --path off
      mc cp "cos/$COS_BACKUP_BUCKET/$SOURCE" /restore/postgres.dump
    '
fi
test -s "$dump_file"

export API_HOST_PORT=${RESTORE_API_HOST_PORT:-18000}
export ADMIN_HOST_PORT=${RESTORE_ADMIN_HOST_PORT:-18080}
export MINIO_API_HOST_PORT=${RESTORE_MINIO_API_HOST_PORT:-19000}
export MINIO_CONSOLE_HOST_PORT=${RESTORE_MINIO_CONSOLE_HOST_PORT:-19001}
compose=(docker compose --project-name "$PROJECT" --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$RELEASE_FILE")
"${compose[@]}" up -d --wait postgres redis minio
"${compose[@]}" cp "$dump_file" postgres:/tmp/restore.dump
"${compose[@]}" exec -T postgres \
  pg_restore --clean --if-exists --no-owner \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" /tmp/restore.dump
"${compose[@]}" exec -T postgres rm -f /tmp/restore.dump

export MINIO_ROOT_USER MINIO_ROOT_PASSWORD OBJECT_STORAGE_BUCKET \
  COS_BACKUP_ENDPOINT COS_BACKUP_BUCKET COS_BACKUP_SECRET_ID \
  COS_BACKUP_SECRET_KEY RESTORE_SOURCE_ID="$restore_source_id"
docker run --rm --user "$(id -u):$(id -g)" \
  --network "${PROJECT}_default" --entrypoint /bin/sh \
  -e MC_CONFIG_DIR=/tmp/.mc \
  -e MINIO_ROOT_USER -e MINIO_ROOT_PASSWORD -e OBJECT_STORAGE_BUCKET \
  -e COS_BACKUP_ENDPOINT -e COS_BACKUP_BUCKET \
  -e COS_BACKUP_SECRET_ID -e COS_BACKUP_SECRET_KEY -e RESTORE_SOURCE_ID \
  -v "$mc_config:/tmp/.mc" "$MC_IMAGE" -eu -c '
    mc alias set cos "$COS_BACKUP_ENDPOINT" "$COS_BACKUP_SECRET_ID" "$COS_BACKUP_SECRET_KEY" --api S3v4 --path off
    mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" --api S3v4
    mc ls "cos/$COS_BACKUP_BUCKET/$RESTORE_SOURCE_ID/minio" >/dev/null
    mc mb --ignore-existing "local/$OBJECT_STORAGE_BUCKET"
    mc mirror --overwrite "cos/$COS_BACKUP_BUCKET/$RESTORE_SOURCE_ID/minio" "local/$OBJECT_STORAGE_BUCKET"
  '

# restore 恢复到 head（备份可能已处于 contract revision，不能用固定 expand 祖先目标）
# migration-head 经 restore profile 显式启用（P1-2）
"${compose[@]}" --profile restore run --rm migration-head
"${compose[@]}" up -d --no-deps --wait --wait-timeout 180 \
  api admin-web celery-worker celery-beat model-derivation-worker
SMOKE_BASE_URL="http://127.0.0.1:$API_HOST_PORT" \
SMOKE_ADMIN_BASE_URL="http://127.0.0.1:$ADMIN_HOST_PORT" \
  "$SCRIPT_DIR/smoke-test.sh"

echo "Restore project $PROJECT passed smoke verification."
