"""Preview artifact API（COMPILER-001）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import get_current_user_id
from app.core.storage import build_design_model_storage, build_storage
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.session import get_db_session
from app.domains.rendering.perspective import CameraPlacementError
from app.domains.rendering.schemas import (
    LayoutSolverErrorDetail,
    LayoutSolverErrorResponse,
    StructuredErrorResponse,
)
from app.domains.scene_compiler.schemas import (
    CompiledPreviewArtifactResponse,
    RoomPreviewArtifactRequest,
)
from app.domains.scene_compiler.service import (
    SceneCompilerError,
    SceneCompilerNotFoundError,
    SceneCompilerService,
)

router = APIRouter(tags=["scene-compiler"])


def _scene_compiler_http_exception(error: SceneCompilerError) -> HTTPException:
    if error.code == "preview_dependency_changed":
        return HTTPException(status_code=status.HTTP_409_CONFLICT,
                             detail={"code": error.code, "message": str(error)})
    is_layout_error = error.code.startswith("LAYOUT_")
    detail = {"code": error.code, "message": str(error)}
    if is_layout_error:
        detail = LayoutSolverErrorDetail(
            code=error.code,
            message=error.message,
            room_id=error.room_id,
            retryable=error.retryable,
        ).model_dump()
    return HTTPException(
        status_code=(
            status.HTTP_503_SERVICE_UNAVAILABLE
            if is_layout_error and error.retryable
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        ),
        detail=detail,
    )


def get_scene_compiler_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SceneCompilerService:
    return SceneCompilerService(
        db_session,
        storage=build_storage(settings),
        settings=settings,
        design_model_storage=build_design_model_storage(settings),
    )


@router.put(
    "/api/v1/render-jobs/{job_id}/scenes/{scene_id}/preview-artifact",
    response_model=CompiledPreviewArtifactResponse,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": StructuredErrorResponse | LayoutSolverErrorResponse,
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": LayoutSolverErrorResponse},
    },
)
def put_preview_artifact(
    job_id: str,
    scene_id: str,
    service: Annotated[SceneCompilerService, Depends(get_scene_compiler_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> CompiledPreviewArtifactResponse:
    try:
        return service.ensure_preview_artifact(
            user_id=current_user_id,
            tenant_id=DEFAULT_TENANT_ID,
            job_id=job_id,
            scene_id=scene_id,
        )
    except SceneCompilerNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except SceneCompilerError as exc:
        raise _scene_compiler_http_exception(exc) from exc


@router.post(
    "/api/v1/structure-snapshots/{structure_snapshot_id}/preview-artifact",
    response_model=CompiledPreviewArtifactResponse,
    responses={
        status.HTTP_409_CONFLICT: {"model": StructuredErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": StructuredErrorResponse | LayoutSolverErrorResponse,
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": LayoutSolverErrorResponse},
    },
)
def post_room_preview_artifact(
    structure_snapshot_id: str,
    payload: RoomPreviewArtifactRequest,
    service: Annotated[SceneCompilerService, Depends(get_scene_compiler_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> CompiledPreviewArtifactResponse:
    """免费 3D 预览：不创建 RenderJob、不扣额度、不触发 AI。"""
    try:
        return service.ensure_room_preview_artifact(
            user_id=current_user_id,
            tenant_id=DEFAULT_TENANT_ID,
            structure_snapshot_id=structure_snapshot_id,
            room_id=payload.room_id,
            expected_dependency_hash=payload.expected_dependency_hash,
        )
    except SceneCompilerNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except CameraPlacementError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "no_safe_preview_camera", "message": str(exc)},
        ) from exc
    except SceneCompilerError as exc:
        raise _scene_compiler_http_exception(exc) from exc
