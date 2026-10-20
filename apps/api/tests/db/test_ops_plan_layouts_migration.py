from importlib import import_module
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings


def test_ops_plan_layouts_migration_creates_content_key_and_drops_cleanly(
    tmp_path, monkeypatch
):
    migration = import_module("app.db.migrations.versions.261020_ops_plan_layouts")
    assert migration.down_revision == "261019_product_primary_image"
    assert len(migration.revision) <= 32
    database_url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("AI_INTERIOR_DATABASE_URL", database_url)
    get_settings.cache_clear()
    engine = create_engine(database_url)
    api_root = Path(__file__).resolve().parents[2]
    config = Config()
    config.set_main_option("script_location", str(api_root / "app/db/migrations"))
    command.stamp(config, migration.down_revision)

    command.upgrade(config, migration.revision)

    columns = {
        column["name"]: column for column in inspect(engine).get_columns("ops_plan_layouts")
    }
    assert columns["kujiale_plan_id"]["type"].length == 128
    assert columns["structure_content_hash"]["type"].length == 16
    assert columns["payload"]["nullable"] is False
    assert columns["updated_by"]["nullable"] is True
    unique_names = {
        item["name"] for item in inspect(engine).get_unique_constraints("ops_plan_layouts")
    }
    assert "uq_ops_plan_layouts_plan_structure" in unique_names
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO ops_plan_layouts ("
                "id, kujiale_plan_id, structure_content_hash, payload, version, "
                "created_at, updated_at"
                ") VALUES ("
                "'row-1', 'plan-1', '0123456789abcdef', '{}', 1, "
                "'2026-10-20T00:00:00', '2026-10-20T00:00:00'"
                ")"
            )
        )
    command.downgrade(config, migration.down_revision)

    assert not inspect(engine).has_table("ops_plan_layouts")
    engine.dispose()
