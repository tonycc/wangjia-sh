from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.runtime_config import get_effective_config
from app.core.security import get_current_user_id
from app.db.session import get_db_session
from app.domains.leads.schemas import (
    ConsultLead,
    CreateConsultLeadRequest,
)
from app.domains.leads.service import LeadService

router = APIRouter(tags=["leads"])


def get_lead_service(db_session: Annotated[Session, Depends(get_db_session)]) -> LeadService:
    return LeadService(db_session=db_session)


def require_consult_lead_enabled(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> None:
    if not get_effective_config(db_session).consult_lead_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="咨询预约功能暂未开放。",
        )


@router.post(
    "/api/v1/leads",
    response_model=ConsultLead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_consult_lead_enabled)],
)
def create_consult_lead(
    request: CreateConsultLeadRequest,
    service: Annotated[LeadService, Depends(get_lead_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> ConsultLead:
    return service.create_lead(current_user_id, request)
