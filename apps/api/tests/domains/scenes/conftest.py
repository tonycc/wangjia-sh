"""SceneSpec 测试夹具：矩形房、L 形房、门窗与布局。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace

import pytest

from app.domains.rendering.control_bundle import (
    CONTROL_BUNDLE_SCHEMA_VERSION,
    CONTROL_RENDERER_VERSION,
)
from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
    StructuralElementGeometry,
    WallGeometry,
)
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.perspective import CAMERA_CONTRACT_VERSION
from app.domains.rendering.prompt import (
    RENDER_PROMPT_TEMPLATE_HASH,
    RENDER_PROMPT_TEMPLATE_VERSION,
)
from app.domains.rendering.semantic_map import SEMANTIC_PALETTE_VERSION
from app.domains.rendering.viewport_contract import (
    CAMERA_VIEWPORT_CONTRACT_VERSION,
    build_camera_viewport_contract,
    render_size_contract,
)
from app.domains.scenes.builder import SceneSpecBuildInput
from app.domains.scenes.schemas_v2 import FrozenInputContractV2


def rect_room(
    room_id: str = "room-living",
    name: str = "客厅",
    w: float = 5000.0,
    d: float = 4000.0,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
) -> RoomGeometry:
    return RoomGeometry(
        id=room_id,
        name=name,
        room_type="living_room",
        area=w * d / 1e6,
        polygon=[
            Point2D(origin_x, origin_y),
            Point2D(origin_x + w, origin_y),
            Point2D(origin_x + w, origin_y + d),
            Point2D(origin_x, origin_y + d),
        ],
    )


def l_shaped_room(room_id: str = "room-l") -> RoomGeometry:
    # L 形：外轮廓点序保留几何语义（不可全量排序）
    return RoomGeometry(
        id=room_id,
        name="客厅",
        room_type="living_room",
        area=18.0,
        polygon=[
            Point2D(0, 0),
            Point2D(6000, 0),
            Point2D(6000, 3000),
            Point2D(3000, 3000),
            Point2D(3000, 5000),
            Point2D(0, 5000),
        ],
    )


def rect_spatial_model(
    *,
    room: RoomGeometry | None = None,
    shuffle_openings: bool = False,
) -> SpatialModel:
    room = room or rect_room()
    walls = [
        WallGeometry(
            id="wall-s", curve_type="line",
            points=[room.polygon[0], room.polygon[1]], thickness=120.0,
        ),
        WallGeometry(
            id="wall-e", curve_type="line",
            points=[room.polygon[1], room.polygon[2]], thickness=120.0,
        ),
        WallGeometry(
            id="wall-n", curve_type="line",
            points=[room.polygon[2], room.polygon[3]], thickness=120.0,
        ),
        WallGeometry(
            id="wall-w", curve_type="line",
            points=[room.polygon[3], room.polygon[0]], thickness=120.0,
        ),
    ]
    openings = [
        OpeningGeometry(
            id="door-1", kind="door",
            points=[Point2D(room.polygon[0].x + 500, room.polygon[0].y),
                    Point2D(room.polygon[0].x + 1400, room.polygon[0].y)],
            host_ids=["wall-s"],
        ),
        OpeningGeometry(
            id="window-1", kind="window",
            points=[Point2D(room.polygon[2].x - 2000, room.polygon[2].y),
                    Point2D(room.polygon[2].x - 500, room.polygon[2].y)],
            host_ids=["wall-n"],
        ),
    ]
    if shuffle_openings:
        openings = list(reversed(openings))
    return SpatialModel(
        rooms=[room],
        walls=walls,
        openings=openings,
        structural_elements=[
            StructuralElementGeometry(
                id="pillar-1",
                kind="pillar",
                polygon=[
                    Point2D(room.polygon[0].x + 100, room.polygon[0].y + 100),
                    Point2D(room.polygon[0].x + 300, room.polygon[0].y + 100),
                    Point2D(room.polygon[0].x + 300, room.polygon[0].y + 300),
                    Point2D(room.polygon[0].x + 100, room.polygon[0].y + 300),
                ],
            )
        ],
    )


def sample_layout(
    room: RoomGeometry,
    structure_hash: str = "struct-hash-1",
    *,
    revision: int = 0,
    items: list[FurnitureItem] | None = None,
) -> FurnitureLayout:
    xs = [p.x for p in room.polygon]
    ys = [p.y for p in room.polygon]
    origin_x, origin_y = min(xs), min(ys)
    if items is None:
        items = [
            FurnitureItem(
                slot_id=f"{room.id}:primary:0",
                name="沙发",
                role="primary",
                x_mm=2000.0,
                y_mm=800.0,
                width_mm=2200,
                depth_mm=900,
                height_mm=800,
                orientation_deg=90.0,
            ),
            FurnitureItem(
                slot_id=f"{room.id}:central:0",
                name="茶几",
                role="central",
                x_mm=2000.0,
                y_mm=1800.0,
                width_mm=1200,
                depth_mm=600,
                height_mm=450,
                orientation_deg=90.0,
            ),
        ]
    return FurnitureLayout(
        room_id=room.id,
        items=items,
        structure_hash=structure_hash,
        origin_world_x=origin_x,
        origin_world_y=origin_y,
        layout_revision=revision,
    )


def current_v2_input(inp: SceneSpecBuildInput) -> SceneSpecBuildInput:
    """为测试输入绑定当前完整用户相机。"""
    room = next(room for room in inp.spatial_model.rooms if room.id == inp.target_room_id)
    viewport = build_camera_viewport_contract(
        room=room,
        spatial_model=inp.spatial_model,
        layout=inp.furniture_layout,
        structure_hash=inp.structure_hash,
        layout_revision=inp.furniture_layout.layout_revision,
        camera_preset_id="user-selected",
        camera_xy=((4500.0, 3500.0), (3000.0, 2500.0)),
        eye_height_mm=1600.0,
        target_height_mm=1000.0,
        fov_horizontal_deg=65.0,
    )
    return replace(inp, camera_xy=viewport.camera_xy, viewport_contract=viewport)


def current_v2_contract(inp: SceneSpecBuildInput) -> FrozenInputContractV2:
    """构造当前三图编辑链的冻结输入合同。"""
    from app.domains.rendering.control_bundle import uses_geometry_control_maps
    from app.domains.rendering.glb_rasterizer import GEOMETRY_CONTROL_RECIPE_VERSION

    size = render_size_contract()
    payload = size.to_dict()
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    layout = inp.furniture_layout
    control_renderer_version = CONTROL_RENDERER_VERSION
    return FrozenInputContractV2(
        structure_parser_version="kujiale-opening-parser-v2",
        layout_schema_version=layout.schema_version,
        layout_catalog_version=layout.catalog_version,
        layout_ruleset_version=layout.ruleset_version,
        camera_contract_version=CAMERA_CONTRACT_VERSION,
        viewport_contract_version=CAMERA_VIEWPORT_CONTRACT_VERSION,
        control_bundle_schema_version=CONTROL_BUNDLE_SCHEMA_VERSION,
        control_renderer_version=control_renderer_version,
        geometry_control_recipe_version=(
            GEOMETRY_CONTROL_RECIPE_VERSION
            if uses_geometry_control_maps(control_renderer_version)
            else None
        ),
        semantic_palette_version=SEMANTIC_PALETTE_VERSION,
        control_map_style="solid",
        furniture_control_style="semantic_footprint_v1",
        render_mode="edit",
        prompt_template_version=RENDER_PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=RENDER_PROMPT_TEMPLATE_HASH,
        size_contract=payload,
        size_contract_hash=digest,
    )


@pytest.fixture
def rect_input() -> SceneSpecBuildInput:
    room = rect_room()
    model = rect_spatial_model(room=room)
    layout = sample_layout(room)
    return SceneSpecBuildInput(
        structure_snapshot_id="snap-1",
        structure_hash="struct-hash-1",
        spatial_model=model,
        target_room_id=room.id,
        furniture_layout=layout,
        style_template_id="style-1",
        style_template_code="modern_minimal",
        style_prompt_config={"keywords": ["现代", "简约"], "mood": "明亮"},
    )
