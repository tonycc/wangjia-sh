"""户型方案自动取景：小房间兜底与「换个角度」候选（2026-10-12）。"""

from __future__ import annotations

import math

from app.domains.rendering.control_maps import SpatialModel
from app.domains.rendering.layout_model import FurnitureItem, FurnitureLayout
from app.domains.rendering.perspective import (
    camera_obstacles_for_layout,
    structural_camera_obstacles,
    validate_user_camera,
)
from app.domains.scenes.plan_camera import (
    EYE_HEIGHT_MM,
    FOV_HORIZONTAL_DEG,
    TARGET_HEIGHT_MM,
    auto_camera,
    auto_cameras,
)
from tests.domains.scenes.conftest import rect_room


def _item(slot: str, category: str, x: float, y: float, w: int, d: int, h: int, deg: float):
    return FurnitureItem(
        slot_id=slot, name=category, role=category, x_mm=x, y_mm=y,
        width_mm=w, depth_mm=d, height_mm=h, orientation_deg=deg, required_category=category,
    )


def _model(room) -> SpatialModel:
    return SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[])


def _assert_valid(room, layout, camera) -> None:
    obstacles = [
        *camera_obstacles_for_layout(layout),
        *structural_camera_obstacles(_model(room), room),
    ]
    reason = validate_user_camera(
        (camera.eye, camera.target),
        room.polygon,
        eye_height_mm=EYE_HEIGHT_MM,
        target_height_mm=TARGET_HEIGHT_MM,
        fov_horizontal_deg=camera.fov_horizontal_deg,
        obstacles=obstacles,
    )
    assert reason is None


def test_small_bathroom_falls_back_to_relaxed_search() -> None:
    # 1.5 m × 1.6 m 卫生间：标准约束的站位（离墙 ≥300 mm）到各注视点都不足 1.1 m，
    # 达不到 1.2 m 的要求，此前返回 no_safe_camera。
    room = rect_room("room-bath", "卫生间", 1500.0, 1600.0)
    layout = FurnitureLayout(
        room_id=room.id, structure_hash="h", origin_world_x=0.0, origin_world_y=0.0,
        items=[
            _item("bath:toilet:0", "toilet", 400.0, 1250.0, 400, 700, 780, -90.0),
            _item("bath:washbasin:0", "washbasin", 1150.0, 1350.0, 600, 500, 850, -90.0),
        ],
    )

    cameras = auto_cameras(room, _model(room), layout, "bathroom", limit=3)

    assert cameras
    first = cameras[0]
    assert first.fov_horizontal_deg == 74.0
    assert math.dist(first.eye, first.target) >= 600
    for camera in cameras:
        _assert_valid(room, layout, camera)
    assert auto_camera(room, _model(room), layout, "bathroom") == first


def test_regular_room_keeps_standard_first_camera() -> None:
    # 标准约束有结果时，自动取景（第一个候选）不受兜底影响。
    room = rect_room("room-bed", "主卧", 4000.0, 4500.0)
    layout = FurnitureLayout(
        room_id=room.id, structure_hash="h", origin_world_x=0.0, origin_world_y=0.0,
        items=[_item("bed:bed:0", "bed", 2000.0, 3450.0, 1800, 2100, 500, -90.0)],
    )

    single = auto_camera(room, _model(room), layout, "bedroom")
    cameras = auto_cameras(room, _model(room), layout, "bedroom", limit=4)

    assert single.fov_horizontal_deg == FOV_HORIZONTAL_DEG
    assert cameras[0] == single
    assert len(cameras) >= 2
    for camera in cameras:
        _assert_valid(room, layout, camera)
