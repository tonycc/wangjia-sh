#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/infra/docker/docker-compose.local.yml"
API_DIR="$ROOT_DIR/apps/api"
API_ENV_FILE="$API_DIR/.env"

api_pid=""
worker_pid=""
mode="local"
check_only="false"
with_minio="auto"
with_model_derivation="auto"
local_redis_port=""
local_timezone=""
api_host="${AI_INTERIOR_LOCAL_API_HOST:-${API_HOST:-127.0.0.1}}"
api_port="${AI_INTERIOR_LOCAL_API_PORT:-${API_PORT:-8001}}"
api_base_url="http://${api_host}:${api_port}"

usage() {
  cat <<'EOF'
用法:
  scripts/start-local.sh                         启动本地服务（含模型派生 Worker）
  scripts/start-local.sh --full                  兼容旧命令，等同于默认本地服务
  scripts/start-local.sh --with-minio            显式启动 MinIO 并创建本地 bucket
  scripts/start-local.sh --no-minio              使用外部 S3，不启动 MinIO
  scripts/start-local.sh --no-model-derivation   跳过本地 Blender 模型派生 Worker
  scripts/start-local.sh --check                 只检查本地模式所需命令和关键文件
  scripts/start-local.sh --help                  显示帮助

模式说明:
  local: 使用 PostgreSQL、Redis、Celery worker、模型派生 Worker 和 S3 后端；除酷家乐临时样本外不启用运行时替身。
  当对象存储 endpoint 为空或指向 localhost:9000 时，脚本会自动启动本地 MinIO。
  模型派生 Worker 首次启动会构建固定 Blender LTS 的 linux/amd64 镜像，后续使用 Docker 缓存。

启动后:
  API:    http://127.0.0.1:8001

常用端口覆盖:
  API_PORT=8002 scripts/start-local.sh
  AI_INTERIOR_LOCAL_REDIS_PORT=16380 scripts/start-local.sh
  AI_INTERIOR_LOCAL_TIMEZONE=UTC scripts/start-local.sh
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
      "--no-model-derivation")
        with_model_derivation="false"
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
  # Source .env first so its values take precedence over script defaults.
  if [ -f "$API_ENV_FILE" ]; then
    set -a
    # shellcheck source=/dev/null
    . "$API_ENV_FILE"
    set +a
  fi

  local_timezone="${AI_INTERIOR_LOCAL_TIMEZONE:-${TZ:-Asia/Shanghai}}"
  export AI_INTERIOR_LOCAL_TIMEZONE="$local_timezone"
  export TZ="$local_timezone"

  local_redis_port="${AI_INTERIOR_LOCAL_REDIS_PORT:-16379}"
  if ! [[ "$local_redis_port" =~ ^[0-9]+$ ]] ||
    [ "$local_redis_port" -lt 1 ] || [ "$local_redis_port" -gt 65535 ]; then
    printf "AI_INTERIOR_LOCAL_REDIS_PORT 必须是 1 到 65535 之间的端口号。\n" >&2
    exit 64
  fi
  export AI_INTERIOR_LOCAL_REDIS_PORT="$local_redis_port"

  export AI_INTERIOR_DATABASE_URL="${AI_INTERIOR_DATABASE_URL:-postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior}"
  export AI_INTERIOR_REDIS_URL="${AI_INTERIOR_REDIS_URL:-redis://127.0.0.1:${local_redis_port}/0}"
  if [ "$local_redis_port" != "6379" ] && {
    [[ "$AI_INTERIOR_REDIS_URL" == *"localhost:6379"* ]] ||
      [[ "$AI_INTERIOR_REDIS_URL" == *"127.0.0.1:6379"* ]];
  }; then
    printf "检测到旧的本地 Redis 端口 6379，自动切换到 Compose 端口 %s。\n" "$local_redis_port"
    AI_INTERIOR_REDIS_URL="$(
      replace_local_service_address \
        "$AI_INTERIOR_REDIS_URL" 6379 "127.0.0.1:${local_redis_port}"
    )"
    export AI_INTERIOR_REDIS_URL
  fi
  export AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND="${AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND:-celery}"
  export AI_INTERIOR_OBJECT_STORAGE_BACKEND="${AI_INTERIOR_OBJECT_STORAGE_BACKEND:-s3}"
  export AI_INTERIOR_OBJECT_STORAGE_BUCKET="${AI_INTERIOR_OBJECT_STORAGE_BUCKET:-ai-interior-local}"

  local storage_backend
  local storage_endpoint
  storage_backend="$(setting_value AI_INTERIOR_OBJECT_STORAGE_BACKEND s3)"
  storage_endpoint="$(setting_value AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL)"

  if [ "$with_minio" = "auto" ]; then
    with_minio="$(auto_minio_mode "$storage_backend" "$storage_endpoint" \
      "$(setting_value AI_INTERIOR_DESIGN_MODEL_STORAGE_ENDPOINT_URL)")"
  fi

  # 业务存储为外部端点（如 COS）时，MinIO 只承载设计模型桶，不能把业务存储默认值指向 MinIO。
  if [ "$with_minio" = "true" ] && [ "$storage_backend" = "s3" ] &&
    minio_endpoint_is_local "$storage_endpoint"; then
    export AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL="${AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL:-http://127.0.0.1:9000}"
    export AI_INTERIOR_OBJECT_STORAGE_REGION="${AI_INTERIOR_OBJECT_STORAGE_REGION:-us-east-1}"
    export AI_INTERIOR_OBJECT_STORAGE_ACCESS_KEY_ID="${AI_INTERIOR_OBJECT_STORAGE_ACCESS_KEY_ID:-minioadmin}"
    export AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY="${AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY:-minioadmin}"
    export AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL="${AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL:-http://127.0.0.1:9000/${AI_INTERIOR_OBJECT_STORAGE_BUCKET}}"
  fi

  if [ "$with_model_derivation" = "auto" ]; then
    with_model_derivation="${AI_INTERIOR_LOCAL_MODEL_DERIVATION_ENABLED:-true}"
  fi
  if [ "$with_model_derivation" != "true" ] && [ "$with_model_derivation" != "false" ]; then
    printf "AI_INTERIOR_LOCAL_MODEL_DERIVATION_ENABLED 只能为 true 或 false。\n" >&2
    exit 64
  fi
}

replace_local_service_address() {
  local value="$1"
  local host_port="$2"
  local service_address="$3"
  value="${value//localhost:${host_port}/${service_address}}"
  value="${value//127.0.0.1:${host_port}/${service_address}}"
  printf "%s" "$value"
}

minio_endpoint_is_local() {
  local endpoint="$1"
  [ -z "$endpoint" ] ||
    [ "$endpoint" = "http://localhost:9000" ] ||
    [ "$endpoint" = "http://127.0.0.1:9000" ]
}

# 业务存储或设计模型存储任一指向本机 MinIO 都要启动 MinIO；
# 设计模型端点为空表示复用业务存储，不单独触发。
auto_minio_mode() {
  local backend="$1" business_endpoint="$2" design_endpoint="$3"
  if { [ "$backend" = "s3" ] && minio_endpoint_is_local "$business_endpoint"; } ||
    { [ -n "$design_endpoint" ] && minio_endpoint_is_local "$design_endpoint"; }; then
    printf "true"
  else
    printf "false"
  fi
}

configure_model_derivation_environment() {
  export AI_INTERIOR_MODEL_WORKER_DATABASE_URL
  AI_INTERIOR_MODEL_WORKER_DATABASE_URL="$(
    replace_local_service_address "$AI_INTERIOR_DATABASE_URL" 15432 "postgres:5432"
  )"
  export AI_INTERIOR_MODEL_WORKER_REDIS_URL
  AI_INTERIOR_MODEL_WORKER_REDIS_URL="$(
    replace_local_service_address "$AI_INTERIOR_REDIS_URL" "$local_redis_port" "redis:6379"
  )"

  # worker 业务存储端点与 API 保持一致:仅当业务端点是本地 MinIO 时改写为
  # 容器网络地址;外部端点(如 COS)原样透传,容器内直连。
  if minio_endpoint_is_local "${AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL:-}" && {
    [ -n "${AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL:-}" ] || [ "$with_minio" = "true" ];
  }; then
    export AI_INTERIOR_MODEL_WORKER_OBJECT_STORAGE_ENDPOINT_URL="http://minio:9000"
    export AI_INTERIOR_MODEL_WORKER_OBJECT_STORAGE_ADDRESSING_STYLE="path"
  else
    export AI_INTERIOR_MODEL_WORKER_OBJECT_STORAGE_ENDPOINT_URL="${AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL:-}"
    export AI_INTERIOR_MODEL_WORKER_OBJECT_STORAGE_ADDRESSING_STYLE="${AI_INTERIOR_OBJECT_STORAGE_ADDRESSING_STYLE:-auto}"
  fi

  local design_model_endpoint="${AI_INTERIOR_DESIGN_MODEL_STORAGE_ENDPOINT_URL:-}"
  local design_model_style="${AI_INTERIOR_DESIGN_MODEL_STORAGE_ADDRESSING_STYLE:-}"
  if [ -n "$design_model_endpoint" ] && minio_endpoint_is_local "$design_model_endpoint"; then
    design_model_endpoint="$(
      replace_local_service_address "$design_model_endpoint" 9000 "minio:9000"
    )"
    design_model_style="${design_model_style:-path}"
  fi
  export AI_INTERIOR_MODEL_WORKER_DESIGN_MODEL_STORAGE_ENDPOINT_URL="$design_model_endpoint"
  export AI_INTERIOR_MODEL_WORKER_DESIGN_MODEL_STORAGE_ADDRESSING_STYLE="$design_model_style"
}

cleanup() {
  local exit_code=$?
  trap - INT TERM EXIT

  if [ -n "$api_pid$worker_pid" ]; then
    printf "\n正在停止本地服务...\n"
  fi

  if [ -n "$api_pid" ] && kill -0 "$api_pid" >/dev/null 2>&1; then
    kill "$api_pid" >/dev/null 2>&1 || true
  fi

  if [ -n "$worker_pid" ] && kill -0 "$worker_pid" >/dev/null 2>&1; then
    kill "$worker_pid" >/dev/null 2>&1 || true
  fi

  for pid in "$api_pid" "$worker_pid"; do
    if [ -n "$pid" ]; then
      wait "$pid" >/dev/null 2>&1 || true
    fi
  done
  exit "$exit_code"
}

run_checks() {
  require_command curl
  require_command uv
  require_file "$API_DIR/alembic.ini"

  require_command docker
  require_file "$COMPOSE_FILE"
  docker compose -f "$COMPOSE_FILE" --profile model-derivation config --quiet
}

start_model_derivation_worker() {
  if [ "$with_model_derivation" != "true" ]; then
    log "跳过模型派生 Worker"
    return
  fi

  log "构建 Blender runtime 基础镜像"
  docker compose -f "$COMPOSE_FILE" --profile model-derivation \
    build blender-runtime
  log "构建并启动模型派生 Worker"
  docker compose -f "$COMPOSE_FILE" --profile model-derivation \
    up -d --build --wait --wait-timeout 180 model-derivation-worker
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
     API_PORT=8002 scripts/start-local.sh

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

  # 业务对象存储为外部端点(如 COS)时,本地 MinIO 只承载设计模型桶;
  # 各 bucket 按自身 endpoint 判断是否需要本地创建。
  local buckets=""
  local public_bucket=""
  if minio_endpoint_is_local "$(setting_value AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL)"; then
    buckets="$AI_INTERIOR_OBJECT_STORAGE_BUCKET"
    public_bucket="$AI_INTERIOR_OBJECT_STORAGE_BUCKET"
  else
    log "业务对象存储使用外部端点,跳过本地业务 bucket 创建"
  fi

  local design_bucket="${AI_INTERIOR_DESIGN_MODEL_STORAGE_BUCKET:-}"
  local design_endpoint="${AI_INTERIOR_DESIGN_MODEL_STORAGE_ENDPOINT_URL:-}"
  if [ -n "$design_bucket" ] && [ -n "$design_endpoint" ] && minio_endpoint_is_local "$design_endpoint"; then
    buckets="${buckets:+$buckets,}$design_bucket"
    # 显式配置的设计模型桶不能由启动脚本设置为公开读取。
    if [ "$public_bucket" = "$design_bucket" ]; then
      public_bucket=""
    fi
  fi

  if [ -z "$buckets" ]; then
    return
  fi

  log "确认 MinIO bucket: $buckets"
  (
    cd "$API_DIR"
    AI_INTERIOR_LOCAL_MINIO_ENSURE_BUCKETS="$buckets" \
      AI_INTERIOR_LOCAL_MINIO_PUBLIC_BUCKET="$public_bucket" uv run python - <<'PY'
import json
import os

import boto3
import botocore

c = boto3.client(
    "s3",
    aws_access_key_id=os.environ.get("AI_INTERIOR_LOCAL_MINIO_ACCESS_KEY", "minioadmin"),
    aws_secret_access_key=os.environ.get("AI_INTERIOR_LOCAL_MINIO_SECRET_KEY", "minioadmin"),
    endpoint_url="http://127.0.0.1:9000",
    region_name="us-east-1",
)
for bucket in dict.fromkeys(os.environ["AI_INTERIOR_LOCAL_MINIO_ENSURE_BUCKETS"].split(",")):
    try:
        c.head_bucket(Bucket=bucket)
    except botocore.exceptions.ClientError as error:
        if error.response.get("Error", {}).get("Code") not in {"404", "NoSuchBucket", "NotFound"}:
            raise
        c.create_bucket(Bucket=bucket)
    if bucket != os.environ["AI_INTERIOR_LOCAL_MINIO_PUBLIC_BUCKET"]:
        continue
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": "*",
                "Action": ["s3:GetObject"],
                "Resource": ["arn:aws:s3:::%s/*" % bucket],
            }
        ],
    }
    c.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))
PY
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
    uv run celery -A app.workers.tasks:celery_app worker \
      --loglevel=INFO \
      --pool=solo \
      --concurrency=1 \
      -Q default,kujiale,render,ai,quality
  ) &
  worker_pid=$!
}

print_ready_message() {
  cat <<EOF

本地服务启动中（模式: ${mode}）:
  API:    ${api_base_url}
  模型派生 Worker: ${with_model_derivation}

按 Ctrl+C 停止本脚本启动的 API 和 worker。
EOF

  cat <<'EOF'
Docker 依赖和模型派生 Worker 会继续运行；如需全部停止，执行:
  docker compose -f infra/docker/docker-compose.local.yml \
    --profile object-storage --profile model-derivation down

查看模型派生日志:
  docker compose -f infra/docker/docker-compose.local.yml \
    --profile model-derivation logs -f model-derivation-worker
EOF
}

parse_args "$@"
configure_mode
configure_model_derivation_environment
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

start_model_derivation_worker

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

  sleep 2
done
