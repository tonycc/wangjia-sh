"""新增类别的冻结增量、别名冲突和无部分写入。"""

from datetime import UTC, datetime
from importlib import import_module

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from tests.db.test_semantic_category_registry_migration import _create_previous_schema


@pytest.mark.parametrize("conflict", [None, "rug", "kitchen_wall_cabinet"])
def test_incremental_catalog_and_conflicts(monkeypatch, conflict):
    migration = import_module("app.db.migrations.versions.260909_wall_cabinet_rug")
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        table = _create_previous_schema(connection)
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        if conflict:
            connection.execute(
                table.insert().values(
                    id="custom",
                    tenant_id="tenant-test",
                    code="custom",
                    label="自定义",
                    aliases_json=[conflict],
                    enabled=True,
                    version=1,
                    sort_order=1,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )
            with pytest.raises(RuntimeError, match="冲突"):
                migration.upgrade()
            assert connection.scalar(sa.select(sa.func.count()).select_from(table)) == 1
        else:
            migration.upgrade()
            migration.upgrade()
            migration.downgrade()  # 引用保护：回退不删已产生类别
            rows = connection.execute(sa.select(table)).mappings().all()
            assert {r["code"] for r in rows} == {"rug", "kitchen_wall_cabinet"}
            assert all(len(r["id"]) <= 36 for r in rows)
