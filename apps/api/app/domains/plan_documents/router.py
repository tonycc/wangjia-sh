from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.security import get_current_user_id
from app.db.session import get_db_session
from app.domains.plan_documents.schemas import (
    PlanDocumentError,
    PlanDocumentListItem,
    PlanDocumentResult,
    PlanWriteResult,
    SavePlanDocument,
)
from app.domains.plan_documents.service import PlanDocumentService

router = APIRouter(tags=["plan-documents"])


def service(
    db: Annotated[Session, Depends(get_db_session)],
    user_id: Annotated[str, Depends(get_current_user_id)],
):
    return PlanDocumentService(db, user_id)


Service = Annotated[PlanDocumentService, Depends(service)]
Errors = {
    404: {"model": PlanDocumentError},
    409: {"model": PlanDocumentError},
    410: {"model": PlanDocumentError},
}


@router.get("/api/v1/users/me/plan-documents", response_model=list[PlanDocumentListItem])
def list_plans(svc: Service, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    return svc.list(limit, offset)


@router.get(
    "/api/v1/floorplans/{plan_id}/plan-document",
    response_model=PlanDocumentResult,
    responses=Errors,
)
def get_plan(plan_id: str, svc: Service):
    return svc.get(plan_id)


@router.put(
    "/api/v1/plan-documents/{instance_id}", response_model=PlanWriteResult, responses=Errors
)
def put_plan(instance_id: UUID, request: SavePlanDocument, svc: Service):
    return svc.put(instance_id, request)


@router.delete("/api/v1/plan-documents/{instance_id}", status_code=204, responses=Errors)
def delete_plan(instance_id: UUID, svc: Service):
    svc.delete(instance_id)
    return Response(status_code=204)
