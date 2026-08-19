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
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc


@router.post(
    "/api/v1/structure-snapshots/{structure_snapshot_id}/preview-artifact",
    response_model=CompiledPreviewArtifactResponse,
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
        )
    except SceneCompilerNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except CameraPlacementError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "no_safe_preview_camera", "message": str(exc)},
        ) from exc
    except SceneCompilerError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
