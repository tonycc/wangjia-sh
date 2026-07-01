import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderJobStatus,
    RenderSceneStatus,
)
from app.domains.rendering.service import (
    RenderJobService,
    RenderSceneNotFoundError,
    RenderSceneNotRetryableError,
)
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from tests.helpers.ai_models import seed_default_ai_model


class FakeRenderJobQueue:
    def __init__(self) -> None:
        self.enqueued_job_ids: list[str] = []

    def enqueue_render_job(self, job_id: str) -> None:
        self.enqueued_job_ids.append(job_id)


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db_session: Session) -> db_models.User:
    user = db_models.User(id="user-001", openid="mock-openid-retry-001")
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture(autouse=True)
def default_ai_model(db_session: Session) -> None:
    seed_default_ai_model(db_session)


def build_service(db_session: Session) -> tuple[RenderJobService, FakeRenderJobQueue]:
    queue = FakeRenderJobQueue()
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(
            db_session=db_session,
            adapter=MockKujialeAdapter(),
            cache=KujialeCache(db_session),
        ),
        quota_service=QuotaService(db_session=db_session, daily_limit=3),
        queue=queue,
    )
    return service, queue


def create_render_job(
    db_session: Session,
    service: RenderJobService,
    user: db_models.User,
) -> db_models.RenderJob:
    created = service.create_render_job(
        user.id,
        CreateRenderJobRequest(
            plan_id="kjl-sz-sunshine-a2",
            style_template_id="style-modern-minimal",
        ),
        tenant_id=DEFAULT_TENANT_ID,
    )
    job = db_session.get(db_models.RenderJob, created.id)
    assert job is not None
    return job


def mark_job_partial_ready_with_one_failed_scene(
    db_session: Session,
    job: db_models.RenderJob,
) -> tuple[db_models.RenderScene, db_models.RenderScene]:
    scenes = db_session.scalars(
        select(db_models.RenderScene)
        .where(db_models.RenderScene.render_job_id == job.id)
        .order_by(db_models.RenderScene.room_type)
    ).all()
    assert scenes
    failed_scene = scenes[0]
    succeeded_scene = db_models.RenderScene(
        id="scene-succeeded-for-retry",
        render_job_id=job.id,
        room_type="补充空间",
        status=RenderSceneStatus.SUCCEEDED.value,
    )
    failed_scene.status = RenderSceneStatus.FAILED.value
    failed_scene.failure_reason = "供应商超时"
    db_session.add(succeeded_scene)
    db_session.flush()
    db_session.add(
        db_models.RenderAsset(
            id="asset-succeeded-scene",
            render_scene_id=succeeded_scene.id,
            image_url="mock://render-jobs/job/scenes/succeeded.jpg",
            width=1024,
            height=768,
            provider_request_id="provider-succeeded",
        )
    )
    job.status = RenderJobStatus.PARTIAL_READY.value
    job.failure_summary = "1 个场景渲染失败"
    db_session.commit()
    return failed_scene, succeeded_scene


def test_retry_failed_scene_resets_scene_preserves_success_assets_and_enqueues_job(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, queue = build_service(db_session)
    job = create_render_job(db_session, service, user)
    failed_scene, succeeded_scene = mark_job_partial_ready_with_one_failed_scene(
        db_session,
        job,
    )
    initial_queue_jobs = list(queue.enqueued_job_ids)

    response = service.retry_failed_scene(failed_scene.id)

    db_session.expire_all()
    refreshed_job = db_session.get(db_models.RenderJob, job.id)
    refreshed_failed_scene = db_session.get(db_models.RenderScene, failed_scene.id)
    refreshed_succeeded_scene = db_session.get(db_models.RenderScene, succeeded_scene.id)
    asset_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAsset))

    assert response.scene_id == failed_scene.id
    assert response.status == RenderSceneStatus.PENDING
    assert response.retry_count == 1
    assert refreshed_job is not None
    assert refreshed_job.status == RenderJobStatus.RENDERING.value
    assert refreshed_job.failure_summary is None
    assert refreshed_failed_scene is not None
    assert refreshed_failed_scene.status == RenderSceneStatus.PENDING.value
    assert refreshed_failed_scene.failure_reason is None
    assert refreshed_failed_scene.retry_count == 1
    assert refreshed_succeeded_scene is not None
    assert refreshed_succeeded_scene.status == RenderSceneStatus.SUCCEEDED.value
    assert asset_count == 1
    assert queue.enqueued_job_ids == [*initial_queue_jobs, job.id]


def test_retry_failed_scene_rejects_unknown_or_non_failed_scene(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session)
    job = create_render_job(db_session, service, user)
    pending_scene = db_session.scalar(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job.id)
    )
    assert pending_scene is not None

    with pytest.raises(RenderSceneNotFoundError):
        service.retry_failed_scene("not-found")

    with pytest.raises(RenderSceneNotRetryableError):
        service.retry_failed_scene(pending_scene.id)
