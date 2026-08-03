from importlib import import_module

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def _create_legacy_schema(connection: sa.Connection) -> None:
    metadata = sa.MetaData()
    sa.Table(
        "users",
        metadata,
        sa.Column("id", sa.String(36), primary_key=True),
    )
    sa.Table(
        "floor_plan_snapshots",
        metadata,
        sa.Column("id", sa.String(36), primary_key=True),
    )
    snapshots = sa.Table(
        "structure_snapshots",
        metadata,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "floor_plan_snapshot_id",
            sa.String(36),
            sa.ForeignKey("floor_plan_snapshots.id"),
            nullable=False,
        ),
        sa.Column("rooms", sa.JSON(), nullable=False),
        sa.Column("walls", sa.JSON(), nullable=False),
        sa.Column("openings", sa.JSON(), nullable=False),
        sa.Column("element_mesh_summary", sa.JSON(), nullable=False),
    )
    metadata.create_all(connection)
    connection.execute(
        metadata.tables["floor_plan_snapshots"].insert(),
        {"id": "floorplan-original"},
    )
    connection.execute(
        snapshots.insert(),
        {
            "id": "structure-original",
            "floor_plan_snapshot_id": "floorplan-original",
            "rooms": [{"id": "room-original"}],
            "walls": [{"id": "wall-original"}],
            "openings": [{"id": "opening-original"}],
            "element_mesh_summary": [{"id": "element-original"}],
        },
    )


def test_wall_lineage_migration_preserves_historical_structure_json(monkeypatch) -> None:
    migration = import_module(
        "app.db.migrations.versions.260803_floorplan_wall_lineage"
    )
    engine = sa.create_engine("sqlite:///:memory:")

    with engine.begin() as connection:
        _create_legacy_schema(connection)
        operations = Operations(MigrationContext.configure(connection))
        monkeypatch.setattr(migration, "op", operations)

        migration.upgrade()

        inspector = sa.inspect(connection)
        columns = {
            column["name"]: column
            for column in inspector.get_columns("structure_snapshots")
        }
        assert {
            "source_structure_snapshot_id",
            "created_by_user_id",
            "edit_revision",
            "edit_request_id",
            "edit_operations",
        }.issubset(columns)
        assert columns["edit_revision"]["nullable"] is False

        snapshots = sa.Table(
            "structure_snapshots",
            sa.MetaData(),
            autoload_with=connection,
        )
        original = connection.execute(
            sa.select(snapshots).where(snapshots.c.id == "structure-original")
        ).mappings().one()
        assert original["source_structure_snapshot_id"] is None
        assert original["created_by_user_id"] is None
        assert original["edit_revision"] == 0
        assert original["edit_request_id"] is None
        assert original["edit_operations"] is None
        assert original["rooms"] == [{"id": "room-original"}]
        assert original["walls"] == [{"id": "wall-original"}]
        assert original["openings"] == [{"id": "opening-original"}]
        assert original["element_mesh_summary"] == [{"id": "element-original"}]

        unique_constraints = {
            item["name"]: tuple(item["column_names"])
            for item in inspector.get_unique_constraints("structure_snapshots")
        }
        assert unique_constraints["uq_structure_snapshots_user_edit_request"] == (
            "created_by_user_id",
            "edit_request_id",
        )

        foreign_keys = {
            item["name"]: (
                item["referred_table"],
                tuple(item["constrained_columns"]),
            )
            for item in inspector.get_foreign_keys("structure_snapshots")
        }
        assert foreign_keys["fk_structure_snapshots_source_structure_snapshot"] == (
            "structure_snapshots",
            ("source_structure_snapshot_id",),
        )
        assert foreign_keys["fk_structure_snapshots_created_by_user"] == (
            "users",
            ("created_by_user_id",),
        )

        indexes = {
            item["name"]: tuple(item["column_names"])
            for item in inspector.get_indexes("structure_snapshots")
        }
        assert indexes["ix_structure_snapshots_source_structure_snapshot_id"] == (
            "source_structure_snapshot_id",
        )
        assert indexes["ix_structure_snapshots_created_by_user_id"] == (
            "created_by_user_id",
        )
