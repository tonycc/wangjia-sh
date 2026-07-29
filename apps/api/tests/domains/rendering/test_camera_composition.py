import pytest

from app.domains.rendering.camera_composition import (
    CAMERA_COMPOSITION_VERSION,
    select_composed_camera,
)
from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
)
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.perspective import validate_user_camera_xy


def _room(
    *,
    name: str,
    room_type: str,
    width: float = 5000,
    depth: float = 4200,
) -> RoomGeometry:
    return RoomGeometry(
        id=f"room-{room_type}",
        name=name,
        room_type=room_type,
        area=width * depth / 1_000_000,
        polygon=[
            Point2D(0, 0),
            Point2D(width, 0),
            Point2D(width, depth),
            Point2D(0, depth),
        ],
    )


def _layout(room: RoomGeometry, items: list[FurnitureItem]) -> FurnitureLayout:
    return FurnitureLayout(
        room_id=room.id,
        items=items,
        structure_hash="a" * 64,
        origin_world_x=0,
        origin_world_y=0,
    )


def _item(
    slot_id: str,
    name: str,
    x: float,
    y: float,
    width: int,
    depth: int,
    height: int,
    orientation: float,
) -> FurnitureItem:
    return FurnitureItem(
        slot_id=slot_id,
        name=name,
        role="primary",
        x_mm=x,
        y_mm=y,
        width_mm=width,
        depth_mm=depth,
        height_mm=height,
        orientation_deg=orientation,
    )


def _model(
    room: RoomGeometry,
    openings: list[OpeningGeometry] | None = None,
) -> SpatialModel:
    return SpatialModel(
        rooms=[room],
        walls=[],
        openings=openings or [],
        structural_elements=[],
    )


def test_bedroom_keeps_bed_complete_front_facing_and_not_full_frame() -> None:
    room = _room(name="次卧", room_type="bedroom")
    layout = _layout(
        room,
        [
            _item("bed", "双人床", 2700, 3000, 1800, 2000, 500, -90),
            _item("wardrobe", "衣柜", 500, 2100, 2200, 600, 2200, 0),
            _item("nightstand", "床头柜", 3900, 3400, 500, 400, 500, -90),
        ],
    )

    selection = select_composed_camera(
        room=room,
        spatial_model=_model(room),
        layout=layout,
        width=1200,
        height=800,
    )

    assert selection.composition_version == CAMERA_COMPOSITION_VERSION
    assert selection.metrics.hero_name == "双人床"
    assert selection.metrics.hero_fully_framed
    assert not selection.metrics.hero_occluded
    assert 0.025 <= selection.metrics.hero_screen_ratio <= 0.52
    assert selection.metrics.hero_facing_score >= -0.15
    assert selection.metrics.furniture_area_framed_ratio > 0.5


@pytest.mark.parametrize(
    ("name", "room_type", "items", "expected_hero"),
    [
        (
            "客餐厅",
            "living_room",
            [
                _item("sofa", "三人沙发", 2500, 3200, 2200, 900, 800, -90),
                _item("table", "餐桌", 4100, 1800, 1400, 800, 750, 180),
            ],
            "三人沙发",
        ),
        (
            "卫生间",
            "bathroom",
            [
                _item("basin", "洗手台", 500, 900, 800, 500, 800, 0),
                _item("toilet", "马桶", 1500, 1600, 400, 700, 750, 180),
                _item("shower", "淋浴", 2350, 3100, 900, 900, 2000, -90),
            ],
            "洗手台",
        ),
        (
            "餐厅",
            "dining_room",
            [_item("table", "餐桌", 2500, 2200, 1400, 800, 750, -90)],
            "餐桌",
        ),
        (
            "衣帽间",
            "wardrobe_room",
            [_item("wardrobe", "衣柜", 2500, 700, 2200, 600, 2200, 90)],
            "衣柜",
        ),
        (
            "卫生间",
            "bathroom",
            [_item("toilet", "马桶", 2500, 2200, 400, 700, 750, -90)],
            "马桶",
        ),
        (
            "卫生间",
            "bathroom",
            [_item("shower", "淋浴", 2500, 2200, 900, 900, 2000, -90)],
            "淋浴",
        ),
    ],
)
def test_room_type_uses_explainable_hero_proxy(
    name: str,
    room_type: str,
    items: list[FurnitureItem],
    expected_hero: str,
) -> None:
    room = _room(name=name, room_type=room_type)

    selection = select_composed_camera(
        room=room,
        spatial_model=_model(room),
        layout=_layout(room, items),
        width=1200,
        height=800,
    )

    assert selection.metrics.hero_name == expected_hero
    assert selection.metrics.hero_fully_framed


def test_window_is_only_tiebreaker_and_does_not_drop_hero() -> None:
    room = _room(name="主卧", room_type="bedroom")
    layout = _layout(
        room,
        [_item("bed", "双人床", 2800, 3000, 1800, 2000, 500, -90)],
    )
    window = OpeningGeometry(
        id="window-opposite",
        kind="window",
        points=[Point2D(0, 500), Point2D(0, 2200)],
        host_ids=[],
        sill_mm=900,
        head_mm=2200,
    )

    selection = select_composed_camera(
        room=room,
        spatial_model=_model(room, [window]),
        layout=layout,
        width=1200,
        height=800,
    )

    assert selection.metrics.hero_fully_framed
    assert selection.metrics.hero_screen_ratio <= 0.52


def test_small_room_returns_safe_degradation_reason() -> None:
    room = _room(
        name="卫生间",
        room_type="bathroom",
        width=2200,
        depth=1900,
    )
    layout = _layout(
        room,
        [
            _item("basin", "洗手台", 450, 500, 700, 450, 800, 0),
            _item("toilet", "马桶", 1350, 1050, 400, 700, 750, 180),
        ],
    )

    selection = select_composed_camera(
        room=room,
        spatial_model=_model(room),
        layout=layout,
        width=1200,
        height=800,
    )
    camera_xy = (
        (selection.camera.eye[0] * 1000, selection.camera.eye[2] * 1000),
        (selection.camera.target[0] * 1000, selection.camera.target[2] * 1000),
    )

    assert selection.reason_code in {
        "preferred_distance_relaxed",
        "furniture_clearance_relaxed",
        "hero_framing_relaxed",
    }
    assert validate_user_camera_xy(camera_xy, room.polygon) is None


def test_selection_is_deterministic() -> None:
    room = _room(name="客厅", room_type="living_room")
    layout = _layout(
        room,
        [_item("sofa", "三人沙发", 2500, 3200, 2200, 900, 800, -90)],
    )
    kwargs = {
        "room": room,
        "spatial_model": _model(room),
        "layout": layout,
        "width": 1200,
        "height": 800,
    }

    first = select_composed_camera(**kwargs)
    second = select_composed_camera(**kwargs)

    assert first == second


def test_user_override_keeps_xy_and_reuses_composition_height() -> None:
    room = _room(name="次卧", room_type="bedroom")
    layout = _layout(
        room,
        [_item("bed", "双人床", 2800, 3000, 1800, 2000, 500, -90)],
    )

    selection = select_composed_camera(
        room=room,
        spatial_model=_model(room),
        layout=layout,
        width=1200,
        height=800,
        camera_xy=((700, 700), (2800, 2800)),
    )

    assert selection.reason_code == "user_override"
    assert selection.camera.eye[0] == pytest.approx(0.7)
    assert selection.camera.eye[2] == pytest.approx(0.7)
    assert selection.camera.target[0] == pytest.approx(2.8)
    assert selection.camera.target[2] == pytest.approx(2.8)
    assert selection.camera.target[1] == pytest.approx(0.75)
