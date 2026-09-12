"""SceneSpec Builder：来源元数据、坐标语义、不可变输入与金标准夹具。"""

from __future__ import annotations

import copy
import math
from dataclasses import replace

import pytest

from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    SpatialModel,
    WallGeometry,
)
from app.domains.rendering.furniture_layout import FurnitureItem
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.canonical import canonical_json, content_hash
from app.domains.scenes.schemas import (
    DEFAULT_CEILING_HEIGHT_MM,
    DEFAULT_EYE_HEIGHT_MM,
    DEFAULT_FOV_HORIZONTAL_DEG,
    FurnitureResolutionStatus,
    ValueSource,
)
from app.domains.scenes.validation import SceneSpecValidationError
from tests.domains.scenes.conftest import (
    l_shaped_room,
    rect_room,
    rect_spatial_model,
    sample_layout,
)


def test_build_minimal_scene_spec(rect_input: SceneSpecBuildInput) -> None:
    spec = build_scene_spec(rect_input)
    assert spec.metadata.schema_version == 1
    assert spec.metadata.structure_snapshot_id == "snap-1"
    assert spec.metadata.structure_hash == "struct-hash-1"
    assert spec.metadata.content_hash
    assert len(spec.metadata.content_hash) == 64
    assert spec.metadata.hash_algorithm == "sha256"
    assert any(room.is_target for room in spec.structure.rooms)
    assert len(spec.design.furniture_instances) == 2
    assert all(
        item.resolution_status == FurnitureResolutionStatus.UNRESOLVED
        and item.asset_id is None
        for item in spec.design.furniture_instances
    )


def test_defaults_have_system_default_source(rect_input: SceneSpecBuildInput) -> None:
    spec = build_scene_spec(rect_input)
    assert spec.assumptions.ceiling_height_mm.value == DEFAULT_CEILING_HEIGHT_MM
    assert spec.assumptions.ceiling_height_mm.source == ValueSource.SYSTEM_DEFAULT
    assert spec.assumptions.ceiling_height_mm.user_confirmed is False
    assert spec.assumptions.eye_height_mm.value == DEFAULT_EYE_HEIGHT_MM
    door = next(o for o in spec.structure.openings if o.kind == "door")
    window = next(o for o in spec.structure.openings if o.kind == "window")
    assert door.vertical_range.sill_mm.source == ValueSource.SYSTEM_DEFAULT
    assert window.vertical_range.sill_mm.source == ValueSource.SYSTEM_DEFAULT
    assert door.vertical_range.sill_mm.value != window.vertical_range.sill_mm.value


def test_opening_vertical_range_uses_structure_snapshot(
    rect_input: SceneSpecBuildInput,
) -> None:
    source_opening = replace(
        rect_input.spatial_model.openings[0],
        sill_mm=0.0,
        head_mm=2300.0,
        raw_type="FloorWindow",
        subtype="FloorWindow",
    )
    model = replace(
        rect_input.spatial_model,
        openings=[source_opening, *rect_input.spatial_model.openings[1:]],
    )
    inp = replace(rect_input, spatial_model=model)

    spec = build_scene_spec(inp)

    opening = next(item for item in spec.structure.openings if item.id == source_opening.id)
    assert opening.vertical_range.sill_mm.value == 0.0
    assert opening.vertical_range.head_mm.value == 2300.0
    assert opening.vertical_range.sill_mm.source == ValueSource.SOURCE_SNAPSHOT
    assert opening.vertical_range.head_mm.source == ValueSource.SOURCE_SNAPSHOT


def test_snapshot_thickness_keeps_source_snapshot(rect_input: SceneSpecBuildInput) -> None:
    spec = build_scene_spec(rect_input)
    wall = next(w for w in spec.structure.walls if w.thickness_mm is not None)
    assert wall.thickness_mm.source == ValueSource.SOURCE_SNAPSHOT
    assert wall.thickness_mm.value == 120.0


def test_style_is_migration_input_not_material_asset(rect_input: SceneSpecBuildInput) -> None:
    spec = build_scene_spec(rect_input)
    assert spec.design.style_source == ValueSource.STYLE_TEMPLATE
    assert "现代" in spec.design.style_keywords
    assert spec.metadata.style_template_code == "modern_minimal"
    assert spec.metadata.style_config_version


def test_furniture_world_coords_match_layout_origin(rect_input: SceneSpecBuildInput) -> None:
    room = rect_room(origin_x=10000, origin_y=20000)
    model = rect_spatial_model(room=room)
    layout = sample_layout(room)
    inp = SceneSpecBuildInput(
        structure_snapshot_id="snap-1",
        structure_hash="struct-hash-1",
        spatial_model=model,
        target_room_id=room.id,
        furniture_layout=layout,
    )
    spec = build_scene_spec(inp)
    sofa = next(i for i in spec.design.furniture_instances if i.name == "沙发")
    assert sofa.world_x_mm == pytest.approx(10000 + sofa.x_mm)
    assert sofa.world_z_mm == pytest.approx(20000 + sofa.y_mm)
    assert spec.structure.coordinate_system.unit == "mm"
    assert spec.structure.coordinate_system.plan_y_maps_to == "world_z"


def test_furniture_orientation_zero_is_plus_x_ccw(rect_input: SceneSpecBuildInput) -> None:
    """与 FurnitureLayout / 小程序约定：0=+x，俯视逆时针为正。"""
    room = rect_room()
    layout = sample_layout(
        room,
        items=[
            FurnitureItem(
                slot_id=f"{room.id}:primary:0",
                name="沙发",
                role="primary",
                x_mm=2000,
                y_mm=1000,
                width_mm=2200,
                depth_mm=900,
                height_mm=800,
                orientation_deg=0.0,
            )
        ],
    )
    inp = SceneSpecBuildInput(
        structure_snapshot_id="snap-1",
        structure_hash="struct-hash-1",
        spatial_model=rect_spatial_model(room=room),
        target_room_id=room.id,
        furniture_layout=layout,
    )
    spec = build_scene_spec(inp)
    assert spec.design.furniture_instances[0].orientation_deg == 0.0
    assert spec.structure.coordinate_system.rotation_positive == "ccw_looking_down"


def test_furniture_instance_carries_default_orientation_deg(
    rect_input: SceneSpecBuildInput,
) -> None:
    from app.domains.scenes.builder import SlotAssetResolution

    room = rect_room()
    slot_id = f"{room.id}:primary:0"
    layout = sample_layout(
        room,
        items=[
            FurnitureItem(
                slot_id=slot_id,
                name="沙发",
                role="primary",
                x_mm=2000,
                y_mm=1000,
                width_mm=2200,
                depth_mm=900,
                height_mm=800,
                orientation_deg=0.0,
            )
        ],
    )
    inp = SceneSpecBuildInput(
        structure_snapshot_id="snap-1",
        structure_hash="struct-hash-1",
        spatial_model=rect_spatial_model(room=room),
        target_room_id=room.id,
        furniture_layout=layout,
        slot_bindings={
            slot_id: SlotAssetResolution(
                asset_id="asset-sofa",
                design_asset_version_id="ver-sofa",
                resolved=True,
                default_orientation_deg=90.0,
            )
        },
    )
    spec = build_scene_spec(inp)
    sofa = spec.design.furniture_instances[0]
    assert sofa.orientation_deg == 0.0
    assert sofa.default_orientation_deg == 90.0


def test_furniture_instance_keeps_model_aware_layout_binding() -> None:
    """免费预览没有显式 slot_bindings 时也必须沿用求解阶段钉定的资产。"""
    room = rect_room()
    slot_id = f"{room.id}:primary:0"
    layout = sample_layout(
        room,
        items=[
            FurnitureItem(
                slot_id=slot_id,
                name="沙发",
                role="primary",
                x_mm=2000,
                y_mm=1000,
                width_mm=2200,
                depth_mm=900,
                height_mm=800,
                orientation_deg=0.0,
                asset_id="asset-sofa",
                default_orientation_deg=90.0,
            )
        ],
    )
    spec = build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id="snap-1",
            structure_hash="struct-hash-1",
            spatial_model=rect_spatial_model(room=room),
            target_room_id=room.id,
            furniture_layout=layout,
        )
    )

    sofa = spec.design.furniture_instances[0]
    assert sofa.asset_id == "asset-sofa"
    assert sofa.resolution_status.value == "resolved"
    assert sofa.default_orientation_deg == 90.0


def test_user_camera_override_source(rect_input: SceneSpecBuildInput) -> None:
    inp = SceneSpecBuildInput(
        structure_snapshot_id=rect_input.structure_snapshot_id,
        structure_hash=rect_input.structure_hash,
        spatial_model=rect_input.spatial_model,
        target_room_id=rect_input.target_room_id,
        furniture_layout=rect_input.furniture_layout,
        camera_xy=((1000.0, 3000.0), (3500.0, 2500.0)),
    )
    spec = build_scene_spec(inp)
    assert spec.presentation.camera.source == ValueSource.USER_OVERRIDE
    assert spec.presentation.camera.plan_eye.x == pytest.approx(1000.0)
    assert spec.presentation.camera.plan_eye.y == pytest.approx(3000.0)
    assert spec.presentation.camera.eye_mm.y == pytest.approx(DEFAULT_EYE_HEIGHT_MM)
    assert spec.presentation.camera.target_mm.y == pytest.approx(
        DEFAULT_EYE_HEIGHT_MM * 0.8
    )


def test_default_camera_matches_perspective_semantics(
    rect_input: SceneSpecBuildInput,
) -> None:
    from app.domains.rendering.perspective import (
        camera_for_room,
        camera_obstacles_for_layout,
        structural_camera_obstacles,
    )

    spec = build_scene_spec(rect_input)
    room = rect_input.spatial_model.rooms[0]
    cam = camera_for_room(
        room,
        1280,
        1280,
        obstacles=[
            *camera_obstacles_for_layout(rect_input.furniture_layout),
            *structural_camera_obstacles(rect_input.spatial_model, room),
        ],
    )
    assert spec.presentation.camera.source == ValueSource.SYSTEM_DEFAULT
    assert spec.presentation.camera.eye_mm.x == pytest.approx(cam.eye[0] * 1000, abs=0.5)
    assert spec.presentation.camera.eye_mm.y == pytest.approx(cam.eye[1] * 1000, abs=0.5)
    assert spec.presentation.camera.eye_mm.z == pytest.approx(cam.eye[2] * 1000, abs=0.5)
    assert abs(
        float(spec.presentation.camera.fov_horizontal_deg.value)
        - math.degrees(cam.fov_horizontal_rad)
    ) < 0.05 or abs(
        float(spec.presentation.camera.fov_horizontal_deg.value) - DEFAULT_FOV_HORIZONTAL_DEG
    ) < 0.05


def test_builder_does_not_mutate_inputs(rect_input: SceneSpecBuildInput) -> None:
    model_before = copy.deepcopy(rect_input.spatial_model)
    layout_before = copy.deepcopy(rect_input.furniture_layout)
    build_scene_spec(rect_input)
    assert rect_input.spatial_model == model_before
    assert rect_input.furniture_layout == layout_before


def test_layout_structure_hash_mismatch_rejected(rect_input: SceneSpecBuildInput) -> None:
    bad = SceneSpecBuildInput(
        structure_snapshot_id=rect_input.structure_snapshot_id,
        structure_hash="other-hash",
        spatial_model=rect_input.spatial_model,
        target_room_id=rect_input.target_room_id,
        furniture_layout=rect_input.furniture_layout,
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        build_scene_spec(bad)
    assert exc.value.code == "layout_structure_hash_mismatch"


def test_mixed_furniture_sources_are_per_slot(rect_input: SceneSpecBuildInput) -> None:
    override_slot = rect_input.furniture_layout.items[0].slot_id
    solver_slot = rect_input.furniture_layout.items[1].slot_id
    inp = SceneSpecBuildInput(
        structure_snapshot_id=rect_input.structure_snapshot_id,
        structure_hash=rect_input.structure_hash,
        spatial_model=rect_input.spatial_model,
        target_room_id=rect_input.target_room_id,
        furniture_layout=rect_input.furniture_layout,
        user_override_slot_ids=frozenset({override_slot}),
    )
    spec = build_scene_spec(inp)
    by_slot = {i.slot_id: i.source for i in spec.design.furniture_instances}
    assert by_slot[override_slot] == ValueSource.USER_OVERRIDE
    assert by_slot[solver_slot] == ValueSource.LAYOUT_SOLVER


def test_user_camera_override_does_not_confirm_fov(
    rect_input: SceneSpecBuildInput,
) -> None:
    inp = SceneSpecBuildInput(
        structure_snapshot_id=rect_input.structure_snapshot_id,
        structure_hash=rect_input.structure_hash,
        spatial_model=rect_input.spatial_model,
        target_room_id=rect_input.target_room_id,
        furniture_layout=rect_input.furniture_layout,
        camera_xy=((1000.0, 3000.0), (3500.0, 2500.0)),
    )
    spec = build_scene_spec(inp)
    assert spec.presentation.camera.source == ValueSource.USER_OVERRIDE
    assert spec.presentation.camera.fov_horizontal_deg.user_confirmed is False


def _read_golden(name: str) -> tuple[str, str]:
    from pathlib import Path

    root = Path(__file__).parent / "golden"
    canonical = (root / f"{name}.canonical.json").read_text(encoding="utf-8").rstrip("\n")
    digest = (root / f"{name}.content_hash.txt").read_text(encoding="utf-8").strip()
    return canonical, digest


def test_golden_rectangular_room_with_openings(rect_input: SceneSpecBuildInput) -> None:
    spec = build_scene_spec(rect_input)
    assert {o.kind for o in spec.structure.openings} == {"door", "window"}
    assert len(spec.structure.walls) == 4
    assert spec.design.layout_revision == 0
    # 当前规则使用独立金标准，旧冻结文件保留供向后兼容验证。
    expected_json, expected_hash = _read_golden("rect_room_current")
    assert canonical_json(spec) == expected_json
    assert spec.metadata.content_hash == expected_hash
    assert content_hash(spec) == expected_hash


def test_golden_l_shaped_room() -> None:
    room = l_shaped_room()
    walls = [
        WallGeometry(
            id=f"w{i}", curve_type="line",
            points=[room.polygon[i], room.polygon[(i + 1) % len(room.polygon)]],
            thickness=100.0,
        )
        for i in range(len(room.polygon))
    ]
    openings = [
        OpeningGeometry(
            id="door-l", kind="door",
            points=[Point2D(1000, 0), Point2D(1900, 0)],
            host_ids=["w0"],
        ),
        OpeningGeometry(
            id="window-l", kind="window",
            points=[Point2D(0, 2000), Point2D(0, 3500)],
            host_ids=["w5"],
        ),
    ]
    model = SpatialModel(
        rooms=[room], walls=walls, openings=openings, structural_elements=[],
    )
    layout = sample_layout(room)
    inp = SceneSpecBuildInput(
        structure_snapshot_id="snap-l",
        structure_hash="struct-hash-1",
        spatial_model=model,
        target_room_id=room.id,
        furniture_layout=layout,
        camera_xy=((1000.0, 2500.0), (2500.0, 2500.0)),
    )
    spec = build_scene_spec(inp)
    target = next(r for r in spec.structure.rooms if r.is_target)
    assert len(target.polygon) == 6
    # 点序保留：首点仍是 (0,0)
    assert target.polygon[0].x == 0 and target.polygon[0].y == 0
    assert spec.presentation.camera.source == ValueSource.USER_OVERRIDE
    expected_json, expected_hash = _read_golden("l_room_current")
    assert canonical_json(spec) == expected_json
    assert spec.metadata.content_hash == expected_hash
