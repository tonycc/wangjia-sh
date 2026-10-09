from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.security import get_current_user_id
from app.core.storage import build_storage
from app.db.session import get_db_session
from app.domains.floorplans.schemas import (
    CreateSnapshotRequest,
    CreateSnapshotResponse,
    FloorPlanAreaCatalog,
    FloorPlanCommunitySearchResult,
    FloorPlanSearchResponse,
    StructureSnapshot,
)
from app.domains.floorplans.service import (
    FloorPlanNotFoundError,
    FloorPlanSearchValidationError,
    FloorPlanService,
    StructureResolutionError,
)
from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.factory import (
    KujialeConfigurationError,
    build_kujiale_adapter,
)

router = APIRouter(tags=["floorplans"], dependencies=[Depends(get_current_user_id)])


def get_kujiale_adapter(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> KujialeAdapter:
    # 搜索/快照端点必然使用 adapter,快速失败正确 → eager 构建。
    try:
        return build_kujiale_adapter(get_effective_config(db_session))
    except KujialeConfigurationError as error:
        if error.reason == "missing_credentials":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(error),
            ) from error
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
        ) from error


def get_floorplan_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    adapter: Annotated[KujialeAdapter, Depends(get_kujiale_adapter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> FloorPlanService:
    return FloorPlanService(
        db_session=db_session,
        adapter=adapter,
        cache=KujialeCache(db_session),
        storage=build_storage(settings),
    )


def get_structure_snapshot_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> FloorPlanService:
    """结构快照读写不触发供应商或对象存储初始化。"""
    return FloorPlanService(
        db_session=db_session,
        adapter=None,
        cache=None,
    )


@router.get("/api/v1/floorplans/search", response_model=FloorPlanSearchResponse)
def search_floorplans(
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
    city: str | None = None,
    community: str | None = None,
    keyword: str | None = None,
    area_id: int | None = None,
    community_id: str | None = None,
    spec_type: int | None = None,
    area_type: int | None = None,
    start: int = 0,
    num: int = 20,
) -> FloorPlanSearchResponse:
    try:
        return service.search_floorplans(
            city=city,
            community=community,
            keyword=keyword,
            area_id=area_id,
            community_id=community_id,
            spec_type=spec_type,
            area_type=area_type,
            start=start,
            num=num,
        )
    except FloorPlanSearchValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error


@router.get("/api/v1/floorplans/areas", response_model=FloorPlanAreaCatalog)
def list_floorplan_areas(
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
) -> FloorPlanAreaCatalog:
    return service.list_areas()


@router.get(
    "/api/v1/floorplans/communities/search",
    response_model=list[FloorPlanCommunitySearchResult],
)
def search_floorplan_communities(
    area_id: Annotated[int, Query(gt=0)],
    keyword: Annotated[str, Query(min_length=2)],
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
) -> list[FloorPlanCommunitySearchResult]:
    return service.search_communities(area_id=area_id, keyword=keyword)


@router.post("/api/v1/floorplans/{plan_id}/snapshots", response_model=CreateSnapshotResponse)
def create_floorplan_snapshot(
    plan_id: str,
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
    body: CreateSnapshotRequest | None = None,
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> CreateSnapshotResponse:
    log_event(
        "floorplan.snapshot.requested",
        plan_id=plan_id,
        user_id=current_user_id,
    )
    try:
        return service.create_snapshots(plan_id, plan_metadata=body)
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except StructureResolutionError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error


@router.get(
    "/api/v1/structure-snapshots/{snapshot_id}",
    response_model=StructureSnapshot,
)
def get_structure_snapshot(
    snapshot_id: str,
    service: Annotated[FloorPlanService, Depends(get_structure_snapshot_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> StructureSnapshot:
    """读取结构快照本体(墙/房间/洞口),供效果页 3D 预览与布局页共用同一几何。"""
    try:
        return service.get_structure_snapshot(snapshot_id, user_id=current_user_id)
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
