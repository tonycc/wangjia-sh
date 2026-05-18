import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderJobStatus,
    RenderSceneStatus,
)
from app.domains.rendering.service import NoopRenderJobQueue, RenderJobService
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest
from app.integrations.ai_render.mock import MockAiRenderAdapter
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.workers import tasks as worker_tasks
from app.workers.celery_app import WORKER_QUEUE_NAMES, celery_app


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
    user = db_models.User(id="user-001", openid="mock-openid-worker-001")
    db_session.add(user)
    db_session.commit()
    return user


def create_render_job(db_session: Session, user: db_models.User) -> str:
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(
            db_session=db_session,
            adapter=MockKujialeAdapter(),
        ),
        quota_service=QuotaService(db_session=db_session, daily_limit=3),
        queue=NoopRenderJobQueue(),
    )
    job = service.create_render_job(
        user.id,
        CreateRenderJobRequest(
            plan_id="kjl-sz-sunshine-a2",
            style_template_id="style-modern-minimal",
        ),
    )
    return job.id


def test_mock_ai_render_adapter_returns_deterministic_asset_metadata() -> None:
    adapter = MockAiRenderAdapter()
    request = AiRenderRequest(
        job_id="job-001",
        scene_id="scene-001",
        room_type="living_room",
        style_code="modern_minimal",
    )

    result = adapter.render_scene(request)

    assert result.image_url == "mock://render-jobs/job-001/scenes/scene-001.jpg"
    assert result.width == 1024
    assert result.height == 768
    assert result.provider_request_id == "mock-job-001-scene-001"


def test_mock_ai_render_adapter_can_fail_configured_room_types() -> None:
    adapter = MockAiRenderAdapter(failing_room_types={"master_bedroom"})
    request = AiRenderRequest(
        job_id="job-001",
        scene_id="scene-002",
        room_type="master_bedroom",
        style_code="modern_minimal",
    )

    with pytest.raises(AiRenderError, match="master_bedroom"):
        adapter.render_scene(request)


def test_render_pipeline_marks_job_succeeded_when_all_scenes_succeed(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)
    pipeline = RenderPipeline(db_session=db_session, renderer=MockAiRenderAdapter())

    pipeline.run(job_id)

    job = db_session.get(db_models.RenderJob, job_id)
    scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).all()
    asset_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAsset))

    assert job is not None
    assert job.status == RenderJobStatus.SUCCEEDED.value
    assert job.failure_summary is None
    assert [scene.status for scene in scenes] == [
        RenderSceneStatus.SUCCEEDED.value,
        RenderSceneStatus.SUCCEEDED.value,
    ]
    assert asset_count == 2


def test_render_pipeline_marks_job_partial_ready_when_some_scenes_fail(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=MockAiRenderAdapter(failing_room_types={"master_bedroom"}),
    )

    pipeline.run(job_id)

    job = db_session.get(db_models.RenderJob, job_id)
    scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).all()
    scene_by_room = {scene.room_type: scene for scene in scenes}
    asset_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAsset))

    assert job is not None
    assert job.status == RenderJobStatus.PARTIAL_READY.value
    assert job.failure_summary == "1 个场景渲染失败"
    assert scene_by_room["living_room"].status == RenderSceneStatus.SUCCEEDED.value
    assert scene_by_room["master_bedroom"].status == RenderSceneStatus.FAILED.value
    assert scene_by_room["master_bedroom"].failure_reason == (
        "mock render failed for master_bedroom"
    )
    assert asset_count == 1


def test_render_pipeline_marks_job_failed_when_all_scenes_fail(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=MockAiRenderAdapter(failing_room_types={"living_room", "master_bedroom"}),
    )

    pipeline.run(job_id)

    job = db_session.get(db_models.RenderJob, job_id)
    scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).all()
    asset_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAsset))

    assert job is not None
    assert job.status == RenderJobStatus.FAILED.value
    assert job.failure_summary == "2 个场景渲染失败"
    assert [scene.status for scene in scenes] == [
        RenderSceneStatus.FAILED.value,
        RenderSceneStatus.FAILED.value,
    ]
    assert asset_count == 0


def test_celery_app_uses_redis_broker_and_declares_worker_queues() -> None:
    queue_names = {queue.name for queue in celery_app.conf.task_queues}

    assert celery_app.conf.broker_url == Settings().redis_url
    assert set(WORKER_QUEUE_NAMES) == {"default", "kujiale", "render", "ai", "quality"}
    assert set(WORKER_QUEUE_NAMES).issubset(queue_names)
    assert celery_app.conf.task_default_queue == "default"


def test_process_render_job_task_runs_pipeline_in_eager_mode(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = create_render_job(db_session, user)
    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True

    try:
        worker_tasks.process_render_job.delay(job_id)
    finally:
        celery_app.conf.task_always_eager = False
        celery_app.conf.task_eager_propagates = False

    job = db_session.get(db_models.RenderJob, job_id)
    asset_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAsset))

    assert job is not None
    assert job.status == RenderJobStatus.SUCCEEDED.value
    assert asset_count == 2


def test_process_render_job_sends_subscribe_message_when_job_succeeds(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = create_render_job(db_session, user)
    sent_messages: list[object] = []

    class RecordingSubscribeMessageClient:
        def send_render_done(self, message: object) -> None:
            sent_messages.append(message)

    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(
        worker_tasks,
        "build_subscribe_message_client",
        lambda settings: RecordingSubscribeMessageClient(),
    )
    monkeypatch.setattr(
        worker_tasks,
        "get_settings",
        lambda: Settings(
            wechat_subscribe_message_enabled=True,
            wechat_subscribe_template_render_done="template-render-done",
        ),
    )
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True

    try:
        worker_tasks.process_render_job.delay(job_id)
    finally:
        celery_app.conf.task_always_eager = False
        celery_app.conf.task_eager_propagates = False

    assert len(sent_messages) == 1
    message = sent_messages[0]
    assert message.openid == user.openid
    assert message.template_id == "template-render-done"
    assert message.status == RenderJobStatus.SUCCEEDED.value
    assert message.completed_scene_count == 2


def test_process_render_job_skips_subscribe_message_when_disabled(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = create_render_job(db_session, user)
    sent_messages: list[object] = []

    class RecordingSubscribeMessageClient:
        def send_render_done(self, message: object) -> None:
            sent_messages.append(message)

    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(
        worker_tasks,
        "build_subscribe_message_client",
        lambda settings: None,
    )
    monkeypatch.setattr(
        worker_tasks,
        "get_settings",
        lambda: Settings(
            wechat_subscribe_message_enabled=False,
            wechat_subscribe_template_render_done="template-render-done",
        ),
    )
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True

    try:
        worker_tasks.process_render_job.delay(job_id)
    finally:
        celery_app.conf.task_always_eager = False
        celery_app.conf.task_eager_propagates = False

    assert sent_messages == []
