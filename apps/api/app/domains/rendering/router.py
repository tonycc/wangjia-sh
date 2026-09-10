from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.security import get_current_user_id
from app.core.storage import build_design_model_storage, build_storage
from app.core.tenancy import TenantContext, get_default_tenant_context
from app.db.session import get_db_session
from app.domains.floorplans.service import FloorPlanNotFoundError, FloorPlanService
from app.domains.quotas.schemas import QuotaSummary
from app.domains.quotas.service import (
    QuotaExceededError,
    QuotaReversalError,
    QuotaService,
)
from app.domains.rendering.binding_preparation import (
    BindingPreparationError,
    BindingPreparationService,
)
from app.domains.rendering.config_freeze import RecoveryConfigError
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    LayoutSolverErrorDetail,
    LayoutSolverErrorResponse,
    MessageErrorResponse,
    PrepareRenderRequest,
    PrepareRenderResponse,
    PrepareSlotBinding,
    RenderJob,
    RenderJobListItem,
    RenderJobStatus,
    RenderSpaceTaskSummary,
    StructuredErrorResponse,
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
    "/api/v1/structure-snapshots/{snapshot_id}/render-bindings/prepare",
    response_model=PrepareRenderResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": StructuredErrorResponse | LayoutSolverErrorResponse,
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": LayoutSolverErrorResponse},
    },
)
def prepare_render(
    snapshot_id: str,
    request: PrepareRenderRequest,
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    tenant_context: Annotated[TenantContext, Depends(get_default_tenant_context)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> PrepareRenderResponse:
    service = BindingPreparationService(db_session)
    try:
        snapshot, token = service.prepare(
            user_id=current_user_id,
            tenant_id=tenant_context.tenant_id,
            # 权威结构快照来自路径参数；body 的 plan/structure_snapshot_id 不再决定目标
            structure_snapshot_id=snapshot_id,
            style_template_id=request.style_template_id,
            structure_room_ids=request.structure_room_ids,
        )
        db_session.commit()
    except BindingPreparationError as error:
        db_session.rollback()
        # 结构化错误响应：detail 含稳定 code，客户端可按 code 自动重新 prepare
        if error.code in ("structure_snapshot_not_found", "style_template_not_found"):
            status_code = status.HTTP_404_NOT_FOUND
        elif error.code == "binding_prepare_context_changed":
            status_code = status.HTTP_409_CONFLICT
        elif error.retryable:
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        else:
            status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
        detail = {"code": error.code, "message": str(error)}
        if error.code.startswith("LAYOUT_"):
            detail = LayoutSolverErrorDetail(
                code=error.code,
                message=error.message,
                room_id=error.room_id,
                retryable=error.retryable,
            ).model_dump()
        raise HTTPException(status_code=status_code, detail=detail) from error
    # preview_lod_path 来自 design_asset_artifacts，必须用模型存储桶签名，
    # 否则独立 design_model_storage_bucket 配置下 URL 指向错误桶 → 404
    storage = build_design_model_storage(settings)
    return PrepareRenderResponse(
        binding_preparation_token=token,
        expires_at=snapshot.expires_at.isoformat(),
        structure_snapshot_id=snapshot.structure_snapshot_id,
        layout_revision=snapshot.layout_revision,
        style_template_id=snapshot.style_template_id or "",
        slot_bindings=[
            PrepareSlotBinding(
                slot_id=rec["slot_id"],
                room_id=rec["room_id"],
                status=rec["status"],
                reason_code=rec["reason_code"],
                design_asset_id=rec["design_asset_id"],
                design_asset_code=rec.get("design_asset_code"),
                group_id=rec.get("group_id"),
                parent_slot_id=rec.get("parent_slot_id"),
                seat_index=rec.get("seat_index"),
                dining_rule_version=rec.get("dining_rule_version"),
                default_orientation_deg=float(
                    rec.get("default_orientation_deg") or 0.0
                ),
                # 客户端安全的签名预览 URL；内部 object_path 不下发
                preview_lod_url=(
                    storage.signed_url(rec["preview_lod_path"], 3600)
                    if rec.get("preview_lod_path")
                    else None
                ),
            )
            for rec in snapshot.slot_bindings_json
            if rec.get("selected_in_layout", True)
        ],
    )


@router.post(
    "/api/v1/render-jobs",
    response_model=RenderJob,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": MessageErrorResponse
            | StructuredErrorResponse
            | LayoutSolverErrorResponse,
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": MessageErrorResponse | LayoutSolverErrorResponse,
        },
    },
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
    except BindingPreparationError as error:
        log_event(
            "render.job.binding_preparation_failed",
            error_code=error.code,
            message=str(error),
        )
        if error.code.startswith("LAYOUT_"):
            raise HTTPException(
                status_code=(
                    status.HTTP_503_SERVICE_UNAVAILABLE
                    if error.retryable
                    else status.HTTP_422_UNPROCESSABLE_CONTENT
                ),
                detail=LayoutSolverErrorDetail(
                    code=error.code,
                    message=error.message,
                    room_id=error.room_id,
                    retryable=error.retryable,
                ).model_dump(),
            ) from error
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": error.code, "message": str(error)},
        ) from error
    except SceneSpecFreezeError as error:
        if error.code.startswith("LAYOUT_"):
            # 新求解器禁止回退；把稳定错误码和安全提示透传给小程序。
            log_event(
                "render.job.layout_solver_failed",
                error_code=error.code,
                message=str(error),
            )
            raise HTTPException(
                status_code=(
                    status.HTTP_503_SERVICE_UNAVAILABLE
                    if error.retryable
                    else status.HTTP_422_UNPROCESSABLE_CONTENT
                ),
                detail=LayoutSolverErrorDetail(
                    code=error.code,
                    message=error.message,
                    room_id=error.room_id,
                    retryable=error.retryable,
                ).model_dump(),
            ) from error
        if error.is_client_error:
            # 客户端分支透传稳定 code（含 asset_binding_stale），供自动重新 prepare
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"code": error.code, "message": str(error)},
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
