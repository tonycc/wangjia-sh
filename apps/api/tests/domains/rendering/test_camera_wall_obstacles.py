import math

import pytest

from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
    WallGeometry,
)
from app.domains.rendering.furniture_layout import FurnitureLayout
from app.domains.rendering.perspective import CameraPlacementError
from app.domains.rendering.viewport_contract import build_camera_viewport_contract


def _viewport(
    camera_xy, *, wall_points=None, wall_curve_type="LS2", openings=(),
    eye_height=1400, target_height=1000, room_size=(5000, 4000),
):
    width, depth = room_size
    room = RoomGeometry(
        id="room", name="卧室", room_type="bedroom", area=width * depth / 1e6,
        polygon=[Point2D(0, 0), Point2D(width, 0), Point2D(width, depth), Point2D(0, depth)],
    )
    wall = WallGeometry(
        id="partition", curve_type=wall_curve_type, thickness=240,
        points=wall_points or [Point2D(0, 2000), Point2D(5000, 2000)],
    )
    return build_camera_viewport_contract(
        room=room,
        spatial_model=SpatialModel([room], [wall], list(openings), []),
        layout=FurnitureLayout(
            room_id=room.id, items=[], structure_hash="a" * 64,
            origin_world_x=0, origin_world_y=0,
        ),
        structure_hash="a" * 64, layout_revision=0,
        camera_preset_id="user-selected-v1:room", camera_xy=camera_xy,
        eye_height_mm=eye_height, target_height_mm=target_height, fov_horizontal_deg=68,
    )


@pytest.mark.parametrize("camera_xy", [
    ((4400, 3000), (2500, 1400)),
    ((4000, 3600), (4000, 2000)),
])
def test_viewport_rejects_camera_inside_or_looking_through_partition(camera_xy):
    with pytest.raises(CameraPlacementError):
        _viewport(camera_xy, wall_points=[Point2D(3000, 3000), Point2D(5000, 3000)])


def test_viewport_accepts_camera_in_front_of_partition():
    viewport = _viewport(
        ((1200, 3600), (2500, 1400)),
        wall_points=[Point2D(3000, 3000), Point2D(5000, 3000)],
    )
    assert viewport.eye_mm.x == 1200


@pytest.mark.parametrize(("kind", "sill", "head"), [("door", 0, 2100), ("window", 900, 2200)])
def test_viewport_keeps_sightline_through_real_opening(kind, sill, head):
    opening = OpeningGeometry(
        id="opening", kind=kind, host_ids=["partition"],
        points=[Point2D(1800, 2000), Point2D(3200, 2000)], sill_mm=sill, head_mm=head,
    )
    viewport = _viewport(((2500, 3200), (2500, 800)), openings=[opening])
    assert viewport.target_mm.z == 800


def test_window_sill_still_blocks_camera_standing_in_window():
    opening = OpeningGeometry(
        id="window", kind="window", host_ids=["partition"],
        points=[Point2D(1800, 2000), Point2D(3200, 2000)], sill_mm=900, head_mm=2200,
    )
    with pytest.raises(CameraPlacementError):
        _viewport(((2500, 2000), (2500, 800)), openings=[opening])


def test_downward_sightline_uses_height_at_window_instead_of_target_height():
    opening = OpeningGeometry(
        id="window", kind="window", host_ids=["partition"],
        points=[Point2D(1800, 2000), Point2D(3200, 2000)], sill_mm=900, head_mm=2200,
    )
    viewport = _viewport(
        ((2500, 3200), (2500, 800)), openings=[opening], eye_height=1800, target_height=300,
    )
    assert viewport.target_mm.y == 300


def test_wall_above_low_opening_blocks_sightline():
    opening = OpeningGeometry(
        id="window", kind="window", host_ids=["partition"],
        points=[Point2D(1800, 2000), Point2D(3200, 2000)], sill_mm=300, head_mm=1200,
    )
    with pytest.raises(CameraPlacementError):
        _viewport(
            ((2500, 3200), (2500, 800)), openings=[opening], eye_height=1800, target_height=1400,
        )


def test_opening_on_other_wall_does_not_remove_partition():
    opening = OpeningGeometry(
        id="door", kind="door", host_ids=["other-wall"],
        points=[Point2D(1800, 2000), Point2D(3200, 2000)], sill_mm=0, head_mm=2100,
    )
    with pytest.raises(CameraPlacementError):
        _viewport(((2500, 3200), (2500, 800)), openings=[opening])


def test_wall_crossing_room_with_all_vertices_outside_is_still_obstacle():
    with pytest.raises(CameraPlacementError):
        _viewport(
            ((2500, 3200), (2500, 800)),
            wall_points=[Point2D(-1000, 2000), Point2D(6000, 2000)],
        )


def test_opening_across_wall_samples_does_not_get_filled_by_segment_end_caps():
    opening = OpeningGeometry(
        id="door", kind="door", host_ids=["partition"],
        points=[Point2D(1800, 2000), Point2D(3200, 2000)], sill_mm=0, head_mm=2100,
    )
    viewport = _viewport(
        ((2500, 3200), (2500, 800)), openings=[opening],
        wall_points=[Point2D(0, 2000), Point2D(2500, 2000), Point2D(5000, 2000)],
    )
    assert viewport.eye_mm.x == 2500


def test_arc_wall_window_remains_open_across_sampled_segments():
    def arc_point(angle):
        return Point2D(4000 + 4000 * math.cos(angle), 4000 + 4000 * math.sin(angle))

    opening = OpeningGeometry(
        id="window", kind="window", host_ids=["partition"],
        points=[arc_point(0), arc_point(math.pi / 6)], sill_mm=900, head_mm=2200,
    )
    viewport = _viewport(
        ((8800, 4300), (7000, 4300)), openings=[opening], room_size=(10000, 10000),
        wall_points=[arc_point(index * math.pi / 36) for index in range(19)],
        wall_curve_type="ARC2",
    )
    assert viewport.eye_mm.x == 8800
