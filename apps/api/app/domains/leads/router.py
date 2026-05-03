from fastapi import APIRouter, HTTPException, Query, status

from app.domains.leads.schemas import ConsultLead, CreateConsultLeadRequest

router = APIRouter(tags=["leads"])


@router.post(
    "/api/v1/render-jobs/{job_id}/leads",
    response_model=ConsultLead,
    status_code=status.HTTP_201_CREATED,
)
def create_consult_lead(job_id: str, _: CreateConsultLeadRequest) -> ConsultLead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)


@router.get("/api/v1/admin/leads", response_model=list[ConsultLead])
def list_admin_leads(
    lead_status: str | None = Query(default=None, alias="status"),
    date_from: str | None = None,
    date_to: str | None = None,
    style_template_id: str | None = None,
) -> list[ConsultLead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)
