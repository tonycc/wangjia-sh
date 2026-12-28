from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.security import get_current_user_id
from app.core.storage import build_storage
from app.core.tenancy import TenantContext, get_miniapp_tenant_context
from app.db.session import get_db_session
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaExceededError, QuotaService
from app.domains.rendering.image_validation import BASE_IMAGE_MAX_BYTES
from app.domains.rendering.schemas import (
    CreateDirectRenderJobPayload,
    MessageErrorResponse,
    RenderJob,
    RenderJobListItem,
    RenderJobStatus,
    RenderSpaceTaskSummary,
    StructuredErrorResponse,
)
from app.domains.rendering.service import (
    DirectRenderError,
    RenderJobNotFoundError,
    RenderJobService,
)
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.factory import LazyKujialeAdapter, build_kujiale_adapter
from app.workers.tasks import CeleryRenderJobQueue

router = APIRouter(tags=["rendering"])


def get_render_job_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RenderJobService:
    cfg = get_effective_config(db_session)
    storage = build_storage(settings)
    floorplan_service = FloorPlanService(
        db_session=db_session,
        adapter=LazyKujialeAdapter(lambda: build_kujiale_adapter(cfg)),
        cache=KujialeCache(db_session),
        storage=storage,
    )
    quota_service = QuotaService(
        db_session=db_session,
        daily_limit=cfg.daily_free_quota,
    )
    return RenderJobService(
        db_session=db_session,
        floorplan_service=floorplan_service,
        quota_service=quota_service,
        queue=CeleryRenderJobQueue(),
        storage=storage,
    )


@router.post(
    "/api/v1/plan-render-jobs",
    response_model=RenderJob,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": StructuredErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": StructuredErrorResponse},
        status.HTTP_409_CONFLICT: {"model": StructuredErrorResponse | MessageErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": StructuredErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": StructuredErrorResponse},
    },
)
async def create_plan_render_job(
    payload: Annotated[str, Form()],
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    tenant_context: Annotated[TenantContext, Depends(get_miniapp_tenant_context)],
    base_image: Annotated[UploadFile | None, File()] = None,
    preview_image: Annotated[UploadFile | None, File()] = None,
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", max_length=128),
    ] = None,
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> RenderJob:
    """单请求直通建单：上传 4:3 底图（或传 parent_job_id 微调），校验通过后扣额入队。"""
    try:
        parsed_payload = CreateDirectRenderJobPayload.model_validate_json(payload)
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "invalid_payload", "message": "建单参数格式不正确"},
        ) from error

    image_bytes: bytes | None = None
    if base_image is not None:
        raw = await base_image.read(BASE_IMAGE_MAX_BYTES + 1)
        if len(raw) > BASE_IMAGE_MAX_BYTES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "base_image_too_large",
                    "message": "底图体积超过 1MB 上限，请重新生成底图后再试",
                },
            )
        image_bytes = raw

    preview_bytes: bytes | None = None
    if preview_image is not None:
        raw_preview = await preview_image.read(BASE_IMAGE_MAX_BYTES + 1)
        if len(raw_preview) <= BASE_IMAGE_MAX_BYTES and raw_preview:
            preview_bytes = raw_preview

    try:
        return service.create_direct_render_job(
            user_id=current_user_id,
            tenant_id=tenant_context.tenant_id,
            payload=parsed_payload,
            base_image_bytes=image_bytes,
            preview_image_bytes=preview_bytes,
            idempotency_key=idempotency_key,
        )
    except QuotaExceededError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="今日免费生成次数已用完，请明天再试。",
        ) from error
    except DirectRenderError as error:
        log_event("render.plan_job.rejected", error_code=error.code, message=error.message)
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": error.message},
        ) from error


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


@router.get(
    "/api/v1/users/me/render-jobs", response_model=list[RenderJobListItem]
)
def list_user_render_jobs(
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    status_filter: Annotated[RenderJobStatus | None, Query(alias="status")] = None,
    user_plan_id: Annotated[str | None, Query(max_length=36)] = None,
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> list[RenderJobListItem]:
    return service.list_user_render_jobs(
        current_user_id,
        status_filter=status_filter,
        user_plan_id=user_plan_id,
    )


@router.get(
    "/api/v1/users/me/render-jobs/space-summary",
    response_model=RenderSpaceTaskSummary,
)
def get_user_render_space_task_summary(
    structure_snapshot_id: Annotated[str, Query(min_length=1, max_length=36)],
    style_template_id: Annotated[str, Query(min_length=1, max_length=64)],
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> RenderSpaceTaskSummary:
    return service.get_user_render_space_task_summary(
        current_user_id,
        structure_snapshot_id=structure_snapshot_id,
        style_template_id=style_template_id,
    )
