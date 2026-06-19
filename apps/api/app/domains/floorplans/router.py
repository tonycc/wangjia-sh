from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.storage import build_storage
from app.db import models as db_models
from app.db.session import get_db_session
from app.domains.floorplans.colored_preview_service import ColoredPreviewService
from app.domains.floorplans.schemas import (
    ColoredPreviewRequest,
    ColoredPreviewResponse,
    CreateSnapshotResponse,
    FloorPlanSearchResult,
)
from app.domains.floorplans.service import FloorPlanNotFoundError, FloorPlanService
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.styles.seed import seed_default_style_templates
from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.mock import MockKujialeAdapter

router = APIRouter(tags=["floorplans"])


def get_kujiale_adapter(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> KujialeAdapter:
    if get_effective_config(db_session).kujiale_mode == "mock":
        return MockKujialeAdapter()
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)


def get_floorplan_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    adapter: Annotated[KujialeAdapter, Depends(get_kujiale_adapter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> FloorPlanService:
    return FloorPlanService(
        db_session=db_session,
        adapter=adapter,
        storage=build_storage(settings),
    )


@router.get("/api/v1/floorplans/search", response_model=list[FloorPlanSearchResult])
def search_floorplans(
    city: Annotated[str, Query(min_length=1)],
    community: Annotated[str, Query(min_length=1)],
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
    keyword: str | None = None,
) -> list[FloorPlanSearchResult]:
    return service.search_floorplans(city=city, community=community, keyword=keyword)


@router.post("/api/v1/floorplans/{plan_id}/snapshots", response_model=CreateSnapshotResponse)
def create_floorplan_snapshot(
    plan_id: str,
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
) -> CreateSnapshotResponse:
    try:
        return service.create_snapshots(plan_id)
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.post(
    "/api/v1/floorplans/{plan_id}/colored-preview",
    response_model=ColoredPreviewResponse,
)
def generate_colored_preview(
    plan_id: str,
    request: ColoredPreviewRequest,
    adapter: Annotated[KujialeAdapter, Depends(get_kujiale_adapter)],
    settings: Annotated[Settings, Depends(get_settings)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> ColoredPreviewResponse:
    from app.workers.tasks import build_ai_renderer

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
        # 与 FloorPlanService.create_snapshots 同一映射（service.py:79-82）
        mesh = adapter.get_structure_mesh(pid)
        source = {
            "roomInfoList": mesh.roomInfoList,
            "wallProfile": mesh.wallProfile,
            "holeInfoList": mesh.holeInfoList,
            "elementMeshInfoList": mesh.elementMeshInfoList,
        }
        return SpatialModelBuilder().build(source)

    try:
        renderer = build_ai_renderer(get_effective_config(db_session))
    except RuntimeError as error:
        log_event(
            "floorplan.colored_preview.renderer_unavailable",
            error_code=error.__class__.__name__,
            reason=str(error),
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI 渲染服务未配置",
        ) from error
    service = ColoredPreviewService(
        spatial_model_provider=spatial_model_provider,
        renderer=renderer,
        storage=build_storage(settings),
    )
    try:
        payload = service.generate(
            plan_id, style_name, style_prompt_config, room_name_overrides
        )
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    return ColoredPreviewResponse(**payload)
