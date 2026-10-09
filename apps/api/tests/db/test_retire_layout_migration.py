"""验证删表前拦截私有快照，及升级/降级的结构和原始快照保留。"""

from importlib import import_module

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.orm import Session

from app.db.schema_guard import require_current_structure_schema

TABLES = {
    "furniture_layout_overrides", "compiled_scene_artifacts",
    "preview_computation_cache", "render_binding_preparation_snapshots",
}


def prepare(connection, monkeypatch):
    metadata = sa.MetaData()
    for name in ["users", "floor_plan_snapshots", "scene_spec_snapshots"]:
        sa.Table(name, metadata, sa.Column("id", sa.String(36), primary_key=True))
    sa.Table(
        "structure_snapshots", metadata, sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("rooms", sa.JSON(), nullable=False),
    )
    metadata.create_all(connection)
    migration = import_module("app.db.migrations.versions.261008_retire_layout")
    monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
    migration.downgrade()
    return migration


@pytest.mark.parametrize("marker", [
    {"created_by_user_id": "private-owner"},
    {"source_structure_snapshot_id": "source"},
    {"edit_revision": 1},
    {"edit_request_id": "request"},
    {"edit_operations": []},
])
def test_private_snapshot_blocks_before_any_destructive_operation(monkeypatch, marker):
    with sa.create_engine("sqlite://").begin() as conn:
        migration = prepare(conn, monkeypatch)
        table = sa.Table("structure_snapshots", sa.MetaData(), autoload_with=conn)
        conn.execute(table.insert().values(id="private", rooms=[{"id": "room"}], **marker))
        with pytest.raises(RuntimeError, match="M3 迁移停止"):
            migration.upgrade()
        assert TABLES <= set(sa.inspect(conn).get_table_names())
        assert "created_by_user_id" in {c["name"] for c in sa.inspect(conn).get_columns(table.name)}
        assert conn.scalar(sa.select(sa.func.count()).select_from(table)) == 1
        with pytest.raises(RuntimeError, match="拒绝启动"):
            require_current_structure_schema(Session(bind=conn))


def test_upgrade_preserves_public_structure_and_roundtrips_schema(monkeypatch):
    with sa.create_engine("sqlite://").begin() as conn:
        migration = prepare(conn, monkeypatch)
        table = sa.Table("structure_snapshots", sa.MetaData(), autoload_with=conn)
        original_columns = {name: {c["name"] for c in sa.inspect(conn).get_columns(name)}
                            for name in TABLES | {"structure_snapshots"}}
        conn.execute(table.insert().values(id="public", rooms=[{"id": "room"}]))
        # JSON null 也表示没有操作记录，不得误当作私有记录。
        conn.execute(table.insert().values(id="json-null", rooms=[], edit_operations=None))
        migration.upgrade()
        assert not TABLES & set(sa.inspect(conn).get_table_names())
        current = sa.Table("structure_snapshots", sa.MetaData(), autoload_with=conn)
        assert conn.scalar(sa.select(current.c.rooms).where(current.c.id == "public")) == [
            {"id": "room"}
        ]
        require_current_structure_schema(Session(bind=conn))
        migration.downgrade()
        for name, columns in original_columns.items():
            assert {c["name"] for c in sa.inspect(conn).get_columns(name)} == columns
        for name in TABLES:
            assert conn.scalar(sa.select(sa.func.count()).select_from(
                sa.Table(name, sa.MetaData(), autoload_with=conn)
            )) == 0


def test_application_refuses_old_schema_before_seeding(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    import app.main as main

    events = []
    db = SimpleNamespace(close=lambda: events.append("closed"))
    monkeypatch.setattr(main, "SessionLocal", lambda: db)

    def refuse(session):
        assert session is db
        events.append("schema_guard")
        raise RuntimeError("M3 数据库迁移尚未完成，拒绝启动")

    monkeypatch.setattr(main, "require_current_structure_schema", refuse)
    monkeypatch.setattr(main, "seed_identity", lambda *a, **k: events.append("seed"))

    async def start():
        async with main.lifespan(main.app):
            events.append("ready")

    with pytest.raises(RuntimeError, match="拒绝启动"):
        asyncio.run(start())
    assert events == ["schema_guard", "closed"]
