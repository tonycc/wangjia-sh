#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}
ENV_FILE="$DEPLOY_DIR/.env.production"
RELEASE_FILE="$DEPLOY_DIR/.release.env"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yml"
BACKUP_ROOT=${BACKUP_ROOT:-/var/lib/wangjia-backups}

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

timestamp=$(date -u +%Y%m%dT%H%M%SZ)
backup_dir="$BACKUP_ROOT/$timestamp"
install -d -m 0700 "$BACKUP_ROOT" "$backup_dir"
dump_file="$backup_dir/postgres.dump"

compose=(docker compose --project-name wangjia-prod --file "$COMPOSE_FILE" \
  --env-file "$ENV_FILE" --env-file "$RELEASE_FILE")
"${compose[@]}" exec -T postgres \
  pg_dump --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --format=custom \
  > "$dump_file"
test -s "$dump_file"

export DEPLOY_DIR
OBJECT_STORAGE_WORK_DIR="$backup_dir" "$SCRIPT_DIR/object-storage.sh" upload COS_BACKUP \
  "$BACKUP_SOURCE_ID/postgres/6hourly/$timestamp.dump" /work/postgres.dump
# 沿用历史前缀 minio/，迁移前后的备份保持连续且都可恢复。
"$SCRIPT_DIR/object-storage.sh" mirror OBJECT_STORAGE_COS COS_BACKUP \
  --target-prefix "$BACKUP_SOURCE_ID/minio/"

RETENTION_DAYS=${RETENTION_DAYS:-3}
if ! find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d \
  -mtime +"$RETENTION_DAYS" -exec rm -rf -- {} +; then
  echo "WARNING: backup uploaded, but one or more expired local backup directories could not be removed." >&2
fi

echo "Backup uploaded for $timestamp."
