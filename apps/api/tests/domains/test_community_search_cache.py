"""搜小区缓存：只有同一城市、同一关键词完整查询过且未过期，才不请求酷家乐。"""

import pytest
from redis.exceptions import RedisError
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.schemas import FloorPlanCommunitySearchResult
from app.domains.floorplans.service import FloorPlanService
from app.integrations.kujiale.cache import COMMUNITY_SEARCH_TTL_SECONDS, KujialeCache

HANGZHOU = 175
FOSHAN = 294


def _community(
    community_id: str, name: str, city_id: int = HANGZHOU
) -> FloorPlanCommunitySearchResult:
    return FloorPlanCommunitySearchResult(
        community_id=community_id, name=name, city_id=city_id, city_name=f"城市{city_id}"
    )


# 上游返回顺序故意与 community_id 顺序不同，用来确认缓存命中时顺序不变。
CATALOG = [
    _community("c3", "阳光花园"),
    _community("c1", "阳光花园北区"),
    _community("c2", "阳光里"),
    _community("f1", "阳光花园", FOSHAN),
]


class CommunityAdapter:
    def __init__(self) -> None:
        self.catalog = list(CATALOG)
        self.calls: list[tuple[int, str]] = []
        self.error: Exception | None = None

    def search_communities(
        self, area_id: int, keyword: str
    ) -> list[FloorPlanCommunitySearchResult]:
        self.calls.append((area_id, keyword))
        if self.error is not None:
            raise self.error
        return [c for c in self.catalog if c.city_id == area_id and keyword in c.name]


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def adapter() -> CommunityAdapter:
    return CommunityAdapter()


@pytest.fixture
def service(db_session: Session, adapter: CommunityAdapter) -> FloorPlanService:
    return FloorPlanService(db_session, adapter, KujialeCache(db_session))


def test_narrow_search_does_not_hide_communities_from_broader_keyword(
    service: FloorPlanService, adapter: CommunityAdapter
) -> None:
    assert [c.name for c in service.search_communities(HANGZHOU, "阳光花园北")] == ["阳光花园北区"]

    results = service.search_communities(HANGZHOU, "阳光")

    assert [c.name for c in results] == ["阳光花园", "阳光花园北区", "阳光里"]
    assert adapter.calls == [(HANGZHOU, "阳光花园北"), (HANGZHOU, "阳光")]


def test_repeated_search_reuses_complete_result_in_upstream_order(
    service: FloorPlanService, adapter: CommunityAdapter
) -> None:
    first = service.search_communities(HANGZHOU, "阳光")

    assert service.search_communities(HANGZHOU, "阳光") == first
    assert [c.community_id for c in first] == ["c3", "c1", "c2"]
    assert adapter.calls == [(HANGZHOU, "阳光")]


def test_communities_are_written_in_id_order(
    service: FloorPlanService, db_session: Session
) -> None:
    """写入顺序固定，并发搜索重叠的关键词时才不会互相死锁。"""
    service.search_communities(HANGZHOU, "阳光")

    written = db_session.scalars(
        select(db_models.KujialeCommunity.community_id).order_by(db_models.KujialeCommunity.id)
    ).all()
    assert written == ["c1", "c2", "c3"]


def test_same_keyword_in_another_city_queries_upstream(
    service: FloorPlanService, adapter: CommunityAdapter
) -> None:
    service.search_communities(HANGZHOU, "阳光")

    assert [c.community_id for c in service.search_communities(FOSHAN, "阳光")] == ["f1"]
    assert adapter.calls == [(HANGZHOU, "阳光"), (FOSHAN, "阳光")]


def test_result_from_another_adapter_is_not_reused(
    service: FloorPlanService, db_session: Session
) -> None:
    class OtherAdapter(CommunityAdapter):
        pass

    service.search_communities(HANGZHOU, "阳光")
    other = OtherAdapter()

    FloorPlanService(db_session, other, KujialeCache(db_session)).search_communities(
        HANGZHOU, "阳光"
    )

    assert other.calls == [(HANGZHOU, "阳光")]


def test_expired_search_queries_upstream_again(
    service: FloorPlanService, adapter: CommunityAdapter, community_search_redis
) -> None:
    service.search_communities(HANGZHOU, "阳光")
    assert list(community_search_redis.ttls.values()) == [COMMUNITY_SEARCH_TTL_SECONDS]

    adapter.catalog.append(_community("c4", "阳光新城"))
    community_search_redis.store.clear()

    results = service.search_communities(HANGZHOU, "阳光")
    assert [c.community_id for c in results] == ["c3", "c1", "c2", "c4"]
    assert len(adapter.calls) == 2


def test_missing_community_row_queries_upstream_again(
    service: FloorPlanService, adapter: CommunityAdapter, db_session: Session
) -> None:
    first = service.search_communities(HANGZHOU, "阳光")
    db_session.execute(
        delete(db_models.KujialeCommunity).where(
            db_models.KujialeCommunity.community_id == "c2"
        )
    )

    assert service.search_communities(HANGZHOU, "阳光") == first
    assert len(adapter.calls) == 2
    # 按 id 选小区依赖这张表，重新查询后须补齐。
    assert service.cache.get_community_by_id("c2") == first[2]


@pytest.mark.parametrize("community_id", ["", "c1"])
def test_result_with_blank_or_duplicate_id_is_not_cached(
    service: FloorPlanService,
    adapter: CommunityAdapter,
    community_search_redis,
    community_id: str,
) -> None:
    adapter.catalog.append(_community(community_id, "阳光新城"))

    first = service.search_communities(HANGZHOU, "阳光")

    assert service.search_communities(HANGZHOU, "阳光") == first
    assert len(first) == 4
    assert len(adapter.calls) == 2
    assert community_search_redis.store == {}


def test_empty_result_is_not_cached(
    service: FloorPlanService, adapter: CommunityAdapter, community_search_redis
) -> None:
    assert service.search_communities(HANGZHOU, "不存在") == []
    assert service.search_communities(HANGZHOU, "不存在") == []
    assert len(adapter.calls) == 2
    assert community_search_redis.store == {}


def test_upstream_failure_propagates_without_caching_or_partial_rows(
    service: FloorPlanService, adapter: CommunityAdapter, community_search_redis
) -> None:
    service.search_communities(HANGZHOU, "阳光花园北")
    keys = set(community_search_redis.store)
    adapter.error = RuntimeError("kujiale down")

    with pytest.raises(RuntimeError, match="kujiale down"):
        service.search_communities(HANGZHOU, "阳光")

    assert set(community_search_redis.store) == keys
    # 已完整查过的关键词不受上游故障影响。
    assert [c.community_id for c in service.search_communities(HANGZHOU, "阳光花园北")] == ["c1"]


def test_redis_outage_falls_back_to_upstream(
    service: FloorPlanService, adapter: CommunityAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    class BrokenRedis:
        def get(self, *args, **kwargs):
            raise RedisError("redis down")

        def set(self, *args, **kwargs):
            raise RedisError("redis down")

    monkeypatch.setattr("app.integrations.kujiale.cache._redis_client", BrokenRedis())
    service.search_communities(HANGZHOU, "阳光花园北")

    for _ in range(2):
        results = service.search_communities(HANGZHOU, "阳光")
        assert [c.community_id for c in results] == ["c3", "c1", "c2"]
    assert len(adapter.calls) == 3
