from importlib import import_module
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings


def test_product_valid_until_upgrade_preserves_existing_products_and_downgrades(
    tmp_path, monkeypatch
):
    migration = import_module("app.db.migrations.versions.261120_product_valid_until")
    assert migration.down_revision == "261119_granular_tenant_modules"
    assert len(migration.revision) <= 32
    database_url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("AI_INTERIOR_DATABASE_URL", database_url)
    get_settings.cache_clear()
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE materials_products ("
                "id VARCHAR(36) PRIMARY KEY, "
                "tenant_id VARCHAR(36) NOT NULL)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO materials_products (id, tenant_id) "
                "VALUES ('existing-product', 'tenant-1')"
            )
        )
    api_root = Path(__file__).resolve().parents[2]
    config = Config()
    config.set_main_option("script_location", str(api_root / "app/db/migrations"))
    command.stamp(config, migration.down_revision)

    command.upgrade(config, migration.revision)

    columns = {
        column["name"]: column for column in inspect(engine).get_columns("materials_products")
    }
    assert columns["valid_until"]["nullable"] is True
    index_names = {idx["name"] for idx in inspect(engine).get_indexes("materials_products")}
    assert "ix_products_tenant_valid_until" in index_names
    with engine.begin() as connection:
        assert (
            connection.execute(
                text("SELECT valid_until FROM materials_products WHERE id='existing-product'")
            ).scalar_one()
            is None
        )
        connection.execute(
            text("UPDATE materials_products SET valid_until=:valid_until"),
            {"valid_until": "2027-12-31"},
        )
    command.downgrade(config, migration.down_revision)

    assert "valid_until" not in {
        column["name"] for column in inspect(engine).get_columns("materials_products")
    }
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id FROM materials_products")).scalar_one() == (
            "existing-product"
        )
    engine.dispose()
