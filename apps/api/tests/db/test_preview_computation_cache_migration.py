"""缓存表增量迁移可往返，缓存不携带业务外键或签名 URL。"""

from datetime import UTC, datetime
from importlib import import_module

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.domains.scene_compiler.models import PreviewComputationCache


def test_preview_cache_migration_roundtrip(monkeypatch):
    migration = import_module("app.db.migrations.versions.260910_preview_compute_cache")
    assert len(migration.revision) <= 32
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        migration.upgrade()
        columns = sa.inspect(connection).get_columns("preview_computation_cache")
        assert {c["name"] for c in columns} == set(PreviewComputationCache.__table__.columns.keys())
        connection.execute(PreviewComputationCache.__table__.insert().values(
            id="f" * 64, tenant_id="tenant", user_id="user", kind="room-layout",
            payload={"items": []}, created_at=datetime.now(UTC),
        ))
        assert connection.scalar(sa.select(sa.func.count()).select_from(
            PreviewComputationCache.__table__,
        )) == 1
        migration.downgrade()
        assert "preview_computation_cache" not in sa.inspect(connection).get_table_names()
        migration.upgrade()
        assert connection.scalar(sa.select(sa.func.count()).select_from(
            PreviewComputationCache.__table__,
        )) == 0
