from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.rendering.pbr_pipeline import PbrRenderPipelineError
from app.domains.rendering.pbr_primary import PbrPrimaryRenderPipeline
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _job_and_scene(db_session: Session) -> tuple[db_models.RenderJob, db_models.RenderScene]:
    job = db_models.RenderJob(
        id="job-pbr-primary",
        tenant_id="tenant-pbr-primary",
        user_id="user-pbr-primary",
        style_template_id="style-pbr-primary",
        status=RenderJobStatus.QUEUED.value,
        render_strategy="pbr",
    )
    scene = db_models.RenderScene(
        id="scene-pbr-primary",
        render_job_id=job.id,
        room_type="客厅",
        status=RenderSceneStatus.PENDING.value,
    )
    db_session.add_all([job, scene])
    db_session.commit()
    return job, scene


def _pipeline(db_session: Session, runner):
    return PbrPrimaryRenderPipeline(
        db_session=db_session,
        run_pbr_scene=runner,
        scene_lease_seconds=60,
    )


def test_pbr_success_promotes_candidate_to_only_selected_result(db_session: Session) -> None:
    job, scene = _job_and_scene(db_session)

    def runner(scene_id: str, _token: str) -> db_models.RenderAsset:
        assert scene_id == scene.id
        asset = db_models.RenderAsset(
            id="asset-pbr-primary",
            render_scene_id=scene.id,
            image_url="https://assets.test/pbr.png",
            width=1024,
            height=1024,
            status="candidate",
            variant="pbr_base",
        )
        db_session.add(asset)
        db_session.commit()
        return asset

    assert _pipeline(db_session, runner).run(job.id) is False

    db_session.refresh(job)
    db_session.refresh(scene)
    asset = db_session.get(db_models.RenderAsset, "asset-pbr-primary")
    assert job.status == RenderJobStatus.SUCCEEDED.value
    assert scene.status == RenderSceneStatus.SUCCEEDED.value
    assert scene.selected_asset_id == "asset-pbr-primary"
    assert asset is not None and asset.status == "selected"


@pytest.mark.parametrize(
    "error_code",
    ("timeout", "pre_render_gate_failed", "storage_write_failed", "renderer_failed"),
)
def test_recoverable_pbr_failure_releases_scene_for_single_ai_fallback(
    db_session: Session,
    error_code: str,
) -> None:
    job, scene = _job_and_scene(db_session)

    def runner(_scene_id: str, _token: str):
        raise PbrRenderPipelineError(error_code, "recoverable PBR failure")

    assert _pipeline(db_session, runner).run(job.id) is True

    db_session.refresh(job)
    db_session.refresh(scene)
    assert job.status == RenderJobStatus.RENDERING.value
    assert scene.status == RenderSceneStatus.PENDING.value
    assert scene.claim_token is None
    assert scene.selected_asset_id is None


def test_integrity_pbr_failure_does_not_fallback_to_ai(db_session: Session) -> None:
    job, scene = _job_and_scene(db_session)

    def runner(_scene_id: str, _token: str):
        raise PbrRenderPipelineError("fencing_failed", "claim mismatch")

    assert _pipeline(db_session, runner).run(job.id) is False

    db_session.refresh(job)
    db_session.refresh(scene)
    assert job.status == RenderJobStatus.FAILED.value
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == "fencing_failed"
