#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/infra/docker/docker-compose.local.yml"
API_DIR="$ROOT_DIR/apps/api"
API_ENV_FILE="$API_DIR/.env"

api_pid=""
worker_pid=""
admin_pid=""
mode="local"
check_only="false"
with_minio="auto"
api_host="${AI_INTERIOR_LOCAL_API_HOST:-${API_HOST:-127.0.0.1}}"
api_port="${AI_INTERIOR_LOCAL_API_PORT:-${API_PORT:-8001}}"
admin_port="${AI_INTERIOR_LOCAL_ADMIN_PORT:-${ADMIN_PORT:-5173}}"
api_base_url="http://${api_host}:${api_port}"
admin_base_url="http://localhost:${admin_port}"

usage() {
  cat <<'EOF'
用法:
  scripts/start-local.sh                         启动本地服务（PostgreSQL、Redis、MinIO、worker）
  scripts/start-local.sh --full                  兼容旧命令，等同于默认本地服务
  scripts/start-local.sh --with-minio            显式启动 MinIO 并创建本地 bucket
  scripts/start-local.sh --no-minio              使用外部 S3，不启动 MinIO
  scripts/start-local.sh --check                 只检查本地模式所需命令和关键文件
  scripts/start-local.sh --help                  显示帮助

模式说明:
  local: 使用 PostgreSQL、Redis、Celery worker 和 S3 后端；除酷家乐临时样本外不启用运行时替身。
  当对象存储 endpoint 为空或指向 localhost:9000 时，脚本会自动启动本地 MinIO。

启动后:
  API:    http://127.0.0.1:8001
  管理端: http://localhost:5173/
  小程序: 用微信开发者工具打开 apps/wechat-miniapp

常用端口覆盖:
  API_PORT=8002 scripts/start-local.sh
  ADMIN_PORT=5174 scripts/start-local.sh
EOF
}

log() {
  printf "\n==> %s\n" "$1"
}

require_command() {
  if ! command -v "$1" >/dev/null 2>&1; then
    printf "缺少命令: %s\n" "$1" >&2
    exit 1
  fi
}

require_file() {
  if [ ! -f "$1" ]; then
    printf "缺少文件: %s\n" "$1" >&2
    exit 1
  fi
}

env_file_value() {
  local key="$1"
  if [ ! -f "$API_ENV_FILE" ]; then
    return
  fi

  awk -F= -v key="$key" '
    $1 == key {
      value = substr($0, length(key) + 2)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", value)
      gsub(/^"|"$/, "", value)
      print value
    }
  ' "$API_ENV_FILE" | tail -n 1
}

setting_value() {
  local key="$1"
  local fallback="${2:-}"
  local value="${!key:-}"

  if [ -z "$value" ]; then
    value="$(env_file_value "$key")"
  fi

  if [ -z "$value" ]; then
    value="$fallback"
  fi

  printf "%s" "$value"
}

parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      "--lite")
        printf "%s\n" "轻量替身模式已删除；请直接运行 scripts/start-local.sh。" >&2
        exit 64
        ;;
      "--full")
        mode="local"
        ;;
      "--with-minio")
        mode="local"
        with_minio="true"
        ;;
      "--no-minio")
        mode="local"
        with_minio="false"
        ;;
      "--check")
        check_only="true"
        ;;
      "--help"|"-h")
        usage
        exit 0
        ;;
      *)
        usage >&2
        exit 64
        ;;
    esac
    shift
  done

}

configure_mode() {
  export AI_INTERIOR_DATABASE_URL="${AI_INTERIOR_DATABASE_URL:-postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior}"
  export AI_INTERIOR_REDIS_URL="${AI_INTERIOR_REDIS_URL:-redis://localhost:6379/0}"
  export AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND="${AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND:-celery}"
  export AI_INTERIOR_OBJECT_STORAGE_BACKEND="${AI_INTERIOR_OBJECT_STORAGE_BACKEND:-s3}"
  export AI_INTERIOR_OBJECT_STORAGE_BUCKET="${AI_INTERIOR_OBJECT_STORAGE_BUCKET:-ai-interior-local}"

  local storage_backend
  local storage_endpoint
  storage_backend="$(setting_value AI_INTERIOR_OBJECT_STORAGE_BACKEND s3)"
  storage_endpoint="$(setting_value AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL)"

  if [ "$with_minio" = "auto" ]; then
    if [ "$storage_backend" = "s3" ] && {
      [ -z "$storage_endpoint" ] ||
        [ "$storage_endpoint" = "http://localhost:9000" ] ||
        [ "$storage_endpoint" = "http://127.0.0.1:9000" ];
    }; then
      with_minio="true"
    else
      with_minio="false"
    fi
  fi

  if [ "$with_minio" = "true" ]; then
    export AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL="${AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL:-http://127.0.0.1:9000}"
    export AI_INTERIOR_OBJECT_STORAGE_REGION="${AI_INTERIOR_OBJECT_STORAGE_REGION:-us-east-1}"
    export AI_INTERIOR_OBJECT_STORAGE_ACCESS_KEY_ID="${AI_INTERIOR_OBJECT_STORAGE_ACCESS_KEY_ID:-minioadmin}"
    export AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY="${AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY:-minioadmin}"
    export AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL="${AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL:-http://127.0.0.1:9000/${AI_INTERIOR_OBJECT_STORAGE_BUCKET}}"
  fi
}

cleanup() {
  local exit_code=$?
  trap - INT TERM EXIT

  if [ -n "$api_pid$worker_pid$admin_pid" ]; then
    printf "\n正在停止本地服务...\n"
  fi

  if [ -n "$api_pid" ] && kill -0 "$api_pid" >/dev/null 2>&1; then
    kill "$api_pid" >/dev/null 2>&1 || true
  fi

  if [ -n "$worker_pid" ] && kill -0 "$worker_pid" >/dev/null 2>&1; then
    kill "$worker_pid" >/dev/null 2>&1 || true
  fi

  if [ -n "$admin_pid" ] && kill -0 "$admin_pid" >/dev/null 2>&1; then
    kill "$admin_pid" >/dev/null 2>&1 || true
  fi

  for pid in "$api_pid" "$worker_pid" "$admin_pid"; do
    if [ -n "$pid" ]; then
      wait "$pid" >/dev/null 2>&1 || true
    fi
  done
  exit "$exit_code"
}

run_checks() {
  require_command curl
  require_command npm
  require_command uv
  require_file "$API_DIR/alembic.ini"
  require_file "$ROOT_DIR/apps/admin-web/package.json"
  require_file "$ROOT_DIR/apps/wechat-miniapp/project.config.json"

  require_command docker
  require_file "$COMPOSE_FILE"
}

http_ok() {
  curl -fsS "$1" >/dev/null 2>&1
}

port_in_use() {
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
    return
  fi

  (echo >"/dev/tcp/${api_host}/$1") >/dev/null 2>&1
}

print_port_conflict() {
  cat >&2 <<EOF
${api_base_url} 已被其他服务占用，但它不是当前项目 API。

处理方式二选一:
  1. 停止占用 ${api_port} 端口的服务后重新运行 scripts/start-local.sh
  2. 使用其他端口启动:
     API_PORT=8002 ADMIN_PORT=5174 scripts/start-local.sh

排查占用进程:
  lsof -nP -iTCP:${api_port} -sTCP:LISTEN
EOF
}

start_docker_dependencies() {
  local compose_args=(-f "$COMPOSE_FILE")
  local services=(postgres redis)

  if [ "$with_minio" = "true" ]; then
    compose_args+=(--profile object-storage)
    services+=(minio)
  fi

  log "启动 Docker 本地依赖"
  docker compose "${compose_args[@]}" up -d "${services[@]}"
}

wait_for_minio() {
  if [ "$with_minio" != "true" ]; then
    return
  fi

  log "等待 MinIO 就绪"
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS "http://127.0.0.1:9000/minio/health/ready" >/dev/null 2>&1; then
      return
    fi
    sleep 1
  done

  printf "MinIO 未在 9000 端口就绪，请检查 Docker 日志。\n" >&2
  exit 1
}

ensure_minio_bucket() {
  if [ "$with_minio" != "true" ]; then
    return
  fi

  log "确认 MinIO bucket"
  (
    cd "$API_DIR"
    uv run python -c '
from app.core.config import get_settings
import json
import boto3
import botocore

s = get_settings()
c = boto3.client(
    "s3",
    aws_access_key_id=s.object_storage_access_key_id,
    aws_secret_access_key=s.object_storage_secret_access_key,
    endpoint_url=s.object_storage_endpoint_url,
    region_name=s.object_storage_region,
)
try:
    c.head_bucket(Bucket=s.object_storage_bucket)
except botocore.exceptions.ClientError:
    c.create_bucket(Bucket=s.object_storage_bucket)

policy = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Principal": "*",
            "Action": ["s3:GetObject"],
            "Resource": ["arn:aws:s3:::%s/*" % s.object_storage_bucket],
        }
    ],
}
c.put_bucket_policy(Bucket=s.object_storage_bucket, Policy=json.dumps(policy))
'
  )
}

start_worker_if_needed() {
  local existing_pid
  existing_pid=$(pgrep -f "celery -A app.workers.tasks:celery_app worker" 2>/dev/null || true)
  if [ -n "$existing_pid" ]; then
    log "终止已有 Celery worker (pid: $existing_pid)"
    kill $existing_pid 2>/dev/null || true
    sleep 1
    # 如果还没退出，强制 kill
    if kill -0 $existing_pid 2>/dev/null; then
      kill -9 $existing_pid 2>/dev/null || true
    fi
  fi

  log "启动 Celery worker"
  (
    cd "$API_DIR"
    uv run celery -A app.workers.tasks:celery_app worker --loglevel=INFO -Q default,kujiale,render,ai,quality
  ) &
  worker_pid=$!
}

print_ready_message() {
  cat <<EOF

本地服务启动中（模式: ${mode}）:
  API:    ${api_base_url}
  管理端: ${admin_base_url}/
  小程序: 用微信开发者工具打开 apps/wechat-miniapp

按 Ctrl+C 停止本脚本启动的 API、worker 和管理端。
EOF

  cat <<'EOF'
Docker 依赖会继续运行；如需停止依赖，执行:
  docker compose -f infra/docker/docker-compose.local.yml down
EOF
}

parse_args "$@"
configure_mode
run_checks

if [ "$check_only" = "true" ]; then
  echo "本地启动脚本检查通过（模式: ${mode}）"
  exit 0
fi

trap cleanup INT TERM EXIT

start_docker_dependencies
wait_for_minio
ensure_minio_bucket

log "执行数据库迁移"
(
  cd "$API_DIR"
  uv run alembic upgrade head
)

if http_ok "${api_base_url}/healthz"; then
  log "API 已在 ${api_port} 端口运行，复用现有服务"
elif port_in_use "$api_port"; then
  print_port_conflict
  exit 1
else
  log "启动 API"
  (
    cd "$API_DIR"
    uv run uvicorn app.main:app --reload --host "$api_host" --port "$api_port"
  ) &
  api_pid=$!
fi

start_worker_if_needed

if http_ok "${admin_base_url}/"; then
  log "管理端已在 ${admin_port} 端口运行，复用现有服务"
else
  log "启动管理端"
  (
    cd "$ROOT_DIR"
    if [ -z "${VITE_API_PROXY_TARGET:-}" ] && [ -z "${VITE_API_BASE_URL:-}" ]; then
      export VITE_API_PROXY_TARGET="$api_base_url"
    fi
    npm --workspace apps/admin-web run dev -- --port "$admin_port" --strictPort
  ) &
  admin_pid=$!
fi

print_ready_message

while :; do
  if [ -n "$api_pid" ] && ! kill -0 "$api_pid" >/dev/null 2>&1; then
    echo "API 进程已退出"
    wait "$api_pid" || true
    exit 1
  fi

  if [ -n "$worker_pid" ] && ! kill -0 "$worker_pid" >/dev/null 2>&1; then
    echo "Celery worker 进程已退出"
    wait "$worker_pid" || true
    exit 1
  fi

  if [ -n "$admin_pid" ] && ! kill -0 "$admin_pid" >/dev/null 2>&1; then
    echo "管理端进程已退出"
    wait "$admin_pid" || true
    exit 1
  fi

  sleep 2
done
