from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.security import get_current_user_id, require_admin_roles, require_admin_token
from app.db.session import get_db_session
from app.domains.admin.audit import AdminAuditService
from app.domains.admin.auth import AdminPrincipal
from app.domains.leads.schemas import (
    ConsultLead,
    ConsultLeadDetail,
    CreateConsultLeadRequest,
    SubmitConsultLeadResponse,
    UpdateConsultLeadRequest,
)
from app.domains.leads.service import EmptyLeadUpdateError, LeadNotFoundError, LeadService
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


@router.get("/api/v1/admin/leads", response_model=list[ConsultLead])
def list_admin_leads(
    service: Annotated[LeadService, Depends(get_lead_service)],
    _admin: Annotated[AdminPrincipal, Depends(require_admin_token)] = None,
    lead_status: str | None = Query(default=None, alias="status"),
    date_from: date | None = None,
    date_to: date | None = None,
    style_template_id: str | None = None,
) -> list[ConsultLead]:
    return service.list_admin_leads(
        status=lead_status,
        date_from=date_from,
        date_to=date_to,
        style_template_id=style_template_id,
    )


@router.get("/api/v1/admin/leads/{lead_id}", response_model=ConsultLeadDetail)
def get_admin_lead(
    lead_id: str,
    service: Annotated[LeadService, Depends(get_lead_service)],
    _admin: Annotated[AdminPrincipal, Depends(require_admin_token)] = None,
) -> ConsultLeadDetail:
    try:
        return service.get_admin_lead(lead_id)
    except LeadNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.patch("/api/v1/admin/leads/{lead_id}", response_model=ConsultLeadDetail)
def update_admin_lead(
    lead_id: str,
    request: UpdateConsultLeadRequest,
    service: Annotated[LeadService, Depends(get_lead_service)],
    db_session: Annotated[Session, Depends(get_db_session)] = None,
    admin: Annotated[
        AdminPrincipal,
        Depends(require_admin_roles("customer-service")),
    ] = None,
) -> ConsultLeadDetail:
    try:
        updated = service.update_admin_lead(
            lead_id=lead_id,
            status=request.status,
            follow_up_note=request.follow_up_note,
            operator_id=admin.admin_user_id,
            commit=False,
        )
        AdminAuditService(db_session).record_event(
            admin_user_id=admin.admin_user_id,
            tenant_id=admin.tenant_id,
            action="lead.update",
            target_type="lead",
            target_id=lead_id,
            metadata={
                "status": request.status,
                "has_follow_up_note": request.follow_up_note is not None,
            },
            allow_missing_admin_user=admin.is_token_fallback,
        )
        db_session.commit()
        return updated
    except EmptyLeadUpdateError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    except LeadNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
