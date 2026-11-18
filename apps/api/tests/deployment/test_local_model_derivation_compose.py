from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LOCAL_COMPOSE = ROOT / "infra/docker/docker-compose.local.yml"
START_LOCAL = ROOT / "scripts/start-local.sh"
ENV_EXAMPLE = ROOT / "apps/api/.env.example"


def test_local_compose_runs_the_pinned_model_derivation_image_contract() -> None:
    source = LOCAL_COMPOSE.read_text(encoding="utf-8")

    assert '${AI_INTERIOR_LOCAL_REDIS_PORT:-16379}:6379' in source
    assert "model-derivation-worker:" in source
    assert "MINIO_API_CORS_ALLOW_ORIGIN" in source
    assert "- model-derivation" in source
    assert "dockerfile: infra/model-derivation/Dockerfile" in source
    assert "platform: linux/amd64" in source
    assert "--queues=model-derivation" in source
    assert "--concurrency=1" in source
    assert "--prefetch-multiplier=1" in source
    assert "--max-tasks-per-child=1" in source
    assert "AI_INTERIOR_MODEL_DERIVATION_BLENDER_EXECUTABLE: /opt/blender/blender" in source
    assert "AI_INTERIOR_MODEL_WORKER_DATABASE_URL" in source
    assert "AI_INTERIOR_MODEL_WORKER_REDIS_URL" in source
    assert "AI_INTERIOR_MODEL_WORKER_OBJECT_STORAGE_ENDPOINT_URL" in source
    assert "condition: service_healthy" in source
    assert "mem_limit:" in source
    assert "pids_limit:" in source
    assert "no-new-privileges:true" in source
    assert "restart: unless-stopped" in source
    assert "TZ: ${AI_INTERIOR_LOCAL_TIMEZONE:-Asia/Shanghai}" in source


def test_start_local_builds_the_model_worker_only_after_migrations() -> None:
    source = START_LOCAL.read_text(encoding="utf-8")

    assert 'local_redis_port="${AI_INTERIOR_LOCAL_REDIS_PORT:-16379}"' in source
    assert 'local_timezone="${AI_INTERIOR_LOCAL_TIMEZONE:-${TZ:-Asia/Shanghai}}"' in source
    assert 'export TZ="$local_timezone"' in source
    assert 'redis://127.0.0.1:${local_redis_port}/0' in source
    assert (
        'replace_local_service_address "$AI_INTERIOR_REDIS_URL" '
        '"$local_redis_port" "redis:6379"'
    ) in source
    assert "--no-model-derivation" in source
    assert "AI_INTERIOR_LOCAL_MODEL_DERIVATION_ENABLED" in source
    assert "configure_model_derivation_environment" in source
    assert "--profile model-derivation" in source
    assert "up -d --build --wait --wait-timeout 180 model-derivation-worker" in source
    assert "logs -f model-derivation-worker" in source
    assert "--pool=solo" in source
    assert "--concurrency=1" in source

    migration_call = source.index('log "执行数据库迁移"')
    worker_call = source.index("\nstart_model_derivation_worker\n", migration_call)
    assert worker_call > migration_call


def test_local_environment_example_documents_the_shared_timezone() -> None:
    source = ENV_EXAMPLE.read_text(encoding="utf-8")

    assert "AI_INTERIOR_LOCAL_TIMEZONE=Asia/Shanghai" in source


def test_worker_image_build_runs_the_multi_category_sample_acceptance() -> None:
    dockerfile = (ROOT / "infra/model-derivation/Dockerfile").read_text(encoding="utf-8")

    assert "generate_sample_library.py" in dockerfile
    assert "run_sample_acceptance.py" in dockerfile
    assert "sample-acceptance-report.json" in dockerfile
    assert dockerfile.index("generate_sample_library.py") < dockerfile.index(
        "run_sample_acceptance.py"
    )

    catalog = (ROOT / "infra/model-derivation/sample_catalog.py").read_text(encoding="utf-8")
    for name in (
        "sofa-fbx",
        "chair-fbx-zip",
        "table-obj",
        "bed-obj-zip",
        "wardrobe-fbx",
        "lighting-obj",
        "coffee-table-heavy-fbx",
        "table-rooted-fbx",
        "bed-obj-zip-windows-path",
        "animated-chair-fbx",
        "multi-model-zip",
    ):
        assert f'name="{name}"' in catalog
    assert 'expect_error="DERIVATION_STATIC_MESH_REQUIRED"' in catalog
    assert 'expect_error="SOURCE_ARCHIVE_MODEL_COUNT_INVALID"' in catalog

    acceptance = (ROOT / "infra/model-derivation/run_sample_acceptance.py").read_text(
        encoding="utf-8"
    )
    assert "validate_converter_artifacts" in acceptance
    assert "deterministic" in acceptance
    assert "residue_free" in acceptance
