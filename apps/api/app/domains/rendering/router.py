from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.storage import build_storage
from app.db.session import get_db_session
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
    RenderJobService,
    RenderSceneNotFoundError,
    RenderSceneNotRetryableError,
    StyleTemplateUnavailableError,
)
from app.domains.users.service import UserNotFoundError
from app.integrations.kujiale.mock import MockKujialeAdapter

router = APIRouter(tags=["rendering"])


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
        queue=NoopRenderJobQueue(),
    )


@router.post("/api/v1/render-jobs", response_model=RenderJob, status_code=status.HTTP_201_CREATED)
def create_render_job(
    request: CreateRenderJobRequest,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    mock_user_id: Annotated[str | None, Header(alias="X-Mock-User-Id")] = None,
) -> RenderJob:
    if mock_user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    try:
        return service.create_render_job(mock_user_id, request)
    except QuotaExceededError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT) from error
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
    mock_user_id: Annotated[str | None, Header(alias="X-Mock-User-Id")] = None,
) -> RenderJob:
    if mock_user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    try:
        return service.get_render_job(mock_user_id, job_id)
    except RenderJobNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.get("/api/v1/users/me/render-jobs", response_model=list[RenderJobListItem])
def list_user_render_jobs(
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    status_filter: Annotated[RenderJobStatus | None, Query(alias="status")] = None,
    mock_user_id: Annotated[str | None, Header(alias="X-Mock-User-Id")] = None,
) -> list[RenderJobListItem]:
    if mock_user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    return service.list_user_render_jobs(mock_user_id, status_filter)


@router.get("/api/v1/admin/render-jobs", response_model=list[RenderJob])
def list_admin_render_jobs(
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
) -> list[RenderJob]:
    return service.list_admin_render_jobs()


@router.post(
    "/api/v1/admin/render-scenes/{scene_id}/retry",
    response_model=RetryRenderSceneResponse,
)
def retry_render_scene(
    scene_id: str,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
) -> RetryRenderSceneResponse:
    try:
        return service.retry_failed_scene(scene_id)
    except RenderSceneNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except RenderSceneNotRetryableError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT) from error
