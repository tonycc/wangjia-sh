from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.security import get_current_user_id
from app.db.session import get_db_session
from app.domains.ops_plan_layouts.schemas import PlanLayoutSeed
from app.domains.ops_plan_layouts.service import (
    PlanLayoutSeedCorrupt,
    PlanLayoutSnapshotNotFound,
    read_for_snapshot,
)

router = APIRouter(tags=["plan-layout-seeds"], dependencies=[Depends(get_current_user_id)])


@router.get(
    "/api/v1/plan-layout-seeds/{structure_snapshot_id}",
    response_model=PlanLayoutSeed,
    response_model_exclude_none=True,
)
def get_plan_layout_seed(
    structure_snapshot_id: str,
    db: Annotated[Session, Depends(get_db_session)],
) -> PlanLayoutSeed:
    try:
        hit = read_for_snapshot(db, structure_snapshot_id)
    except PlanLayoutSnapshotNotFound as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except PlanLayoutSeedCorrupt as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "PLAN_LAYOUT_SEED_CORRUPT", "message": "运营布局种子无法读取"},
        ) from error
    if hit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return hit.seed
