"""W9.6 墙体编辑领域与服务的可执行规格。"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanNotFoundError, FloorPlanService
from app.integrations.kujiale.schemas import (
    KujialeFloorPlanDetail,
    KujialeStructureMesh,
)


def _point(x: float, y: float) -> dict[str, float]:
    return {"x": x, "y": y}


def _line(start: tuple[float, float], end: tuple[float, float]) -> dict[str, Any]:
    return {
        "tp": "LS2",
        "p0": _point(*start),
        "p1": _point(*end),
    }


def _loop(points: list[tuple[float, float]]) -> dict[str, Any]:
    closed = [*points, points[0]]
    return {
        "curves": [
            _line(closed[index], closed[index + 1])
            for index in range(len(points))
        ]
    }


def _wall(
    wall_id: str,
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    room_ids: list[str],
    load_bearing: bool | None,
    exterior: bool = False,
    curve_type: str = "LS2",
) -> dict[str, Any]:
    location = _line(start, end)
    location["tp"] = curve_type
    return {
        "id": wall_id,
        "wallId": wall_id,
        "tp": "wall",
        "location": location,
        "start": list(start),
        "end": list(end),
        "thickness": 200,
        "load_bearing": load_bearing,
        "is_exterior": exterior,
        "adjacent_room_ids": room_ids,
    }


def _two_room_snapshot(*, split_x: float = 4000) -> dict[str, Any]:
    left_points = [(0, 0), (split_x, 0), (split_x, 4000), (0, 4000)]
    right_points = [
        (split_x, 0),
        (8000, 0),
        (8000, 4000),
        (split_x, 4000),
    ]
    return {
        "id": "snapshot-source",
        "floor_plan_snapshot_id": "floorplan-source",
        "rooms": [
            {
                "roomId": "room-left",
                "name": "客厅",
                "roomType": "living_room",
                "area": split_x * 4000 / 1_000_000,
                "roomContour": _loop(left_points),
            },
            {
                "roomId": "room-right",
                "name": "餐厅",
                "roomType": "dining_room",
                "area": (8000 - split_x) * 4000 / 1_000_000,
                "roomContour": _loop(right_points),
            },
        ],
        "walls": [
            _wall(
                "wall-left",
                (0, 0),
                (0, 4000),
                room_ids=["room-left"],
                load_bearing=True,
                exterior=True,
            ),
            _wall(
                "wall-right",
                (8000, 0),
                (8000, 4000),
                room_ids=["room-right"],
                load_bearing=True,
                exterior=True,
            ),
            _wall(
                "wall-bottom-left",
                (0, 0),
                (split_x, 0),
                room_ids=["room-left"],
                load_bearing=True,
                exterior=True,
            ),
            _wall(
                "wall-bottom-right",
                (split_x, 0),
                (8000, 0),
                room_ids=["room-right"],
                load_bearing=True,
                exterior=True,
            ),
            _wall(
                "wall-top-left",
                (0, 4000),
                (split_x, 4000),
                room_ids=["room-left"],
                load_bearing=True,
                exterior=True,
            ),
            _wall(
                "wall-top-right",
                (split_x, 4000),
                (8000, 4000),
                room_ids=["room-right"],
                load_bearing=True,
                exterior=True,
            ),
            _wall(
                "wall-shared",
                (split_x, 0),
                (split_x, 4000),
                room_ids=["room-left", "room-right"],
                load_bearing=False,
            ),
        ],
        "openings": [
            {
                "id": "opening-shared",
                "tp": "door",
                "host_ids": ["wall-shared"],
                "start": [split_x, 1600],
                "end": [split_x, 2500],
            }
        ],
        "element_mesh_summary": [],
        "raw_snapshot_url": "mock://wall-edit/source.json",
    }


def _engine_api():
    from app.domains.floorplans.wall_editing import (
        WallEditValidationError,
        apply_wall_edit_operations,
        build_wall_edit_capabilities,
        validate_edited_structure,
    )

    return (
        WallEditValidationError,
        apply_wall_edit_operations,
        build_wall_edit_capabilities,
        validate_edited_structure,
    )


def _value(item: Any, name: str) -> Any:
    return item[name] if isinstance(item, dict) else getattr(item, name)


def _capability(snapshot: dict[str, Any], wall_id: str) -> Any:
    _, _, build_capabilities, _ = _engine_api()
    capabilities = build_capabilities(snapshot)
    return next(item for item in capabilities if _value(item, "wall_id") == wall_id)


def _result_snapshot(result: Any) -> dict[str, Any]:
    snapshot = _value(result, "structure_snapshot")
    if hasattr(snapshot, "model_dump"):
        return snapshot.model_dump(mode="python")
    return snapshot


def _operation(operation_type: str, **changes: Any) -> dict[str, Any]:
    operation = {
        "operation_id": f"operation-{operation_type.lower()}",
        "type": operation_type,
        "wall_id": "wall-shared",
    }
    operation.update(changes)
    return operation


def test_internal_straight_non_load_bearing_wall_is_editable() -> None:
    capability = _capability(_two_room_snapshot(), "wall-shared")

    assert _value(capability, "editable") is True
    assert _value(capability, "blocked_reason") is None
    assert set(_value(capability, "allowed_operations")) == {
        "MOVE_WALL",
        "DELETE_WALL",
    }
    assert _value(capability, "adjacent_room_ids") == ["room-left", "room-right"]


@pytest.mark.parametrize(
    ("mutate", "expected_reason"),
    [
        (lambda wall, snapshot: wall.update(is_exterior=True), "EXTERIOR_WALL"),
        (
            lambda wall, snapshot: wall["location"].update(tp="ARC2"),
            "CURVED_OR_UNSUPPORTED_WALL",
        ),
        (lambda wall, snapshot: wall.update(load_bearing=True), "LOAD_BEARING_WALL"),
        (lambda wall, snapshot: wall.update(load_bearing=None), "UNKNOWN_LOAD_BEARING"),
        (
            lambda wall, snapshot: wall.update(adjacent_room_ids=["room-left"]),
            "INVALID_ADJACENCY",
        ),
        (
            lambda wall, snapshot: snapshot["element_mesh_summary"].append(
                {
                    "id": "pillar-shared",
                    "tp": "pillar",
                    "polygon": [
                        [3900, 1800],
                        [4100, 1800],
                        [4100, 2200],
                        [3900, 2200],
                    ],
                }
            ),
            "STRUCTURAL_ELEMENT_CONFLICT",
        ),
    ],
)
def test_wall_capability_rejects_unsafe_or_unsupported_walls(
    mutate,
    expected_reason: str,
) -> None:
    snapshot = _two_room_snapshot()
    wall = next(item for item in snapshot["walls"] if item["id"] == "wall-shared")
    mutate(wall, snapshot)

    capability = _capability(snapshot, "wall-shared")

    assert _value(capability, "editable") is False
    assert _value(capability, "allowed_operations") == []
    assert _value(capability, "blocked_reason") == expected_reason


def test_capabilities_accept_provider_collection_names() -> None:
    snapshot = _two_room_snapshot()
    snapshot["roomInfoList"] = snapshot.pop("rooms")
    snapshot["wallProfile"] = snapshot.pop("walls")
    snapshot["holeInfoList"] = snapshot.pop("openings")
    snapshot["elementMeshInfoList"] = snapshot.pop("element_mesh_summary")

    capability = _capability(snapshot, "wall-shared")

    assert _value(capability, "editable") is True


def test_move_wall_updates_connected_geometry_rooms_areas_and_opening() -> None:
    _, apply_operations, _, _ = _engine_api()
    result = apply_operations(
        _two_room_snapshot(),
        [_operation("MOVE_WALL", delta_x_mm=500, delta_y_mm=0)],
    )
    snapshot = _result_snapshot(result)
    shared = next(item for item in snapshot["walls"] if item["id"] == "wall-shared")
    opening = next(item for item in snapshot["openings"] if item["id"] == "opening-shared")
    rooms = {item["roomId"]: item for item in snapshot["rooms"]}
    bottom_left = next(
        item for item in snapshot["walls"] if item["id"] == "wall-bottom-left"
    )

    assert shared["start"] == [4500, 0]
    assert shared["end"] == [4500, 4000]
    assert bottom_left["end"] == [4500, 0]
    assert rooms["room-left"]["area"] == pytest.approx(18.0)
    assert rooms["room-right"]["area"] == pytest.approx(14.0)
    assert opening["start"][0] == 4500
    assert opening["end"][0] == 4500
    assert set(_value(result, "changed_room_ids")) == {"room-left", "room-right"}


def test_domain_engine_keeps_source_snapshot_immutable() -> None:
    _, apply_operations, _, _ = _engine_api()
    source = _two_room_snapshot()
    original = deepcopy(source)

    apply_operations(
        source,
        [_operation("MOVE_WALL", delta_x_mm=500, delta_y_mm=0)],
    )

    assert source == original


def test_move_wall_rejects_non_normal_vector() -> None:
    Error, apply_operations, _, _ = _engine_api()

    with pytest.raises(Error) as captured:
        apply_operations(
            _two_room_snapshot(),
            [_operation("MOVE_WALL", delta_x_mm=0, delta_y_mm=500)],
        )

    assert captured.value.code == "MOVE_VECTOR_NOT_NORMAL"


def test_edited_snapshot_is_consumable_by_current_spatial_model_builder() -> None:
    from app.domains.rendering.control_maps import SpatialModelBuilder

    _, apply_operations, _, _ = _engine_api()
    result = apply_operations(
        _two_room_snapshot(),
        [_operation("MOVE_WALL", delta_x_mm=500, delta_y_mm=0)],
    )
    snapshot = _result_snapshot(result)

    model = SpatialModelBuilder().build(
        {
            "roomInfoList": snapshot["rooms"],
            "wallProfile": snapshot["walls"],
            "holeInfoList": snapshot["openings"],
            "elementMeshInfoList": snapshot["element_mesh_summary"],
        }
    )

    assert {room.id for room in model.rooms} == {"room-left", "room-right"}
    assert next(wall for wall in model.walls if wall.id == "wall-shared").points[
        0
    ].x == 4500


def test_delete_wall_merges_rooms_inherits_larger_name_and_removes_opening() -> None:
    _, apply_operations, _, _ = _engine_api()
    result = apply_operations(
        _two_room_snapshot(split_x=5000),
        [_operation("DELETE_WALL", remove_hosted_openings=True)],
    )
    snapshot = _result_snapshot(result)

    assert all(item["id"] != "wall-shared" for item in snapshot["walls"])
    assert all(item["id"] != "opening-shared" for item in snapshot["openings"])
    assert len(snapshot["rooms"]) == 1
    assert snapshot["rooms"][0]["name"] == "客厅"
    assert snapshot["rooms"][0]["area"] == pytest.approx(32.0)
    assert set(_value(result, "removed_room_ids")) == {"room-left", "room-right"}
    assert _value(result, "removed_opening_ids") == ["opening-shared"]
    merged_room_id = snapshot["rooms"][0]["roomId"]
    assert all(
        set(wall["adjacent_room_ids"]) <= {merged_room_id}
        for wall in snapshot["walls"]
    )


def test_delete_wall_generates_deterministic_merged_room_id() -> None:
    _, apply_operations, _, _ = _engine_api()
    first = apply_operations(
        _two_room_snapshot(split_x=5000),
        [_operation("DELETE_WALL", remove_hosted_openings=True)],
    )
    second = apply_operations(
        _two_room_snapshot(split_x=5000),
        [_operation("DELETE_WALL", remove_hosted_openings=True)],
    )

    assert _result_snapshot(first)["rooms"][0]["roomId"] == _result_snapshot(second)[
        "rooms"
    ][0]["roomId"]


def test_delete_wall_requires_explicit_hosted_opening_confirmation() -> None:
    Error, apply_operations, _, _ = _engine_api()

    with pytest.raises(Error) as captured:
        apply_operations(
            _two_room_snapshot(),
            [_operation("DELETE_WALL", remove_hosted_openings=False)],
        )

    assert captured.value.code == "HOSTED_OPENING_CONFIRMATION_REQUIRED"


def _assert_invalid(snapshot: dict[str, Any], expected_code: str) -> None:
    Error, _, _, validate_structure = _engine_api()
    with pytest.raises(Error) as captured:
        validate_structure(snapshot)
    assert captured.value.code == expected_code


def test_validation_rejects_self_intersecting_room() -> None:
    snapshot = _two_room_snapshot()
    snapshot["rooms"][0]["roomContour"] = _loop(
        [(0, 0), (4000, 4000), (0, 4000), (4000, 0)]
    )

    _assert_invalid(snapshot, "ROOM_SELF_INTERSECTION")


def test_validation_rejects_overlapping_rooms() -> None:
    snapshot = _two_room_snapshot()
    snapshot["rooms"][1]["roomContour"] = _loop(
        [(3500, 0), (8000, 0), (8000, 4000), (3500, 4000)]
    )

    _assert_invalid(snapshot, "ROOM_OVERLAP")


def test_validation_rejects_room_below_minimum_area() -> None:
    snapshot = _two_room_snapshot()
    snapshot["rooms"][0]["roomContour"] = _loop(
        [(0, 0), (100, 0), (100, 4000), (0, 4000)]
    )

    _assert_invalid(snapshot, "ROOM_AREA_TOO_SMALL")


def test_validation_rejects_open_room_boundary() -> None:
    snapshot = _two_room_snapshot()
    snapshot["rooms"][0]["roomContour"]["curves"].pop()

    _assert_invalid(snapshot, "ROOM_BOUNDARY_NOT_CLOSED")


def test_validation_rejects_wall_below_minimum_length() -> None:
    snapshot = _two_room_snapshot()
    wall = snapshot["walls"][0]
    wall["end"] = [0, 50]
    wall["location"]["p1"] = {"x": 0, "y": 50}

    _assert_invalid(snapshot, "WALL_TOO_SHORT")


def test_validation_rejects_structural_element_conflict() -> None:
    snapshot = _two_room_snapshot()
    snapshot["element_mesh_summary"] = [
        {
            "id": "pillar-shared",
            "tp": "pillar",
            "polygon": [[3900, 1800], [4100, 1800], [4100, 2200], [3900, 2200]],
        }
    ]

    _assert_invalid(snapshot, "STRUCTURAL_ELEMENT_CONFLICT")


def test_validation_rejects_coordinate_out_of_range() -> None:
    snapshot = _two_room_snapshot()
    snapshot["walls"][0]["start"] = [100_000_000, 0]

    _assert_invalid(snapshot, "COORDINATE_OUT_OF_RANGE")


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _seed_original_snapshot(session) -> db_models.StructureSnapshot:
    payload = _two_room_snapshot()
    session.add(
        db_models.FloorPlanSnapshot(
            id="floorplan-source",
            source_plan_id="plan-source",
            city="深圳",
            community_name="示例小区",
            name="测试户型",
            area_square_meters=32,
            room_summary="2室",
        )
    )
    row = db_models.StructureSnapshot(
        id="snapshot-source",
        floor_plan_snapshot_id="floorplan-source",
        rooms=payload["rooms"],
        walls=payload["walls"],
        openings=payload["openings"],
        element_mesh_summary=payload["element_mesh_summary"],
    )
    session.add(row)
    session.commit()
    return row


def _service(session) -> FloorPlanService:
    return FloorPlanService(session, adapter=None, cache=None)


def test_service_creates_derived_snapshot_without_mutating_parent(db_session) -> None:
    source = _seed_original_snapshot(db_session)
    original = deepcopy(source.walls)

    result = _service(db_session).apply_wall_edits(
        "snapshot-source",
        user_id="user-a",
        idempotency_key="edit-request-1",
        operations=[_operation("MOVE_WALL", delta_x_mm=500, delta_y_mm=0)],
    )

    db_session.refresh(source)
    assert source.walls == original
    assert result.structure_snapshot.id != source.id
    assert result.structure_snapshot.source_structure_snapshot_id == source.id
    assert result.structure_snapshot.created_by_user_id == "user-a"
    assert result.edit_revision == 1


def test_service_scopes_derived_snapshot_to_owner(db_session) -> None:
    _seed_original_snapshot(db_session)
    result = _service(db_session).apply_wall_edits(
        "snapshot-source",
        user_id="user-a",
        idempotency_key="edit-request-owner",
        operations=[_operation("MOVE_WALL", delta_x_mm=500, delta_y_mm=0)],
    )

    with pytest.raises(FloorPlanNotFoundError):
        _service(db_session).get_wall_edit_capabilities(
            result.structure_snapshot.id,
            user_id="user-b",
        )
    assert (
        _service(db_session)
        .get_structure_snapshot(result.structure_snapshot.id, user_id="user-a")
        .id
        == result.structure_snapshot.id
    )
    with pytest.raises(FloorPlanNotFoundError):
        _service(db_session).get_structure_snapshot(
            result.structure_snapshot.id,
            user_id="user-b",
        )
    with pytest.raises(FloorPlanNotFoundError):
        _service(db_session).get_structure_layout(
            result.structure_snapshot.id,
            user_id="user-b",
        )


def test_service_replays_same_idempotent_request_and_rejects_payload_conflict(
    db_session,
) -> None:
    from app.domains.floorplans.wall_editing import WallEditConflictError

    _seed_original_snapshot(db_session)
    service = _service(db_session)
    first = service.apply_wall_edits(
        "snapshot-source",
        user_id="user-a",
        idempotency_key="edit-request-repeat",
        operations=[_operation("MOVE_WALL", delta_x_mm=500, delta_y_mm=0)],
    )
    replay = service.apply_wall_edits(
        "snapshot-source",
        user_id="user-a",
        idempotency_key="edit-request-repeat",
        operations=[_operation("MOVE_WALL", delta_x_mm=500, delta_y_mm=0)],
    )

    assert replay.structure_snapshot.id == first.structure_snapshot.id
    with pytest.raises(WallEditConflictError):
        service.apply_wall_edits(
            "snapshot-source",
            user_id="user-a",
            idempotency_key="edit-request-repeat",
            operations=[_operation("MOVE_WALL", delta_x_mm=-500, delta_y_mm=0)],
        )


def test_original_snapshot_reuse_ignores_newer_user_derived_snapshot(db_session) -> None:
    original = _seed_original_snapshot(db_session)
    derived_payload = _two_room_snapshot(split_x=4500)
    derived = db_models.StructureSnapshot(
        id="zz-derived",
        floor_plan_snapshot_id="floorplan-source",
        rooms=derived_payload["rooms"],
        walls=derived_payload["walls"],
        openings=derived_payload["openings"],
        element_mesh_summary=derived_payload["element_mesh_summary"],
        source_structure_snapshot_id=original.id,
        created_by_user_id="user-a",
        edit_revision=1,
        edit_request_id="edit-request-derived",
        edit_operations=[_operation("MOVE_WALL", delta_x_mm=500, delta_y_mm=0)],
    )
    db_session.add(derived)
    db_session.commit()
    floorplan = KujialeFloorPlanDetail(
        plan_id="plan-source",
        city="深圳",
        community_name="示例小区",
        name="测试户型",
        area_square_meters=32,
        room_summary="2室",
    )
    source_payload = _two_room_snapshot()
    mesh = KujialeStructureMesh(
        plan_id="plan-source",
        roomInfoList=source_payload["rooms"],
        wallProfile=source_payload["walls"],
        holeInfoList=source_payload["openings"],
        elementMeshInfoList=source_payload["element_mesh_summary"],
    )

    reusable = _service(db_session)._find_matching_snapshots(floorplan, mesh)

    assert reusable is not None
    assert reusable[1].id == "snapshot-source"
