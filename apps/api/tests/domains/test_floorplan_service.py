import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanNotFoundError, FloorPlanService
from app.integrations.kujiale.mock import MockKujialeAdapter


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
    service = FloorPlanService(db_session=db_session, adapter=MockKujialeAdapter())

    results = service.search_floorplans(city="深圳", community="阳光花园", keyword=None)

    assert [result.plan_id for result in results] == [
        "kjl-sz-sunshine-a2",
        "kjl-sz-sunshine-b1",
    ]
    assert results[0].community_name == "阳光花园"
    assert results[0].room_summary == "3室2厅1卫"


def test_create_snapshots_persists_floorplan_and_structure(
    db_session: Session,
) -> None:
    service = FloorPlanService(db_session=db_session, adapter=MockKujialeAdapter())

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


def test_create_snapshots_raises_not_found_for_unknown_plan(
    db_session: Session,
) -> None:
    service = FloorPlanService(db_session=db_session, adapter=MockKujialeAdapter())

    with pytest.raises(FloorPlanNotFoundError):
        service.create_snapshots("not-found")
