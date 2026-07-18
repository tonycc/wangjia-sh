import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import (
    FloorPlanNotFoundError,
    FloorPlanService,
    StructureResolutionError,
)
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.integrations.kujiale.schemas import KujialeFloorPlanDetail


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def test_search_floorplans_maps_mock_plans_to_api_schema(db_session: Session) -> None:
    service = FloorPlanService(
        db_session=db_session, adapter=MockKujialeAdapter(), cache=KujialeCache(db_session)
    )

    results = service.search_floorplans(city="深圳", community="阳光花园", keyword=None)

    assert [result.plan_id for result in results] == [
        "kjl-sz-sunshine-a2",
        "kjl-sz-sunshine-b1",
    ]
    assert results[0].community_name == "阳光花园"
    assert results[0].room_summary == "3室2厅1卫"


def test_cache_get_floorplan_by_plan_id_after_search(db_session: Session) -> None:
    # OPT3-5 #12:搜索已把结果写进缓存,再按 plan_id 命中,免重复打 API
    service = FloorPlanService(
        db_session=db_session, adapter=MockKujialeAdapter(), cache=KujialeCache(db_session)
    )
    service.search_floorplans(city="深圳", community="阳光花园", keyword=None)

    cached = service.cache.get_floorplan_by_plan_id("kjl-sz-sunshine-a2")
    assert cached is not None
    assert isinstance(cached, KujialeFloorPlanDetail)
    assert cached.plan_id == "kjl-sz-sunshine-a2"
    assert service.cache.get_floorplan_by_plan_id("does-not-exist") is None


def test_create_snapshots_persists_floorplan_and_structure(
    db_session: Session,
) -> None:
    service = FloorPlanService(
        db_session=db_session, adapter=MockKujialeAdapter(), cache=KujialeCache(db_session)
    )

    response = service.create_snapshots("kjl-sz-sunshine-a2")

    floorplan_count = db_session.scalar(
        select(func.count()).select_from(db_models.FloorPlanSnapshot)
    )
    structure_count = db_session.scalar(
        select(func.count()).select_from(db_models.StructureSnapshot)
    )

    assert floorplan_count == 1
    assert structure_count == 1
    assert response.floor_plan_snapshot.source_plan_id == "kjl-sz-sunshine-a2"
    assert (
        response.structure_snapshot.floor_plan_snapshot_id
        == response.floor_plan_snapshot.id
    )
    assert response.structure_snapshot.rooms
    assert response.structure_snapshot.walls
    assert response.structure_snapshot.openings
    assert response.structure_snapshot.element_mesh_summary


def test_create_snapshots_reuses_latest_snapshot_when_content_is_unchanged(
    db_session: Session,
) -> None:
    service = FloorPlanService(
        db_session=db_session, adapter=MockKujialeAdapter(), cache=KujialeCache(db_session)
    )

    first = service.create_snapshots("kjl-sz-sunshine-a2")
    second = service.create_snapshots("kjl-sz-sunshine-a2")

    assert second.floor_plan_snapshot.id == first.floor_plan_snapshot.id
    assert second.structure_snapshot.id == first.structure_snapshot.id
    assert db_session.scalar(
        select(func.count()).select_from(db_models.FloorPlanSnapshot)
    ) == 1
    assert db_session.scalar(
        select(func.count()).select_from(db_models.StructureSnapshot)
    ) == 1


def test_create_snapshots_creates_new_version_when_structure_changes(
    db_session: Session,
) -> None:
    service = FloorPlanService(
        db_session=db_session, adapter=MockKujialeAdapter(), cache=KujialeCache(db_session)
    )
    first = service.create_snapshots("kjl-sz-sunshine-a2")
    cached = db_session.scalar(
        select(db_models.KujialeStructure).where(
            db_models.KujialeStructure.plan_id == "kjl-sz-sunshine-a2"
        )
    )
    assert cached is not None
    cached.elements = [*(cached.elements or []), {"id": "new-structural-element"}]
    db_session.commit()

    second = service.create_snapshots("kjl-sz-sunshine-a2")

    assert second.floor_plan_snapshot.id != first.floor_plan_snapshot.id
    assert second.structure_snapshot.id != first.structure_snapshot.id
    assert db_session.scalar(
        select(func.count()).select_from(db_models.FloorPlanSnapshot)
    ) == 2
    assert db_session.scalar(
        select(func.count()).select_from(db_models.StructureSnapshot)
    ) == 2


def test_create_snapshots_raises_not_found_for_unknown_plan(
    db_session: Session,
) -> None:
    service = FloorPlanService(
        db_session=db_session, adapter=MockKujialeAdapter(), cache=KujialeCache(db_session)
    )

    with pytest.raises(FloorPlanNotFoundError):
        service.create_snapshots("not-found")


def test_create_snapshots_raises_when_mesh_unavailable(
    db_session: Session,
) -> None:
    class AdapterThatRaisesOnMesh:
        def search_floorplans(self, **kwargs):  # type: ignore[no-untyped-def]
            return []

        def list_areas(self):  # type: ignore[no-untyped-def]
            ...

        def search_communities(self, **kwargs):  # type: ignore[no-untyped-def]
            return []

        def get_floorplan(self, plan_id: str) -> KujialeFloorPlanDetail:
            return KujialeFloorPlanDetail(
                plan_id=plan_id,
                city="测试",
                community_name="测试小区",
                name="测试户型",
                area_square_meters=100,
                room_summary="3室",
            )

        def get_structure_mesh(self, plan_id: str):  # type: ignore[no-untyped-def]
            raise KeyError(plan_id)

        def create_design(self, plan_id: str) -> str:
            raise RuntimeError("unavailable")

    service = FloorPlanService(
        db_session=db_session, adapter=AdapterThatRaisesOnMesh(), cache=KujialeCache(db_session)
    )
    with pytest.raises(StructureResolutionError, match="无法获取户型"):
        service.create_snapshots("missing-mesh")
