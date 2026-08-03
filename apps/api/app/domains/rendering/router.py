from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.security import get_current_user_id
from app.core.storage import build_storage
from app.core.tenancy import TenantContext, get_default_tenant_context
from app.db.session import get_db_session
from app.domains.floorplans.service import FloorPlanNotFoundError, FloorPlanService
from app.domains.quotas.schemas import QuotaSummary
from app.domains.quotas.service import (
    QuotaExceededError,
    QuotaReversalError,
    QuotaService,
)
from app.domains.rendering.config_freeze import RecoveryConfigError
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderJob,
    RenderJobListItem,
    RenderJobStatus,
)
from app.domains.rendering.service import (
    DefaultAiModelNotConfiguredError,
    NoRenderableRoomsError,
    RenderJobNotFoundError,
    RenderJobService,
    RenderSceneNotFoundError,
    RenderSceneNotRetryableError,
    RenderSceneRetryLimitError,
    StructureSemanticInvalidError,
    StructureSnapshotNotFoundError,
    StructureSnapshotPlanMismatchError,
    StyleTemplateUnavailableError,
)
from app.domains.scenes.freezing import SceneSpecFreezeError
from app.domains.users.service import UserNotFoundError
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.factory import (
    KujialeConfigurationError,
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


@router.post(
    "/api/v1/render-jobs",
    response_model=RenderJob,
    status_code=status.HTTP_201_CREATED,
)
def create_render_job(
    request: CreateRenderJobRequest,
    service: Annotated[RenderJobService, Depends(get_render_job_service)],
    tenant_context: Annotated[TenantContext, Depends(get_default_tenant_context)],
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
            tenant_id=tenant_context.tenant_id,
            idempotency_key=idempotency_key,
        )
    except QuotaExceededError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="今日免费生成次数已用完，请明天再试。",
        ) from error
    except DefaultAiModelNotConfiguredError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="尚未配置默认 AI 模型",
        ) from error
    except RecoveryConfigError as error:
        log_event("render.job.recovery_preflight_failed", error_code=error.error_code)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="自动恢复配置未通过准入校验",
        ) from error
    except KujialeConfigurationError as error:
        # real 模式错配下冷 plan_id 兜底建快照:此前静默走 mock 拿假数据,现显式报错
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="酷家乐服务未配置",
        ) from error
    except StructureSemanticInvalidError as error:
        # 结构语义为空(OPT1-14):扣配额前拒绝,不产出与户型无关的纯文生图
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="户型结构数据不完整，暂无法生成效果图",
        ) from error
    except NoRenderableRoomsError as error:
        # 逐空间渲染:选中的空间在户型结构中不存在
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="选中的空间无效或不存在",
        ) from error
    except StructureSnapshotPlanMismatchError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="结构快照与户型不匹配",
        ) from error
    except StructureSnapshotNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="结构快照不存在或已失效",
        ) from error
    except SceneSpecFreezeError as error:
        if error.is_client_error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="场景规格冻结失败，请重新确认空间与布局后重试",
            ) from error
        # 求解器/程序缺陷等不得伪装成客户端输入问题
        log_event(
            "render.job.scene_spec_freeze_failed",
            error_code=error.code,
            message=str(error),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="场景规格冻结失败，请稍后重试",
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
