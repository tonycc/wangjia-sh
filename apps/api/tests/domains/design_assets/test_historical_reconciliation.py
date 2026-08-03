import importlib


def _valid_version() -> dict[str, object]:
    return {
        "quality_status": "passed",
        "width_mm": 2000,
        "depth_mm": 900,
        "height_mm": 800,
        "source_uri": "internal://sofa.glb",
        "canonical_frame_version": 1,
        "canonical_forward_axis": "+X",
        "source_to_canonical_matrix_json": [1, 0, 0, 0] * 4,
        "canonical_bounds_json": {"min_m": [0, 0, 0], "max_m": [2, 0.9, 0.8]},
    }


def _valid_lods() -> list[dict[str, object]]:
    return [
        {
            "purpose": purpose,
            "quality_status": "passed",
            "object_path": f"design-assets/sofa/{purpose}/asset",
            "content_hash": "a" * 64,
            "byte_size": 100,
        }
        for purpose in ("plan_2d", "preview", "render")
    ]


def test_historical_active_gate_requires_all_delivery_lods() -> None:
    migration = importlib.import_module(
        "app.db.migrations.versions.260803_reconcile_design_asset_active_state"
    )

    assert migration._valid_version(_valid_version(), _valid_lods()) is True

    missing_plan = [lod for lod in _valid_lods() if lod["purpose"] != "plan_2d"]
    assert migration._valid_version(_valid_version(), missing_plan) is False

    incomplete_lod = _valid_lods()
    incomplete_lod[0]["content_hash"] = None
    assert migration._valid_version(_valid_version(), incomplete_lod) is False
