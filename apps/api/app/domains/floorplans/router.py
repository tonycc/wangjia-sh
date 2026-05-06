from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.storage import build_storage
from app.db.session import get_db_session
from app.domains.floorplans.schemas import CreateSnapshotResponse, FloorPlanSearchResult
from app.domains.floorplans.service import FloorPlanNotFoundError, FloorPlanService
from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.mock import MockKujialeAdapter

router = APIRouter(tags=["floorplans"])


def get_kujiale_adapter(settings: Annotated[Settings, Depends(get_settings)]) -> KujialeAdapter:
    if settings.kujiale_mode == "mock":
        return MockKujialeAdapter()
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)


def get_floorplan_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    adapter: Annotated[KujialeAdapter, Depends(get_kujiale_adapter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> FloorPlanService:
    return FloorPlanService(
        db_session=db_session,
        adapter=adapter,
        storage=build_storage(settings),
    )


@router.get("/api/v1/floorplans/search", response_model=list[FloorPlanSearchResult])
def search_floorplans(
    city: Annotated[str, Query(min_length=1)],
    community: Annotated[str, Query(min_length=1)],
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
    keyword: str | None = None,
) -> list[FloorPlanSearchResult]:
    return service.search_floorplans(city=city, community=community, keyword=keyword)


@router.post("/api/v1/floorplans/{plan_id}/snapshots", response_model=CreateSnapshotResponse)
def create_floorplan_snapshot(
    plan_id: str,
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
) -> CreateSnapshotResponse:
    try:
        return service.create_snapshots(plan_id)
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
