from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.security import get_current_user_id
from app.core.storage import build_design_model_storage, build_storage
from app.db.session import get_db_session
from app.domains.floorplans.schemas import (
    ApplyWallEditsRequest,
    ApplyWallEditsResponse,
    CreateSnapshotRequest,
    CreateSnapshotResponse,
    FloorPlanAreaCatalog,
    FloorPlanCommunitySearchResult,
    FloorPlanSearchResponse,
    LayoutValidationErrorResponse,
    SaveLayoutOverrideRequest,
    StructureLayoutResponse,
    StructureLayoutVersion,
    StructureSnapshot,
    WallEditCapabilitiesResponse,
    WallEditErrorResponse,
)
from app.domains.floorplans.service import (
    FloorPlanNotFoundError,
    FloorPlanSearchValidationError,
    FloorPlanService,
    LayoutRevisionConflictError,
    LayoutValidationError,
    StructureResolutionError,
)
from app.domains.floorplans.wall_editing import (
    WallEditConflictError,
    WallEditValidationError,
)
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.schemas import (
    LayoutSolverErrorDetail,
    LayoutSolverErrorResponse,
)
from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.factory import (
    KujialeConfigurationError,
    build_kujiale_adapter,
)

router = APIRouter(tags=["floorplans"])


def _layout_solver_http_exception(error: LayoutSolverError) -> HTTPException:
    return HTTPException(
        status_code=(
            status.HTTP_503_SERVICE_UNAVAILABLE
            if error.retryable
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        ),
        detail=LayoutSolverErrorDetail(
            code=error.code,
            message=str(error),
            room_id=error.room_id,
            retryable=error.retryable,
        ).model_dump(),
    )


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


def get_structure_snapshot_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> FloorPlanService:
    """结构快照读写不触发供应商或对象存储初始化。"""
    return FloorPlanService(
        db_session=db_session,
        adapter=None,
        cache=None,
    )


def get_layout_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> FloorPlanService:
    """布局读取需 design_model_storage 以签名下发 plan_2d/preview_lod2 资产 URL。"""
    return FloorPlanService(
        db_session=db_session,
        adapter=None,
        cache=None,
        design_model_storage=build_design_model_storage(settings),
        storage_url_expire_seconds=settings.storage_url_expire_seconds,
    )


@router.get("/api/v1/floorplans/search", response_model=FloorPlanSearchResponse)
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
) -> FloorPlanSearchResponse:
    try:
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
    except FloorPlanSearchValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error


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
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error


@router.get(
    "/api/v1/structure-snapshots/{snapshot_id}",
    response_model=StructureSnapshot,
)
def get_structure_snapshot(
    snapshot_id: str,
    service: Annotated[FloorPlanService, Depends(get_structure_snapshot_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> StructureSnapshot:
    """读取结构快照本体(墙/房间/洞口),供效果页 3D 预览与布局页共用同一几何。"""
    try:
        return service.get_structure_snapshot(snapshot_id, user_id=current_user_id)
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.get(
    "/api/v1/structure-snapshots/{snapshot_id}/wall-edit-capabilities",
    response_model=WallEditCapabilitiesResponse,
)
def get_wall_edit_capabilities(
    snapshot_id: str,
    service: Annotated[FloorPlanService, Depends(get_structure_snapshot_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> WallEditCapabilitiesResponse:
    try:
        return service.get_wall_edit_capabilities(
            snapshot_id,
            user_id=current_user_id,
        )
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.post(
    "/api/v1/structure-snapshots/{snapshot_id}/wall-edits",
    response_model=ApplyWallEditsResponse,
    responses={
        status.HTTP_409_CONFLICT: {"model": WallEditErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": WallEditErrorResponse},
    },
)
def apply_wall_edits(
    snapshot_id: str,
    request: ApplyWallEditsRequest,
    service: Annotated[FloorPlanService, Depends(get_structure_snapshot_service)],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=128),
    ],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> ApplyWallEditsResponse:
    try:
        return service.apply_wall_edits(
            snapshot_id,
            user_id=current_user_id,
            idempotency_key=idempotency_key,
            operations=[
                operation.model_dump(mode="python")
                for operation in request.operations
            ],
        )
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except WallEditConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": error.code},
        ) from error
    except WallEditValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": error.code},
        ) from error


@router.get(
    "/api/v1/structure-snapshots/{snapshot_id}/layout-version",
    response_model=StructureLayoutVersion,
)
def get_structure_layout_version(
    snapshot_id: str,
    service: Annotated[FloorPlanService, Depends(get_layout_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> StructureLayoutVersion:
    """只检查当前可访问结构的依赖版本，不运行布局求解器。"""
    try:
        return service.get_structure_layout_version(snapshot_id, current_user_id or None)
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.get(
    "/api/v1/structure-snapshots/{snapshot_id}/layout",
    response_model=StructureLayoutResponse,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": LayoutSolverErrorResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": LayoutSolverErrorResponse},
    },
)
def get_structure_layout(
    snapshot_id: str,
    service: Annotated[FloorPlanService, Depends(get_layout_service)],
    allow_partial: Annotated[
        bool,
        Query(
            description=(
                "是否在单个房间已证明无解时返回其余成功房间；"
                "默认 false 以保持整户失败语义"
            )
        ),
    ] = False,
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> StructureLayoutResponse:
    """LI-1/LI-2:读取结构快照的家具布局；部分成功必须显式 opt-in。"""
    try:
        return service.get_structure_layout(
            snapshot_id,
            user_id=current_user_id or None,
            allow_partial=allow_partial,
        )
    except FloorPlanNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    except LayoutSolverError as error:
        raise _layout_solver_http_exception(error) from error


@router.put(
    "/api/v1/structure-snapshots/{snapshot_id}/layout",
    response_model=StructureLayoutResponse,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": LayoutValidationErrorResponse | LayoutSolverErrorResponse,
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": LayoutSolverErrorResponse},
    },
)
def save_structure_layout(
    snapshot_id: str,
    request: SaveLayoutOverrideRequest,
    service: Annotated[FloorPlanService, Depends(get_layout_service)],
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
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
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
    except LayoutSolverError as error:
        raise _layout_solver_http_exception(error) from error
