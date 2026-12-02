from importlib import import_module
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings

_IAM_DDL = (
    "CREATE TABLE identity_users (id VARCHAR(36) PRIMARY KEY)",
    "CREATE TABLE brand_parties (id VARCHAR(36) PRIMARY KEY)",
    "CREATE TABLE permissions (id VARCHAR(36) PRIMARY KEY, code VARCHAR(64), scope VARCHAR(16), "
    "description TEXT, category VARCHAR(32), category_name VARCHAR(64), category_order INTEGER, "
    "created_at DATETIME, updated_at DATETIME, created_by VARCHAR(36), updated_by VARCHAR(36), "
    "deleted_at DATETIME, version INTEGER)",
    "CREATE TABLE roles (id VARCHAR(36) PRIMARY KEY, tenant_id VARCHAR(36), code VARCHAR(64), "
    "deleted_at DATETIME)",
    "CREATE TABLE role_permissions (id VARCHAR(36) PRIMARY KEY, role_id VARCHAR(36), "
    "permission_id VARCHAR(36), created_at DATETIME, updated_at DATETIME, "
    "created_by VARCHAR(36), updated_by VARCHAR(36), deleted_at DATETIME, version INTEGER)",
    "CREATE TABLE tenant_system_role_overrides (id VARCHAR(36) PRIMARY KEY, "
    "tenant_id VARCHAR(36), role_id VARCHAR(36), deleted_at DATETIME)",
    "CREATE TABLE tenant_system_role_override_permissions (id VARCHAR(36) PRIMARY KEY, "
    "override_id VARCHAR(36), permission_id VARCHAR(36), created_at DATETIME, "
    "updated_at DATETIME, created_by VARCHAR(36), updated_by VARCHAR(36), deleted_at DATETIME, "
    "version INTEGER)",
    "CREATE TABLE tenant_memberships (id VARCHAR(36) PRIMARY KEY, permission_version INTEGER)",
    "CREATE TABLE tenant_membership_roles (id VARCHAR(36) PRIMARY KEY, "
    "membership_id VARCHAR(36), role_id VARCHAR(36), deleted_at DATETIME)",
)

_SEED = (
    "INSERT INTO roles VALUES ('ops', NULL, 'project-ops', NULL)",
    "INSERT INTO roles VALUES ('admin', NULL, 'tenant-admin', NULL)",
    "INSERT INTO tenant_system_role_overrides VALUES ('ovr-1', 'tenant-1', 'ops', NULL)",
    "INSERT INTO tenant_memberships VALUES ('m-ops', 1)",
    "INSERT INTO tenant_memberships VALUES ('m-other', 1)",
    "INSERT INTO tenant_membership_roles VALUES ('mr-1', 'm-ops', 'ops', NULL)",
    "INSERT INTO materials_products VALUES ('p-active', 'tenant-1', 'active', NULL)",
    "INSERT INTO materials_products VALUES ('p-off', 'tenant-1', 'discontinued', NULL)",
    "INSERT INTO materials_products VALUES "
    "('p-deleted', 'tenant-1', 'active', '2026-01-01 00:00:00')",
)


def _alembic_config() -> Config:
    api_root = Path(__file__).resolve().parents[2]
    config = Config()
    config.set_main_option("script_location", str(api_root / "app/db/migrations"))
    return config


def test_workflow_m0_backfills_products_grants_permissions_and_downgrades(
    tmp_path, monkeypatch
):
    migration = import_module("app.db.migrations.versions.261202_workflow_approval_m0")
    assert migration.down_revision == "261121_quantity_comp_strategy"
    assert len(migration.revision) <= 32
    database_url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("AI_INTERIOR_DATABASE_URL", database_url)
    get_settings.cache_clear()
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE materials_products (id VARCHAR(36) PRIMARY KEY, "
                "tenant_id VARCHAR(36) NOT NULL, status VARCHAR(16), deleted_at DATETIME)"
            )
        )
        for statement in (*_IAM_DDL, *_SEED):
            connection.execute(text(statement))
    config = _alembic_config()
    command.stamp(config, migration.down_revision)

    command.upgrade(config, migration.revision)

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {
        "workflow_definitions",
        "workflow_definition_nodes",
        "workflow_instances",
        "workflow_instance_items",
        "workflow_tasks",
        "workflow_actions",
        "materials_import_batches",
        "materials_approval_batches",
    } <= tables
    index_names = {index["name"] for index in inspector.get_indexes("materials_products")}
    assert {"ix_products_tenant_approval", "ix_products_tenant_import_batch"} <= index_names
    with engine.begin() as connection:
        statuses = dict(
            connection.execute(text("SELECT id, approval_status FROM materials_products")).all()
        )
        # 存量产品（含已下架、已软删）统一视为已审，已下架产品仍可恢复上架
        assert statuses == {
            "p-active": "approved",
            "p-off": "approved",
            "p-deleted": "approved",
        }
        grants = set(
            connection.execute(
                text(
                    "SELECT p.code, rp.role_id FROM role_permissions rp "
                    "JOIN permissions p ON p.id = rp.permission_id"
                )
            ).all()
        )
        assert grants == {
            ("material:product:review", "ops"),
            ("workflow:config:manage", "admin"),
        }
        override_codes = connection.execute(
            text(
                "SELECT p.code FROM tenant_system_role_override_permissions op "
                "JOIN permissions p ON p.id = op.permission_id WHERE op.override_id = 'ovr-1'"
            )
        ).scalars().all()
        assert override_codes == ["material:product:review"]
        versions = dict(
            connection.execute(text("SELECT id, permission_version FROM tenant_memberships")).all()
        )
        assert versions == {"m-ops": 2, "m-other": 1}

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO materials_products (id, tenant_id, status) "
                "VALUES ('p-new', 'tenant-1', 'active')"
            )
        )

    command.downgrade(config, migration.down_revision)

    inspector = inspect(engine)
    assert "workflow_instances" not in inspector.get_table_names()
    assert "approval_status" not in {
        column["name"] for column in inspector.get_columns("materials_products")
    }
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM materials_products")).scalar() == 3
        assert connection.execute(text("SELECT count(*) FROM permissions")).scalar() == 0
        assert (
            connection.execute(
                text("SELECT count(*) FROM tenant_system_role_override_permissions")
            ).scalar()
            == 0
        )
    engine.dispose()
    get_settings.cache_clear()
