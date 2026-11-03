#!/usr/bin/env bash
# Boot-time services: Docker, Postgres/Redis/MinIO, API, Celery, and admin-web.
# Idempotent. Skips the model-derivation image; build that on demand.
set -euo pipefail

ROOT="$(pwd)"
export AI_INTERIOR_LOCAL_MODEL_DERIVATION_ENABLED=false

if ! sudo docker info >/dev/null 2>&1; then
  sudo service docker start
fi

ready=0
for _ in $(seq 1 30); do
  if sudo docker info >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  echo "Docker daemon did not become ready" >&2
  exit 1
fi

# Keep the socket root:docker 660. A world-writable docker.sock is root-equivalent.
if [ -S /var/run/docker.sock ]; then
  sudo groupadd -f docker
  sudo chgrp docker /var/run/docker.sock
  sudo chmod 660 /var/run/docker.sock
fi
if ! id -nG | tr ' ' '\n' | grep -qx docker; then
  if [ "${DOCKER_GROUP_REEXEC:-}" = 1 ]; then
    echo "Current process is not in the docker group" >&2
    exit 1
  fi
  sudo usermod -aG docker "$(id -un)"
  exec sg docker -c "export DOCKER_GROUP_REEXEC=1; exec bash $(printf '%q' "$0")"
fi

# Docker Hub removed minio/minio in 2026. Keep the compose tag usable by
# substituting a pullable, API-compatible build when the pinned image is gone.
ensure_local_minio_image() {
  local image="minio/minio:RELEASE.2024-09-13T20-26-02Z"
  local compose_image=""
  compose_image="$(
    docker compose -f "${ROOT}/infra/docker/docker-compose.local.yml" \
      --profile object-storage config --format '{{index .services "minio" "image"}}' 2>/dev/null || true
  )"
  if [ -n "${compose_image}" ]; then
    image="${compose_image}"
  fi
  if docker image inspect "${image}" >/dev/null 2>&1; then
    return 0
  fi
  if docker pull "${image}"; then
    return 0
  fi
  local stand_in="pgsty/silo:RELEASE.2026-10-26T00-00-00Z"
  echo "Image ${image} is not pullable; tagging ${stand_in} as ${image}."
  docker pull "${stand_in}"
  docker tag "${stand_in}" "${image}"
}

ensure_local_minio_image

if [ ! -f "${ROOT}/apps/api/.env" ]; then
  cp "${ROOT}/apps/api/.env.example" "${ROOT}/apps/api/.env"
fi

if ! tmux has-session -t api 2>/dev/null; then
  tmux new-session -d -s api -c "${ROOT}" -- \
    bash -lc 'scripts/start-local.sh --no-model-derivation > /tmp/ai-interior-api.log 2>&1'
fi

if ! tmux has-session -t admin 2>/dev/null; then
  tmux new-session -d -s admin -c "${ROOT}" -- \
    bash -lc 'npm run dev:admin > /tmp/ai-interior-admin.log 2>&1'
fi

for _ in $(seq 1 150); do
  if curl -fsS "http://127.0.0.1:8001/readyz" >/dev/null 2>&1 \
    && curl -fsS -o /dev/null "http://127.0.0.1:5173/"; then
    echo "API and admin-web are ready"
    exit 0
  fi
  sleep 2
done

echo "Timed out waiting for http://127.0.0.1:8001/readyz and http://127.0.0.1:5173/" >&2
exit 1
