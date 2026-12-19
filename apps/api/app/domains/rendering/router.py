from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.security import get_current_user_id
from app.core.storage import Storage, build_design_model_storage, build_storage
from app.core.tenancy import TenantContext, get_miniapp_tenant_context
from app.db.session import get_db_session
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.schemas import QuotaSummary
from app.domains.quotas.service import (
    QuotaExceededError,
    QuotaReversalError,
    QuotaService,
)
from app.domains.rendering.config_freeze import RecoveryConfigError
from app.domains.rendering.plan_render import (
    CLIENT_PLAN_RENDER_CODES,
    PlanRenderError,
    PlanRenderJobService,
)
from app.domains.rendering.schemas import (
    CreatePlanRenderJobRequest,
    MessageErrorResponse,
    PlanFurnitureModelRequest,
    PlanFurnitureModelResponse,
    PlanRenderCameraPreview,
    PlanRenderCameraPreviewRequest,
    RenderJob,
    RenderJobListItem,
    RenderJobStatus,
    RenderSpaceTaskSummary,
    StructuredErrorResponse,
)
from app.domains.rendering.service import (
    RenderJobNotFoundError,
    RenderJobService,
    RenderSceneNotFoundError,
    RenderSceneNotRetryableError,
    RenderSceneRetryLimitError,
)
from app.domains.scenes.preview_models import preview_furniture_models
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.factory import (
    LazyKujialeAdapter,
    build_kujiale_adapter,
)
from app.workers.tasks import CeleryRenderJobQueue

router = APIRouter(tags=["rendering"])


def get_render_job_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RenderJobService:
    # 懒构建:adapter 仅在冷 plan_id 兜底建快照时才被调用;real 模式错配不应
    # 炸掉不触 adapter 的 list/get/retry 端点。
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
        daily_limit=get_effective_config(db_session).daily_free_quota,
    )
    return RenderJobService(
        db_session=db_session,
        floorplan_service=floorplan_service,
        quota_service=quota_service,
        queue=CeleryRenderJobQueue(),
        scene_max_retries=settings.render_scene_max_retries,
        storage=storage,
    )


# 建单拒绝码 → HTTP 状态；未列出的客户端码统一 422。
_PLAN_RENDER_STATUS = {
    "structure_snapshot_not_found": status.HTTP_404_NOT_FOUND,
    "style_template_unavailable": status.HTTP_404_NOT_FOUND,
    "plan_mismatch": status.HTTP_400_BAD_REQUEST,
    "room_render_in_progress": status.HTTP_409_CONFLICT,
    "ai_model_not_configured": status.HTTP_503_SERVICE_UNAVAILABLE,
}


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
def create_plan_render_job(
    request: CreatePlanRenderJobRequest,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    tenant_context: Annotated[TenantContext, Depends(get_miniapp_tenant_context)],
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", max_length=128),
    ] = None,
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> RenderJob:
    """按户型方案文档为单个房间生成效果图；一个房间一次生成扣 1 次额度。"""
    plan_service = PlanRenderJobService(
        service.db_session,
        quota_service=service.quota_service,
        queue=service.queue,
        render_jobs=service,
    )
    try:
        return plan_service.create(
            current_user_id,
            request,
            tenant_id=tenant_context.tenant_id,
            idempotency_key=idempotency_key,
        )
    except QuotaExceededError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="今日免费生成次数已用完，请明天再试。",
        ) from error
    except RecoveryConfigError as error:
        log_event("render.job.recovery_preflight_failed", error_code=error.error_code)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "recovery_config_invalid", "message": "自动恢复配置未通过准入校验"},
        ) from error
    except PlanRenderError as error:
        log_event("render.plan_job.rejected", error_code=error.code, message=error.message)
        if error.code in _PLAN_RENDER_STATUS:
            status_code = _PLAN_RENDER_STATUS[error.code]
        elif error.code in CLIENT_PLAN_RENDER_CODES:
            status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
        else:
            # 冻结或 SceneSpec 构建失败属服务端问题，不把内部细节透给小程序。
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={"code": "scene_spec_build_failed", "message": "效果图任务创建失败"},
            ) from error
        raise HTTPException(
            status_code=status_code,
            detail={"code": error.code, "message": error.message},
        ) from error


@router.post(
    "/api/v1/plan-render-cameras",
    response_model=PlanRenderCameraPreview,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": StructuredErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": StructuredErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": StructuredErrorResponse},
    },
)
def preview_plan_render_cameras(
    request: PlanRenderCameraPreviewRequest,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> PlanRenderCameraPreview:
    """预览方案各房间的自动机位（与建单缺省取景一致），供绘制视角缩略图；不建单、不扣额。"""
    plan_service = PlanRenderJobService(
        service.db_session,
        quota_service=service.quota_service,
        queue=service.queue,
        render_jobs=service,
    )
    try:
        return plan_service.preview_cameras(request)
    except PlanRenderError as error:
        raise HTTPException(
            status_code=_PLAN_RENDER_STATUS.get(error.code, status.HTTP_422_UNPROCESSABLE_CONTENT),
            detail={"code": error.code, "message": error.message},
        ) from error


def get_design_model_storage(
    settings: Annotated[Settings, Depends(get_settings)],
) -> Storage:
    return build_design_model_storage(settings)


@router.post("/api/v1/plan-furniture-models", response_model=PlanFurnitureModelResponse)
def preview_plan_furniture_models(
    request: PlanFurnitureModelRequest,
    db_session: Annotated[Session, Depends(get_db_session)],
    storage: Annotated[Storage, Depends(get_design_model_storage)],
    tenant_context: Annotated[TenantContext, Depends(get_miniapp_tenant_context)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> PlanFurnitureModelResponse:
    """结果页视角缩略图的家具模型（按所选风格，preview_lod2 短时签名 URL）；只读、不扣额。"""
    return preview_furniture_models(
        db_session, storage, tenant_id=tenant_context.tenant_id, request=request
    )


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


@router.post(
    "/api/v1/render-jobs/{job_id}/scenes/{scene_id}/retry",
    response_model=RenderJob,
)
def retry_render_scene(
    job_id: str,
    scene_id: str,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> RenderJob:
    """失败场景重试:不扣新额度,沿用原 job/机位重新入队。"""
    try:
        service.retry_failed_scene_for_user(current_user_id, job_id, scene_id)
        return service.get_render_job(current_user_id, job_id)
    except RenderJobNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except RenderSceneNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="渲染场景不存在",
        ) from error
    except RenderSceneRetryLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该空间重试次数已用完，请稍后再试或重新发起渲染",
        ) from error
    except RenderSceneNotRetryableError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="当前任务状态不可重试",
        ) from error


@router.post(
    "/api/v1/render-jobs/{job_id}/quota-reversal",
    response_model=QuotaSummary,
)
def reverse_render_job_quota(
    job_id: str,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> QuotaSummary:
    """失败任务额度冲正:仅系统/供应商归因可退;用户责任不退。"""
    try:
        return service.reverse_quota_for_user(current_user_id, job_id)
    except RenderJobNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except QuotaReversalError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="当前任务不符合冲正条件",
        ) from error


@router.get(
    "/api/v1/users/me/render-jobs", response_model=list[RenderJobListItem]
)
def list_user_render_jobs(
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    status_filter: Annotated[RenderJobStatus | None, Query(alias="status")] = None,
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> list[RenderJobListItem]:
    return service.list_user_render_jobs(current_user_id, status_filter)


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
    """按当前用户、结构快照和风格一次读取每个空间的最新任务。"""
    return service.get_user_render_space_task_summary(
        current_user_id,
        structure_snapshot_id=structure_snapshot_id,
        style_template_id=style_template_id,
    )
