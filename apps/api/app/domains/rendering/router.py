from fastapi import APIRouter, HTTPException, status

from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderJob,
    RetryRenderSceneResponse,
)

router = APIRouter(tags=["rendering"])


@router.post("/api/v1/render-jobs", response_model=RenderJob, status_code=status.HTTP_201_CREATED)
def create_render_job(_: CreateRenderJobRequest) -> RenderJob:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)


@router.get("/api/v1/render-jobs/{job_id}", response_model=RenderJob)
def get_render_job(job_id: str) -> RenderJob:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)


@router.get("/api/v1/admin/render-jobs", response_model=list[RenderJob])
def list_admin_render_jobs() -> list[RenderJob]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)


@router.post("/api/v1/admin/render-scenes/{scene_id}/retry", response_model=RetryRenderSceneResponse)
def retry_render_scene(scene_id: str) -> RetryRenderSceneResponse:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)
