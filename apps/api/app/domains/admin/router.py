from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import get_current_user_id
from app.core.storage import build_storage
from app.db.session import get_db_session
from app.domains.floorplans.service import FloorPlanService
from app.domains.leads.schemas import ConsultLead
from app.domains.leads.service import LeadService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.schemas import RenderJob
from app.domains.rendering.service import (
    RenderJobNotFoundError,
    RenderJobService,
)
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.workers.tasks import CeleryRenderJobQueue

router = APIRouter(tags=["admin"], prefix="/api/v1/admin")


def get_lead_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> LeadService:
    return LeadService(db_session=db_session)


def get_render_job_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RenderJobService:
    floorplan_service = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        storage=build_storage(settings),
    )
    quota_service = QuotaService(
        db_session=db_session,
        daily_limit=settings.daily_free_quota,
    )
    return RenderJobService(
        db_session=db_session,
        floorplan_service=floorplan_service,
        quota_service=quota_service,
        queue=CeleryRenderJobQueue(),
    )


@router.get("/leads", response_model=list[ConsultLead])
def list_admin_leads(
    service: Annotated[LeadService, Depends(get_lead_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    date_from: Annotated[date | None, Query(alias="date_from")] = None,
    date_to: Annotated[date | None, Query(alias="date_to")] = None,
    style_template_id: Annotated[str | None, Query(alias="style_template_id")] = None,
) -> list[ConsultLead]:
    return service.list_admin_leads(
        status=status_filter,
        date_from=date_from,
        date_to=date_to,
        style_template_id=style_template_id,
    )


@router.get("/render-jobs", response_model=list[RenderJob])
def list_admin_render_jobs(
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> list[RenderJob]:
    return service.list_admin_render_jobs()


@router.get("/render-jobs/{job_id}", response_model=RenderJob)
def get_admin_render_job(
    job_id: str,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> RenderJob:
    try:
        return service.get_admin_render_job(job_id)
    except RenderJobNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
