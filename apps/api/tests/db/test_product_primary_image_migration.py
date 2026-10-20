from importlib import import_module
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings


def test_product_primary_image_upgrade_preserves_existing_products_and_downgrades(
    tmp_path, monkeypatch
):
    migration = import_module("app.db.migrations.versions.261019_product_primary_image")
    assert migration.down_revision == "261019_identity_phone_login"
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
    assert columns["primary_image_key"]["nullable"] is True
    assert columns["primary_image_key"]["type"].length == 512
    with engine.begin() as connection:
        assert connection.execute(
            text("SELECT primary_image_key FROM materials_products WHERE id='existing-product'")
        ).scalar_one() is None
        connection.execute(
            text("UPDATE materials_products SET primary_image_key=:key"),
            {"key": "material-products/t/p/image.png"},
        )
    command.downgrade(config, migration.down_revision)

    assert "primary_image_key" not in {
        column["name"] for column in inspect(engine).get_columns("materials_products")
    }
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id FROM materials_products")).scalar_one() == (
            "existing-product"
        )
    engine.dispose()
