from importlib import import_module


def test_design_asset_room_types_migration_is_on_current_head() -> None:
    migration = import_module(
        "app.db.migrations.versions.260914_design_asset_rooms"
    )

    assert migration.revision == "260914_asset_room_types"
    assert migration.down_revision == "260910_preview_compute_cache"
    assert len(migration.revision) <= 32
