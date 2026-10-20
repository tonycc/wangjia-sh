from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.logging import log_event
from app.domains.floorplans.router import get_floorplan_service
from app.domains.floorplans.schemas import (
    CreateSnapshotRequest,
    CreateSnapshotResponse,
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
from app.domains.identity.dependencies import CurrentSubject, require_module, require_permission

router = APIRouter(
    tags=["ops-floorplans"],
    dependencies=[
        Depends(require_permission("ops:plan_layout:write")),
        Depends(require_module("render")),
    ],
)


@router.get("/api/v1/ops/floorplans/search", response_model=FloorPlanSearchResponse)
def search_ops_floorplans(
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


@router.get("/api/v1/ops/floorplans/areas", response_model=FloorPlanAreaCatalog)
def list_ops_floorplan_areas(
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
) -> FloorPlanAreaCatalog:
    return service.list_areas()


@router.get(
    "/api/v1/ops/floorplans/communities/search",
    response_model=list[FloorPlanCommunitySearchResult],
)
def search_ops_floorplan_communities(
    area_id: Annotated[int, Query(gt=0)],
    keyword: Annotated[str, Query(min_length=2)],
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
) -> list[FloorPlanCommunitySearchResult]:
    return service.search_communities(area_id=area_id, keyword=keyword)


@router.post(
    "/api/v1/ops/floorplans/{plan_id}/snapshots",
    response_model=CreateSnapshotResponse,
)
def create_ops_floorplan_snapshot(
    plan_id: str,
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("ops:plan_layout:write"))],
    body: CreateSnapshotRequest | None = None,
) -> CreateSnapshotResponse:
    log_event(
        "floorplan.snapshot.requested",
        plan_id=plan_id,
        user_id=subject.identity_user_id,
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
