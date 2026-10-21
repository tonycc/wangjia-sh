# Inline blender-runtime stage keeps verify/local builds self-contained.
# Production `build-model` overrides this stage via build-contexts:
#   blender-runtime=docker-image://ghcr.io/<owner>/wangjia-sh-blender-runtime:<version>
FROM debian:bookworm-slim AS blender-runtime

ARG TARGETARCH=amd64
ARG BLENDER_VERSION=4.5.12
ARG BLENDER_SHA256=95e3a2dfedba3bd32ca54fc355eac6b15a11986954ccb02815a07535d0120a25

RUN test "$TARGETARCH" = "amd64"
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    xz-utils \
    && rm -rf /var/lib/apt/lists/*
RUN curl --fail --location --show-error \
    "https://download.blender.org/release/Blender4.5/blender-${BLENDER_VERSION}-linux-x64.tar.xz" \
    --output /tmp/blender.tar.xz \
    && printf '%s  %s\n' "$BLENDER_SHA256" /tmp/blender.tar.xz | sha256sum --check --strict \
    && mkdir -p /opt/blender \
    && tar --extract --xz --file /tmp/blender.tar.xz --directory /opt/blender --strip-components=1 \
    && rm /tmp/blender.tar.xz

FROM python:3.12-slim-bookworm AS runtime

ARG TARGETARCH=amd64
ARG BLENDER_VERSION=4.5.12

LABEL org.opencontainers.image.title="wangjia-sh model derivation worker" \
      org.opencontainers.image.description="CPU-only FBX to mobile GLB design-asset ETL" \
      org.opencontainers.image.version="${BLENDER_VERSION}" \
      com.wangjia.runtime.architecture="linux/amd64"

RUN test "$TARGETARCH" = "amd64"
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    libdbus-1-3 \
    libegl1 \
    libfontconfig1 \
    libfreetype6 \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    libice6 \
    libsm6 \
    libwayland-client0 \
    libx11-6 \
    libxcb1 \
    libxfixes3 \
    libxi6 \
    libxkbcommon0 \
    libxrender1 \
    libxxf86vm1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=blender-runtime /opt/blender /opt/blender

WORKDIR /app
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN pip install --no-cache-dir uv && uv sync --frozen --no-cache --no-dev

ENV UV_NO_SYNC=1 \
    PYTHONPATH=/app \
    PATH="/opt/blender:${PATH}" \
    AI_INTERIOR_MODEL_DERIVATION_BLENDER_EXECUTABLE=/opt/blender/blender \
    AI_INTERIOR_MODEL_DERIVATION_CONVERTER_SCRIPT=/app/infra/model-derivation/convert_fbx.py \
    AI_INTERIOR_MODEL_DERIVATION_WORKSPACE_ROOT=/var/tmp/model-derivation

# The worker only needs the runtime application package. Keeping tests, migration
# helpers, local tooling, and API-only scripts out of this layer preserves the
# expensive Blender acceptance cache when those files change.
COPY apps/api/app/ ./app/
COPY infra/model-derivation/ /app/infra/model-derivation/

# 源码权限随构建机文件模式复制；部分编辑工具会把文件写成 600，非 root 的 worker
# 将无法导入。统一放开只读权限（目录可进入），不授予写权限。
RUN chmod -R a+rX /app/app /app/infra \
    && groupadd --gid 10001 model-worker \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin model-worker \
    && mkdir -p /var/tmp/model-derivation \
    && chown model-worker:model-worker /var/tmp/model-derivation

USER model-worker:model-worker

CMD ["uv", "run", "celery", "-A", "app.workers.celery_app:celery_app", "worker", "--loglevel=info", "--queues=model-derivation", "--concurrency=1", "--prefetch-multiplier=1", "--max-tasks-per-child=1"]

FROM runtime AS acceptance

# Build-time smoke proves that the pinned Blender can import direct/ZIP FBX and OBJ,
# render WebP, export all GLBs, pass server-side gates, and reproduce FBX package hashes.
RUN mkdir -p /tmp/model-derivation-image-smoke \
    && /opt/blender/blender --background --factory-startup --disable-autoexec \
      --python-exit-code 70 --python /app/infra/model-derivation/generate_smoke_fbx.py \
      -- --workspace /tmp/model-derivation-image-smoke \
    && uv run python /app/infra/model-derivation/prepare_smoke_request.py \
      --workspace /tmp/model-derivation-image-smoke \
    && /opt/blender/blender --background --factory-startup --disable-autoexec \
      --python-exit-code 70 --python /app/infra/model-derivation/convert_fbx.py \
      -- --request /tmp/model-derivation-image-smoke/request.json \
    && uv run python /app/infra/model-derivation/verify_smoke.py \
      --request /tmp/model-derivation-image-smoke/request.json \
    && uv run python /app/infra/model-derivation/prepare_smoke_request.py \
      --workspace /tmp/model-derivation-image-smoke --case zip \
    && /opt/blender/blender --background --factory-startup --disable-autoexec \
      --python-exit-code 70 --python /app/infra/model-derivation/convert_fbx.py \
      -- --request /tmp/model-derivation-image-smoke/zip-case/request.json \
    && uv run python /app/infra/model-derivation/verify_smoke.py \
      --request /tmp/model-derivation-image-smoke/zip-case/request.json \
      --compare-request /tmp/model-derivation-image-smoke/request.json \
    && uv run python /app/infra/model-derivation/prepare_smoke_request.py \
      --workspace /tmp/model-derivation-image-smoke --case obj \
    && /opt/blender/blender --background --factory-startup --disable-autoexec \
      --python-exit-code 70 --python /app/infra/model-derivation/convert_fbx.py \
      -- --request /tmp/model-derivation-image-smoke/obj-case/request.json \
    && uv run python /app/infra/model-derivation/verify_smoke.py \
      --request /tmp/model-derivation-image-smoke/obj-case/request.json \
    && uv run python /app/infra/model-derivation/prepare_smoke_request.py \
      --workspace /tmp/model-derivation-image-smoke --case obj-zip \
    && /opt/blender/blender --background --factory-startup --disable-autoexec \
      --python-exit-code 70 --python /app/infra/model-derivation/convert_fbx.py \
      -- --request /tmp/model-derivation-image-smoke/obj-zip-case/request.json \
    && uv run python /app/infra/model-derivation/verify_smoke.py \
      --request /tmp/model-derivation-image-smoke/obj-zip-case/request.json \
      --require-texture --require-mobile-optimization \
    && rm -rf /tmp/model-derivation-image-smoke

# Multi-category sample-set acceptance (ASSET-MODEL-003): procedurally generate
# the license-free catalog, convert each positive sample twice through the real
# converter boundary, prove byte-identical artifacts and frozen bounds, reject
# the negative samples with their stable error codes, then remove every local
# copy. The JSON report stays in the image build log as acceptance evidence.
RUN mkdir -p /tmp/model-derivation-sample-acceptance \
    && PATH="/opt/blender:${PATH}" /opt/blender/blender --background --factory-startup --disable-autoexec \
      --python-exit-code 70 --python /app/infra/model-derivation/generate_sample_library.py \
      -- --workspace /tmp/model-derivation-sample-acceptance/library \
    && PATH="/opt/blender:${PATH}" uv run python /app/infra/model-derivation/run_sample_acceptance.py \
      --workspace /tmp/model-derivation-sample-acceptance \
      --report /tmp/model-derivation-sample-acceptance/sample-acceptance-report.json \
    && cat /tmp/model-derivation-sample-acceptance/sample-acceptance-report.json \
    && rm -rf /tmp/model-derivation-sample-acceptance
