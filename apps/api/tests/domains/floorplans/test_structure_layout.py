"""LI-1 布局读取:结构快照 → 求解器几何布局(FloorPlanService.get_structure_layout)。"""

import types

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanNotFoundError, FloorPlanService
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel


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
