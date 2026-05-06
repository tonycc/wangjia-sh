#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/infra/docker/docker-compose.local.yml"
API_DIR="$ROOT_DIR/apps/api"

api_pid=""
worker_pid=""
admin_pid=""

usage() {
  cat <<'EOF'
用法:
  scripts/start-local.sh          启动本地 Docker 依赖、API、worker 和管理端
  scripts/start-local.sh --check  只检查启动所需命令和关键文件
  scripts/start-local.sh --help   显示帮助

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

  wait "$api_pid" "$worker_pid" "$admin_pid" >/dev/null 2>&1 || true
  exit "$exit_code"
}

run_checks() {
  require_command curl
  require_command docker
  require_command npm
  require_command uv
  require_file "$COMPOSE_FILE"
  require_file "$API_DIR/alembic.ini"
  require_file "$ROOT_DIR/apps/admin-web/package.json"
  require_file "$ROOT_DIR/apps/wechat-miniapp/project.config.json"
}

http_ok() {
  curl -fsS "$1" >/dev/null 2>&1
}

case "${1:-}" in
  "")
    ;;
  "--check")
    run_checks
    echo "本地启动脚本检查通过"
    exit 0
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

run_checks
trap cleanup INT TERM EXIT

log "启动 Docker 本地依赖"
docker compose -f "$COMPOSE_FILE" up -d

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

log "启动 Celery worker"
(
  cd "$API_DIR"
  uv run celery -A app.workers.tasks:celery_app worker --loglevel=INFO -Q default,kujiale,render,ai,quality
) &
worker_pid=$!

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

cat <<'EOF'

本地服务启动中:
  API:    http://127.0.0.1:8000
  管理端: http://localhost:5173/
  小程序: 用微信开发者工具打开 apps/wechat-miniapp

按 Ctrl+C 停止本脚本启动的 API、worker 和管理端。
Docker 依赖会继续运行；如需停止依赖，执行:
  docker compose -f infra/docker/docker-compose.local.yml down
EOF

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
