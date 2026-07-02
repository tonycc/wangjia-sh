from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
COMPOSE = ROOT / "infra/production/docker-compose.yml"


def test_production_compose_requires_immutable_images_and_migration_gate() -> None:
    source = COMPOSE.read_text(encoding="utf-8")
    assert "${API_IMAGE:?" in source
    assert "${ADMIN_WEB_IMAGE:?" in source
    assert "entrypoint: []" in source
    assert 'command: ["uv", "run", "alembic", "upgrade", "head"]' in source
    assert source.count("condition: service_completed_successfully") >= 3
    assert ":latest" not in source


def test_api_entrypoint_does_not_run_migrations() -> None:
    source = (ROOT / "apps/api/entrypoint.sh").read_text(encoding="utf-8")
    assert "alembic" not in source
    assert 'exec "$@"' in source
