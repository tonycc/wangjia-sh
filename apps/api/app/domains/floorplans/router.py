from fastapi import APIRouter, HTTPException, Query, status

from app.domains.floorplans.schemas import CreateSnapshotResponse, FloorPlanSearchResult

router = APIRouter(tags=["floorplans"])


@router.get("/api/v1/floorplans/search", response_model=list[FloorPlanSearchResult])
def search_floorplans(
    city: str = Query(min_length=1),
    community: str = Query(min_length=1),
    keyword: str | None = None,
) -> list[FloorPlanSearchResult]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)


@router.post("/api/v1/floorplans/{plan_id}/snapshots", response_model=CreateSnapshotResponse)
def create_floorplan_snapshot(plan_id: str) -> CreateSnapshotResponse:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)
