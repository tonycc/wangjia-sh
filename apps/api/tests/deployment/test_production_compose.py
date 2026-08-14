from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
COMPOSE = ROOT / "infra/production/docker-compose.yml"


def test_production_compose_requires_immutable_images_and_migration_gate() -> None:
    source = COMPOSE.read_text(encoding="utf-8")
    assert "${API_IMAGE:?" in source
    assert "${ADMIN_WEB_IMAGE:?" in source
    assert "${MODEL_DERIVATION_IMAGE:?" in source
    assert "entrypoint: []" in source
    assert 'command: ["uv", "run", "alembic", "upgrade", "head"]' in source
    assert "minio-init:" in source
    assert "mc mb --ignore-existing" in source
    assert source.count("condition: service_completed_successfully") >= 5
    assert "http://127.0.0.1/admin/" in source
    assert ":latest" not in source
    assert "model-derivation-worker:" in source
    assert "--queues=model-derivation" in source
    assert "--concurrency=1" in source
    assert "mem_limit:" in source
    assert "pids_limit:" in source
    assert "no-new-privileges:true" in source
    assert "AI_INTERIOR_DESIGN_MODEL_STORAGE_ADDRESSING_STYLE" in source


def test_api_entrypoint_does_not_run_migrations() -> None:
    source = (ROOT / "apps/api/entrypoint.sh").read_text(encoding="utf-8")
    assert "alembic" not in source
    assert 'exec "$@"' in source


def test_production_images_and_release_config_exclude_retired_renderers() -> None:
    paths = [
        ROOT / "apps/api/Dockerfile",
        ROOT / "apps/admin-web/Dockerfile",
        ROOT / "apps/api/pyproject.toml",
    ]
    retired_tokens = (
        "liblib",
        "render_refiner_model_name",
        "control_image_bytes",
        "openai_images",
        "ai_enhanced",
        "blender",
        "bpy",
        "pyrender",
        "pbr_pipeline",
        "render_shadow",
        "shadow_pipeline",
    )

    for path in paths:
        source = path.read_text(encoding="utf-8").lower()
        for token in retired_tokens:
            assert token not in source, f"{path.relative_to(ROOT)} contains {token}"


def test_blender_is_isolated_to_offline_model_derivation_image() -> None:
    dockerfile = (ROOT / "infra/model-derivation/Dockerfile").read_text(encoding="utf-8")
    compose = COMPOSE.read_text(encoding="utf-8")

    assert "BLENDER_VERSION=4.5.12" in dockerfile
    assert "BLENDER_SHA256=" in dockerfile
    assert 'test "$TARGETARCH" = "amd64"' in dockerfile
    assert "generate_smoke_fbx.py" in dockerfile
    assert "verify_smoke.py" in dockerfile
    assert "model-derivation-worker:" in compose
    assert "MODEL_DERIVATION_IMAGE" in compose


def test_nginx_proxies_admin_api_readiness_and_cached_storage() -> None:
    source = (ROOT / "infra/production/nginx/default.conf").read_text(encoding="utf-8")
    assert "location /admin/" in source
    assert "location /api/" in source
    assert "location /storage/" in source
    assert "proxy_cache storage_cache" in source
    assert "location /readyz" in source
    assert "127.0.0.1:9000" not in source
