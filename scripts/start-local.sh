#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/infra/docker/docker-compose.local.yml"
API_DIR="$ROOT_DIR/apps/api"

api_pid=""
worker_pid=""
admin_pid=""
mode="lite"
check_only="false"
with_minio="false"

usage() {
  cat <<'EOF'
用法:
  scripts/start-local.sh                         启动轻量本地 demo（默认）
  scripts/start-local.sh --lite                  启动轻量本地 demo
  scripts/start-local.sh --full                  启动完整本地服务（PostgreSQL、Redis、worker）
  scripts/start-local.sh --full --with-minio     完整模式下额外启动 MinIO
  scripts/start-local.sh --check                 只检查轻量模式所需命令和关键文件
  scripts/start-local.sh --full --check          只检查完整模式所需命令和关键文件
  scripts/start-local.sh --help                  显示帮助

模式说明:
  lite: 使用 SQLite、local storage 和 inline mock 渲染队列，不启动 Docker 或 Celery worker。
  full: 使用 PostgreSQL、Redis 和 Celery worker，保留真实异步 worker 调试路径。

启动后:
  API:    http://127.0.0.1:8000
  管理端: http://localhost:5173/
  小程序: 用微信开发者工具打开 apps/wechat-miniapp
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

parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      "--lite")
        mode="lite"
        ;;
      "--full")
        mode="full"
        ;;
      "--with-minio")
        mode="full"
        with_minio="true"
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

  if [ "$mode" = "lite" ] && [ "$with_minio" = "true" ]; then
    printf "%s\n" "--with-minio 只能和 --full 一起使用" >&2
    exit 64
  fi
}

configure_mode() {
  if [ "$mode" = "lite" ]; then
    export AI_INTERIOR_DATABASE_URL="${AI_INTERIOR_DATABASE_URL:-sqlite:////private/tmp/wangjia-sh-local-lite.db}"
    export AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND="${AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND:-inline}"
    export AI_INTERIOR_OBJECT_STORAGE_BACKEND="${AI_INTERIOR_OBJECT_STORAGE_BACKEND:-local}"
    export AI_INTERIOR_OBJECT_STORAGE_LOCAL_ROOT="${AI_INTERIOR_OBJECT_STORAGE_LOCAL_ROOT:-/private/tmp/wangjia-sh-local-storage}"
    export AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL="${AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL:-http://127.0.0.1:8000/local-storage}"
  else
    export AI_INTERIOR_DATABASE_URL="${AI_INTERIOR_DATABASE_URL:-postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior}"
    export AI_INTERIOR_REDIS_URL="${AI_INTERIOR_REDIS_URL:-redis://localhost:6379/0}"
    export AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND="${AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND:-celery}"
    export AI_INTERIOR_OBJECT_STORAGE_BACKEND="${AI_INTERIOR_OBJECT_STORAGE_BACKEND:-local}"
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

  if [ "$mode" = "full" ]; then
    require_command docker
    require_file "$COMPOSE_FILE"
  fi
}

http_ok() {
  curl -fsS "$1" >/dev/null 2>&1
}

start_docker_dependencies() {
  if [ "$mode" = "lite" ]; then
    log "轻量模式跳过 Docker 依赖"
    return
  fi

  local compose_args=(-f "$COMPOSE_FILE")
  local services=(postgres redis)

  if [ "$with_minio" = "true" ]; then
    compose_args+=(--profile object-storage)
    services+=(minio)
  fi

  log "启动 Docker 本地依赖"
  docker compose "${compose_args[@]}" up -d "${services[@]}"
}

start_worker_if_needed() {
  if [ "$mode" = "lite" ]; then
    log "轻量模式使用 inline 渲染队列，不启动 Celery worker"
    return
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
  API:    http://127.0.0.1:8000
  管理端: http://localhost:5173/
  小程序: 用微信开发者工具打开 apps/wechat-miniapp

按 Ctrl+C 停止本脚本启动的 API、worker 和管理端。
EOF

  if [ "$mode" = "full" ]; then
    cat <<'EOF'
Docker 依赖会继续运行；如需停止依赖，执行:
  docker compose -f infra/docker/docker-compose.local.yml down
EOF
  fi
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

log "执行数据库迁移"
(
  cd "$API_DIR"
  uv run alembic upgrade head
)

if http_ok "http://127.0.0.1:8000/healthz"; then
  log "API 已在 8000 端口运行，复用现有服务"
else
  log "启动 API"
  (
    cd "$API_DIR"
    uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
  ) &
  api_pid=$!
fi

start_worker_if_needed

if http_ok "http://127.0.0.1:5173/"; then
  log "管理端已在 5173 端口运行，复用现有服务"
else
  log "启动管理端"
  (
    cd "$ROOT_DIR"
    npm --workspace apps/admin-web run dev -- --port 5173 --strictPort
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
