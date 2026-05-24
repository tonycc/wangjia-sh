from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import get_current_user_id, require_admin_roles, require_admin_token
from app.core.storage import build_storage
from app.db import models as db_models
from app.db.session import get_db_session
from app.domains.admin.audit import AdminAuditService
from app.domains.admin.auth import AdminPrincipal
from app.domains.floorplans.service import FloorPlanNotFoundError, FloorPlanService
from app.domains.quotas.service import QuotaExceededError, QuotaService
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderJob,
    RenderJobListItem,
    RenderJobStatus,
    RetryRenderSceneResponse,
)
from app.domains.rendering.service import (
    NoopRenderJobQueue,
    RenderJobNotFoundError,
    RenderJobQueue,
    RenderJobService,
    RenderSceneNotFoundError,
    RenderSceneNotRetryableError,
    StyleTemplateUnavailableError,
)
from app.domains.users.service import UserNotFoundError
from app.integrations.kujiale.mock import MockKujialeAdapter

router = APIRouter(tags=["rendering"])


def build_render_job_queue(settings: Settings) -> RenderJobQueue:
    if settings.render_job_queue_backend == "inline":
        from app.workers.tasks import InlineRenderJobQueue

        return InlineRenderJobQueue(settings=settings)
    if settings.render_job_queue_backend == "celery":
        from app.workers.tasks import CeleryRenderJobQueue

        return CeleryRenderJobQueue()
    return NoopRenderJobQueue()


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
        queue=build_render_job_queue(settings),
    )


@router.post("/api/v1/render-jobs", response_model=RenderJob, status_code=status.HTTP_201_CREATED)
def create_render_job(
    request: CreateRenderJobRequest,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", max_length=128),
    ] = None,
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> RenderJob:
    try:
        return service.create_render_job(
            current_user_id,
            request,
            idempotency_key=idempotency_key,
        )
    except QuotaExceededError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="今日免费生成次数已用完，请明天再试。",
        ) from error
    except (
        FloorPlanNotFoundError,
        StyleTemplateUnavailableError,
        UserNotFoundError,
    ) as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.get("/api/v1/render-jobs/{job_id}", response_model=RenderJob)
def get_render_job(
    job_id: str,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> RenderJob:
    try:
        return service.get_render_job(current_user_id, job_id)
    except RenderJobNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.get("/api/v1/users/me/render-jobs", response_model=list[RenderJobListItem])
def list_user_render_jobs(
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    status_filter: Annotated[RenderJobStatus | None, Query(alias="status")] = None,
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> list[RenderJobListItem]:
    return service.list_user_render_jobs(current_user_id, status_filter)


@router.get("/api/v1/admin/render-jobs", response_model=list[RenderJob])
def list_admin_render_jobs(
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    _admin: Annotated[AdminPrincipal, Depends(require_admin_token)] = None,
) -> list[RenderJob]:
    return service.list_admin_render_jobs()


@router.get("/api/v1/admin/render-jobs/{job_id}", response_model=RenderJob)
def get_admin_render_job(
    job_id: str,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    _admin: Annotated[AdminPrincipal, Depends(require_admin_token)] = None,
) -> RenderJob:
    try:
        return service.get_admin_render_job(job_id)
    except RenderJobNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.post(
    "/api/v1/admin/render-scenes/{scene_id}/retry",
    response_model=RetryRenderSceneResponse,
)
def retry_render_scene(
    scene_id: str,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    db_session: Annotated[Session, Depends(get_db_session)] = None,
    admin: Annotated[
        AdminPrincipal,
        Depends(require_admin_roles("task-ops")),
    ] = None,
) -> RetryRenderSceneResponse:
    try:
        response = service.retry_failed_scene(scene_id, commit=False, enqueue=False)
        scene = db_session.get(db_models.RenderScene, scene_id)
        AdminAuditService(db_session).record_event(
            admin_user_id=admin.admin_user_id,
            tenant_id=admin.tenant_id,
            action="render_scene.retry",
            target_type="render_scene",
            target_id=scene_id,
            metadata={"retry_count": response.retry_count},
            allow_missing_admin_user=admin.is_token_fallback,
        )
        db_session.commit()
        if scene is not None:
            service.queue.enqueue_render_job(scene.render_job_id)
        return response
    except RenderSceneNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except RenderSceneNotRetryableError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT) from error
