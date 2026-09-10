import json
from copy import deepcopy
from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.domains.rendering.control_maps import Point2D, RoomGeometry
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.dining_generation import (
    DiningGenerationInput,
    snapshot_dining_generation,
)
from app.domains.rendering.furniture_layout import FurnitureItem
from app.domains.rendering.placement_rules import PlacementResolutionError
from app.domains.scene_compiler.assets import ReadyDesignAsset, ReadyLod
from app.domains.scene_compiler.binding_context import BindingResolverContextV2
from app.domains.scene_compiler.dining_runtime import (
    DiningMetadata,
    dining_source_document,
    validate_dining_source_records,
)
from app.domains.scene_compiler.dining_runtime import (
    _prepare_legacy_independent_dining as prepare_dining_generation,
)

# 原独立餐组算法继续单独回归；新生产策略由 test_dining_set_runtime 覆盖。


@pytest.mark.parametrize("reviewed", [1, "true", False, None, "unknown", "missing"])
def test_json_review_requires_explicit_boolean_true(reviewed):
    room, assets, context = inputs()
    document = assets[0].dining_metadata
    if reviewed == "missing":
        del document["geometry"]["reviewed"]
    else:
        document["geometry"]["reviewed"] = reviewed
    with pytest.raises(ValidationError):
        DiningMetadata.model_validate_json(json.dumps(document), strict=True)
    descriptors, bindings, sources = prepare_dining_generation(room, assets, context)
    assert descriptors and all(d.mode == "unavailable" for d in descriptors.values())
    assert bindings == sources == {}


def metadata(kind):
    value = {
        "version": "dining-metadata-v1",
        "source_ref": "fixture:review",
        "revision": "1",
        "confirmed": True,
        "kind": kind,
        "coordinate_frame": "layout-aligned-mm",
        "alignment_version": "dining-alignment-v1",
        "model_dimensions_mm": (
            [450.2, 500.2, 850.2] if kind == "dining_chair" else [1400.2, 800.2, 750.2]
        ),
        "default_orientation_deg": 0.0,
    }
    if kind == "dining_table":
        value["geometry"] = {
            "version": "dining-geometry-v1",
            "reviewed": True,
            "shape": "rectangle",
            "tabletop_underside_mm": 680.0,
            "legs": [],
            "pullback_mm": 350.0,
            "tuck_mm": 50.0,
            "min_seats": 2,
            "max_seats": 8,
        }
    if kind == "dining_chair":
        value["seat_height_mm"] = 450.0
    return value


def asset(kind, suffix=""):
    lod = ReadyLod("lod", "preview_lod1", "storage://fixture", "hash", "1", "glb")
    dims = (1400.2, 800.2, 750.2) if kind != "dining_chair" else (450.2, 500.2, 850.2)
    return ReadyDesignAsset(
        kind + suffix,
        kind + suffix,
        "1",
        kind,
        *dims,
        0.0,
        lod,
        lod,
        dining_metadata=metadata(kind),
        dining_version_id=kind + suffix + "-v1",
    )


def inputs():
    room = RoomGeometry(
        "r1",
        "餐厅",
        "dining",
        30,
        [
            Point2D(0, 0),
            Point2D(6000, 0),
            Point2D(6000, 5000),
            Point2D(0, 5000),
        ],
    )
    context = BindingResolverContextV2("t", None, None, None, None, {}, (), "context")
    return room, [asset("dining_table"), asset("dining_chair")], context


def test_independent_actual_ceil_dimensions_all_slots_and_json_replay():
    room, assets, context = inputs()
    descriptors, bindings, sources = prepare_dining_generation(room, assets, context)
    slot, descriptor = next(iter(descriptors.items()))
    assert descriptor.mode == "independent"
    assert descriptor.table_dimensions == (1401, 801, 751)
    assert sorted(descriptor.chair_dimensions[:2]) == [451, 501]
    assert len(bindings) == len(sources) == 9
    assert all(source == sources[slot] for source in sources.values())
    assert prepare_dining_generation(room, list(reversed(assets)), context) == (
        descriptors,
        bindings,
        sources,
    )
    records = [
        {
            "room_id": room.id,
            "slot_id": slot,
            "dining_generation": descriptor.model_dump(mode="json"),
        }
    ]
    assert snapshot_dining_generation(records, room_id=room.id) == descriptors
    with pytest.raises(ValueError):
        descriptor.mode = "complete_set"


@pytest.mark.parametrize(
    "failure",
    [
        "missing",
        "unconfirmed",
        "unknown",
        "revision",
        "bool",
        "seat",
        "category",
        "version",
        "geometry_bool",
    ],
)
def test_bad_evidence_suppresses_without_implicit_set_fallback(failure):
    room, assets, context = inputs()
    if failure == "missing":
        assets.pop()
    elif failure == "unconfirmed":
        assets[0].dining_metadata["confirmed"] = False
    elif failure == "unknown":
        assets[0].dining_metadata["extra"] = "ignored?"
    elif failure == "revision":
        assets[0].dining_metadata["revision"] = " "
    elif failure == "bool":
        assets[0].dining_metadata["confirmed"] = 1
    elif failure == "seat":
        assets[1].dining_metadata["seat_height_mm"] = 700.0
    elif failure == "category":
        assets[0] = replace(assets[0], semantic_category="coffee_table")
    elif failure == "version":
        assets[0] = replace(assets[0], dining_version_id=None)
    else:
        assets[0].dining_metadata["geometry"]["reviewed"] = 1
    descriptors, bindings, sources = prepare_dining_generation(
        room,
        assets + [asset("dining_set")],
        context,
    )
    assert descriptors and all(d.mode == "unavailable" for d in descriptors.values())
    assert bindings == sources == {}


def test_new_layout_rejects_explicit_set_and_fixed_unavailable_never_rebinds():
    room, assets, context = inputs()
    slot = next(iter(prepare_dining_generation(room, [], context)[0]))
    fixed = FurnitureItem(
        slot,
        "餐桌",
        "central",
        0,
        0,
        1,
        1,
        1,
        0,
        asset_id="dining_set",
        required_category="dining_table",
    )
    with pytest.raises(LayoutSolverError, match="仅支持独立餐桌"):
        prepare_dining_generation(
            room, assets + [asset("dining_set")], context, fixed_items=[fixed],
        )
    descriptors, bindings, _ = prepare_dining_generation(
        room,
        assets,
        context,
        fixed_items=[fixed],
    )
    assert descriptors[slot].mode == "unavailable" and not bindings


def test_filter_before_ranking_and_custom_category():
    room, assets, context = inputs()
    invalid = replace(assets[0], id="invalid", code="000", dining_metadata=None)
    assets[0] = replace(assets[0], semantic_category="custom_table")
    context = replace(context, category_map={"dining_table": ("custom_table",)})
    _, bindings, _ = prepare_dining_generation(room, [invalid, *assets], context)
    assert bindings and all(b.design_asset_id != "invalid" for b in bindings.values())


@pytest.mark.parametrize(
    "field,value",
    [("mode", "other"), ("table_dimensions", [True, 2, 3]), ("reason_code", "bad"), ("extra", 1)],
)
def test_snapshot_strict_rejects_corrupt_input(field, value):
    room, assets, context = inputs()
    descriptors, _, _ = prepare_dining_generation(room, assets, context)
    slot, descriptor = next(iter(descriptors.items()))
    document = descriptor.model_dump(mode="json")
    document[field] = value
    with pytest.raises(LayoutSolverError):
        snapshot_dining_generation(
            [{"room_id": room.id, "slot_id": slot, "dining_generation": document}], room_id=room.id
        )


@pytest.mark.parametrize("mutation", ["metadata", "dims", "yaw", "version", "absent", "hash"])
def test_source_guard_reloads_pinned_pair_and_detects_drift(monkeypatch, mutation):
    room, assets, context = inputs()
    _, bindings, sources = prepare_dining_generation(room, assets, context)
    slot = next(iter(bindings))
    records = [
        {
            "slot_id": slot,
            "design_asset_id": assets[0].id,
            "design_asset_version_id": assets[0].dining_version_id,
            "dining_sources": sources[slot],
        }
    ]
    calls = []

    class Session:
        def get(self, model, identity, **kwargs):
            calls.append((identity, kwargs))

    def ready(db, *, tenant_id, asset_ids):
        assert tenant_id == "t" and asset_ids == {"dining_table", "dining_chair"}
        return assets

    monkeypatch.setattr("app.domains.scene_compiler.catalog.load_ready_design_assets", ready)
    validate_dining_source_records(Session(), tenant_id="t", records=records)
    assert len(calls) == 4 and all(c[1] == {"populate_existing": True} for c in calls)
    if mutation == "metadata":
        assets[1].dining_metadata["revision"] = "2"
    elif mutation == "dims":
        assets[1] = replace(assets[1], width_mm=451)
    elif mutation == "yaw":
        assets[1] = replace(assets[1], default_orientation_deg=90)
    elif mutation == "version":
        assets[1] = replace(assets[1], dining_version_id="v2")
    elif mutation == "absent":
        assets.pop()
    else:
        records[0]["dining_sources"]["chair"]["content_hash"] = "bad"
    with pytest.raises(PlacementResolutionError) as error:
        validate_dining_source_records(Session(), tenant_id="t", records=records)
    assert error.value.code == "dining_source_stale"


def test_unavailable_has_no_future_availability_guard():
    validate_dining_source_records(
        None,
        tenant_id="t",
        records=[
            {
                "dining_sources": None,
                "dining_generation": DiningGenerationInput(
                    mode="unavailable",
                    reason_code="missing",
                ).model_dump(),
            }
        ],
    )


def test_source_document_copies_complete_metadata():
    table = asset("dining_table")
    before = deepcopy(table.dining_metadata)
    source = dining_source_document(table)
    source["metadata"]["geometry"]["legs"].append({})
    assert table.dining_metadata == before


def test_catalog_only_copies_validated_canonical_version_and_guard_reads_db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.tenancy import DEFAULT_TENANT_ID
    from app.db.base import Base
    from app.domains.design_assets.models import DesignAssetVersion
    from app.domains.scene_compiler.catalog import load_ready_design_assets
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        table = seed_ready_asset(
            db,
            tenant_id=DEFAULT_TENANT_ID,
            semantic_category="dining_table",
            width_mm=1400.2,
            depth_mm=800.2,
            height_mm=750.2,
        )
        version = db.get(DesignAssetVersion, table.active_version_id)
        version.anchor_json = {"dining_v1": metadata("dining_table")}
        db.commit()
        ready = load_ready_design_assets(db, tenant_id=DEFAULT_TENANT_ID)[0]
        assert ready.dining_version_id == version.id
        assert ready.dining_metadata == version.anchor_json["dining_v1"]
        ready.dining_metadata["geometry"]["legs"].append({})
        assert version.anchor_json["dining_v1"]["geometry"]["legs"] == []
        ready = load_ready_design_assets(db, tenant_id=DEFAULT_TENANT_ID)[0]
        records = [
            {
                "design_asset_id": table.id,
                "design_asset_version_id": version.id,
                "dining_sources": {
                    "version": "dining-sources-v1",
                    "table": dining_source_document(ready),
                    "chair": None,
                },
            }
        ]
        validate_dining_source_records(db, tenant_id=DEFAULT_TENANT_ID, records=records)
        changed = deepcopy(version.anchor_json)
        changed["dining_v1"]["revision"] = "2"
        version.anchor_json = changed
        db.commit()
        with pytest.raises(PlacementResolutionError):
            validate_dining_source_records(db, tenant_id=DEFAULT_TENANT_ID, records=records)
        # canonical 指向的版本不属于此租户，不能透传任何 dining 资料。
        version.tenant_id = "foreign"
        db.commit()
        ready = load_ready_design_assets(db, tenant_id=DEFAULT_TENANT_ID)
        assert all(a.dining_metadata is None and a.dining_version_id is None for a in ready)
    engine.dispose()


def test_snapshot_rejects_duplicate_and_chair_records():
    room, assets, context = inputs()
    descriptors, _, _ = prepare_dining_generation(room, assets, context)
    slot, descriptor = next(iter(descriptors.items()))
    record = {
        "room_id": room.id,
        "slot_id": slot,
        "dining_generation": descriptor.model_dump(mode="json"),
    }
    with pytest.raises(LayoutSolverError):
        snapshot_dining_generation([record, record], room_id=room.id)
    record["required_category"] = "dining_chair"
    with pytest.raises(LayoutSolverError):
        snapshot_dining_generation([record], room_id=room.id)


@pytest.mark.parametrize("asset_index", [0, 1])
@pytest.mark.parametrize("field", ["width_mm", "depth_mm", "height_mm", "default_orientation_deg"])
def test_new_prepare_rejects_reviewed_raw_geometry_drift(asset_index, field):
    room, assets, context = inputs()
    original = assets[asset_index]
    assets[asset_index] = replace(original, **{field: getattr(original, field) + 0.01})
    descriptors, bindings, sources = prepare_dining_generation(room, assets, context)
    assert descriptors and all(d.mode == "unavailable" for d in descriptors.values())
    assert bindings == sources == {}


@pytest.mark.parametrize("field", ["width_mm", "default_orientation_deg"])
@pytest.mark.parametrize("delta,available", [(5e-7, True), (2e-6, False), (360.0, False)])
def test_raw_geometry_binding_uses_absolute_tolerance_without_yaw_modulo(field, delta, available):
    room, assets, context = inputs()
    assets[0] = replace(assets[0], **{field: getattr(assets[0], field) + delta})
    descriptors, _, _ = prepare_dining_generation(room, assets, context)
    assert all((d.mode == "independent") == available for d in descriptors.values())


@pytest.mark.parametrize(
    "field,value",
    [
        ("coordinate_frame", "canonical"),
        ("coordinate_frame", None),
        ("model_dimensions_mm", [True, 800.2, 750.2]),
        ("model_dimensions_mm", ["1400.2", 800.2, 750.2]),
        ("model_dimensions_mm", [0.0, 800.2, 750.2]),
        ("model_dimensions_mm", [1400.2, 800.2]),
        ("model_dimensions_mm", [float("inf"), 800.2, 750.2]),
        ("default_orientation_deg", True),
        ("default_orientation_deg", "0"),
        ("default_orientation_deg", float("nan")),
        ("default_orientation_deg", float("inf")),
    ],
)
def test_new_prepare_rejects_invalid_coordinate_binding(field, value):
    room, assets, context = inputs()
    assets[0].dining_metadata[field] = value
    descriptors, bindings, sources = prepare_dining_generation(room, assets, context)
    assert all(d.mode == "unavailable" for d in descriptors.values())
    assert bindings == sources == {}


@pytest.mark.parametrize(
    "field",
    [
        "coordinate_frame",
        "model_dimensions_mm",
        "default_orientation_deg",
    ],
)
def test_coordinate_binding_fields_are_required(field):
    room, assets, context = inputs()
    del assets[0].dining_metadata[field]
    descriptors, _, _ = prepare_dining_generation(room, assets, context)
    assert all(d.mode == "unavailable" for d in descriptors.values())


def test_nonzero_yaw_binds_raw_dimensions_and_preserves_already_aligned_legs():
    room, assets, context = inputs()
    document = assets[0].dining_metadata
    document["default_orientation_deg"] = 90.0
    leg = {
        "x_mm": 100.0,
        "y_mm": 200.0,
        "width_mm": 30.0,
        "depth_mm": 40.0,
        "orientation_deg": 15.0,
    }
    document["geometry"]["legs"] = [leg]
    assets[0] = replace(assets[0], default_orientation_deg=90.0)
    descriptors, _, _ = prepare_dining_generation(room, assets, context)
    descriptor = next(iter(descriptors.values()))
    assert descriptor.mode == "independent"
    assert descriptor.geometry.legs[0].model_dump() == leg
    assert descriptor.table_dimensions == (1401, 801, 751)
    # 原尺寸声明不能偷换成 default yaw 后的包围盒，即使最终 align 又换轴。
    document["model_dimensions_mm"] = [800.2, 1400.2, 750.2]
    descriptors, _, _ = prepare_dining_generation(room, assets, context)
    assert all(d.mode == "unavailable" for d in descriptors.values())


def test_explicit_complete_set_also_requires_current_raw_geometry():
    room, _, context = inputs()
    complete_set = asset("dining_set")
    complete_set = replace(complete_set, width_mm=1500.0)
    slot = next(iter(prepare_dining_generation(room, [], context)[0]))
    fixed = FurnitureItem(
        slot,
        "餐桌",
        "central",
        0,
        0,
        1,
        1,
        1,
        0,
        asset_id=complete_set.id,
        required_category="dining_table",
    )
    descriptors, bindings, sources = prepare_dining_generation(
        room,
        [complete_set],
        context,
        fixed_items=[fixed],
    )
    assert descriptors[slot].mode == "unavailable"
    assert bindings == sources == {}


def fixed_chair(room, slot, asset_id, index=0):
    from app.domains.rendering.dining_groups import dining_chair_slot_id, dining_group_id

    return FurnitureItem(
        dining_chair_slot_id(dining_group_id(room.id, slot), index),
        "餐椅",
        "chair",
        0,
        0,
        451,
        501,
        851,
        0,
        asset_id=asset_id,
        required_category="dining_chair",
    )


def test_fixed_chair_pins_identity_across_pair_retries_and_retains_high_slot():
    room, assets, context = inputs()
    alternative_table = asset("dining_table", "-other")
    preferred_chair = asset("dining_chair", "-pinned")
    assets.extend([alternative_table, preferred_chair])
    slot = next(iter(prepare_dining_generation(room, assets, context)[0]))
    for table in (assets[0], alternative_table):
        table.dining_metadata["geometry"]["max_seats"] = 4
    fixed = fixed_chair(room, slot, preferred_chair.id, index=7)
    exclusions = {}
    selected = []
    for _ in range(2):
        descriptors, bindings, sources = prepare_dining_generation(
            room,
            assets,
            context,
            fixed_items=[fixed],
            excluded_pairs=exclusions,
        )
        assert descriptors[slot].mode == "independent"
        assert bindings[fixed.slot_id].design_asset_id == preferred_chair.id
        assert all(
            b.design_asset_id == preferred_chair.id for s, b in bindings.items() if s != slot
        )
        pair = (sources[slot]["table"]["asset_id"], sources[slot]["chair"]["asset_id"])
        selected.append(pair)
        exclusions.setdefault(slot, set()).add(pair)
    assert len(set(selected)) == 2
    descriptors, bindings, _ = prepare_dining_generation(
        room,
        assets,
        context,
        fixed_items=[fixed],
        excluded_pairs=exclusions,
    )
    assert descriptors[slot].mode == "unavailable" and not bindings


@pytest.mark.parametrize("failure", ["missing", "unreviewed", "category"])
def test_fixed_chair_unavailable_does_not_rebind(failure):
    room, assets, context = inputs()
    slot = next(iter(prepare_dining_generation(room, assets, context)[0]))
    pinned = asset("dining_chair", "-pinned")
    fixed = fixed_chair(room, slot, pinned.id)
    if failure == "unreviewed":
        assets.append(replace(pinned, dining_metadata=None))
    elif failure == "category":
        assets.append(replace(pinned, semantic_category="chair"))
    descriptors, bindings, sources = prepare_dining_generation(
        room,
        assets,
        context,
        fixed_items=[fixed],
    )
    assert descriptors[slot].mode == "unavailable" and bindings == sources == {}


def test_distinct_fixed_chair_assets_explicitly_rejected():
    room, assets, context = inputs()
    slot = next(iter(prepare_dining_generation(room, assets, context)[0]))
    with pytest.raises(LayoutSolverError, match="多种餐椅"):
        prepare_dining_generation(
            room,
            assets,
            context,
            fixed_items=[
                fixed_chair(room, slot, "chair-a", 0),
                fixed_chair(room, slot, "chair-b", 1),
            ],
        )


def test_leg_blocked_first_pair_tries_next_table():
    room, assets, context = inputs()
    assets[0].dining_metadata["geometry"]["legs"] = [
        {
            "x_mm": 0.0,
            "y_mm": 0.0,
            "width_mm": 10000.0,
            "depth_mm": 10000.0,
        }
    ]
    alternative = asset("dining_table", "-next")
    assets.append(alternative)
    descriptors, bindings, _ = prepare_dining_generation(room, assets, context)
    slot = next(iter(descriptors))
    assert descriptors[slot].mode == "independent"
    assert bindings[slot].design_asset_id == alternative.id
    descriptors, bindings, _ = prepare_dining_generation(room, assets[:2], context)
    assert descriptors[slot].mode == "unavailable" and not bindings


def test_geometry_pair_attempts_are_bounded_and_exclusions_are_not_mutated(monkeypatch):
    room, assets, context = inputs()
    assets.extend(asset("dining_chair", f"-{i:02}") for i in range(40))
    slot = next(iter(prepare_dining_generation(room, assets, context)[0]))
    calls = []

    def no_seats(*args, **kwargs):
        calls.append(args)
        return []

    monkeypatch.setattr("app.domains.scene_compiler.dining_runtime.seating_variants", no_seats)
    exclusions = {slot: {(assets[0].id, assets[1].id)}}
    original = deepcopy(exclusions)
    descriptors, bindings, _ = prepare_dining_generation(
        room,
        assets,
        context,
        excluded_pairs=exclusions,
    )
    assert descriptors[slot].mode == "unavailable" and not bindings
    assert len(calls) == 31
    assert exclusions == original


def test_retry_preserves_fixed_table_and_chair_assets_when_pair_excluded():
    room, assets, context = inputs()
    slot = next(iter(prepare_dining_generation(room, assets, context)[0]))
    fixed = [
        FurnitureItem(
            slot,
            "餐桌",
            "central",
            0,
            0,
            1401,
            801,
            751,
            0,
            asset_id=assets[0].id,
            required_category="dining_table",
        ),
        fixed_chair(room, slot, assets[1].id),
    ]
    pair = (assets[0].id, assets[1].id)
    assets.extend([asset("dining_table", "-other"), asset("dining_chair", "-other")])
    for _ in range(2):
        descriptors, bindings, sources = prepare_dining_generation(
            room,
            assets,
            context,
            fixed_items=fixed,
            excluded_pairs={slot: {pair}},
        )
        assert descriptors[slot].mode == "unavailable" and bindings == sources == {}


@pytest.mark.parametrize(
    "maximum,clearance,expected",
    [
        (None, None, 0.0),
        (0.0, None, 0.0),
        (30.0, 500.0, 30.0),
        (100.0, 500.0, 50.0),
        (100.0, 680.0, 0.0),
        (100.0, 700.0, 0.0),
    ],
)
def test_pair_tuck_requires_both_evidence_and_clears_all_chair_front_geometry(
    maximum,
    clearance,
    expected,
):
    room, assets, context = inputs()
    if maximum is not None:
        assets[1].dining_metadata["max_tuck_mm"] = maximum
        assets[1].dining_metadata["tuck_clearance_height_mm"] = clearance
    original = deepcopy(assets[0].dining_metadata)
    descriptors, bindings, _ = prepare_dining_generation(room, assets, context)
    descriptor = next(iter(descriptors.values()))
    assert descriptor.mode == "independent" and bindings
    assert descriptor.geometry.tuck_mm == expected
    assert assets[0].dining_metadata == original


@pytest.mark.parametrize(
    "maximum,clearance",
    [
        (10.0, None),
        (-1.0, 500.0),
        (10.0, 0.0),
        (10.0, 900.0),
        (True, 500.0),
        ("10", 500.0),
        (10.0, True),
        (10.0, "500"),
        (float("inf"), 500.0),
        (10.0, float("nan")),
    ],
)
def test_invalid_chair_tuck_evidence_rejected(maximum, clearance):
    room, assets, context = inputs()
    assets[1].dining_metadata.update(
        max_tuck_mm=maximum,
        tuck_clearance_height_mm=clearance,
    )
    descriptors, bindings, sources = prepare_dining_generation(room, assets, context)
    assert all(d.mode == "unavailable" for d in descriptors.values())
    assert bindings == sources == {}


@pytest.mark.parametrize("yaw", [0.0, 90.0])
@pytest.mark.parametrize("over", [0.0, 0.01])
def test_max_tuck_checked_against_unrounded_aligned_depth(yaw, over):
    from app.domains.rendering.furniture_layout import align_model_dimensions_to_category
    from app.domains.rendering.furniture_model_dimensions import oriented_model_dimensions

    room, assets, context = inputs()
    chair = replace(assets[1], default_orientation_deg=yaw)
    dimensions = oriented_model_dimensions(
        width_mm=chair.width_mm,
        depth_mm=chair.depth_mm,
        height_mm=chair.height_mm,
        default_orientation_deg=yaw,
    )
    dimensions, _ = align_model_dimensions_to_category("餐椅", dimensions)
    chair.dining_metadata.update(
        default_orientation_deg=yaw,
        max_tuck_mm=dimensions[1] / 2 + over,
        tuck_clearance_height_mm=500.0,
    )
    assets[1] = chair
    descriptors, _, _ = prepare_dining_generation(room, assets, context)
    assert all((d.mode == "independent") == (over == 0) for d in descriptors.values())


@pytest.mark.parametrize("alignment", [None, "canonical", "dining-alignment-v2", "missing"])
def test_alignment_contract_is_required_and_versioned(alignment):
    room, assets, context = inputs()
    if alignment == "missing":
        del assets[1].dining_metadata["alignment_version"]
    else:
        assets[1].dining_metadata["alignment_version"] = alignment
    descriptors, bindings, sources = prepare_dining_generation(room, assets, context)
    assert all(d.mode == "unavailable" for d in descriptors.values())
    assert bindings == sources == {}


def test_chair_tuck_evidence_changes_source_hash():
    chair = asset("dining_chair")
    before = dining_source_document(chair)["content_hash"]
    chair.dining_metadata.update(max_tuck_mm=50.0, tuck_clearance_height_mm=500.0)
    after = dining_source_document(chair)["content_hash"]
    assert after != before
    chair.dining_metadata["tuck_clearance_height_mm"] = 700.0
    assert dining_source_document(chair)["content_hash"] != after
