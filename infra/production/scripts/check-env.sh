#!/usr/bin/env bash
set -euo pipefail

ENV_FILE=${1:-/opt/wangjia-sh/.env.production}
TEMPLATE_FILE=${2:-"$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/.env.production.example"}

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: environment file not found: $ENV_FILE" >&2
  exit 1
fi
if [[ ! -f "$TEMPLATE_FILE" ]]; then
  echo "ERROR: environment template not found: $TEMPLATE_FILE" >&2
  exit 1
fi

validate_env_file() {
  local file=$1
  local line
  while IFS= read -r line || [[ -n "$line" ]]; do
    line=${line%$'\r'}
    [[ "$line" =~ ^[[:space:]]*$ ]] && continue
    [[ "$line" =~ ^[[:space:]]*# ]] && continue
    if [[ ! "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*=.*$ ]]; then
      echo "ERROR: invalid environment line in $file" >&2
      exit 1
    fi
  done < "$file"
}

get_value() {
  local file=$1
  local wanted=$2
  local line key
  while IFS= read -r line || [[ -n "$line" ]]; do
    line=${line%$'\r'}
    key=${line%%=*}
    if [[ "$key" == "$wanted" ]]; then
      printf '%s' "${line#*=}"
      return 0
    fi
  done < "$file"
  return 1
}

has_key() {
  get_value "$1" "$2" >/dev/null
}

validate_env_file "$ENV_FILE"
validate_env_file "$TEMPLATE_FILE"

required=(
  ENV_SCHEMA_VERSION POSTGRES_USER POSTGRES_PASSWORD POSTGRES_DB
  OBJECT_STORAGE_COS_ENDPOINT OBJECT_STORAGE_COS_REGION OBJECT_STORAGE_COS_BUCKET
  OBJECT_STORAGE_COS_SECRET_ID OBJECT_STORAGE_COS_SECRET_KEY
  OBJECT_STORAGE_COS_ADDRESSING_STYLE
  DESIGN_MODEL_COS_ENDPOINT DESIGN_MODEL_COS_REGION DESIGN_MODEL_COS_BUCKET
  DESIGN_MODEL_COS_SECRET_ID DESIGN_MODEL_COS_SECRET_KEY
  DESIGN_MODEL_COS_ADDRESSING_STYLE
  PUBLIC_API_BASE_URL JWT_SECRET_KEY PHONE_HASH_SECRET
  CONFIG_ENCRYPTION_KEY ADMIN_LOCAL_PASSWORD CORS_ALLOWED_ORIGINS
  COS_BACKUP_ENDPOINT COS_BACKUP_BUCKET COS_BACKUP_SECRET_ID
  COS_BACKUP_SECRET_KEY BACKUP_SOURCE_ID
)

failed=0
for key in "${required[@]}"; do
  value=$(get_value "$ENV_FILE" "$key" || true)
  lower_value=$(printf '%s' "$value" | tr '[:upper:]' '[:lower:]')
  if [[ -z "$value" || "$lower_value" == *change_me* || "$lower_value" == *example* ]]; then
    echo "ERROR: $key is missing or still uses a placeholder" >&2
    failed=1
  fi
done

for key in OBJECT_STORAGE_COS_ADDRESSING_STYLE DESIGN_MODEL_COS_ADDRESSING_STYLE; do
  if [[ "$(get_value "$ENV_FILE" "$key" || true)" != "virtual" ]]; then
    echo "ERROR: $key must be virtual for Tencent COS" >&2
    failed=1
  fi
done

primary_bucket=$(get_value "$ENV_FILE" OBJECT_STORAGE_COS_BUCKET || true)
for key in DESIGN_MODEL_COS_BUCKET COS_BACKUP_BUCKET; do
  if [[ -n "$primary_bucket" && "$primary_bucket" == "$(get_value "$ENV_FILE" "$key" || true)" ]]; then
    echo "ERROR: OBJECT_STORAGE_COS_BUCKET must differ from $key" >&2
    failed=1
  fi
done

actual_schema=$(get_value "$ENV_FILE" ENV_SCHEMA_VERSION || true)
template_schema=$(get_value "$TEMPLATE_FILE" ENV_SCHEMA_VERSION || true)
if [[ "$actual_schema" != "$template_schema" ]]; then
  echo "ERROR: ENV_SCHEMA_VERSION does not match the template" >&2
  failed=1
fi

while IFS= read -r line || [[ -n "$line" ]]; do
  [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || continue
  key=${line%%=*}
  if ! has_key "$ENV_FILE" "$key"; then
    echo "warning: template variable $key is not configured" >&2
  fi
done < "$TEMPLATE_FILE"
while IFS= read -r line || [[ -n "$line" ]]; do
  [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || continue
  key=${line%%=*}
  if ! has_key "$TEMPLATE_FILE" "$key"; then
    echo "warning: unknown or legacy variable $key" >&2
  fi
done < "$ENV_FILE"

if [[ "$failed" -ne 0 ]]; then
  exit 1
fi

echo "Production environment validation passed."
