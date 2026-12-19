#!/usr/bin/env bash
# 在当前发布的 API 镜像内运行 object_storage.py，宿主机与公共仓库都无需额外工具。
# 用法：object-storage.sh <check|mirror|upload|download|stat|delete> ...
#   OBJECT_STORAGE_WORK_DIR  挂载到容器 /work 的宿主机目录（upload/download 使用）
#   OBJECT_STORAGE_NETWORK   需要访问 Compose 内部服务时加入的 Docker 网络
# 同名 shell 环境变量优先于 .env.production，供恢复流程改写目标 Bucket。
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DEPLOY_DIR=${DEPLOY_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}
ENV_FILE="$DEPLOY_DIR/.env.production"
RELEASE_FILE="$DEPLOY_DIR/.release.env"

get_value() {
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

API_IMAGE=${API_IMAGE:-$(get_value "$RELEASE_FILE" API_IMAGE || true)}
if [[ -z "$API_IMAGE" ]]; then
  echo "ERROR: API_IMAGE is not configured in $RELEASE_FILE" >&2
  exit 1
fi

docker_args=(run --rm --user "$(id -u):$(id -g)" --entrypoint /app/.venv/bin/python
  -e PYTHONDONTWRITEBYTECODE=1
  -v "$SCRIPT_DIR/object_storage.py:/opt/object_storage.py:ro")
for location in OBJECT_STORAGE_COS COS_BACKUP LEGACY_MINIO; do
  for field in ENDPOINT REGION BUCKET SECRET_ID SECRET_KEY ADDRESSING_STYLE; do
    key="${location}_${field}"
    value=${!key:-$(get_value "$ENV_FILE" "$key" || true)}
    [[ -n "$value" ]] || continue
    # 只传变量名，避免密钥出现在进程参数里。
    export "$key=$value"
    docker_args+=(-e "$key")
  done
done
if [[ -n "${OBJECT_STORAGE_WORK_DIR:-}" ]]; then
  docker_args+=(-v "$OBJECT_STORAGE_WORK_DIR:/work")
fi
if [[ -n "${OBJECT_STORAGE_NETWORK:-}" ]]; then
  docker_args+=(--network "$OBJECT_STORAGE_NETWORK")
fi

exec docker "${docker_args[@]}" "$API_IMAGE" /opt/object_storage.py "$@"
