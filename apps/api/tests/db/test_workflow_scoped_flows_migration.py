from importlib import import_module

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from tests.db.test_workflow_approval_m0_migration import _IAM_DDL, _SEED, _alembic_config

_INSERT_DEFINITION = (
    "INSERT INTO workflow_definitions (id, tenant_id, biz_type, name, enabled, version, "
    "scope_type, scope_id, deleted_at) VALUES (:id, 'tenant-1', 'material_product_listing', "
    "'产品上架审批', 1, 1, :scope_type, :scope_id, NULL)"
)

_LEGACY_INSERT = (
    "INSERT INTO workflow_definitions (id, tenant_id, biz_type, name, enabled, version) "
    "VALUES ('{id}', 'tenant-1', 'material_product_listing', '产品上架审批', 1, 1)"
)


def _insert(connection, definition_id: str, scope_type=None, scope_id=None) -> None:
    connection.execute(
        text(_INSERT_DEFINITION),
        {"id": definition_id, "scope_type": scope_type, "scope_id": scope_id},
    )


def test_scoped_flows_migration_splits_unique_index_and_downgrades(tmp_path, monkeypatch):
    migration = import_module("app.db.migrations.versions.261205_workflow_scoped_flows")
    assert migration.down_revision == "261202_workflow_approval_m0"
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
    command.stamp(config, "261121_quantity_comp_strategy")
    command.upgrade(config, "261202_workflow_approval_m0")
    with engine.begin() as connection:
        connection.execute(text(_LEGACY_INSERT.format(id="def-default")))

    command.upgrade(config, migration.revision)

    inspector = inspect(engine)
    assert {"workflow_definition_node_approvers", "workflow_task_assignees"} <= set(
        inspector.get_table_names()
    )
    assert "detail_json" in {column["name"] for column in inspector.get_columns("workflow_actions")}
    with engine.begin() as connection:
        # 存量定义成为默认流程
        assert (
            connection.execute(
                text("SELECT scope_id FROM workflow_definitions WHERE id = 'def-default'")
            ).scalar()
            is None
        )
        _insert(connection, "def-a", "brand_party", "party-a")
        _insert(connection, "def-b", "brand_party", "party-b")
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert(connection, "def-default-2")
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert(connection, "def-a-2", "brand_party", "party-a")
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert(connection, "def-half", "brand_party", None)

    command.downgrade(config, migration.down_revision)

    inspector = inspect(engine)
    assert "workflow_task_assignees" not in inspector.get_table_names()
    assert "scope_id" not in {
        column["name"] for column in inspector.get_columns("workflow_definitions")
    }
    with engine.begin() as connection:
        live = (
            connection.execute(text("SELECT id FROM workflow_definitions WHERE deleted_at IS NULL"))
            .scalars()
            .all()
        )
        assert live == ["def-default"]
    # 恢复后的唯一索引仍只约束未删除记录
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(_LEGACY_INSERT.format(id="dup")))
    engine.dispose()
    get_settings.cache_clear()
