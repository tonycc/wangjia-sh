from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.runtime_config import get_effective_config
from app.core.security import get_current_user_id
from app.core.storage import build_storage
from app.db.session import get_db_session
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.schemas import QuotaSummary
from app.domains.quotas.service import (
    QuotaReversalError,
    QuotaService,
)
from app.domains.rendering.schemas import (
    RenderJob,
    RenderJobListItem,
    RenderJobStatus,
    RenderSpaceTaskSummary,
)
from app.domains.rendering.service import (
    RenderJobNotFoundError,
    RenderJobService,
    RenderSceneNotFoundError,
    RenderSceneNotRetryableError,
    RenderSceneRetryLimitError,
)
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
    floorplan_service = FloorPlanService(
        db_session=db_session,
        adapter=LazyKujialeAdapter(lambda: build_kujiale_adapter(cfg)),
        cache=KujialeCache(db_session),
        storage=build_storage(settings),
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
