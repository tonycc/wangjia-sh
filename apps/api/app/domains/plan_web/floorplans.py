"""网站的户型搜索与导入：在现有户型服务外加缓存、限流和并发名额。"""

import hashlib
import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from threading import BoundedSemaphore
from typing import Any

from pydantic import BaseModel
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.core.storage import StorageBackendError
from app.db.models import FloorPlanSnapshot, StructureSnapshot
from app.domains.floorplans.schemas import (
    FloorPlanAreaCatalog,
    FloorPlanCommunitySearchResult,
    FloorPlanSearchResponse,
)
from app.domains.floorplans.schemas import StructureSnapshot as StructureSnapshotView
from app.domains.floorplans.service import (
    FloorPlanSearchValidationError,
    FloorPlanService,
    StructureResolutionError,
)
from app.domains.plan_web.counters import (
    Counter,
    LimitExceededError,
    give_back,
    per_day,
    per_minute,
    take,
)
from app.domains.plan_web.plans import to_floor_plan
from app.domains.plan_web.schemas import PlanWebImportedFloorPlan, PlanWebStructureSnapshot
from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.schemas import KujialeFloorPlanDetail

logger = logging.getLogger(__name__)

SEARCH_CACHE_SECONDS = 10 * 60
AREA_CACHE_SECONDS = 24 * 60 * 60
# 请求酷家乐期间会占用数据库连接，单次可长达 15 秒；每个进程只允许这么多请求同时进行，
# 保证其他用户仍能打开和保存方案。
PROVIDER_SLOTS = 4
_provider_slots = BoundedSemaphore(PROVIDER_SLOTS)


class ProviderBusyError(Exception):
    pass


class FloorPlanNotSearchedError(LookupError):
    """本地没有搜索时存下的户型信息。"""


class _DesignQuotaAdapter:
    """只在真正新建酷家乐方案时计数；等锁后读到他人结果、重取结构和重试都不计。"""

    def __init__(
        self, adapter: KujialeAdapter, reserve: Callable[[], None], release: Callable[[], None]
    ) -> None:
        self._adapter = adapter
        self._reserve = reserve
        self._release = release

    def __getattr__(self, name: str) -> Any:
        return getattr(self._adapter, name)

    def create_design(self, plan_id: str) -> str:
        self._reserve()
        try:
            return self._adapter.create_design(plan_id)
        except Exception:
            self._release()
            raise


@contextmanager
def provider_slot() -> Iterator[None]:
    """取不到名额时不排队。"""
    if not _provider_slots.acquire(blocking=False):
        raise ProviderBusyError
    try:
        yield
    finally:
        _provider_slots.release()


class PlanWebFloorPlanService:
    def __init__(
        self,
        *,
        db_session: Session,
        floorplans: FloorPlanService,
        cache: KujialeCache,
        redis: Redis,
        settings: Settings,
        tenant_id: str,
        user_id: str,
    ) -> None:
        self.db_session = db_session
        self.floorplans = floorplans
        self.cache = cache
        self.redis = redis
        self.settings = settings
        self.user_id = user_id
        # 切换租户或 mock/real 后不能命中之前的结果。
        self.source = f"{tenant_id}:{type(floorplans.adapter).__name__}"

    def list_areas(self) -> FloorPlanAreaCatalog:
        key = self._cache_key("areas", {})
        cached = self._read_cache(key, FloorPlanAreaCatalog)
        if cached is not None:
            return cached
        with provider_slot():
            areas = self.floorplans.list_areas()
        if areas.provinces:
            self._write_cache(key, areas, AREA_CACHE_SECONDS)
        return areas

    def search_communities(
        self, *, area_id: int, keyword: str
    ) -> list[FloorPlanCommunitySearchResult]:
        self._count_user_search()
        cached = self.floorplans.cached_communities(area_id=area_id, keyword=keyword)
        if cached:
            return cached
        with provider_slot():
            self._count_site_search()
            results = self.floorplans.search_communities(area_id=area_id, keyword=keyword)
            self.db_session.commit()
        return results

    def search_floorplans(self, **params) -> FloorPlanSearchResponse:
        if not params.get("keyword") and not params.get("community_id"):
            raise FloorPlanSearchValidationError
        self._count_user_search()
        key = self._cache_key("floorplans", params)
        cached = self._read_cache(key, FloorPlanSearchResponse)
        if cached is not None:
            return cached
        with provider_slot():
            self._count_site_search()
            result = self.floorplans.search_floorplans(**params)
            # 导入时要用到搜索结果，须先落库再缓存。
            self.db_session.commit()
        if result.items:
            self._write_cache(key, result, SEARCH_CACHE_SECONDS)
        return result

    def import_floorplan(self, plan_id: str) -> PlanWebImportedFloorPlan:
        """已导入过的户型直接读最近一次的快照，不等锁、不占名额也不计数。"""
        row = self._latest_snapshot(plan_id)
        searched = self.floorplans.searched_floorplan(plan_id)
        if row is None or not self.floorplans.is_usable_snapshot(row):
            if searched is None:
                raise FloorPlanNotSearchedError(plan_id)
            self._create_snapshots(plan_id)
        elif self._is_outdated(row, searched):
            imported = self._to_imported(row)
            try:
                self._create_snapshots(plan_id)
            except (ProviderBusyError, StorageBackendError, StructureResolutionError):
                # 只是更正摘要，失败时仍可打开。
                self.db_session.rollback()
                return imported
        else:
            return self._to_imported(row)
        row = self._latest_snapshot(plan_id)
        if row is None:
            raise StructureResolutionError("无法获取有效户型结构，请稍后重试")
        return self._to_imported(row)

    def _is_outdated(
        self, row: StructureSnapshot, searched: KujialeFloorPlanDetail | None
    ) -> bool:
        """小程序导入时可能采用用户提交的摘要；以搜索结果为准，用本地结构重建即可更正。"""
        return (
            searched is not None
            and bool(searched.community_name.strip())
            and not self.floorplans.describes_snapshot(searched, row.floor_plan_snapshot)
            and self.floorplans.has_local_structure(row.floor_plan_snapshot.source_plan_id)
        )

    def _create_snapshots(self, plan_id: str) -> None:
        service = FloorPlanService(
            db_session=self.db_session,
            adapter=_DesignQuotaAdapter(
                self.floorplans.adapter, self._reserve_design, self._release_design
            ),
            cache=self.cache,
            storage=self.floorplans.storage,
        )
        with provider_slot():
            try:
                service.create_snapshots(plan_id)
            except StructureResolutionError as error:
                # 限流发生在新建酷家乐方案之前，户型服务会把它一并包装。
                if isinstance(error.__cause__, LimitExceededError | RedisError):
                    raise error.__cause__ from None
                raise

    def _design_counters(self) -> list[Counter]:
        settings = self.settings
        return [
            per_day(
                "user", f"import:user:{self.user_id}", settings.plan_web_import_user_daily_limit
            ),
            per_day("site", "import:site", settings.plan_web_import_site_daily_limit),
        ]

    def _reserve_design(self) -> None:
        try:
            take(self.redis, self._design_counters())
        except LimitExceededError as error:
            if error.scope == "site":
                limit = self.settings.plan_web_import_site_daily_limit
                logger.warning("plan_web.import.site_daily_limit_reached limit=%s", limit)
            raise

    def _release_design(self) -> None:
        try:
            give_back(self.redis, self._design_counters())
        except RedisError:
            logger.warning("plan_web.import.release_failed")

    def _latest_snapshot(self, plan_id: str) -> StructureSnapshot | None:
        return self.db_session.scalar(
            select(StructureSnapshot)
            .join(StructureSnapshot.floor_plan_snapshot)
            .where(FloorPlanSnapshot.source_plan_id == plan_id)
            .options(selectinload(StructureSnapshot.floor_plan_snapshot))
            .order_by(StructureSnapshot.created_at.desc(), StructureSnapshot.id.desc())
            .limit(1)
        )

    @staticmethod
    def _to_imported(row: StructureSnapshot) -> PlanWebImportedFloorPlan:
        structure = StructureSnapshotView(
            id=row.id,
            floor_plan_snapshot_id=row.floor_plan_snapshot_id,
            rooms=row.rooms,
            walls=row.walls,
            openings=row.openings,
            element_mesh_summary=row.element_mesh_summary,
        )
        return PlanWebImportedFloorPlan(
            floor_plan=to_floor_plan(row.floor_plan_snapshot),
            structure_snapshot=PlanWebStructureSnapshot(
                **structure.model_dump(exclude={"raw_snapshot_url"})
            ),
        )

    def _count_user_search(self) -> None:
        limit = self.settings.plan_web_search_user_minute_limit
        take(self.redis, [per_minute("user", f"search:user:{self.user_id}", limit)])

    def _count_site_search(self) -> None:
        """只计实际发往酷家乐的搜索。"""
        limit = self.settings.plan_web_search_site_minute_limit
        take(self.redis, [per_minute("site", "search:site", limit)])

    def _cache_key(self, kind: str, params: dict) -> str:
        raw = json.dumps([self.source, params], ensure_ascii=False, sort_keys=True)
        return f"plan-web:cache:{kind}:{hashlib.sha256(raw.encode()).hexdigest()}"

    def _read_cache[T: BaseModel](self, key: str, model: type[T]) -> T | None:
        try:
            stored = self.redis.get(key)
        except RedisError:
            return None
        return model.model_validate_json(stored) if stored else None

    def _write_cache(self, key: str, value: BaseModel, ttl_seconds: int) -> None:
        try:
            self.redis.set(key, value.model_dump_json(), ex=ttl_seconds)
        except RedisError:
            logger.warning("plan_web.cache.write_failed")
