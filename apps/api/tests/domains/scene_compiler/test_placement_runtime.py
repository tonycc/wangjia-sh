from dataclasses import replace

import pytest

from app.domains.rendering.control_maps import Point2D, RoomGeometry, WallGeometry
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.placement_rules import PlacementResolutionError, resolve_item_placement
from app.domains.rendering.placement_sources import (
    read_model_installation_source,
    read_scene_installation_source,
)
from app.domains.scene_compiler.assets import ReadyDesignAsset, ReadyLod
from app.domains.scene_compiler.binding_context import BindingResolverContextV2
from app.domains.scene_compiler.model_aware_layout import solve_model_aware_room_layout
from app.domains.scene_compiler.placement_runtime import (
    consume_installation_sources,
    installation_geometry_hash,
    installation_source_document,
)
from app.domains.scene_compiler.schemas import DesignAssetBinding


@pytest.mark.parametrize(
    "category",
    [
        "ceiling_lamp",
        "pendant_lamp",
        "floor_lamp",
        "table_lamp",
        "wall_lamp",
        "vanity",
    ],
)
def test_device_rules_do_not_implicitly_expand_the_generated_catalog(category):
    from app.domains.design_assets.category_registry import (
        registry_category,
        registry_category_for_furniture_name,
    )
    from app.domains.rendering.furniture_layout import FURNITURE_CATALOG

    generated = {
        registry_category_for_furniture_name(name)
        for items in FURNITURE_CATALOG.values()
        for name, _ in items
    }
    assert None not in generated
    assert category not in generated
    assert registry_category(category).auto_layout_support == "pending_evidence"


@pytest.mark.parametrize("category", ["cooktop", "kitchen_sink", "washbasin", "shower"])
def test_legacy_generated_devices_still_require_installation_evidence(category):
    from app.domains.design_assets.category_registry import registry_category

    definition = registry_category(category)
    assert definition.auto_layout_support == "pending_evidence"
    assert "installation_evidence" in definition.required_conditions


def test_api_entrypoint_imports_in_a_fresh_process():
    import subprocess
    import sys
    from pathlib import Path

    subprocess.run(
        [sys.executable, "-c", "from app.main import app; assert app.title"],
        cwd=Path(__file__).resolve().parents[3],
        check=True,
        capture_output=True,
        timeout=30,
    )


def _asset(name="sofa", mode="floor"):
    lod = ReadyLod("lod", "preview_lod1", "storage://fixture", "a", "v1", "glb")
    return ReadyDesignAsset(
        name,
        name,
        "v1",
        name,
        1200,
        600,
        750,
        0,
        lod,
        lod,
        installation_source=read_model_installation_source(
            {
                "installation_v1": {
                    "schema_version": 1,
                    "source_ref": "fixture:model-review",
                    "revision": "1",
                    "confirmed": True,
                    "mounting_mode": mode,
                }
            },
            version_id=f"version-{name}",
        ),
    )


def _fixture(category="sofa", mode="floor"):
    room = RoomGeometry(
        "r1",
        "客厅",
        "living_room",
        20,
        [
            Point2D(0, 0),
            Point2D(5000, 0),
            Point2D(5000, 4000),
            Point2D(0, 4000),
        ],
    )
    item = FurnitureItem(
        "slot",
        "沙发",
        "primary",
        2000,
        2000,
        1200,
        600,
        750,
        0,
        required_category=category,
    )
    layout = FurnitureLayout("r1", [item], "structure", 0, 0)
    asset = _asset(category, mode)
    bindings = {
        "slot": DesignAssetBinding(
            status="resolved",
            slot_id="slot",
            design_asset_id=asset.id,
            width_mm=1200,
            depth_mm=600,
            height_mm=750,
        )
    }
    sources = {"slot": installation_source_document(asset, room)}
    document = {
        "schema_version": 1,
        "source_ref": "fixture:site-review",
        "revision": "1",
        "confirmed": True,
        "room_id": "r1",
        "layout_geometry_hash": installation_geometry_hash(room, layout, sources),
        "slots": [
            {
                "slot_id": "slot",
                "design_asset_version_id": f"version-{asset.id}",
                "floor_support_available": True,
                "confirmed_conditions": ["passage_clearance", "user_clearance"],
            }
        ],
    }
    return room, layout, asset, bindings, document


def _approved(room, document):
    return replace(
        room, installation_source=read_scene_installation_source(document, room_id=room.id)
    )


def test_installation_geometry_ignores_save_revision_but_not_pose_or_version():
    room, layout, _, _, _ = _fixture()
    sources = {"slot": {"asset_id": "sofa", "version_id": "v1"}}
    before = installation_geometry_hash(room, layout, sources)
    assert installation_geometry_hash(room, replace(layout, layout_revision=1), sources) == before
    moved = replace(layout, items=[replace(layout.items[0], x_mm=2001)])
    assert installation_geometry_hash(room, moved, sources) != before
    assert installation_geometry_hash(
        room, layout, {"slot": {"asset_id": "sofa", "version_id": "v2"}},
    ) != before


def test_consumes_only_explicit_sources_and_keeps_missing_source_identity():
    room, layout, asset, bindings, document = _fixture()
    evidence, sources, digest = consume_installation_sources(
        _approved(room, document),
        layout,
        bindings,
        [asset],
    )
    assert evidence["slot"].installation_confirmed
    assert digest == document["layout_geometry_hash"]
    assert sources["slot"]["version_id"] == "version-sofa"
    missing = replace(
        asset, installation_source=read_model_installation_source(None, version_id="v1")
    )
    evidence, sources, digest = consume_installation_sources(room, layout, bindings, [missing])
    assert evidence == {} and digest is None
    assert sources["slot"]["model_hash"] is not None


@pytest.mark.parametrize(
    "change", ["model_missing", "scene_missing", "version", "position", "slot", "denied"]
)
def test_rejects_missing_mismatched_and_negative_sources(change):
    room, layout, asset, bindings, document = _fixture()
    if change == "model_missing":
        asset = replace(
            asset,
            installation_source=read_model_installation_source(None, version_id="version-sofa"),
        )
    elif change == "scene_missing":
        document = None
    elif change == "version":
        document["slots"][0]["design_asset_version_id"] = "other"
    elif change == "position":
        layout = replace(layout, items=[replace(layout.items[0], x_mm=2001)])
    elif change == "slot":
        document["slots"][0]["slot_id"] = "absent"
    else:
        document["slots"][0]["floor_support_available"] = False
    with pytest.raises(PlacementResolutionError):
        consume_installation_sources(_approved(room, document), layout, bindings, [asset])


@pytest.mark.parametrize("change", ["rotation", "dimension", "binding", "wall", "room"])
def test_geometry_hash_tracks_installation_relevant_changes(change):
    room, layout, asset, bindings, _ = _fixture()
    sources = {"slot": installation_source_document(asset, room)}
    original = installation_geometry_hash(room, layout, sources)
    geometry = {}
    if change == "rotation":
        layout = replace(layout, items=[replace(layout.items[0], orientation_deg=90)])
    elif change == "dimension":
        layout = replace(layout, items=[replace(layout.items[0], height_mm=800)])
    elif change == "binding":
        sources["slot"]["version_id"] = "other"
    elif change == "wall":
        geometry["walls"] = [WallGeometry("w", "line", [Point2D(0, 0), Point2D(1000, 0)], 100)]
    else:
        room = replace(room, polygon=[Point2D(1, 0), *room.polygon[1:]])
    assert installation_geometry_hash(room, layout, sources, **geometry) != original


@pytest.mark.parametrize("change", ["valid", "floating", "cycle", "missing"])
def test_tabletop_dependencies_use_resolved_support_and_real_contact(change):
    room, layout, desk, bindings, document = _fixture("desk")
    lamp = _asset("table_lamp", "tabletop")
    lamp_item = replace(
        layout.items[0],
        slot_id="lamp",
        required_category="table_lamp",
        width_mm=200,
        depth_mm=200,
        height_mm=200,
    )
    if change == "floating":
        lamp_item = replace(lamp_item, x_mm=4000)
    layout = replace(layout, items=[lamp_item, *layout.items])
    bindings["lamp"] = DesignAssetBinding(
        status="resolved", slot_id="lamp", design_asset_id=lamp.id
    )
    document["slots"].append(
        {
            "slot_id": "lamp",
            "design_asset_version_id": "version-table_lamp",
            "support_slot_id": "absent" if change == "missing" else "slot",
        }
    )
    if change == "cycle":
        document["slots"][0]["support_slot_id"] = "lamp"
    sources = {
        slot: installation_source_document(asset, room)
        for slot, asset in [("slot", desk), ("lamp", lamp)]
    }
    document["layout_geometry_hash"] = installation_geometry_hash(room, layout, sources)
    if change != "valid":
        with pytest.raises(PlacementResolutionError):
            consume_installation_sources(_approved(room, document), layout, bindings, [desk, lamp])
    else:
        evidence, _, _ = consume_installation_sources(
            _approved(room, document), layout, bindings, [desk, lamp]
        )
        assert evidence["lamp"].support_top_elevation_mm == 750


@pytest.mark.parametrize("drift", [False, True])
def test_production_orchestrator_passes_sources_back_to_solver_and_rechecks_geometry(
    monkeypatch, drift
):
    room, layout, asset, bindings, document = _fixture()
    slot = "r1:primary:0"
    layout = replace(layout, items=[replace(layout.items[0], slot_id=slot)])
    document["slots"][0]["slot_id"] = slot
    document["layout_geometry_hash"] = installation_geometry_hash(
        room, layout, {slot: installation_source_document(asset, room)},
    )
    room = _approved(room, document)
    calls = []

    def solver(*args, **kwargs):
        calls.append(kwargs)
        evidence = kwargs.get("placement_evidence_by_slot", {})
        if not evidence:
            return layout
        item = resolve_item_placement(layout.items[0], evidence[slot])
        return replace(layout, items=[replace(item, x_mm=2001) if drift else item])

    monkeypatch.setattr("app.domains.scene_compiler.model_aware_layout.solve_room_layout", solver)
    monkeypatch.setattr(
        "app.domains.scene_compiler.model_aware_layout.resolve_slot_binding",
        lambda **kwargs: bindings["slot"],
    )
    context = BindingResolverContextV2("t", None, None, None, None, {}, (), "context")
    if drift:
        with pytest.raises(LayoutSolverError, match="installation_geometry_stale"):
            solve_model_aware_room_layout(
                room, "structure", room_label=room.name, ready_assets=[asset], context=context
            )
    else:
        result = solve_model_aware_room_layout(
            room, "structure", room_label=room.name, ready_assets=[asset], context=context
        )
        assert result.layout.items[0].mounting_mode == "floor"
        assert result.placement_geometry_hash == document["layout_geometry_hash"]
    # 来源已在候选阶段参与；漂移可在最终重放之前被拒绝。
    assert len(calls) == (1 if drift else 2)
