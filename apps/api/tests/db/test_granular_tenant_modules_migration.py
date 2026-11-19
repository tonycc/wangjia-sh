from importlib import import_module
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.core.config import get_settings


def test_granular_tenant_modules_migration_splits_supply_and_downgrades(
    tmp_path, monkeypatch
):
    migration = import_module("app.db.migrations.versions.261119_granular_tenant_modules")
    assert migration.down_revision == "261118_product_model"
    assert len(migration.revision) <= 32
    database_url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("AI_INTERIOR_DATABASE_URL", database_url)
    get_settings.cache_clear()
    engine = create_engine(database_url)

    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE tenants ("
                "id VARCHAR(36) PRIMARY KEY, code VARCHAR(64), name VARCHAR(128), "
                "deleted_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE tenant_module_access ("
                "id VARCHAR(36) PRIMARY KEY, tenant_id VARCHAR(36) NOT NULL, "
                "module_code VARCHAR(32) NOT NULL, enabled BOOLEAN NOT NULL, "
                "enabled_at DATETIME, disabled_at DATETIME, "
                "created_at DATETIME, updated_at DATETIME, version INTEGER)"
            )
        )
        conn.execute(
            text("INSERT INTO tenants (id, code, name, deleted_at) VALUES ('t1', 't1', 'T1', NULL)")
        )
        conn.execute(
            text("INSERT INTO tenants (id, code, name, deleted_at) VALUES ('t2', 't2', 'T2', NULL)")
        )
        conn.execute(
            text(
                "INSERT INTO tenant_module_access "
                "(id, tenant_id, module_code, enabled, version) "
                "VALUES ('m1', 't1', 'supply', 1, 1), ('m2', 't1', 'render', 1, 1), "
                "('m3', 't2', 'supply', 0, 1)"
            )
        )

    api_root = Path(__file__).resolve().parents[2]
    config = Config()
    config.set_main_option("script_location", str(api_root / "app/db/migrations"))
    command.stamp(config, migration.down_revision)

    command.upgrade(config, migration.revision)

    with engine.connect() as conn:
        t1_rows = dict(
            conn.execute(
                text("SELECT module_code, enabled FROM tenant_module_access WHERE tenant_id='t1'")
            ).all()
        )
        t2_rows = dict(
            conn.execute(
                text("SELECT module_code, enabled FROM tenant_module_access WHERE tenant_id='t2'")
            ).all()
        )
    assert "supply" not in t1_rows
    assert t1_rows == {
        "render": 1,
        "project": 1,
        "supplier": 1,
        "material": 1,
        "support": 1,
    }
    assert t2_rows == {
        "project": 0,
        "supplier": 0,
        "material": 0,
        "support": 1,
    }

    command.downgrade(config, migration.down_revision)

    with engine.connect() as conn:
        t1_after = dict(
            conn.execute(
                text("SELECT module_code, enabled FROM tenant_module_access WHERE tenant_id='t1'")
            ).all()
        )
        t2_after = dict(
            conn.execute(
                text("SELECT module_code, enabled FROM tenant_module_access WHERE tenant_id='t2'")
            ).all()
        )
    assert t1_after == {"render": 1, "supply": 1}
    assert t2_after == {"supply": 0}
    engine.dispose()
