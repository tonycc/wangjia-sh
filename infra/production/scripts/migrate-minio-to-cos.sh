#!/usr/bin/env bash
# 一次性迁移：把旧 MinIO 容器中的对象复制到主业务 COS Bucket。
# 可重复执行；不覆盖 COS 已有对象，不修改也不删除 MinIO 数据。
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}
ENV_FILE="$DEPLOY_DIR/.env.production"

require_env_value() {
  local key=$1
  local line
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "${line%%=*}" == "$key" && -n "${line#*=}" ]]; then
      printf '%s' "${line#*=}"
      return 0
    fi
  done < "$ENV_FILE"
  echo "ERROR: $key must stay in $ENV_FILE until MinIO is retired" >&2
  return 1
}

LEGACY_MINIO_SECRET_ID=$(require_env_value MINIO_ROOT_USER)
LEGACY_MINIO_SECRET_KEY=$(require_env_value MINIO_ROOT_PASSWORD)
LEGACY_MINIO_BUCKET=$(require_env_value OBJECT_STORAGE_BUCKET)
export LEGACY_MINIO_SECRET_ID LEGACY_MINIO_SECRET_KEY LEGACY_MINIO_BUCKET
export LEGACY_MINIO_ENDPOINT=http://minio:9000
export LEGACY_MINIO_ADDRESSING_STYLE=path

OBJECT_STORAGE_NETWORK=${LEGACY_MINIO_NETWORK:-wangjia-prod_default} \
  "$SCRIPT_DIR/object-storage.sh" mirror LEGACY_MINIO OBJECT_STORAGE_COS \
  --skip-existing --verify

echo "MinIO objects copied to COS. MinIO data was not changed."
