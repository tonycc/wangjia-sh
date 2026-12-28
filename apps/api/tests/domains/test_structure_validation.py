import math

from app.domains.floorplans.spatial_model import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.structure_validation import (
    STRUCTURE_ROOM_INVALID,
    structure_snapshot_source,
    validate_room,
    validate_spatial_model,
)


def _room(room_id: str, polygon: list[Point2D]) -> RoomGeometry:
    return RoomGeometry(id=room_id, name="房", room_type="living_room", area=None, polygon=polygon)


def _square(size: float = 4000.0) -> list[Point2D]:
    return [Point2D(0, 0), Point2D(size, 0), Point2D(size, size), Point2D(0, size)]


def _model(rooms: list[RoomGeometry]) -> SpatialModel:
    return SpatialModel(rooms=rooms, walls=[], openings=[], structural_elements=[])


def test_valid_square_room_passes() -> None:
    assert validate_room(_room("r1", _square())) is None


def test_fewer_than_three_points_invalid() -> None:
    assert validate_room(_room("r1", [Point2D(0, 0), Point2D(1000, 0)])) == STRUCTURE_ROOM_INVALID


def test_collinear_polygon_invalid() -> None:
    collinear = [Point2D(0, 0), Point2D(1000, 0), Point2D(2000, 0)]
    assert validate_room(_room("r1", collinear)) == STRUCTURE_ROOM_INVALID


def test_area_below_threshold_invalid() -> None:
    # 100mm x 100mm = 1e4 mm² < 0.5 m² 阈值
    tiny = [Point2D(0, 0), Point2D(100, 0), Point2D(100, 100), Point2D(0, 100)]
    assert validate_room(_room("r1", tiny)) == STRUCTURE_ROOM_INVALID


def test_nan_coordinate_invalid() -> None:
    poly = [Point2D(0, 0), Point2D(4000, 0), Point2D(4000, math.nan), Point2D(0, 4000)]
    assert validate_room(_room("r1", poly)) == STRUCTURE_ROOM_INVALID


def test_inf_coordinate_invalid() -> None:
    poly = [Point2D(0, 0), Point2D(math.inf, 0), Point2D(4000, 4000), Point2D(0, 4000)]
    assert validate_room(_room("r1", poly)) == STRUCTURE_ROOM_INVALID


def test_out_of_scale_coordinate_invalid() -> None:
    poly = [Point2D(0, 0), Point2D(2e7, 0), Point2D(2e7, 4000), Point2D(0, 4000)]
    assert validate_room(_room("r1", poly)) == STRUCTURE_ROOM_INVALID


def test_validate_spatial_model_mixed_rooms() -> None:
    valid = _room("ok", _square())
    invalid = _room("bad", [Point2D(0, 0), Point2D(100, 0), Point2D(100, 100), Point2D(0, 100)])
    result = validate_spatial_model(_model([valid, invalid]))

    assert result.is_usable is True
    assert result.total_rooms == 2
    assert result.valid_room_ids == {"ok"}
    assert result.issues == {"bad": STRUCTURE_ROOM_INVALID}


def test_validate_spatial_model_all_invalid_not_usable() -> None:
    tiny = [Point2D(0, 0), Point2D(100, 0), Point2D(100, 100), Point2D(0, 100)]
    result = validate_spatial_model(_model([_room("bad", tiny)]))

    assert result.is_usable is False
    assert result.valid_room_ids == set()


def test_validate_spatial_model_empty_not_usable() -> None:
    result = validate_spatial_model(_model([]))

    assert result.is_usable is False
    assert result.total_rooms == 0


def test_structure_snapshot_source_maps_fields() -> None:
    class _Snap:
        rooms = [{"roomId": "r1"}]
        walls = [{"w": 1}]
        openings = [{"o": 1}]
        element_mesh_summary = [{"e": 1}]

    source = structure_snapshot_source(_Snap())

    assert source == {
        "roomInfoList": [{"roomId": "r1"}],
        "wallProfile": [{"w": 1}],
        "holeInfoList": [{"o": 1}],
        "elementMeshInfoList": [{"e": 1}],
    }
