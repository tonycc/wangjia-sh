"""云端方案文档表：261007 建表、261012 删表（取消云端同步）往返一致。"""

from importlib import import_module

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.db.base import Base


def test_plan_documents_table_is_dropped_and_restorable(monkeypatch):
    create = import_module("app.db.migrations.versions.261007_plan_documents")
    drop = import_module("app.db.migrations.versions.261012_drop_plan_documents")
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        Base.metadata.create_all(connection)
        ops = Operations(MigrationContext.configure(connection))
        monkeypatch.setattr(create, "op", ops)
        monkeypatch.setattr(drop, "op", ops)
        create.upgrade()
        assert "plan_documents" in sa.inspect(connection).get_table_names()
        drop.upgrade()
        assert "plan_documents" not in sa.inspect(connection).get_table_names()
        drop.downgrade()
        assert "plan_documents" in sa.inspect(connection).get_table_names()


def test_orm_no_longer_maps_plan_documents():
    assert "plan_documents" not in Base.metadata.tables
