from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.dialects import postgresql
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
from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeFloorPlanSearchPage,
)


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

    response = service.search_floorplans(city="深圳", community="阳光花园", keyword=None)

    assert response.total == 2
    assert [result.plan_id for result in response.items] == [
        "kjl-sz-sunshine-a2",
        "kjl-sz-sunshine-b1",
    ]
    assert response.items[0].community_name == "阳光花园"
    assert response.items[0].room_summary == "3室2厅1卫"


def test_cache_get_floorplan_by_plan_id_after_search(db_session: Session) -> None:
    # OPT3-5 #12:搜索已把结果写进缓存,再按 plan_id 命中,免重复打 Kujiale API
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


def test_create_snapshots_archives_to_storage_only_for_new_versions(
    db_session: Session,
) -> None:
    written: list[str] = []

    def put_json(path: str, data: object) -> SimpleNamespace:
        written.append(path)
        return SimpleNamespace(url=f"https://storage.test/{path}")

    plan = "kjl-sz-sunshine-a2"
    paths = [f"kujiale/floorplans/{plan}/{name}.json" for name in ("raw", "mesh")]
    service = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        cache=KujialeCache(db_session),
        storage=SimpleNamespace(put_json=put_json),
    )

    first = service.create_snapshots(plan)
    second = service.create_snapshots(plan)

    assert written == paths
    assert second.structure_snapshot.id == first.structure_snapshot.id
    assert second.structure_snapshot.raw_snapshot_url == f"https://storage.test/{paths[1]}"

    cached = db_session.scalar(
        select(db_models.KujialeStructure).where(db_models.KujialeStructure.plan_id == plan)
    )
    cached.elements = [*(cached.elements or []), {"id": "new-structural-element"}]
    db_session.commit()

    assert service.create_snapshots(plan).structure_snapshot.id != first.structure_snapshot.id
    assert written == paths * 2


def test_create_snapshots_does_not_lock_floorplan_row_while_archiving(
    db_session: Session,
) -> None:
    statements: list[str] = []

    @event.listens_for(db_session, "do_orm_execute")
    def record(state) -> None:
        if state.is_select:
            statements.append(str(state.statement.compile(dialect=postgresql.dialect())))

    FloorPlanService(
        db_session=db_session, adapter=MockKujialeAdapter(), cache=KujialeCache(db_session)
    ).create_snapshots("kjl-sz-sunshine-a2")

    assert any("kujiale_floorplans" in statement for statement in statements)
    assert not any("FOR UPDATE" in statement for statement in statements)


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
            return KujialeFloorPlanSearchPage()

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
    with pytest.raises(StructureResolutionError, match="无法获取有效户型结构"):
        service.create_snapshots("missing-mesh")


class KeywordAreaSearchAdapter:
    def __init__(self, total: int) -> None:
        self.total = total
        self.calls: list[dict[str, int | str | None]] = []

    def list_areas(self):  # type: ignore[no-untyped-def]
        from app.domains.floorplans.schemas import FloorPlanAreaCatalog

        return FloorPlanAreaCatalog(provinces=[])

    def search_floorplans(self, **kwargs):  # type: ignore[no-untyped-def]
        self.calls.append(
            {
                "community_id": kwargs.get("community_id"),
                "keyword": kwargs.get("keyword"),
                "area_id": kwargs.get("area_id"),
                "start": kwargs.get("start", 0),
                "num": kwargs.get("num", 20),
            }
        )
        start = int(kwargs.get("start", 0))
        num = int(kwargs.get("num", 20))
        items = [
            KujialeFloorPlan(
                plan_id=f"plan-{index:02d}",
                city="佛山",
                community_name="保利天汇",
                name=f"保利天汇户型 {index}",
                area_square_meters=80 + index,
                room_summary="3室2厅1卫",
            )
            for index in range(start, min(start + num, self.total))
        ]
        return KujialeFloorPlanSearchPage(items=items, total=self.total)


def _seed_community(db_session: Session, *, community_id: str, city_id: int) -> None:
    db_session.add(
        db_models.KujialeCommunity(
            community_id=community_id,
            name="保利天汇",
            city_id=city_id,
            city_name="佛山市",
        )
    )
    db_session.flush()


def test_search_floorplans_with_community_id_uses_city_keyword_not_community_scope(
    db_session: Session,
) -> None:
    community_id = "comm-poly"
    _seed_community(db_session, community_id=community_id, city_id=294)
    adapter = KeywordAreaSearchAdapter(total=3770)
    service = FloorPlanService(
        db_session=db_session, adapter=adapter, cache=KujialeCache(db_session)
    )

    response = service.search_floorplans(
        community_id=community_id,
        start=0,
        num=20,
    )

    assert response.total == 3770
    assert len(response.items) == 20
    assert adapter.calls
    assert adapter.calls[0]["community_id"] is None
    assert adapter.calls[0]["keyword"] == "保利天汇"
    assert adapter.calls[0]["area_id"] == 294


def test_search_floorplans_keeps_community_id_when_cache_cannot_resolve(
    db_session: Session,
) -> None:
    adapter = KeywordAreaSearchAdapter(total=1)
    service = FloorPlanService(
        db_session=db_session, adapter=adapter, cache=KujialeCache(db_session)
    )

    response = service.search_floorplans(
        community_id="unknown-community",
        keyword="保利天汇",
        start=0,
        num=20,
    )

    assert response.total == 1
    assert adapter.calls[0]["community_id"] == "unknown-community"
    assert adapter.calls[0]["keyword"] == "保利天汇"
    assert adapter.calls[0]["area_id"] is None


def test_search_floorplans_rejects_unscoped_keyword_search(
    db_session: Session,
) -> None:
    from app.domains.floorplans.service import FloorPlanSearchValidationError

    service = FloorPlanService(
        db_session=db_session,
        adapter=KeywordAreaSearchAdapter(total=0),
        cache=KujialeCache(db_session),
    )

    with pytest.raises(FloorPlanSearchValidationError):
        service.search_floorplans(keyword="保利天汇", start=0, num=20)


def test_search_floorplans_rejects_city_only_when_city_not_in_catalog(
    db_session: Session,
) -> None:
    """city 无法解析为 area_id 时不得当作有效地理约束。"""
    from app.domains.floorplans.service import FloorPlanSearchValidationError

    service = FloorPlanService(
        db_session=db_session,
        adapter=KeywordAreaSearchAdapter(total=0),
        cache=KujialeCache(db_session),
    )

    with pytest.raises(FloorPlanSearchValidationError):
        service.search_floorplans(city="不存在的城市", keyword="保利天汇", start=0, num=20)


def test_search_floorplans_resolves_city_name_to_area_id(
    db_session: Session,
) -> None:
    """city=深圳 → mock 目录 area_id=440300，适配器收到 area_id。"""
    from app.integrations.kujiale.mock import MockKujialeAdapter

    class TrackingMock(MockKujialeAdapter):
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def search_floorplans(self, **kwargs):  # type: ignore[no-untyped-def]
            self.calls.append(kwargs)
            return super().search_floorplans(**kwargs)

    mock = TrackingMock()
    service = FloorPlanService(
        db_session=db_session, adapter=mock, cache=KujialeCache(db_session)
    )
    response = service.search_floorplans(city="深圳", keyword="阳光", start=0, num=20)

    assert response.total == 2
    assert mock.calls[0]["area_id"] == 440300
    assert mock.calls[0]["keyword"] == "阳光"


def test_search_floorplans_standard_city_name_matches_mock_catalog(
    db_session: Session,
) -> None:
    """areas 返回「深圳市」时解析 area_id 后不应因 city 后缀导致 mock 零结果。"""
    service = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        cache=KujialeCache(db_session),
    )

    response = service.search_floorplans(city="深圳市", keyword="阳光", start=0, num=20)

    assert response.total == 2
    assert [item.plan_id for item in response.items] == [
        "kjl-sz-sunshine-a2",
        "kjl-sz-sunshine-b1",
    ]


def test_search_floorplans_returns_paginated_page(db_session: Session) -> None:
    community_id = "comm-poly"
    _seed_community(db_session, community_id=community_id, city_id=294)
    adapter = KeywordAreaSearchAdapter(total=25)
    service = FloorPlanService(
        db_session=db_session, adapter=adapter, cache=KujialeCache(db_session)
    )

    first_page = service.search_floorplans(
        community_id=community_id,
        start=0,
        num=20,
    )
    second_page = service.search_floorplans(
        community_id=community_id,
        start=20,
        num=20,
    )

    assert first_page.total == 25
    assert len(first_page.items) == 20
    assert second_page.total == 25
    assert len(second_page.items) == 5


@pytest.mark.parametrize("bad", ["empty", "invalid_contour", "invalid_wall"])
def test_invalid_structure_is_not_cached_and_retry_recovers(db_session, bad):
    from app.integrations.kujiale.schemas import KujialeStructureMesh
    adapter = MockKujialeAdapter()
    valid = adapter.get_structure_mesh("kjl-sz-sunshine-a2")
    invalid = KujialeStructureMesh(plan_id="bad") if bad == "empty" else valid.model_copy(deep=True)
    if bad == "invalid_contour":
        invalid.roomInfoList[0]["roomContour"] = {"curves": []}
    if bad == "invalid_wall":
        invalid.wallProfile[0]["thickness"] = -10
    adapter.get_structure_mesh = lambda _: invalid
    service = FloorPlanService(db_session, adapter, KujialeCache(db_session))
    with pytest.raises(StructureResolutionError):
        service.create_snapshots("kjl-sz-sunshine-a2")
    assert service.cache.get_structure("kjl-sz-sunshine-a2") is None
    assert db_session.scalar(select(func.count()).select_from(db_models.StructureSnapshot)) == 0
    adapter.get_structure_mesh = lambda _: valid
    assert service.create_snapshots("kjl-sz-sunshine-a2").structure_snapshot.rooms


def test_invalid_local_structure_is_refetched_but_old_one_is_kept(db_session):
    from datetime import UTC, datetime, timedelta

    from app.integrations.kujiale.schemas import KujialeStructureMesh
    adapter = MockKujialeAdapter()
    plan = "kjl-sz-sunshine-a2"
    valid = adapter.get_structure_mesh(plan)
    calls = []
    adapter.get_structure_mesh = lambda design: calls.append(design) or valid
    service = FloorPlanService(db_session, adapter, KujialeCache(db_session))
    service.cache.save_structure(plan, KujialeStructureMesh(plan_id=plan))
    first = service.create_snapshots(plan)
    assert len(calls) == 1

    row = db_session.scalar(select(db_models.KujialeStructure))
    row.updated_at = datetime.now(UTC) - timedelta(days=400)
    db_session.commit()
    second = service.create_snapshots(plan)
    assert len(calls) == 1
    assert second.structure_snapshot.id == first.structure_snapshot.id


def test_contour_start_does_not_change_the_stored_structure(db_session):
    adapter = MockKujialeAdapter()
    plan = "kjl-sz-sunshine-a2"
    valid = adapter.get_structure_mesh(plan)
    service = FloorPlanService(db_session, adapter, KujialeCache(db_session))
    snapshot_ids = set()
    for offset in (0, 1, 2):
        mesh = valid.model_copy(deep=True)
        for room in mesh.roomInfoList:
            curves = room["roomContour"]["curves"]
            room["roomContour"]["curves"] = curves[offset:] + curves[:offset]
        adapter.get_structure_mesh = lambda _, mesh=mesh: mesh
        snapshot_ids.add(service.create_snapshots(plan).structure_snapshot.id)
        # 清掉本地结构，迫使下一轮重新获取。
        db_session.delete(db_session.scalar(select(db_models.KujialeStructure)))
        db_session.commit()
    assert len(snapshot_ids) == 1


def test_canonical_contour_only_rotates_the_loop():
    from app.domains.floorplans.room_contours import canonical_room_contours

    mesh = MockKujialeAdapter().get_structure_mesh("kjl-sz-sunshine-a2")
    before = mesh.model_dump()
    result = canonical_room_contours(mesh.roomInfoList)
    assert mesh.model_dump() == before
    for source, room in zip(mesh.roomInfoList, result, strict=True):
        curves = source["roomContour"]["curves"]
        rotations = [curves[i:] + curves[:i] for i in range(len(curves))]
        assert room["roomContour"]["curves"] in rotations


def test_empty_metadata_cannot_create_degraded_snapshot(db_session):
    from app.domains.floorplans.schemas import CreateSnapshotRequest
    adapter = MockKujialeAdapter()
    def missing(_):
        raise KeyError("missing")
    adapter.get_floorplan = missing
    service = FloorPlanService(db_session, adapter, KujialeCache(db_session))
    with pytest.raises(StructureResolutionError, match="摘要不完整"):
        service.create_snapshots("kjl-sz-sunshine-a2", CreateSnapshotRequest())
    assert db_session.scalar(select(func.count()).select_from(db_models.FloorPlanSnapshot)) == 0


def test_existing_design_failure_does_not_create_another_design(db_session):
    adapter = MockKujialeAdapter()
    service = FloorPlanService(db_session, adapter, KujialeCache(db_session))
    service.cache.save_design_id("kjl-sz-sunshine-a2", "existing")
    def fail(_):
        raise RuntimeError("transient")
    adapter.get_structure_mesh = fail
    adapter.create_design = lambda _: pytest.fail("不能因临时错误重复创建供应商方案")
    with pytest.raises(StructureResolutionError):
        service.create_snapshots("kjl-sz-sunshine-a2")
