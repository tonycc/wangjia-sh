import logging
from collections.abc import Callable
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import StringConstraints
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.storage import StorageBackendError, build_design_model_storage, build_storage
from app.core.tenancy import TenantContext, resolve_plan_web_tenant_context
from app.db.session import get_db_session
from app.domains.floorplans.schemas import (
    FloorPlanAreaCatalog,
    FloorPlanCommunitySearchResult,
    FloorPlanSearchResponse,
)
from app.domains.floorplans.service import (
    FloorPlanNotFoundError,
    FloorPlanSearchValidationError,
    FloorPlanService,
    StructureResolutionError,
)
from app.domains.ops_plan_layouts.schemas import PlanLayoutSeed
from app.domains.ops_plan_layouts.service import (
    PlanLayoutSeedCorrupt,
    PlanLayoutSnapshotNotFound,
    read_for_snapshot,
)
from app.domains.plan_furniture.schemas import PlanFurnitureCatalogResponse
from app.domains.plan_furniture.service import PlanFurnitureService
from app.domains.plan_web.counters import LimitExceededError, get_redis
from app.domains.plan_web.dependencies import (
    PlanWebSession,
    require_plan_web_enabled,
    require_plan_web_session,
)
from app.domains.plan_web.errors import PlanWebRoute, api_error, service_unavailable
from app.domains.plan_web.floorplans import (
    FloorPlanNotSearchedError,
    PlanWebFloorPlanService,
    ProviderBusyError,
)
from app.domains.plan_web.schemas import PlanWebImportedFloorPlan
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.client import KujialeApiError
from app.integrations.kujiale.factory import KujialeConfigurationError, build_kujiale_adapter

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/plan-web",
    tags=["plan-web"],
    dependencies=[Depends(require_plan_web_enabled)],
    route_class=PlanWebRoute,
)

DbDep = Annotated[Session, Depends(get_db_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[PlanWebSession, Depends(require_plan_web_session)]


def get_plan_web_tenant(
    _session: SessionDep, db_session: DbDep, settings: SettingsDep
) -> TenantContext:
    return resolve_plan_web_tenant_context(db_session, settings)


TenantDep = Annotated[TenantContext, Depends(get_plan_web_tenant)]


def get_floorplan_service(
    session: SessionDep, tenant: TenantDep, db_session: DbDep, settings: SettingsDep
) -> PlanWebFloorPlanService:
    effective = get_effective_config(db_session, tenant.tenant_id)
    if settings.environment != "local" and effective.kujiale_mode == "mock":
        # 不能把假户型给真实用户。
        logger.warning("plan_web.kujiale.mock_mode")
        raise service_unavailable()
    try:
        adapter = build_kujiale_adapter(effective)
    except KujialeConfigurationError as error:
        logger.warning("plan_web.kujiale.not_configured reason=%s", error.reason)
        raise service_unavailable() from error
    cache = KujialeCache(db_session)
    return PlanWebFloorPlanService(
        db_session=db_session,
        floorplans=FloorPlanService(
            db_session=db_session, adapter=adapter, cache=cache, storage=build_storage(settings)
        ),
        cache=cache,
        redis=get_redis(),
        settings=settings,
        tenant_id=tenant.tenant_id,
        user_id=session.user.id,
    )


ServiceDep = Annotated[PlanWebFloorPlanService, Depends(get_floorplan_service)]

_LIMIT_MESSAGES = {
    "search": "搜索过于频繁，请稍后再试",
    "import": "今天打开的新户型已达上限，请明天再试；打开过的户型不受影响",
}


def _limited(error: LimitExceededError, action: str) -> HTTPException:
    return api_error(
        status.HTTP_429_TOO_MANY_REQUESTS,
        f"{action.upper()}_LIMITED",
        _LIMIT_MESSAGES[action],
        {"Retry-After": str(error.retry_after_seconds)},
    )


def _busy() -> HTTPException:
    return api_error(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "FLOORPLAN_BUSY",
        "当前访问人数较多，请稍后重试",
        {"Retry-After": "5"},
    )


def _search[T](search: Callable[[], T]) -> T:
    try:
        return search()
    except LimitExceededError as error:
        raise _limited(error, "search") from error
    except ProviderBusyError as error:
        raise _busy() from error
    except RedisError as error:
        raise service_unavailable() from error
    except (httpx.HTTPError, KujialeApiError, ValueError, KeyError) as error:
        logger.warning("plan_web.kujiale.search_failed error=%s", error.__class__.__name__)
        raise api_error(
            status.HTTP_503_SERVICE_UNAVAILABLE, "FLOORPLAN_UNAVAILABLE", "暂时无法搜索，请稍后重试"
        ) from error


@router.get("/floorplans/areas", response_model=FloorPlanAreaCatalog)
def list_areas(service: ServiceDep) -> FloorPlanAreaCatalog:
    return _search(service.list_areas)


@router.get(
    "/floorplans/communities/search", response_model=list[FloorPlanCommunitySearchResult]
)
def search_communities(
    service: ServiceDep,
    area_id: Annotated[int, Query(gt=0)],
    keyword: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=2, max_length=64), Query()
    ],
) -> list[FloorPlanCommunitySearchResult]:
    return _search(lambda: service.search_communities(area_id=area_id, keyword=keyword))


@router.get("/floorplans/search", response_model=FloorPlanSearchResponse)
def search_floorplans(
    service: ServiceDep,
    area_id: Annotated[int, Query(gt=0)],
    keyword: Annotated[str | None, Query(max_length=64)] = None,
    community_id: Annotated[str | None, Query(max_length=128)] = None,
    spec_type: int | None = None,
    area_type: int | None = None,
    start: Annotated[int, Query(ge=0, le=10_000)] = 0,
    num: Annotated[int, Query(ge=1, le=50)] = 20,
) -> FloorPlanSearchResponse:
    try:
        return _search(
            lambda: service.search_floorplans(
                area_id=area_id,
                keyword=(keyword or "").strip() or None,
                community_id=community_id,
                spec_type=spec_type,
                area_type=area_type,
                start=start,
                num=num,
            )
        )
    except FloorPlanSearchValidationError as error:
        raise api_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "SEARCH_INVALID", "请先选择小区或输入关键词"
        ) from error


@router.post("/floorplans/{plan_id}/snapshots", response_model=PlanWebImportedFloorPlan)
def import_floorplan(
    plan_id: Annotated[str, Path(min_length=1, max_length=128)],
    service: ServiceDep,
    session: SessionDep,
) -> PlanWebImportedFloorPlan:
    """打开户型；只使用搜索时存下的信息，不接收客户端提交的小区名和面积。"""
    log_event("plan_web.floorplan.requested", plan_id=plan_id, user_id=session.user.id)
    try:
        return service.import_floorplan(plan_id)
    except (FloorPlanNotSearchedError, FloorPlanNotFoundError) as error:
        raise api_error(
            status.HTTP_404_NOT_FOUND, "FLOORPLAN_NOT_FOUND", "没有找到这个户型，请重新搜索"
        ) from error
    except LimitExceededError as error:
        raise _limited(error, "import") from error
    except ProviderBusyError as error:
        raise _busy() from error
    except (RedisError, StorageBackendError) as error:
        raise service_unavailable() from error
    except StructureResolutionError as error:
        raise api_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "FLOORPLAN_UNAVAILABLE",
            "暂时无法打开这个户型，请稍后重试或换一个户型",
        ) from error


@router.get(
    "/layout-seeds/{structure_snapshot_id}",
    response_model=PlanLayoutSeed,
    response_model_exclude_none=True,
)
def get_layout_seed(
    structure_snapshot_id: str, _session: SessionDep, db_session: DbDep
) -> PlanLayoutSeed:
    """运营布局；没有时返回 404，由网页自动布置。"""
    try:
        hit = read_for_snapshot(db_session, structure_snapshot_id)
    except PlanLayoutSnapshotNotFound:
        hit = None
    except PlanLayoutSeedCorrupt:
        logger.warning("plan_web.layout_seed.corrupt snapshot=%s", structure_snapshot_id)
        hit = None
    if hit is None:
        raise api_error(status.HTTP_404_NOT_FOUND, "LAYOUT_NOT_FOUND", "没有预设布局")
    return hit.seed


@router.get("/furniture-catalog", response_model=PlanFurnitureCatalogResponse)
def get_furniture_catalog(
    tenant: TenantDep, db_session: DbDep, settings: SettingsDep
) -> PlanFurnitureCatalogResponse:
    return PlanFurnitureService(
        db_session,
        build_storage(settings),
        design_model_storage=build_design_model_storage(settings),
    ).list_published_catalog(tenant_id=tenant.tenant_id)
