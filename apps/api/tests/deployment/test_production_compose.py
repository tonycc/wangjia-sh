from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
COMPOSE = ROOT / "infra/production/docker-compose.yml"


def test_production_compose_requires_immutable_images_and_migration_gate() -> None:
    source = COMPOSE.read_text(encoding="utf-8")
    assert "${API_IMAGE:?" in source
    assert "${ADMIN_WEB_IMAGE:?" in source
    assert "entrypoint: []" in source
    assert 'command: ["uv", "run", "alembic", "upgrade", "head"]' in source
    assert "minio-init:" in source
    assert "mc mb --ignore-existing" in source
    assert source.count("condition: service_completed_successfully") >= 5
    assert "http://127.0.0.1/admin/" in source
    assert ":latest" not in source


def test_api_entrypoint_does_not_run_migrations() -> None:
    source = (ROOT / "apps/api/entrypoint.sh").read_text(encoding="utf-8")
    assert "alembic" not in source
    assert 'exec "$@"' in source


def test_nginx_proxies_admin_api_readiness_and_cached_storage() -> None:
    source = (ROOT / "infra/production/nginx/default.conf").read_text(encoding="utf-8")
    assert "location /admin/" in source
    assert "location /api/" in source
    assert "location /storage/" in source
    assert "proxy_cache storage_cache" in source
    assert "location /readyz" in source
    assert "127.0.0.1:9000" not in source
