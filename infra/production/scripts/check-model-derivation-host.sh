#!/usr/bin/env bash
set -euo pipefail

ENV_FILE=${1:-/opt/wangjia-sh/.env.production}

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: environment file not found: $ENV_FILE" >&2
  exit 1
fi

get_value() {
  local wanted=$1
  local line key
  while IFS= read -r line || [[ -n "$line" ]]; do
    line=${line%$'\r'}
    key=${line%%=*}
    if [[ "$key" == "$wanted" ]]; then
      printf '%s' "${line#*=}"
      return 0
    fi
  done < "$ENV_FILE"
  return 1
}

for command_name in uname nproc free df docker awk; do
  command -v "$command_name" >/dev/null || {
    echo "ERROR: model derivation host check requires $command_name" >&2
    exit 1
  }
done

architecture=$(uname -m)
if [[ "$architecture" != "x86_64" && "$architecture" != "amd64" ]]; then
  echo "ERROR: model derivation image requires x86_64/amd64, got $architecture" >&2
  exit 1
fi

minimum_cpu=$(get_value MODEL_DERIVATION_MIN_HOST_CPU_CORES || printf '4')
minimum_memory=$(get_value MODEL_DERIVATION_MIN_HOST_MEMORY_BYTES || printf '8589934592')
minimum_disk=$(get_value MODEL_DERIVATION_MIN_FREE_BYTES || printf '3221225472')
for value in "$minimum_cpu" "$minimum_memory" "$minimum_disk"; do
  if [[ ! "$value" =~ ^[1-9][0-9]*$ ]]; then
    echo "ERROR: model derivation host thresholds must be positive integers" >&2
    exit 1
  fi
done

cpu_count=$(nproc)
memory_bytes=$(free -b | awk '/^Mem:/ {print $2}')
docker_root=${MODEL_DERIVATION_DOCKER_ROOT:-$(docker info --format '{{.DockerRootDir}}')}
if [[ -z "$docker_root" || ! -d "$docker_root" ]]; then
  echo "ERROR: Docker root directory cannot be inspected" >&2
  exit 1
fi
disk_bytes=$(df -PB1 "$docker_root" | awk 'NR == 2 {print $4}')

if [[ ! "$cpu_count" =~ ^[0-9]+$ || "$cpu_count" -lt "$minimum_cpu" ]]; then
  echo "ERROR: model derivation requires at least $minimum_cpu CPU cores; got $cpu_count" >&2
  exit 1
fi
if [[ ! "$memory_bytes" =~ ^[0-9]+$ || "$memory_bytes" -lt "$minimum_memory" ]]; then
  echo "ERROR: model derivation requires at least $minimum_memory host memory bytes; got $memory_bytes" >&2
  exit 1
fi
if [[ ! "$disk_bytes" =~ ^[0-9]+$ || "$disk_bytes" -lt "$minimum_disk" ]]; then
  echo "ERROR: model derivation requires at least $minimum_disk free Docker bytes; got $disk_bytes" >&2
  exit 1
fi

echo "Model derivation host check passed: arch=$architecture cpu=$cpu_count memory=$memory_bytes disk=$disk_bytes."
