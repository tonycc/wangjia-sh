#!/usr/bin/env bash
# Idempotent Cloud Agent install: system packages, Docker, uv, npm, and Python deps.
# Does not start daemons. Safe to run twice.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
export UCF_FORCE_CONFFOLD=1
APT_OPTS=(
  -y
  --no-install-recommends
  -o Dpkg::Options::=--force-confdef
  -o Dpkg::Options::=--force-confold
)

sudo apt-get update
sudo apt-get install "${APT_OPTS[@]}" \
  ca-certificates \
  curl \
  gnupg \
  libpango-1.0-0 \
  libpangoft2-1.0-0 \
  libharfbuzz0b \
  libcairo2 \
  libgdk-pixbuf-2.0-0 \
  shared-mime-info \
  fonts-noto-cjk \
  fuse-overlayfs \
  iptables

if ! command -v docker >/dev/null 2>&1; then
  sudo install -m 0755 -d /etc/apt/keyrings
  if [ ! -f /etc/apt/keyrings/docker.gpg ]; then
    curl --retry 3 --retry-delay 5 -fsSL https://download.docker.com/linux/ubuntu/gpg \
      | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    sudo chmod a+r /etc/apt/keyrings/docker.gpg
  fi
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update
  # Docs pin 5:28.5.2; fall back to the current stable package if that build is gone.
  if apt-cache show docker-ce=5:28.5.2-1~ubuntu.24.04~noble >/dev/null 2>&1; then
    sudo apt-get install "${APT_OPTS[@]}" \
      docker-ce=5:28.5.2-1~ubuntu.24.04~noble \
      docker-ce-cli=5:28.5.2-1~ubuntu.24.04~noble \
      containerd.io \
      docker-buildx-plugin \
      docker-compose-plugin
  else
    sudo apt-get install "${APT_OPTS[@]}" \
      docker-ce \
      docker-ce-cli \
      containerd.io \
      docker-buildx-plugin \
      docker-compose-plugin
  fi
fi

sudo mkdir -p /etc/docker
if [ ! -f /etc/docker/daemon.json ] || ! grep -q fuse-overlayfs /etc/docker/daemon.json; then
  printf '%s\n' '{' '  "storage-driver": "fuse-overlayfs"' '}' | sudo tee /etc/docker/daemon.json >/dev/null
fi

if [ -x /usr/sbin/iptables-legacy ]; then
  sudo update-alternatives --set iptables /usr/sbin/iptables-legacy
  sudo update-alternatives --set ip6tables /usr/sbin/ip6tables-legacy
fi

sudo groupadd -f docker
sudo usermod -aG docker "${USER}"

if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
if [ -x "${HOME}/.local/bin/uv" ]; then
  sudo ln -sfn "${HOME}/.local/bin/uv" /usr/local/bin/uv
fi
if [ -x "${HOME}/.local/bin/uvx" ]; then
  sudo ln -sfn "${HOME}/.local/bin/uvx" /usr/local/bin/uvx
fi

npm ci

(
  cd apps/api
  uv sync --frozen
  if [ ! -f .env ]; then
    cp .env.example .env
  fi
)
