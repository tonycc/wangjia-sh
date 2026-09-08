from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.furniture_layout import FurnitureItem
from app.domains.rendering.placement_rules import (
    PlacementEvidence,
    PlacementResolutionError,
    resolve_item_placement,
    resolve_placement_contract,
)
from app.domains.rendering.placement_sources import (
    placement_evidence_from_sources,
    read_model_installation_source,
    read_scene_installation_source,
)


def _model_document(**changes):
    return {
        "schema_version": 1,
        "source_ref": "fixture:model-review",
        "revision": "review-1",
        "confirmed": True,
        "mounting_mode": "wall",
        **changes,
    }


def _scene_document(**slot_changes):
    return {
        "schema_version": 1,
        "source_ref": "fixture:site-review",
        "revision": "site-1",
        "confirmed": True,
        "room_id": "r1",
        "layout_geometry_hash": "a" * 64,
        "slots": [
            {
                "slot_id": "lamp",
                "design_asset_version_id": "v1",
                "wall_support_available": True,
                "wall_mount_elevation_mm": 1400,
                **slot_changes,
            }
        ],
    }


def _compose(model_document=None, scene_document=None, **kwargs):
    return placement_evidence_from_sources(
        model=read_model_installation_source(
            {"installation_v1": model_document or _model_document()},
            version_id="v1",
        ),
        scene=read_scene_installation_source(scene_document or _scene_document(), room_id="r1"),
        **{
            "room_id": "r1",
            "slot_id": "lamp",
            "design_asset_version_id": "v1",
            "layout_geometry_hash": "a" * 64,
            **kwargs,
        },
    )


@pytest.mark.parametrize("anchor", [None, {}, {"unrelated_anchor": [0, 0, 0]}])
def test_missing_model_facts_are_not_confirmed(anchor):
    source = read_model_installation_source(anchor, version_id="v1")
    assert source.status == "missing"
    assert source.facts is None


@pytest.mark.parametrize("anchor", [[], "not-an-object", True])
def test_malformed_anchor_is_invalid_instead_of_missing(anchor):
    source = read_model_installation_source(anchor, version_id="v1")
    assert source.status == "invalid"
    assert source.facts is None


@pytest.mark.parametrize("changes", [{"confirmed": False}, {"mounting_mode": None}])
def test_unconfirmed_model_facts_cannot_be_promoted_by_scene(changes):
    document = _model_document(**changes)
    source = read_model_installation_source({"installation_v1": document}, version_id="v1")
    assert source.status == "unconfirmed"
    with pytest.raises(PlacementResolutionError) as error:
        _compose(model_document=document)
    assert error.value.code == "installation_evidence_unknown"


@pytest.mark.parametrize(
    "changes",
    [
        {"confirmed": "true"},
        {"schema_version": True},
        {"schema_version": 2},
        {"mounting_mode": "unknown"},
        {"source_ref": " "},
        {"revision": ""},
        {"floor_support_available": True},
        {"confirmed_conditions": ["passage_clearance"]},
    ],
)
def test_model_source_rejects_malformed_or_scene_facts(changes):
    source = read_model_installation_source(
        {"installation_v1": _model_document(**changes)},
        version_id="v1",
    )
    assert source.status == "invalid"
    assert source.reason_code == "installation_source_invalid"


def test_explicit_wall_facts_resolve_without_inventing_floor_support():
    evidence = _compose()
    assert evidence.floor_support_available is False
    contract = resolve_placement_contract("wall_lamp", height_mm=200, evidence=evidence)
    assert contract.base_elevation_mm == 1400
    assert contract.mounting_mode == "wall"


@pytest.mark.parametrize("wall_support", [False, None])
def test_negative_or_unknown_site_support_is_not_overridden(wall_support):
    evidence = _compose(scene_document=_scene_document(wall_support_available=wall_support))
    with pytest.raises(PlacementResolutionError) as error:
        resolve_placement_contract("wall_lamp", height_mm=200, evidence=evidence)
    assert error.value.code == "wall_support_missing"


@pytest.mark.parametrize(
    "kwargs,code",
    [
        ({"room_id": "other"}, "installation_room_mismatch"),
        ({"slot_id": "other"}, "installation_slot_mismatch"),
        ({"design_asset_version_id": "v2"}, "installation_version_mismatch"),
        ({"layout_geometry_hash": "b" * 64}, "installation_geometry_stale"),
    ],
)
def test_cross_scope_or_stale_geometry_is_rejected(kwargs, code):
    with pytest.raises(PlacementResolutionError) as error:
        _compose(**kwargs)
    assert error.value.code == code


def test_scene_cannot_bind_another_asset_version():
    with pytest.raises(PlacementResolutionError) as error:
        _compose(scene_document=_scene_document(design_asset_version_id="v2"))
    assert error.value.code == "installation_slot_mismatch"


@pytest.mark.parametrize("change", ["duplicate", "other-room", "unconfirmed", "missing"])
def test_scene_source_preserves_unknown_or_invalid_state(change):
    document = _scene_document()
    expected = "invalid"
    if change == "duplicate":
        document["slots"].append(dict(document["slots"][0]))
    elif change == "other-room":
        document["room_id"] = "other"
    elif change == "unconfirmed":
        document["confirmed"] = False
        expected = "unconfirmed"
    else:
        document = None
        expected = "missing"
    source = read_scene_installation_source(document, room_id="r1")
    assert source.status == expected


@pytest.mark.parametrize(
    "changes",
    [
        {"wall_mount_elevation_mm": float("nan")},
        {"ceiling_height_mm": -1},
        {"wall_support_available": "true"},
        {"support_top_elevation_mm": 1234},
        {"mounting_mode": "wall"},
        {"confirmed_conditions": [True]},
    ],
)
def test_scene_cannot_supply_model_facts_or_invent_support_height(changes):
    assert read_scene_installation_source(_scene_document(**changes), room_id="r1").status == (
        "invalid"
    )


def test_source_projection_is_immutable_and_hash_tracks_content_and_origin():
    document = _scene_document()
    source = read_scene_installation_source(document, room_id="r1")
    document["slots"][0]["wall_support_available"] = False
    assert source.facts.slots[0].wall_support_available is True
    assert (
        source.content_hash != read_scene_installation_source(document, room_id="r1").content_hash
    )
    with pytest.raises(ValidationError):
        source.facts.slots[0].wall_support_available = False
    model = {"installation_v1": _model_document()}
    first = read_model_installation_source(model, version_id="v1")
    second = read_model_installation_source(model, version_id="v2")
    assert first.content_hash != second.content_hash


def test_tabletop_height_comes_only_from_resolved_runtime_support():
    support = resolve_item_placement(
        FurnitureItem(
            slot_id="desk",
            name="书桌",
            required_category="desk",
            role="desk",
            x_mm=1000,
            y_mm=1000,
            width_mm=1200,
            depth_mm=600,
            height_mm=750,
            orientation_deg=0,
        ),
        PlacementEvidence(confirmed_conditions=frozenset({"user_clearance", "passage_clearance"})),
    )
    kwargs = {
        "model_document": _model_document(mounting_mode="tabletop"),
        "scene_document": _scene_document(support_slot_id="desk"),
    }
    evidence = _compose(**kwargs, support=support)
    contract = resolve_placement_contract("table_lamp", height_mm=200, evidence=evidence)
    assert contract.base_elevation_mm == 750
    for invalid in [None, replace(support, slot_id="other"), replace(support, mounting_mode=None)]:
        with pytest.raises(PlacementResolutionError):
            _compose(**kwargs, support=invalid)


@pytest.mark.parametrize("input_kind", ["structureInfos", "roomInfoList"])
@pytest.mark.parametrize("present", [True, False])
def test_structure_builder_preserves_installation_source_without_guessing(input_kind, present):
    points = [(0, 0), (5000, 0), (5000, 4000), (0, 4000), (0, 0)]
    room = {
        "tp": "room",
        "id": "r1",
        "roomId": "r1",
        "roomName": "卫生间",
        "roomContour": {
            "curves": [
                {"tp": "LS2", "p0": {"x": a[0], "y": a[1]}, "p1": {"x": b[0], "y": b[1]}}
                for a, b in zip(points, points[1:], strict=False)
            ]
        },
    }
    if present:
        room["installation_context"] = _scene_document()
    result = SpatialModelBuilder().build({input_kind: [room]}).rooms[0]
    assert result.installation_source.status == ("confirmed" if present else "missing")
    if present:
        assert result.installation_source.facts.slots[0].wall_mount_elevation_mm == 1400
