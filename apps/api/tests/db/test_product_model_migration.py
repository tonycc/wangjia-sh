from importlib import import_module
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings


def test_product_model_upgrade_preserves_existing_products_and_downgrades(
    tmp_path, monkeypatch
):
    migration = import_module("app.db.migrations.versions.261118_product_model")
    assert migration.down_revision == "261117_project_design_supplier"
    assert len(migration.revision) <= 32
    database_url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("AI_INTERIOR_DATABASE_URL", database_url)
    get_settings.cache_clear()
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE materials_products (id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(text("INSERT INTO materials_products (id) VALUES ('existing-product')"))
    api_root = Path(__file__).resolve().parents[2]
    config = Config()
    config.set_main_option("script_location", str(api_root / "app/db/migrations"))
    command.stamp(config, migration.down_revision)

    command.upgrade(config, migration.revision)

    columns = {
        column["name"]: column for column in inspect(engine).get_columns("materials_products")
    }
    assert columns["model"]["nullable"] is True
    assert columns["model"]["type"].length == 128
    with engine.begin() as connection:
        assert connection.execute(
            text("SELECT model FROM materials_products WHERE id='existing-product'")
        ).scalar_one() is None
        connection.execute(
            text("UPDATE materials_products SET model=:model"),
            {"model": "CDT18205AS-M"},
        )
    command.downgrade(config, migration.down_revision)

    assert "model" not in {
        column["name"] for column in inspect(engine).get_columns("materials_products")
    }
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id FROM materials_products")).scalar_one() == (
            "existing-product"
        )
    engine.dispose()
