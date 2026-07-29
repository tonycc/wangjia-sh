"""LI-1 布局读取:结构快照 → 求解器几何布局(FloorPlanService.get_structure_layout)。"""

import types

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.schemas import (
    RoomLayoutOverrideInput,
    SaveLayoutOverrideRequest,
)
from app.domains.floorplans.service import (
    FloorPlanNotFoundError,
    FloorPlanService,
    LayoutRevisionConflictError,
    LayoutValidationError,
)
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.perspective import CameraPlacementError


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
    assert len(resp.rooms) == 1
    room = resp.rooms[0]
    assert room.room_id == "r1" and room.room_label == "客厅"
    assert any(item.name == "沙发" for item in room.items)  # 客厅求解出沙发
    # 每件家具带稳定 slot_id + 局部坐标(供 LI-3 拖拽)
    assert all(item.slot_id.startswith("r1:") for item in room.items)
    assert len(room.polygon) == 4  # 房间局部多边形(供俯视图 + 客户端校验)
    assert min(p[0] for p in room.polygon) == 0  # 局部坐标:原点在 min 角
    assert room.camera_viewport is not None
    assert room.camera_viewport.camera_preset_id == "system-best-v3:r1:layout-0"
    assert room.camera_viewport.layout_revision == 0
    assert room.camera_viewport.camera_hash
    assert (
        room.camera_viewport.logical_viewport.width,
        room.camera_viewport.logical_viewport.height,
    ) == (1200, 800)
    assert room.camera_viewport.crop_policy == "none"
    assert room.camera_selection_reason_code in {
        "optimal",
        "preferred_distance_relaxed",
        "furniture_clearance_relaxed",
        "hero_framing_relaxed",
    }
    assert room.camera_composition_version == "camera-composition-v1"
    assert room.camera_composition_metrics is not None
    assert room.camera_composition_metrics["hero_name"] == "沙发"


def test_get_structure_layout_returns_stable_reason_when_no_camera(
    db_session,
    monkeypatch,
) -> None:
    _seed_snapshot(db_session)
    model = SpatialModel(
        rooms=[RoomGeometry(
            id="r1", name="客厅", room_type="living_room", area=20.0,
            polygon=[
                Point2D(0, 0),
                Point2D(5000, 0),
                Point2D(5000, 4000),
                Point2D(0, 4000),
            ],
        )],
        walls=[],
        openings=[],
        structural_elements=[],
    )
    _mock_model(monkeypatch, model)

    def _raise_no_camera(**_kwargs):
        raise CameraPlacementError("no safe camera")

    monkeypatch.setattr(
        "app.domains.floorplans.service.build_camera_viewport_selection",
        _raise_no_camera,
    )

    room = _service(db_session).get_structure_layout("snap1").rooms[0]

    assert room.camera_viewport is None
    assert room.camera_selection_reason_code == "no_safe_camera"
    assert room.camera_composition_version == "camera-composition-v1"
    assert room.camera_composition_metrics is None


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


def _sofa_override(service, room_id="r1", x=2500.0, y=2000.0) -> SaveLayoutOverrideRequest:
    """取 baseline 的沙发,拖到房间中央(合法),构造覆盖请求。"""
    base = service.get_structure_layout("snap1")
    sofa = next(i for r in base.rooms for i in r.items if i.name == "沙发")
    moved = sofa.model_copy(update={"x_mm": x, "y_mm": y})
    return SaveLayoutOverrideRequest(
        expected_revision=0,
        rooms=[RoomLayoutOverrideInput(room_id=room_id, items=[moved])],
    )


def test_save_layout_override_then_get_applies_it(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)

    saved = service.save_layout_override("snap1", "user1", _sofa_override(service))

    assert saved.layout_revision == 1
    saved_sofa = next(i for r in saved.rooms for i in r.items if i.name == "沙发")
    assert (saved_sofa.x_mm, saved_sofa.y_mm) == (2500.0, 2000.0)  # 覆盖位生效
    # 重读(带 user)→ 覆盖持久化
    again = service.get_structure_layout("snap1", user_id="user1")
    again_sofa = next(i for r in again.rooms for i in r.items if i.name == "沙发")
    assert again.layout_revision == 1
    assert (again_sofa.x_mm, again_sofa.y_mm) == (2500.0, 2000.0)
    assert again.rooms[0].camera_viewport is not None
    assert again.rooms[0].camera_viewport.layout_revision == 1
    assert again.rooms[0].camera_viewport.camera_preset_id.endswith("layout-1")
    # 匿名读(无 user)→ baseline,不泄漏他人覆盖
    anon = service.get_structure_layout("snap1")
    assert anon.layout_revision == 0 and anon.override_stale is False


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


def test_save_is_scoped_per_user(db_session, monkeypatch) -> None:
    _seed_snapshot(db_session)
    _mock_model(monkeypatch, _living_room_model())
    service = _service(db_session)
    service.save_layout_override("snap1", "user1", _sofa_override(service))
    # 另一用户读同快照 → 无覆盖(隔离)
    other = service.get_structure_layout("snap1", user_id="user2")
    assert other.layout_revision == 0
