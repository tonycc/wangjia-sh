"""LI-1 布局读取:结构快照 → 求解器几何布局(FloorPlanService.get_structure_layout)。"""

import types

import pytest
from shapely.geometry import Polygon
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans import service as floorplan_service_module
from app.domains.floorplans.schemas import (
    RoomLayoutOverrideInput,
    SaveLayoutOverrideRequest,
)
from app.domains.floorplans.service import (
    FloorPlanNotFoundError,
    FloorPlanService,
    LayoutRevisionConflictError,
    LayoutValidationError,
    _item_to_view,
    _view_to_item,
)
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.furniture_layout import FurnitureItem, _item_polygon, validate_layout


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _seed_snapshot(session, snapshot_id: str = "snap1") -> None:
    session.add(db_models.FloorPlanSnapshot(
        id="fp", source_plan_id="p", city="c", community_name="cc",
        name="n", area_square_meters=50, room_summary="s",
    ))
    session.add(db_models.StructureSnapshot(
        id=snapshot_id, floor_plan_snapshot_id="fp",
        rooms=[], walls=[], openings=[], element_mesh_summary=[],
    ))
    session.commit()


def _service(session) -> FloorPlanService:
    return FloorPlanService(session, adapter=None, cache=None)


def _mock_model(monkeypatch, model: SpatialModel) -> None:
    monkeypatch.setattr(
        "app.domains.floorplans.service.SpatialModelBuilder",
        lambda: types.SimpleNamespace(build=lambda source: model),
    )


def test_get_structure_layout_returns_solved_layout(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    model = SpatialModel(
        rooms=[RoomGeometry(
            id="r1", name="客厅", room_type="living_room", area=20.0,
            polygon=[Point2D(0, 0), Point2D(5000, 0), Point2D(5000, 4000), Point2D(0, 4000)],
        )],
        walls=[], openings=[], structural_elements=[],
    )
    _mock_model(monkeypatch, model)

    resp = _service(db_session).get_structure_layout("snap1")

    assert resp.structure_snapshot_id == "snap1"
    assert resp.structure_hash and resp.schema_version >= 1
    assert resp.solver_type == "cp_sat_shapely"
    assert resp.catalog_version >= 13
    assert resp.ruleset_version >= 11
    assert len(resp.rooms) == 1
    assert resp.failed_rooms == []
    room = resp.rooms[0]
    assert room.room_id == "r1" and room.room_label == "客厅"
    assert any(item.name == "沙发" for item in room.items)  # 客厅求解出沙发
    # 每件家具带稳定 slot_id + 局部坐标(供 LI-3 拖拽)
    assert all(item.slot_id.startswith("r1:") for item in room.items)
    assert len(room.polygon) == 4  # 房间局部多边形(供俯视图 + 客户端校验)
    assert min(p[0] for p in room.polygon) == 0  # 局部坐标:原点在 min 角
    assert room.actual_coverage >= room.target_coverage
    assert len(room.skipped_details) == len(room.skipped)
    dumped = room.model_dump()
    assert "camera_viewport" not in dumped
    assert "camera_selection_reason_code" not in dumped
    assert "camera_composition_version" not in dumped
    assert "camera_composition_metrics" not in dumped


def test_layout_item_view_preserves_solver_geometry_precision() -> None:
    item = FurnitureItem(
        slot_id="r1:primary:0",
        name="沙发",
        role="primary",
        x_mm=4550.4990140625,
        y_mm=2000.1124999964843,
        width_mm=2200,
        depth_mm=900,
        height_mm=850,
        orientation_deg=179.98567605542016,
    )

    view = _item_to_view(item)

    assert view.x_mm == item.x_mm
    assert view.y_mm == item.y_mm
    assert view.orientation_deg == item.orientation_deg
    assert view.x_mm != item.to_dict()["x_mm"]
    assert view.orientation_deg != item.to_dict()["orientation_deg"]


def test_layout_and_save_respect_snapshot_pillar_with_world_offset(db_session) -> None:
    """真实快照中的柱子应同时约束自动布局和拖拽保存，含非零世界坐标。"""
    _seed_snapshot(db_session)
    snapshot = db_session.get(db_models.StructureSnapshot, "snap1")
    points = [(12000, -8000), (17000, -8000), (17000, -4000), (12000, -4000)]
    snapshot.rooms = [{
        "roomId": "r1",
        "name": "客厅",
        "roomType": "living_room",
        "area": 20,
        "roomContour": {
            "curves": [
                {
                    "tp": "LS2",
                    "p0": {"x": first[0], "y": first[1]},
                    "p1": {"x": second[0], "y": second[1]},
                }
                for first, second in zip(points, points[1:] + points[:1], strict=True)
            ],
        },
    }]
    db_session.commit()
    service = _service(db_session)
    baseline = service.get_structure_layout("snap1").rooms[0]
    original_sofa = next(item for item in baseline.items if item.name == "沙发")
    local_column = Polygon([
        (original_sofa.x_mm - 200, original_sofa.y_mm - 200),
        (original_sofa.x_mm + 200, original_sofa.y_mm - 200),
        (original_sofa.x_mm + 200, original_sofa.y_mm + 200),
        (original_sofa.x_mm - 200, original_sofa.y_mm + 200),
    ])
    snapshot.element_mesh_summary = [{
        "id": "pillar-1",
        "type": "pillar",
        "polygon": [
            [x + baseline.origin_world_x, y + baseline.origin_world_y]
            for x, y in list(local_column.exterior.coords)[:-1]
        ],
    }]
    db_session.commit()

    updated = service.get_structure_layout("snap1").rooms[0]

    assert updated.items
    for view in updated.items:
        assert _item_polygon(FurnitureItem(**view.model_dump())).intersection(
            local_column,
        ).area < 1.0
    sofa = next(item for item in updated.items if item.name == "沙发")
    moved = sofa.model_copy(update={
        "x_mm": original_sofa.x_mm,
        "y_mm": original_sofa.y_mm,
        "orientation_deg": original_sofa.orientation_deg,
    })
    with pytest.raises(LayoutValidationError) as captured:
        service.save_layout_override(
            "snap1",
            "user1",
            SaveLayoutOverrideRequest(
                rooms=[RoomLayoutOverrideInput(room_id="r1", items=[moved])],
            ),
        )
    assert any(
        violation.slot_id == sofa.slot_id and violation.kind == "structural_overlap"
        for violation in captured.value.violations
    )
    assert db_session.query(db_models.FurnitureLayoutOverride).count() == 0


def test_get_structure_layout_deterministic(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    model = SpatialModel(
        rooms=[RoomGeometry(
            id="r1", name="卧室", room_type="bedroom", area=16.0,
            polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 4000), Point2D(0, 4000)],
        )],
        walls=[], openings=[], structural_elements=[],
    )
    _mock_model(monkeypatch, model)
    service = _service(db_session)
    first = service.get_structure_layout("snap1").model_dump()
    second = service.get_structure_layout("snap1").model_dump()
    assert first == second  # 同快照恒返回同布局(无覆盖时确定性)


def test_get_structure_layout_skips_degenerate_rooms(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    model = SpatialModel(
        rooms=[
            RoomGeometry(id="ok", name="客厅", room_type="living_room", area=20.0,
                         polygon=[Point2D(0, 0), Point2D(5000, 0), Point2D(5000, 4000),
                                  Point2D(0, 4000)]),
            RoomGeometry(id="bad", name="退化", room_type="unknown", area=0.0,
                         polygon=[Point2D(0, 0), Point2D(1, 1)]),  # <3 点
        ],
        walls=[], openings=[], structural_elements=[],
    )
    _mock_model(monkeypatch, model)
    resp = _service(db_session).get_structure_layout("snap1")
    assert [r.room_id for r in resp.rooms] == ["ok"]  # 退化房跳过


def test_get_structure_layout_requires_opt_in_for_partial_success(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    model = SpatialModel(
        rooms=[
            RoomGeometry(
                id="ok",
                name="客厅",
                room_type="living_room",
                area=20.0,
                polygon=[
                    Point2D(0, 0),
                    Point2D(5000, 0),
                    Point2D(5000, 4000),
                    Point2D(0, 4000),
                ],
            ),
            RoomGeometry(
                id="infeasible",
                name="次卧",
                room_type="bedroom",
                area=0.64,
                polygon=[
                    Point2D(6000, 0),
                    Point2D(6800, 0),
                    Point2D(6800, 800),
                    Point2D(6000, 800),
                ],
            ),
        ],
        walls=[],
        openings=[],
        structural_elements=[],
    )
    _mock_model(monkeypatch, model)
    real_solve = floorplan_service_module.solve_model_aware_room_layout

    def fail_selected_room(room, *args, **kwargs):
        if room.id == "infeasible":
            raise LayoutSolverError(
                "LAYOUT_SOLVER_INFEASIBLE",
                "家具布局无可行解",
                room_id=room.id,
            )
        return real_solve(room, *args, **kwargs)

    monkeypatch.setattr(
        floorplan_service_module,
        "solve_model_aware_room_layout",
        fail_selected_room,
    )
    service = _service(db_session)

    with pytest.raises(LayoutSolverError) as captured:
        service.get_structure_layout("snap1")

    assert captured.value.code == "LAYOUT_SOLVER_INFEASIBLE"
    assert captured.value.room_id == "infeasible"

    response = service.get_structure_layout("snap1", allow_partial=True)

    assert [room.room_id for room in response.rooms] == ["ok"]
    assert len(response.failed_rooms) == 1
    failure = response.failed_rooms[0]
    assert failure.room_id == "infeasible"
    assert failure.room_label == "次卧"
    assert failure.code == "LAYOUT_SOLVER_INFEASIBLE"
    assert failure.retryable is False


def test_get_structure_layout_does_not_isolate_model_errors(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    model = SpatialModel(
        rooms=[
            RoomGeometry(
                id="ok",
                name="客厅",
                room_type="living_room",
                area=20.0,
                polygon=[
                    Point2D(0, 0),
                    Point2D(5000, 0),
                    Point2D(5000, 4000),
                    Point2D(0, 4000),
                ],
            ),
            RoomGeometry(
                id="model-invalid",
                name="次卧",
                room_type="bedroom",
                area=12.0,
                polygon=[
                    Point2D(6000, 0),
                    Point2D(10000, 0),
                    Point2D(10000, 3000),
                    Point2D(6000, 3000),
                ],
            ),
        ],
        walls=[],
        openings=[],
        structural_elements=[],
    )
    _mock_model(monkeypatch, model)
    real_solve = floorplan_service_module.solve_model_aware_room_layout
    solved_room_ids: list[str] = []

    def fail_model_invalid_room(room, *args, **kwargs):
        solved_room_ids.append(room.id)
        if room.id == "model-invalid":
            raise LayoutSolverError(
                "LAYOUT_SOLVER_MODEL_INVALID",
                "家具布局约束无效，暂时无法生成布局",
                room_id=room.id,
            )
        return real_solve(room, *args, **kwargs)

    monkeypatch.setattr(
        floorplan_service_module,
        "solve_model_aware_room_layout",
        fail_model_invalid_room,
    )

    with pytest.raises(LayoutSolverError) as captured:
        _service(db_session).get_structure_layout("snap1", allow_partial=True)

    assert solved_room_ids == ["ok", "model-invalid"]
    assert captured.value.code == "LAYOUT_SOLVER_MODEL_INVALID"
    assert captured.value.room_id == "model-invalid"


def test_get_structure_layout_still_fails_when_every_room_is_infeasible(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    model = SpatialModel(
        rooms=[
            RoomGeometry(
                id="infeasible",
                name="次卧",
                room_type="bedroom",
                area=0.64,
                polygon=[
                    Point2D(0, 0),
                    Point2D(800, 0),
                    Point2D(800, 800),
                    Point2D(0, 800),
                ],
            )
        ],
        walls=[],
        openings=[],
        structural_elements=[],
    )
    _mock_model(monkeypatch, model)

    def fail_room(room, *_args, **_kwargs):
        raise LayoutSolverError(
            "LAYOUT_SOLVER_INFEASIBLE",
            "家具布局无可行解",
            room_id=room.id,
        )

    monkeypatch.setattr(
        floorplan_service_module,
        "solve_model_aware_room_layout",
        fail_room,
    )

    with pytest.raises(LayoutSolverError) as captured:
        _service(db_session).get_structure_layout("snap1", allow_partial=True)

    assert captured.value.code == "LAYOUT_SOLVER_INFEASIBLE"
    assert captured.value.room_id == "infeasible"


def test_get_structure_layout_missing_snapshot_raises(db_session) -> None:
    with pytest.raises(FloorPlanNotFoundError):
        _service(db_session).get_structure_layout("does-not-exist")


# ---- LI-2: 布局覆盖持久化(save + 叠加 + 乐观锁 + 校验 + 结构失效)----


def _living_room_model() -> SpatialModel:
    return SpatialModel(
        rooms=[RoomGeometry(
            id="r1", name="客厅", room_type="living_room", area=20.0,
            polygon=[Point2D(0, 0), Point2D(5000, 0), Point2D(5000, 4000), Point2D(0, 4000)],
        )],
        walls=[], openings=[], structural_elements=[],
    )


def _sofa_override(service, room_id="r1", x=None, y=None) -> SaveLayoutOverrideRequest:
    """小幅移动且避开完整布局；房间中央可能已被茶几占用。"""
    base = service.get_structure_layout("snap1")
    sofa = next(i for r in base.rooms for i in r.items if i.name == "沙发")
    if x is None and y is None:
        for dx, dy in [(10, 0), (-10, 0), (0, 10), (0, -10)]:
            moved = sofa.model_copy(update={"x_mm": sofa.x_mm + dx, "y_mm": sofa.y_mm + dy})
            items = [_view_to_item(moved if i.slot_id == sofa.slot_id else i)
                     for i in base.rooms[0].items]
            if not validate_layout(items, _living_room_model().rooms[0],
                                   check_furniture_conflicts=True):
                break
        else:
            raise AssertionError("测试布局没有可用的微调位置")
    else:
        moved = sofa.model_copy(update={"x_mm": x, "y_mm": y})
    return SaveLayoutOverrideRequest(
        expected_revision=0,
        rooms=[RoomLayoutOverrideInput(room_id=room_id, items=[moved])],
    )


def test_save_layout_override_then_get_applies_it(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)

    request = _sofa_override(service)
    expected = (request.rooms[0].items[0].x_mm, request.rooms[0].items[0].y_mm)
    saved = service.save_layout_override("snap1", "user1", request)

    assert saved.layout_revision == 1
    saved_sofa = next(i for r in saved.rooms for i in r.items if i.name == "沙发")
    assert (saved_sofa.x_mm, saved_sofa.y_mm) == expected  # 覆盖位生效
    # 重读(带 user)→ 覆盖持久化
    again = service.get_structure_layout("snap1", user_id="user1")
    again_sofa = next(i for r in again.rooms for i in r.items if i.name == "沙发")
    assert again.layout_revision == 1
    assert (again_sofa.x_mm, again_sofa.y_mm) == expected
    assert "camera_viewport" not in again.rooms[0].model_dump()
    # 匿名读(无 user)→ baseline,不泄漏他人覆盖
    anon = service.get_structure_layout("snap1")
    assert anon.layout_revision == 0 and anon.override_stale is False


def test_save_rejects_collision_with_complete_layout(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    with pytest.raises(LayoutValidationError) as captured:
        service.save_layout_override("snap1", "user1", _sofa_override(service, x=2500, y=2000))
    assert any(v.kind == "furniture_overlap" for v in captured.value.violations)
    assert db_session.query(db_models.FurnitureLayoutOverride).count() == 0


def test_save_layout_override_ignores_spoofed_furniture_identity_and_dimensions(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    baseline = service.get_structure_layout("snap1")
    sofa = next(item for item in baseline.rooms[0].items if item.name == "沙发")
    moved = _sofa_override(service).rooms[0].items[0]
    spoofed = sofa.model_copy(
        update={
            "name": "马桶",
            "role": "fixture",
            "x_mm": moved.x_mm,
            "y_mm": moved.y_mm,
            "width_mm": 700,
            "depth_mm": 1000,
            "height_mm": 800,
        }
    )

    saved = service.save_layout_override(
        "snap1",
        "user1",
        SaveLayoutOverrideRequest(
            rooms=[RoomLayoutOverrideInput(room_id="r1", items=[spoofed])],
        ),
    )
    saved_sofa = next(
        item for item in saved.rooms[0].items if item.slot_id == sofa.slot_id
    )

    assert (saved_sofa.name, saved_sofa.role) == (sofa.name, sofa.role)
    assert (
        saved_sofa.width_mm,
        saved_sofa.depth_mm,
        saved_sofa.height_mm,
    ) == (sofa.width_mm, sofa.depth_mm, sofa.height_mm)
    assert (saved_sofa.x_mm, saved_sofa.y_mm) == (moved.x_mm, moved.y_mm)


def test_save_layout_override_rejects_unknown_and_duplicate_slots(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    baseline = service.get_structure_layout("snap1")
    sofa = next(item for item in baseline.rooms[0].items if item.name == "沙发")
    unknown = sofa.model_copy(update={"slot_id": "r1:primary:999"})
    request = SaveLayoutOverrideRequest(
        rooms=[
            RoomLayoutOverrideInput(
                room_id="r1",
                items=[unknown, unknown.model_copy()],
            )
        ],
    )

    with pytest.raises(LayoutValidationError) as captured:
        service.save_layout_override("snap1", "user1", request)

    assert {violation.kind for violation in captured.value.violations} == {
        "duplicate_slot",
        "unknown_slot",
    }
    assert db_session.query(db_models.FurnitureLayoutOverride).count() == 0


def test_dragging_sofa_preserves_other_furniture_positions(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    model = SpatialModel(
        rooms=[RoomGeometry(
            id="r1", name="客餐厅", room_type="living_room", area=57.6,
            polygon=[
                Point2D(0, 0), Point2D(9000, 0),
                Point2D(9000, 6400), Point2D(0, 6400),
            ],
        )],
        walls=[], openings=[], structural_elements=[],
    )
    _mock_model(monkeypatch, model)
    service = _service(db_session)
    baseline = service.get_structure_layout("snap1")
    room = baseline.rooms[0]
    sofa = next(item for item in room.items if item.name == "沙发")
    previous_positions = {
        item.slot_id: (item.x_mm, item.y_mm)
        for item in room.items
        if item.slot_id != sofa.slot_id
    }

    saved = service.save_layout_override(
        "snap1",
        "user1",
        SaveLayoutOverrideRequest(
            rooms=[RoomLayoutOverrideInput(
                room_id="r1",
                items=[sofa.model_copy(update={"x_mm": sofa.x_mm + 100.0})],
            )],
        ),
    )
    saved_room = saved.rooms[0]

    assert sum(item.name == "座椅" for item in saved_room.items) == 2
    assert {
        item.slot_id: (item.x_mm, item.y_mm)
        for item in saved_room.items
        if item.slot_id != sofa.slot_id
    } == previous_positions


def test_save_layout_override_rolls_back_when_solver_fails(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    request = _sofa_override(service)
    real_get_layout = service.get_structure_layout
    call_count = 0
    allow_partial_values: list[bool] = []

    def fail_after_flush(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        allow_partial_values.append(kwargs["allow_partial"])
        if call_count == 1:
            return real_get_layout(*args, **kwargs)
        raise LayoutSolverError(
            "LAYOUT_SOLVER_TIMEOUT",
            "家具布局计算超时，请稍后重试",
            room_id="r1",
            retryable=True,
        )

    monkeypatch.setattr(service, "get_structure_layout", fail_after_flush)

    with pytest.raises(LayoutSolverError):
        service.save_layout_override("snap1", "user1", request)

    assert call_count == 2
    assert allow_partial_values == [False, False]
    assert db_session.query(db_models.FurnitureLayoutOverride).count() == 0


def test_stale_revision_is_rejected_before_layout_solver_runs(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    stale_request = _sofa_override(service)
    service.save_layout_override("snap1", "user1", stale_request)

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("版本冲突应在整屋求解前返回")

    monkeypatch.setattr(service, "get_structure_layout", fail_if_called)

    with pytest.raises(LayoutRevisionConflictError) as exc_info:
        service.save_layout_override("snap1", "user1", stale_request)

    assert exc_info.value.actual == 1


def test_saved_living_override_refreshes_dimensions_from_current_catalog(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    model = SpatialModel(
        rooms=[RoomGeometry(
            id="r1", name="客餐厅", room_type="living_room", area=57.6,
            polygon=[
                Point2D(0, 0), Point2D(9000, 0),
                Point2D(9000, 6400), Point2D(0, 6400),
            ],
        )],
        walls=[], openings=[], structural_elements=[],
    )
    _mock_model(monkeypatch, model)
    service = _service(db_session)
    baseline = service.get_structure_layout("snap1")
    sofa = next(item for room in baseline.rooms for item in room.items if item.name == "沙发")
    old_sofa = sofa.model_copy(update={
        "width_mm": 2200,
        "depth_mm": 900,
        "height_mm": 800,
    })

    saved = service.save_layout_override(
        "snap1",
        "user1",
        SaveLayoutOverrideRequest(
            rooms=[RoomLayoutOverrideInput(room_id="r1", items=[old_sofa])],
        ),
    )
    saved_sofa = next(
        item for room in saved.rooms for item in room.items if item.name == "沙发"
    )

    assert (saved_sofa.x_mm, saved_sofa.y_mm) == (old_sofa.x_mm, old_sofa.y_mm)
    assert saved_sofa.orientation_deg == old_sofa.orientation_deg
    # 大会客区使用四人位上限；旧客户端尺寸不能覆盖当前目录的 1.5 倍规格。
    assert (saved_sofa.width_mm, saved_sofa.depth_mm, saved_sofa.height_mm) == (
        3300, 1350, 1200,
    )


def test_save_rejects_out_of_bounds_layout(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    base = service.get_structure_layout("snap1")
    sofa = next(i for r in base.rooms for i in r.items if i.name == "沙发")
    outside = sofa.model_copy(update={"x_mm": 99999.0})  # 拖出房间
    req = SaveLayoutOverrideRequest(
        rooms=[RoomLayoutOverrideInput(room_id="r1", items=[outside])]
    )
    with pytest.raises(LayoutValidationError) as exc:
        service.save_layout_override("snap1", "user1", req)
    assert any(v.kind == "out_of_bounds" for v in exc.value.violations)


def test_save_optimistic_lock_conflict(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    service.save_layout_override("snap1", "user1", _sofa_override(service))  # rev → 1
    with pytest.raises(LayoutRevisionConflictError) as exc:  # 再用旧版本 0 保存
        service.save_layout_override("snap1", "user1", _sofa_override(service))
    assert exc.value.expected == 0 and exc.value.actual == 1


@pytest.mark.parametrize("already_saved", [False, True])
def test_save_rejects_writer_committed_after_revision_check(
    db_session, monkeypatch, already_saved,
) -> None:
    """确定性交错两个会话：旧请求校验之后，另一个写者先提交。"""
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    request = _sofa_override(service)
    if already_saved:
        service.save_layout_override("snap1", "user1", request)
        request = request.model_copy(update={"expected_revision": 1})
    real_get = service.get_structure_layout
    winner_payload = None

    def interleaved_get(*args, **kwargs):
        nonlocal winner_payload
        response = real_get(*args, **kwargs)
        with sessionmaker(bind=db_session.get_bind())() as other:
            _service(other).save_layout_override("snap1", "user1", request)
            winner_payload = other.query(db_models.FurnitureLayoutOverride).one().overrides
        return response

    monkeypatch.setattr(service, "get_structure_layout", interleaved_get)
    with pytest.raises(LayoutRevisionConflictError) as exc:
        service.save_layout_override("snap1", "user1", request)
    assert exc.value.actual == request.expected_revision + 1
    row = db_session.query(db_models.FurnitureLayoutOverride).one()
    assert row.layout_revision == request.expected_revision + 1
    assert row.overrides == winner_payload


def test_override_marked_stale_after_structure_change(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    service.save_layout_override("snap1", "user1", _sofa_override(service))
    # 结构快照内容变更 → structure_hash 变 → 旧覆盖失效
    row = db_session.get(db_models.StructureSnapshot, "snap1")
    row.rooms = [{"changed": True}]
    db_session.commit()

    stale = service.get_structure_layout("snap1", user_id="user1")

    assert stale.override_stale is True
    assert stale.layout_revision == 0  # 失效覆盖不报版本
    stale_sofa = next(i for r in stale.rooms for i in r.items if i.name == "沙发")
    assert (stale_sofa.x_mm, stale_sofa.y_mm) != (2500.0, 2000.0)  # 回退求解器布局


def test_override_marked_stale_after_solver_upgrade_and_can_be_replaced(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    service.save_layout_override("snap1", "user1", _sofa_override(service))
    override = db_session.query(db_models.FurnitureLayoutOverride).one()
    override.solver_version = "legacy-solver"
    db_session.commit()

    stale = service.get_structure_layout("snap1", user_id="user1")
    assert stale.override_stale is True
    assert stale.layout_revision == 0

    replacement = _sofa_override(service)
    saved = service.save_layout_override("snap1", "user1", replacement)
    assert saved.override_stale is False
    assert saved.layout_revision == 1


def test_parent_snapshot_override_is_stale_for_derived_structure(
    db_session, monkeypatch
) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    service.save_layout_override("snap1", "user1", _sofa_override(service))
    db_session.add(db_models.StructureSnapshot(
        id="snap-derived",
        floor_plan_snapshot_id="fp",
        rooms=[{"changed": True}],
        walls=[],
        openings=[],
        element_mesh_summary=[],
        source_structure_snapshot_id="snap1",
        created_by_user_id="user1",
        edit_revision=1,
    ))
    db_session.commit()

    derived = service.get_structure_layout("snap-derived", user_id="user1")

    assert derived.structure_snapshot_id == "snap-derived"
    assert derived.override_stale is True
    assert derived.layout_revision == 0
    derived_sofa = next(i for r in derived.rooms for i in r.items if i.name == "沙发")
    assert (derived_sofa.x_mm, derived_sofa.y_mm) != (2500.0, 2000.0)


def test_save_is_scoped_per_user(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    service.save_layout_override("snap1", "user1", _sofa_override(service))
    # 另一用户读同快照 → 无覆盖(隔离)
    other = service.get_structure_layout("snap1", user_id="user2")
    assert other.layout_revision == 0


# ---------- P1-4: layout 接口按件资产绑定(plan_2d/preview_lod2 签名 URL) ----------

from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from tests.domains.design_assets._ready_asset import seed_ready_asset  # noqa: E402

_IDENT_4X4 = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
_BOUNDS = {"min_m": [0.0, 0.0, 0.0], "max_m": [1.0, 1.0, 1.0]}


class _FakeStorage:
    """最小 signed_url 实现（layout 资产签名用）。"""

    def __init__(self) -> None:
        self.signed: list[str] = []

    def signed_url(self, path: str, expires_seconds: int) -> str:
        self.signed.append(path)
        return f"https://cdn/{path}?expires={expires_seconds}"


def _layout_service(session, storage=None) -> FloorPlanService:
    return FloorPlanService(
        session, adapter=None, cache=None, design_model_storage=storage
    )


def _seed_sofa_asset(session, *, with_plan_2d: bool) -> None:
    seed_ready_asset(
        session,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id="asset-sofa",
        code="sofa",
        with_optional=with_plan_2d,
    )


def test_layout_bindings_resolved_with_signed_plan_2d(db_session, monkeypatch) -> None:
    """有 plan_2d 的就绪沙发资产 → layout 绑 resolved 且 plan_2d 为签名 URL。"""
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    _seed_sofa_asset(db_session, with_plan_2d=True)
    storage = _FakeStorage()
    resp = _layout_service(db_session, storage).get_structure_layout("snap1")

    assert resp.asset_bindings, "layout 响应应含资产绑定"
    sofa = next(b for b in resp.asset_bindings if b.design_asset_id == "asset-sofa")
    assert sofa.status == "resolved"
    assert sofa.plan_2d is not None
    assert sofa.plan_2d.purpose == "plan_2d"
    assert sofa.plan_2d.uri.startswith("https://cdn/assets/plan_2d.webp")
    assert "assets/plan_2d.webp" in storage.signed  # 确认走了签名路径


def test_layout_reflows_with_bound_model_real_dimensions(db_session, monkeypatch) -> None:
    """深沙发保持真实比例，但受品类尺度上限约束后再参与碰撞求解。"""
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    seed_ready_asset(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id="asset-sofa",
        code="sofa",
        with_optional=True,
        width_mm=3519.6501,
        depth_mm=2564.9101,
        height_mm=960.5402,
    )

    resp = _layout_service(db_session, _FakeStorage()).get_structure_layout("snap1")
    sofa = next(item for item in resp.rooms[0].items if item.name == "沙发")

    # 沿墙客餐布局采用 15% 家具本体下限后，可选择更大的等比档位；三轴仍由
    # 同一模型倍率产生，不能为了贴墙分别拉伸。
    assert (sofa.width_mm, sofa.depth_mm, sofa.height_mm) == (1853, 1350, 506)


def test_layout_uses_dimensions_after_default_orientation(db_session, monkeypatch) -> None:
    """90° 资产应先交换宽深再求解，且不能依赖 URL 签名存储是否存在。"""
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    seed_ready_asset(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id="asset-rotated-sofa",
        code="rotated-sofa",
        width_mm=2000.0,
        depth_mm=1000.0,
        height_mm=800.0,
        default_orientation_deg=90.0,
    )

    resp = _service(db_session).get_structure_layout("snap1")
    sofa = next(item for item in resp.rooms[0].items if item.name == "沙发")

    assert sofa.width_mm / sofa.depth_mm == pytest.approx(2.0, abs=0.002)
    assert resp.asset_bindings == []


def test_layout_keeps_initial_asset_binding_after_model_reflow(
    db_session, monkeypatch
) -> None:
    """最终尺寸变化即使更接近另一资产，也必须继续下发求解时钉定的资产。"""
    _seed_snapshot(db_session)
    _mock_model(
        monkeypatch,
        SpatialModel(
            rooms=[RoomGeometry(
                id="r1",
                name="客厅",
                room_type="living_room",
                area=57.6,
                polygon=[
                    Point2D(0, 0),
                    Point2D(9000, 0),
                    Point2D(9000, 6400),
                    Point2D(0, 6400),
                ],
            )],
            walls=[],
            openings=[],
            structural_elements=[],
        ),
    )
    seed_ready_asset(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id="asset-a",
        code="asset-a",
        width_mm=1496.0,
        depth_mm=1364.0,
        height_mm=1242.0,
    )
    seed_ready_asset(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id="asset-b",
        code="asset-b",
        width_mm=2918.0,
        depth_mm=3215.0,
        height_mm=643.0,
    )

    resp = _layout_service(db_session, _FakeStorage()).get_structure_layout("snap1")
    sofa_item = next(item for item in resp.rooms[0].items if item.name == "沙发")
    sofa_binding = next(
        binding
        for binding in resp.asset_bindings
        if binding.slot_id == sofa_item.slot_id
    )

    assert sofa_binding.design_asset_id == "asset-a"
    assert sofa_item.width_mm / sofa_item.depth_mm == pytest.approx(
        1496 / 1364,
        abs=0.002,
    )


def test_layout_bindings_skipped_without_storage(db_session, monkeypatch) -> None:
    """无 design_model_storage（如结构快照依赖）→ asset_bindings 为空，不阻塞布局。"""
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    resp = _service(db_session).get_structure_layout("snap1")
    assert resp.asset_bindings == []
    assert resp.rooms  # 布局仍正常返回


def test_layout_bindings_unresolved_when_no_candidate(db_session, monkeypatch) -> None:
    """无匹配资产（只 seed 了无 plan_2d 且无 sofa 之外类别）→ unresolved 占位。"""
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    # 不 seed 任何资产 → 所有 slot 无候选
    resp = _layout_service(db_session, _FakeStorage()).get_structure_layout("snap1")
    assert resp.asset_bindings
    assert all(b.status == "unresolved" for b in resp.asset_bindings)
    assert all(b.plan_2d is None for b in resp.asset_bindings)


def test_layout_bindings_use_caller_tenant_for_catalog(
    db_session, monkeypatch
) -> None:
    """非默认租户：目录查询必须使用调用方 tenant_id。

    BINDING-CONTEXT-001-C：逐 slot binding_token 已删除，只保留租户目录隔离验证。
    """
    tenant_id = "tenant-acme"
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    seed_ready_asset(
        db_session,
        tenant_id=tenant_id,
        asset_id="asset-sofa-acme",
        code="sofa",
        with_optional=True,
    )
    storage = _FakeStorage()
    service = _layout_service(db_session, storage)

    default_resp = service.get_structure_layout("snap1")
    assert default_resp.asset_bindings
    assert all(b.status == "unresolved" for b in default_resp.asset_bindings)

    resp = service.get_structure_layout("snap1", tenant_id=tenant_id)
    sofa = next(b for b in resp.asset_bindings if b.design_asset_id == "asset-sofa-acme")
    assert sofa.status == "resolved"
