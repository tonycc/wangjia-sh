from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.security import get_current_user_id
from app.db.session import get_db_session
from app.domains.leads.schemas import (
    CreateConsultLeadRequest,
    SubmitConsultLeadResponse,
)
from app.domains.leads.service import LeadService
from app.domains.rendering.service import RenderJobNotFoundError

router = APIRouter(tags=["leads"])


def get_lead_service(db_session: Annotated[Session, Depends(get_db_session)]) -> LeadService:
    return LeadService(db_session=db_session)


@router.post(
    "/api/v1/render-jobs/{job_id}/leads",
    response_model=SubmitConsultLeadResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_consult_lead(
    job_id: str,
    request: CreateConsultLeadRequest,
    service: Annotated[LeadService, Depends(get_lead_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> SubmitConsultLeadResponse:
    try:
        return service.create_lead(current_user_id, job_id, request)
    except RenderJobNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
