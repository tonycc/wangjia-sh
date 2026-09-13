#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}
ENV_FILE="$DEPLOY_DIR/.env.production"
RELEASE_FILE="$DEPLOY_DIR/.release.env"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"
BACKUP_ROOT=${BACKUP_ROOT:-/var/lib/wangjia-backups}
MC_IMAGE=${MC_IMAGE:-minio/mc:RELEASE.2025-04-16T18-13-26Z}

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

timestamp=$(date -u +%Y%m%dT%H%M%SZ)
backup_dir="$BACKUP_ROOT/$timestamp"
install -d -m 0700 "$BACKUP_ROOT" "$backup_dir"
dump_file="$backup_dir/postgres.dump"
mc_config=$(mktemp -d "$backup_dir/mc.XXXXXX")
cleanup() {
  rm -rf "$mc_config"
}
trap cleanup EXIT INT TERM

compose=(docker compose --project-name wangjia-prod --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$RELEASE_FILE")
"${compose[@]}" exec -T postgres \
  pg_dump --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --format=custom \
  > "$dump_file"
test -s "$dump_file"

docker run --rm --user "$(id -u):$(id -g)" \
  --network wangjia-prod_default --entrypoint /bin/sh \
  -e MC_CONFIG_DIR=/tmp/.mc \
  -e COS_BACKUP_ENDPOINT -e COS_BACKUP_BUCKET \
  -e COS_BACKUP_SECRET_ID -e COS_BACKUP_SECRET_KEY \
  -e MINIO_ROOT_USER -e MINIO_ROOT_PASSWORD \
  -e OBJECT_STORAGE_BUCKET -e BACKUP_SOURCE_ID -e TIMESTAMP="$timestamp" \
  -v "$backup_dir:/backup:ro" -v "$mc_config:/tmp/.mc" \
  "$MC_IMAGE" -eu -c '
    mc alias set cos "$COS_BACKUP_ENDPOINT" "$COS_BACKUP_SECRET_ID" "$COS_BACKUP_SECRET_KEY" --api S3v4 --path off
    mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" --api S3v4
    mc ls "cos/$COS_BACKUP_BUCKET/$BACKUP_SOURCE_ID" >/dev/null
    mc cp /backup/postgres.dump "cos/$COS_BACKUP_BUCKET/$BACKUP_SOURCE_ID/postgres/6hourly/$TIMESTAMP.dump"
    mc mb --ignore-existing "local/$OBJECT_STORAGE_BUCKET"
    mc mirror --overwrite "local/$OBJECT_STORAGE_BUCKET" "cos/$COS_BACKUP_BUCKET/$BACKUP_SOURCE_ID/minio"
  '

RETENTION_DAYS=${RETENTION_DAYS:-3}
if ! find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d \
  -mtime +"$RETENTION_DAYS" -exec rm -rf -- {} +; then
  echo "WARNING: backup uploaded, but one or more expired local backup directories could not be removed." >&2
fi

echo "Backup uploaded for $timestamp."
