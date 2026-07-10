from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.security import get_current_user_id
from app.core.storage import build_storage
from app.core.tenancy import TenantContext, get_default_tenant_context
from app.db import models as db_models
from app.db.session import get_db_session
from app.domains.ai_models.errors import AiModelNotFoundError
from app.domains.ai_models.service import AiModelService
from app.domains.floorplans.colored_preview_service import ColoredPreviewService
from app.domains.floorplans.schemas import (
    ColoredPreviewRequest,
    ColoredPreviewResponse,
    CreateSnapshotRequest,
    CreateSnapshotResponse,
    FloorPlanAreaCatalog,
    FloorPlanCommunitySearchResult,
    FloorPlanSearchResult,
    SaveLayoutOverrideRequest,
    StructureLayoutResponse,
)
from app.domains.floorplans.service import (
    FloorPlanNotFoundError,
    FloorPlanService,
    LayoutRevisionConflictError,
    LayoutValidationError,
    StructureResolutionError,
)
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.styles.seed import seed_default_style_templates
from app.integrations.ai_render.factory import build_ai_renderer_from_model
from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.factory import (
    KujialeConfigurationError,
    build_kujiale_adapter,
)

router = APIRouter(tags=["floorplans"])


def get_kujiale_adapter(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> KujialeAdapter:
    # 搜索/快照端点必然使用 adapter,快速失败正确 → eager 构建。
    try:
        return build_kujiale_adapter(get_effective_config(db_session))
    except KujialeConfigurationError as error:
        if error.reason == "missing_credentials":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(error),
            ) from error
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
        ) from error


def get_floorplan_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    adapter: Annotated[KujialeAdapter, Depends(get_kujiale_adapter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> FloorPlanService:
    return FloorPlanService(
        db_session=db_session,
        adapter=adapter,
        cache=KujialeCache(db_session),
        storage=build_storage(settings),
    )


@router.get("/api/v1/floorplans/search", response_model=list[FloorPlanSearchResult])
def search_floorplans(
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
    city: str | None = None,
    community: str | None = None,
    keyword: str | None = None,
    area_id: int | None = None,
    community_id: str | None = None,
    spec_type: int | None = None,
    area_type: int | None = None,
    start: int = 0,
    num: int = 20,
) -> list[FloorPlanSearchResult]:
    return service.search_floorplans(
        city=city,
        community=community,
        keyword=keyword,
        area_id=area_id,
        community_id=community_id,
        spec_type=spec_type,
        area_type=area_type,
        start=start,
        num=num,
    )


@router.get("/api/v1/floorplans/areas", response_model=FloorPlanAreaCatalog)
def list_floorplan_areas(
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
) -> FloorPlanAreaCatalog:
    return service.list_areas()


@router.get(
    "/api/v1/floorplans/communities/search",
    response_model=list[FloorPlanCommunitySearchResult],
)
def search_floorplan_communities(
    area_id: Annotated[int, Query(gt=0)],
    keyword: Annotated[str, Query(min_length=2)],
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
) -> list[FloorPlanCommunitySearchResult]:
    return service.search_communities(area_id=area_id, keyword=keyword)


@router.post("/api/v1/floorplans/{plan_id}/snapshots", response_model=CreateSnapshotResponse)
def create_floorplan_snapshot(
    plan_id: str,
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
    body: CreateSnapshotRequest | None = None,
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> CreateSnapshotResponse:
    log_event(
        "floorplan.snapshot.requested",
        plan_id=plan_id,
        user_id=current_user_id,
    )
    try:
        return service.create_snapshots(plan_id, plan_metadata=body)
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except StructureResolutionError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error


@router.get(
    "/api/v1/structure-snapshots/{snapshot_id}/layout",
    response_model=StructureLayoutResponse,
)
def get_structure_layout(
    snapshot_id: str,
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> StructureLayoutResponse:
    """LI-1/LI-2:读取结构快照的家具布局(叠加当前用户覆盖,供结构图页家具图层 + 拖拽)。"""
    try:
        return service.get_structure_layout(snapshot_id, user_id=current_user_id or None)
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.put(
    "/api/v1/structure-snapshots/{snapshot_id}/layout",
    response_model=StructureLayoutResponse,
)
def save_structure_layout(
    snapshot_id: str,
    request: SaveLayoutOverrideRequest,
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> StructureLayoutResponse:
    """LI-2:保存用户拖拽后的家具布局覆盖(校验非法→422,乐观锁冲突→409),
    返回钉住重排后的完整布局。
    """
    try:
        return service.save_layout_override(snapshot_id, current_user_id, request)
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except LayoutValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": str(error),
                "violations": [v.to_dict() for v in error.violations],
            },
        ) from error
    except LayoutRevisionConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": str(error),
                "expected_revision": error.expected,
                "actual_revision": error.actual,
            },
        ) from error


@router.post(
    "/api/v1/floorplans/{plan_id}/colored-preview",
    response_model=ColoredPreviewResponse,
)
def generate_colored_preview(
    plan_id: str,
    request: ColoredPreviewRequest,
    floorplan_service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    db_session: Annotated[Session, Depends(get_db_session)],
    tenant_context: Annotated[TenantContext, Depends(get_default_tenant_context)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> ColoredPreviewResponse:
    log_event(
        "floorplan.colored_preview.requested",
        plan_id=plan_id,
        user_id=current_user_id,
    )
    seed_default_style_templates(db_session)
    style = db_session.get(db_models.StyleTemplate, request.style_template_id)
    style_name = style.name if style else "现代简约"
    style_prompt_config = style.prompt_config if style else {}
    room_name_overrides = {
        item.room_id.strip(): item.name.strip()
        for item in request.room_name_overrides
        if item.room_id.strip() and item.name.strip()
    }

    def spatial_model_provider(pid: str):
        mesh = floorplan_service._resolve_structure(pid)
        source = {
            "roomInfoList": mesh.roomInfoList,
            "wallProfile": mesh.wallProfile,
            "holeInfoList": mesh.holeInfoList,
            "elementMeshInfoList": mesh.elementMeshInfoList,
        }
        return SpatialModelBuilder().build(source)

    try:
        # 彩色布局图是 img2img(control_image_bytes),需 supports_edit 的模型;默认模型若是
        # 只做 controlnet 的 liblib_ultra(L4)则回退到 edit-capable 模型(如百炼)
        model_config = AiModelService(db_session).get_edit_capable_entity(
            tenant_id=tenant_context.tenant_id
        )
        renderer = build_ai_renderer_from_model(model_config)
    except AiModelNotFoundError as error:
        log_event(
            "floorplan.colored_preview.renderer_unavailable",
            error_code=error.__class__.__name__,
            reason="no_edit_capable_ai_model",
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="尚未配置支持 img2img 的 AI 模型(彩色布局图需要)",
        ) from error
    preview_service = ColoredPreviewService(
        spatial_model_provider=spatial_model_provider,
        renderer=renderer,
        storage=build_storage(settings),
    )
    try:
        payload = preview_service.generate(
            plan_id, style_name, style_prompt_config, room_name_overrides
        )
    except StructureResolutionError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    finally:
        close_renderer = getattr(renderer, "close", None)
        if callable(close_renderer):
            close_renderer()
    return ColoredPreviewResponse(**payload)
