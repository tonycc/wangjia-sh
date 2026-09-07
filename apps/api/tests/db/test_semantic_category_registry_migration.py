from __future__ import annotations

from datetime import UTC, datetime
from importlib import import_module

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.domains.design_assets.category_registry import registry_codes


def _create_previous_schema(connection: sa.Connection) -> sa.Table:
    metadata = sa.MetaData()
    categories = sa.Table(
        "design_asset_semantic_categories",
        metadata,
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(36)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(36)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("layout_category", sa.String(64)),
        sa.Column("aliases_json", sa.JSON()),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
    )
    metadata.create_all(connection)
    return categories


def _insert_snapshot(connection: sa.Connection, categories: sa.Table) -> None:
    now = datetime.now(UTC)
    rows = (
        ("sofa", "沙发", "sofa", []),
        ("chair", "椅子", "chair", []),
        ("coffee_table", "茶几", "coffee_table", []),
        ("table", "桌类（通用）", "table", []),
        ("tv_stand", "电视柜", "tv_stand", []),
        ("bed", "床", "bed", []),
        ("nightstand", "床头柜", "nightstand", []),
        ("wardrobe", "衣柜", "wardrobe", ["closet"]),
        ("dining", "餐桌椅", "dining", []),
        ("sideboard", "餐边柜", "sideboard", []),
        ("vanity", "浴室柜", "vanity", []),
        ("lighting", "灯具", "lighting", ["lamp"]),
        ("toilet", "马桶", "toilet", ["bathroom"]),
    )
    connection.execute(
        categories.insert(),
        [
            {
                "tenant_id": "*",
                "id": f"semantic-category-{code}",
                "created_at": now,
                "updated_at": now,
                "version": 1,
                "code": code,
                "label": label,
                "layout_category": layout,
                "aliases_json": aliases,
                "enabled": True,
                "sort_order": (index + 1) * 10,
            }
            for index, (code, label, layout, aliases) in enumerate(rows)
        ],
    )


def _run_migration(connection, monkeypatch):
    migration = import_module("app.db.migrations.versions.260907_semantic_category_registry")
    monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
    migration.upgrade()
    return migration


def test_registry_migration_expands_and_repairs_global_snapshot(monkeypatch) -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        categories = _create_previous_schema(connection)
        _insert_snapshot(connection, categories)

        _run_migration(connection, monkeypatch)

        rows = connection.execute(
            sa.select(categories.c.code, categories.c.label, categories.c.layout_category)
            .where(categories.c.tenant_id == "*")
            .order_by(categories.c.sort_order)
        ).all()
        assert [row.code for row in rows] == list(registry_codes())
        assert len(rows) == 40
        assert next(row.label for row in rows if row.code == "dining") == "餐桌椅（历史）"
        assert (
            connection.scalar(
                sa.select(sa.func.count())
                .select_from(categories)
                .where(categories.c.tenant_id != "*")
            )
            == 0
        )


def test_registry_revision_fits_alembic_version_column() -> None:
    migration = import_module("app.db.migrations.versions.260907_semantic_category_registry")

    assert len(migration.revision) <= 32


def test_registry_migration_rejects_tenant_alias_before_writing(monkeypatch) -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        categories = _create_previous_schema(connection)
        _insert_snapshot(connection, categories)
        now = datetime.now(UTC)
        connection.execute(
            categories.insert(),
            {
                "tenant_id": "tenant-a",
                "id": "custom-1",
                "created_at": now,
                "updated_at": now,
                "version": 1,
                "code": "custom-shelf",
                "label": "自定义柜",
                "layout_category": None,
                "aliases_json": ["bookshelf"],
                "enabled": True,
                "sort_order": 1000,
            },
        )

        migration = import_module("app.db.migrations.versions.260907_semantic_category_registry")
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        with pytest.raises(RuntimeError, match="migration aborted before writes"):
            migration.upgrade()

        assert (
            connection.scalar(
                sa.select(sa.func.count())
                .select_from(categories)
                .where(categories.c.code == "bookshelf")
            )
            == 0
        )
