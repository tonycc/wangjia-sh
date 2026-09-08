"""SemanticExpectationV1 contract tests (Stage B2 / Task B2.1)."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.domains.rendering.control_bundle import build_control_bundle
from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
)
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.instance_map import (
    InstanceMapResult,
    InstanceRecord,
    render_instance_map,
)
from app.domains.rendering.perspective import CameraXY, visible_openings
from app.domains.rendering.semantic_expectation import (
    ALLOWED_CHANGES_V1,
    FORBIDDEN_CHANGES_V1,
    CameraExpectationV1,
    SemanticExpectationBuildError,
    SemanticExpectationV1,
    SemanticExpectationValidationError,
    VisibleFurnitureExpectationV1,
    VisibleOpeningExpectationV1,
    _visible_core_furniture_expectations,
    build_semantic_expectation,
    canonical_semantic_expectation_document,
    compute_semantic_expectation_hash,
    core_furniture_categories_for_room,
)
from app.domains.rendering.size_contract import SizeContract
from tests.eval.eval_schema_helpers import load_schema, validate

FIXTURES_DIR = Path(__file__).parent / "fixtures"
GOLDEN_PATH = FIXTURES_DIR / "semantic_expectation_v1_golden.json"
HASHES = {
    "scene_spec_hash": "a" * 64,
    "camera_hash": "b" * 64,
    "layout_hash": "c" * 64,
    "control_bundle_hash": "d" * 64,
    "instance_map_hash": "e" * 64,
}


def _expectation(**overrides: object) -> SemanticExpectationV1:
    data: dict[str, object] = {
        "room_type": "bedroom",
        "visible_openings": (
            VisibleOpeningExpectationV1("window-01", "window", "right", (0.72, 0.16, 0.96, 0.74)),
            VisibleOpeningExpectationV1("door-01", "door", "left", (0.06, 0.34, 0.22, 0.92)),
        ),
        "visible_core_furniture": (
            VisibleFurnitureExpectationV1("bed-01", "bed", (0.22, 0.44, 0.78, 0.96), 0.88, 0.12),
        ),
        "camera": CameraExpectationV1(0.42, "front", ((0.12, 0.12, 0.88, 0.9),)),
        "input_hashes": HASHES,
    }
    data.update(overrides)
    return SemanticExpectationV1(**data)  # type: ignore[arg-type]


def test_golden_fixture_matches_python_canonical_document_and_schema() -> None:
    fixture = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    document = canonical_semantic_expectation_document(_expectation())

    assert document == fixture
    validate(document, load_schema("semantic-expectation-v1"))


def test_hash_is_independent_of_projection_collection_order() -> None:
    original = _expectation()
    reversed_collections = _expectation(
        visible_openings=tuple(reversed(original.visible_openings)),
        visible_core_furniture=tuple(reversed(original.visible_core_furniture)),
    )

    assert compute_semantic_expectation_hash(original) == compute_semantic_expectation_hash(
        reversed_collections
    )


@pytest.mark.parametrize(
    ("factory", "message"),
    [
        (
            lambda: _expectation(input_hashes={**HASHES, "instance_map_hash": "f" * 63}),
            "SHA-256",
        ),
        (
            lambda: _expectation(allowed_changes=("material",)),
            "allowed_changes",
        ),
        (
            lambda: _expectation(forbidden_changes=FORBIDDEN_CHANGES_V1[:-1]),
            "forbidden_changes",
        ),
        (
            lambda: _expectation(
                visible_openings=(
                    VisibleOpeningExpectationV1("door-01", "door", "left", (0.1, 0.1, 0.2, 0.2)),
                    VisibleOpeningExpectationV1("door-01", "door", "right", (0.5, 0.1, 0.7, 0.4)),
                )
            ),
            "duplicate",
        ),
    ],
)
def test_invalid_expectation_is_rejected(factory: object, message: str) -> None:
    with pytest.raises(SemanticExpectationValidationError, match=message):
        factory()  # type: ignore[operator]


def test_invalid_bbox_and_version_are_rejected() -> None:
    with pytest.raises(SemanticExpectationValidationError, match="x1 < x2"):
        VisibleFurnitureExpectationV1("bed-01", "bed", (0.8, 0.1, 0.2, 0.4), 0.8, 0.2)
    with pytest.raises(SemanticExpectationValidationError, match="schema_version"):
        _expectation(schema_version="semantic-expectation-v2")


def test_schema_rejects_version_incompatibility_and_extra_hash() -> None:
    schema = load_schema("semantic-expectation-v1")
    document = canonical_semantic_expectation_document(_expectation())
    document["schema_version"] = "semantic-expectation-v2"
    with pytest.raises(AssertionError, match="const"):
        validate(document, schema)

    document = canonical_semantic_expectation_document(_expectation())
    document["input_hashes"]["future_hash"] = "f" * 64
    with pytest.raises(AssertionError, match="不允许额外字段"):
        validate(document, schema)


def test_frozen_change_vocabularies_are_explicit() -> None:
    assert ALLOWED_CHANGES_V1 == (
        "material",
        "soft_furnishing_detail",
        "decorative_accessory",
    )
    assert FORBIDDEN_CHANGES_V1[-2:] == (
        "core_furniture_category",
        "core_furniture_position",
    )


CAMERA_XY: CameraXY = ((600.0, 600.0), (3000.0, 2400.0))


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[Point2D]:
    return [Point2D(x0, y0), Point2D(x1, y0), Point2D(x1, y1), Point2D(x0, y1)]


def _spatial_model() -> SpatialModel:
    room = RoomGeometry(
        id="room-living",
        name="客厅",
        room_type="living_room",
        area=15.12,
        polygon=_rect(0.0, 0.0, 4200.0, 3600.0),
    )
    other_room = RoomGeometry(
        id="room-bedroom",
        name="卧室",
        room_type="bedroom",
        area=10.8,
        polygon=_rect(4200.0, 0.0, 7800.0, 3000.0),
    )
    return SpatialModel(
        rooms=[room, other_room],
        walls=[],
        openings=[
            OpeningGeometry(
                id="window-01",
                kind="window",
                points=[Point2D(2600.0, 3600.0), Point2D(3600.0, 3600.0)],
                host_ids=[],
            ),
            OpeningGeometry(
                id="door-01",
                kind="door",
                points=[Point2D(0.0, 1200.0), Point2D(0.0, 2200.0)],
                host_ids=[],
            ),
        ],
        structural_elements=[],
    )


def _layout() -> FurnitureLayout:
    return FurnitureLayout(
        room_id="room-living",
        items=[
            FurnitureItem(
                slot_id="room-living:primary:0",
                name="沙发",
                role="primary",
                x_mm=1600.0,
                y_mm=2400.0,
                width_mm=1800,
                depth_mm=800,
                height_mm=800,
                orientation_deg=0.0,
            ),
            FurnitureItem(
                slot_id="room-living:storage:0",
                name="高柜",
                role="storage",
                x_mm=3000.0,
                y_mm=2400.0,
                width_mm=800,
                depth_mm=500,
                height_mm=1200,
                orientation_deg=0.0,
            ),
        ],
        structure_hash="fixture-hash",
        origin_world_x=0.0,
        origin_world_y=0.0,
    )


@pytest.mark.parametrize("category,label", [
    ("dining_table", "餐桌"), ("dining_chair", "餐椅"), ("dining_set", "餐桌椅组合"),
])
@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("visibility", ["visible", "occluded", "no_bbox", "invalid_ideal"])
def test_dining_expectations_use_group_category_and_existing_visibility_gate(
    category: str, label: str, grouped: bool, visibility: str,
) -> None:
    layout = _layout()
    member = replace(
        layout.items[0], name="餐椅" if category == "dining_chair" else "餐桌",
        required_category=category, group_id="group-1" if grouped else None,
    )
    layout = replace(layout, items=[member])
    record = InstanceRecord(
        slot_id=member.slot_id, name=member.name, role=member.role, color=(1, 2, 3),
        bbox=None if visibility == "no_bbox" else (10, 20, 19, 29),
        visible_pixels=0 if visibility == "occluded" else 50,
        ideal_visible_pixels=0 if visibility == "invalid_ideal" else 100,
        occlusion_ratio=1.0 if visibility == "occluded" else 0.5,
    )
    instance_map = InstanceMapResult(
        png_bytes=b"", width=100, height=100, instances=(record,), color_to_slot={},
    )
    included = grouped or category != "dining_chair"
    if included and visibility == "invalid_ideal":
        with pytest.raises(SemanticExpectationBuildError, match="ideal visible-pixel"):
            _visible_core_furniture_expectations(
                room_type="dining_room", furniture_layout=layout, instance_map=instance_map,
            )
        return
    result = _visible_core_furniture_expectations(
        room_type="dining_room", furniture_layout=layout, instance_map=instance_map,
    )
    if included and visibility == "visible":
        assert len(result) == 1
        assert result[0].category == (label if grouped else member.name)
        assert result[0].instance_id == member.slot_id
        assert result[0].visible_ratio == 0.5
        assert result[0].bbox == (0.1, 0.2, 0.2, 0.3)
    else:
        assert result == ()


def _built_expectation(
    provider_input: tuple[int, int] = (128, 128),
) -> SemanticExpectationV1:
    model = _spatial_model()
    layout = _layout()
    contract = SizeContract(
        logical_viewport=provider_input,
        provider_input=provider_input,
        requested_output=(1024, 1024),
        resize_policy_version="resize-policy-v1",
    )
    bundle = build_control_bundle(
        spatial_model=model,
        room_type="living_room",
        size_contract=contract,
        room_id="room-living",
        camera_xy=CAMERA_XY,
        camera_eye_height_m=1.6,
        camera_target_height_m=1.0,
        camera_fov_horizontal_deg=65.0,
        furniture_layout=layout,
        furniture_style="semantic_footprint_v1",
        scene_spec_hash=HASHES["scene_spec_hash"],
        camera_hash=HASHES["camera_hash"],
        layout_hash=HASHES["layout_hash"],
    )
    instance = render_instance_map(
        model,
        "living_room",
        layout,
        *provider_input,
        room_id="room-living",
        camera_xy=CAMERA_XY,
        camera_eye_height_m=1.6,
        camera_target_height_m=1.0,
        camera_fov_horizontal_deg=65.0,
    )
    assert instance is not None
    return build_semantic_expectation(
        spatial_model=model,
        room_type="living_room",
        room_id="room-living",
        furniture_layout=layout,
        control_bundle=bundle,
        instance_map=instance,
        camera_xy=CAMERA_XY,
    )


def test_builder_uses_same_view_openings_and_core_furniture_only() -> None:
    expectation = _built_expectation()
    model = _spatial_model()
    room = model.rooms[0]
    projected = visible_openings(model, room, 128, 128, camera_xy=CAMERA_XY)

    assert {opening.id for opening in expectation.visible_openings} == {
        opening.id for opening in projected if opening.kind in {"door", "window"}
    }
    assert expectation.visible_openings
    assert all(opening.bbox is not None for opening in projected)
    assert [item.category for item in expectation.visible_core_furniture] == ["沙发"]
    furniture = expectation.visible_core_furniture[0]
    assert 0 < furniture.visible_ratio <= 1
    assert 0 <= furniture.occlusion_ratio <= 1
    assert expectation.camera.primary_vanishing_direction in {"left", "front", "right"}
    assert expectation.camera.composition_safe_areas == ((0.05, 0.05, 0.95, 0.95),)


@pytest.mark.parametrize("provider_input", [(128, 96), (96, 128)])
def test_builder_is_deterministic_for_landscape_and_portrait(
    provider_input: tuple[int, int],
) -> None:
    first = _built_expectation(provider_input)
    second = _built_expectation(provider_input)

    assert compute_semantic_expectation_hash(first) == compute_semantic_expectation_hash(second)


def test_builder_rejects_instance_map_dimension_mismatch() -> None:
    model = _spatial_model()
    layout = _layout()
    contract = SizeContract(
        logical_viewport=(128, 128),
        provider_input=(128, 128),
        requested_output=(1024, 1024),
        resize_policy_version="resize-policy-v1",
    )
    bundle = build_control_bundle(
        spatial_model=model,
        room_type="living_room",
        size_contract=contract,
        room_id="room-living",
        camera_xy=CAMERA_XY,
        camera_eye_height_m=1.6,
        camera_target_height_m=1.0,
        camera_fov_horizontal_deg=65.0,
        scene_spec_hash=HASHES["scene_spec_hash"],
        camera_hash=HASHES["camera_hash"],
        layout_hash=HASHES["layout_hash"],
    )
    instance = render_instance_map(
        model,
        "living_room",
        layout,
        128,
        128,
        room_id="room-living",
        camera_xy=CAMERA_XY,
        camera_eye_height_m=1.6,
        camera_target_height_m=1.0,
        camera_fov_horizontal_deg=65.0,
    )
    assert instance is not None
    with pytest.raises(SemanticExpectationBuildError, match="dimensions"):
        build_semantic_expectation(
            spatial_model=model,
            room_type="living_room",
            room_id="room-living",
            furniture_layout=layout,
            control_bundle=bundle,
            instance_map=replace(instance, width=127),
            camera_xy=CAMERA_XY,
        )


def test_core_furniture_category_rules_are_versioned_and_fail_closed() -> None:
    assert core_furniture_categories_for_room("客厅") == core_furniture_categories_for_room(
        "living_room"
    )
    assert core_furniture_categories_for_room("living_room") == frozenset(
        {"沙发", "电视柜", "茶几", "餐桌"}
    )
    assert core_furniture_categories_for_room("主卧") == core_furniture_categories_for_room(
        "master_bedroom"
    )
    assert core_furniture_categories_for_room("unknown_room") == frozenset()
