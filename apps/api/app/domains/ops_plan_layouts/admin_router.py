from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.identity.dependencies import CurrentSubject, require_module, require_permission
from app.domains.ops_plan_layouts.schemas import (
    OpsPlanLayoutEnvelope,
    OpsPlanLayoutListResponse,
    WritePlanLayoutResult,
    WritePlanLayoutSeed,
)
from app.domains.ops_plan_layouts.service import (
    PlanLayoutSeedCorrupt,
    PlanLayoutSnapshotNotFound,
    PlanLayoutVersionConflict,
    delete_by_id,
    list_saved,
    read_for_snapshot,
    write_for_snapshot,
)

router = APIRouter(
    tags=["ops-plan-layouts"],
    dependencies=[
        Depends(require_permission("ops:plan_layout:write")),
        Depends(require_module("render")),
    ],
)


@router.get(
    "/api/v1/ops/plan-layouts",
    response_model=OpsPlanLayoutListResponse,
)
def list_ops_plan_layouts(
    db: Annotated[Session, Depends(get_db_session)],
    keyword: Annotated[str | None, Query(max_length=64)] = None,
    start: Annotated[int, Query(ge=0)] = 0,
    num: Annotated[int, Query(ge=1, le=100)] = 20,
) -> OpsPlanLayoutListResponse:
    return list_saved(db, keyword=keyword, start=start, num=num)


@router.delete(
    "/api/v1/ops/plan-layouts/layouts/{layout_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
def delete_ops_plan_layout(
    layout_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    expected_version: Annotated[int, Query(ge=1)],
) -> None:
    try:
        delete_by_id(db, layout_id, expected_version)
    except PlanLayoutSnapshotNotFound as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except PlanLayoutVersionConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PLAN_LAYOUT_VERSION_CONFLICT",
                "message": "户型布局版本冲突",
            },
        ) from error


@router.get(
    "/api/v1/ops/plan-layouts/{structure_snapshot_id}",
    response_model=OpsPlanLayoutEnvelope,
)
def get_ops_plan_layout(
    structure_snapshot_id: str,
    db: Annotated[Session, Depends(get_db_session)],
) -> OpsPlanLayoutEnvelope:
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
        return OpsPlanLayoutEnvelope(seed=None, version=None)
    return OpsPlanLayoutEnvelope(seed=hit.seed, version=hit.version)


@router.put(
    "/api/v1/ops/plan-layouts/{structure_snapshot_id}",
    response_model=WritePlanLayoutResult,
)
def put_ops_plan_layout(
    structure_snapshot_id: str,
    body: WritePlanLayoutSeed,
    subject: Annotated[CurrentSubject, Depends(require_permission("ops:plan_layout:write"))],
    db: Annotated[Session, Depends(get_db_session)],
) -> WritePlanLayoutResult:
    try:
        version = write_for_snapshot(
            db,
            structure_snapshot_id,
            body.seed,
            body.expected_version,
            subject.identity_user_id,
        )
    except PlanLayoutSnapshotNotFound as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except PlanLayoutVersionConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PLAN_LAYOUT_VERSION_CONFLICT",
                "message": "户型布局版本冲突",
            },
        ) from error
    return WritePlanLayoutResult(version=version)
