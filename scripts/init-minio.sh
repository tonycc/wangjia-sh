#!/bin/bash
set -e

BUCKET="${1:-ai-interior-prod}"
MINIO_ALIAS="localminio"

# Wait for MinIO to be ready
echo "Waiting for MinIO..."
for i in $(seq 1 30); do
  if curl -sf http://localhost:9000/minio/health/live > /dev/null 2>&1; then
    echo "MinIO is ready."
    break
  fi
  if [ "$i" -eq 30 ]; then
    echo "MinIO did not become ready in time."
    exit 1
  fi
  sleep 2
done

# Configure mc client
mc alias set "$MINIO_ALIAS" http://localhost:9000 "${MINIO_ROOT_USER:-minioadmin}" "${MINIO_ROOT_PASSWORD:-minioadmin}" --api S3v4

# Create bucket if it doesn't exist
if mc ls "${MINIO_ALIAS}/${BUCKET}" > /dev/null 2>&1; then
  echo "Bucket '${BUCKET}' already exists."
else
  echo "Creating bucket '${BUCKET}'..."
  mc mb "${MINIO_ALIAS}/${BUCKET}"
fi

# Set public read policy
echo "Setting public read policy on '${BUCKET}'..."
mc anonymous set download "${MINIO_ALIAS}/${BUCKET}"

echo "MinIO init complete."
