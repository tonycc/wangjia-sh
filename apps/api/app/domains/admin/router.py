from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.storage import build_storage
from app.db import models as db_models
from app.db.session import get_db_session
from app.domains.admin.schemas import DashboardSummary
from app.domains.identity.dependencies import CurrentSubject, require_permission
from app.domains.leads.schemas import (
    ConsultLead,
    ConsultLeadDetail,
    LeadStatus,
    UpdateConsultLeadRequest,
)
from app.domains.leads.service import (
    EmptyLeadUpdateError,
    LeadNotFoundError,
    LeadService,
)
from app.domains.rendering.schemas import RenderJob
from app.domains.rendering.service import (
    RenderJobNotFoundError,
    RenderJobService,
)
from app.domains.styles.schemas import StyleTemplate, UpdateStyleTemplateRequest
from app.domains.styles.service import StyleTemplateNotFoundError, StyleTemplateService
from app.domains.users.schemas import AdminUserDetail, CurrentUser
from app.domains.users.service import UserNotFoundError, UserService
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.workers.tasks import CeleryRenderJobQueue

router = APIRouter(tags=["admin"])


def _get_render_service(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RenderJobService:
    return RenderJobService(
        db_session=db,
        floorplan_service=FloorPlanService(
            db_session=db,
            adapter=MockKujialeAdapter(),
            storage=build_storage(settings),
        ),
        quota_service=QuotaService(db_session=db, daily_limit=settings.daily_free_quota),
        queue=CeleryRenderJobQueue(),
    )


def _get_lead_service(db: Annotated[Session, Depends(get_db_session)]) -> LeadService:
    return LeadService(db_session=db)


def _get_user_service(db: Annotated[Session, Depends(get_db_session)]) -> UserService:
    return UserService(db_session=db)


def _get_style_service(db: Annotated[Session, Depends(get_db_session)]) -> StyleTemplateService:
    return StyleTemplateService(db_session=db)


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/dashboard/summary", response_model=DashboardSummary)
def get_dashboard_summary(
    db: Annotated[Session, Depends(get_db_session)],
    render_svc: Annotated[RenderJobService, Depends(_get_render_service)],
    lead_svc: Annotated[LeadService, Depends(_get_lead_service)],
    style_svc: Annotated[StyleTemplateService, Depends(_get_style_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
) -> DashboardSummary:
    task_rows = db.execute(
        select(db_models.RenderJob.status, func.count())
        .group_by(db_models.RenderJob.status)
    ).all()
    task_counts = {row[0]: row[1] for row in task_rows}

    failed_scene_count = db.scalar(
        select(func.count()).select_from(db_models.RenderScene)
        .where(db_models.RenderScene.status == "FAILED")
    ) or 0

    lead_rows = db.execute(
        select(db_models.ConsultLead.status, func.count())
        .group_by(db_models.ConsultLead.status)
    ).all()
    lead_counts = {row[0]: row[1] for row in lead_rows}

    enabled_style_count = len(style_svc.list_enabled_templates())

    recent_jobs = render_svc.list_admin_render_jobs()[:5]
    recent_leads = lead_svc.list_admin_leads()[:5]

    return DashboardSummary(
        task_counts=task_counts,
        failed_scene_count=failed_scene_count,
        enabled_style_count=enabled_style_count,
        lead_counts=lead_counts,
        api_health={"status": "ok", "message": "API is running"},
        recent_render_jobs=recent_jobs,
        recent_leads=recent_leads,
    )


# ---------------------------------------------------------------------------
# Render Jobs
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/render-jobs", response_model=list[RenderJob])
def list_admin_render_jobs(
    svc: Annotated[RenderJobService, Depends(_get_render_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
) -> list[RenderJob]:
    return svc.list_admin_render_jobs()


@router.get("/api/v1/admin/render-jobs/{job_id}", response_model=RenderJob)
def get_admin_render_job(
    job_id: str,
    svc: Annotated[RenderJobService, Depends(_get_render_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
) -> RenderJob:
    try:
        return svc.get_admin_render_job(job_id)
    except RenderJobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/users", response_model=list[CurrentUser])
def list_admin_users(
    svc: Annotated[UserService, Depends(_get_user_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
) -> list[CurrentUser]:
    return svc.list_admin_users()


@router.get("/api/v1/admin/users/{user_id}", response_model=AdminUserDetail)
def get_admin_user(
    user_id: str,
    svc: Annotated[UserService, Depends(_get_user_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
) -> AdminUserDetail:
    try:
        return svc.get_admin_user_detail(user_id)
    except UserNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc


# ---------------------------------------------------------------------------
# Leads
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/leads", response_model=list[ConsultLead])
def list_admin_leads(
    svc: Annotated[LeadService, Depends(_get_lead_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
    lead_status: Annotated[str | None, Query(alias="status")] = None,
) -> list[ConsultLead]:
    return svc.list_admin_leads(status=lead_status)


@router.get("/api/v1/admin/leads/{lead_id}", response_model=ConsultLeadDetail)
def get_admin_lead(
    lead_id: str,
    svc: Annotated[LeadService, Depends(_get_lead_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
) -> ConsultLeadDetail:
    try:
        return svc.get_admin_lead(lead_id)
    except LeadNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc


@router.patch("/api/v1/admin/leads/{lead_id}", response_model=ConsultLeadDetail)
def update_admin_lead(
    lead_id: str,
    body: UpdateConsultLeadRequest,
    svc: Annotated[LeadService, Depends(_get_lead_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:leads:write"))],
) -> ConsultLeadDetail:
    try:
        return svc.update_admin_lead(
            lead_id,
            status=body.status,
            follow_up_note=body.follow_up_note,
            operator_id=subject.identity_user_id,
            commit=False,
        )
    except LeadNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except EmptyLeadUpdateError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="status or follow_up_note is required",
        ) from exc


# ---------------------------------------------------------------------------
# Style Templates (admin write)
# ---------------------------------------------------------------------------

@router.patch(
    "/api/v1/admin/style-templates/{template_id}",
    response_model=StyleTemplate,
)
def update_style_template(
    template_id: str,
    body: UpdateStyleTemplateRequest,
    svc: Annotated[StyleTemplateService, Depends(_get_style_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
) -> StyleTemplate:
    try:
        return svc.update_template(template_id, body, commit=False)
    except StyleTemplateNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
