from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core import redis_lock, secret_crypto
from app.core.config import Settings
from app.core.storage import StorageObject
from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering import error_codes
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.quality import BasicQualityChecker
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderJobStatus,
    RenderSceneStatus,
)
from app.domains.rendering.service import RenderJobService
from app.integrations.ai_render.base import (
    AiRenderCapacityError,
    AiRenderError,
    AiRenderRequest,
    AiRenderResult,
)
from app.integrations.ai_render.factory import RendererConfigError
from app.integrations.ai_render.provider_guard import GuardedAiRenderAdapter
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.workers import tasks as worker_tasks
from app.workers.celery_app import WORKER_QUEUE_NAMES, celery_app


class FakeRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        pass


def _clear_frozen_snapshot(db_session: Session, job_id: str) -> None:
    """清掉 A7 冻结配置,让 worker 走 A9 的运行时回退路径(模拟旧数据)。"""
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    job.renderer_config_snapshot_json = None
    db_session.commit()


class FakeAiRenderAdapter:
    """协议声明 ali_multimodal(preflight 放行 whitebox+semantic 双图 bundle,
    A8);render_scene 仍是同步 fake,不触发真实供应商。"""

    protocol = "ali_multimodal"

    def __init__(self, failing_room_types: set[str] | None = None) -> None:
        self.failing_room_types = failing_room_types or set()

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        if request.room_type in self.failing_room_types:
            raise AiRenderError(f"render failed for {request.room_type}")
        return AiRenderResult(
            image_url=f"openai://images/{request.scene_id}",
            image_bytes=b"real-image-bytes",
            mime_type="image/jpeg",
            width=1024,
            height=768,
            provider_request_id=f"openai-{request.scene_id}",
        )


class RecordingStorage:
    def put_json(self, path: str, data: object) -> StorageObject:
        return StorageObject(
            path=path,
            url=f"https://assets.test/{path}",
            content_type="application/json",
            size_bytes=2,
        )

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
    ) -> StorageObject:
        return StorageObject(
            path=path,
            url=f"https://assets.test/{path}",
            content_type=content_type,
            size_bytes=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.test/{path}?expires={expires_seconds}"


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    # 对齐生产 SessionLocal(expire_on_commit=False):否则 commit 后对象 expire、访问关系
    # 时 reload,会掩盖"预加载集合 + 外键新建不刷新"这类 stale-relationship 缺陷。
    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db_session: Session) -> db_models.User:
    user = db_models.User(id="user-001", openid="wechat-openid-worker-001")
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture(autouse=True)
def default_ai_model(db_session: Session) -> None:
    if db_session.get(AiModelConfig, "model-default") is None:
        seed_default_ai_model(db_session, tenant_id="tenant-worker-default")


@pytest.fixture(autouse=True)
def _stub_render_job_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    # 默认让 per-job 锁始终成功、续租/释放无副作用,避免单测触达真实 Redis;
    # 需要验证"锁被占用"的用例在自身内覆写 acquire。
    monkeypatch.setattr(redis_lock, "acquire", lambda job_id, token, ttl: True)
    monkeypatch.setattr(redis_lock, "renew", lambda job_id, token, ttl: True)
    monkeypatch.setattr(redis_lock, "release", lambda job_id, token: None)


@pytest.fixture(autouse=True)
def _stub_guarded_renderer(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """A9:renderer 统一经 build_renderer_for_config 装配(冻结/回退两路同源)。

    默认把守卫包裹降为恒等(它就是 provider_guard 包一层,另有专项测试),
    让 patch build_ai_renderer_from_model/build_tenant_default_renderer 的用例
    拿到的正是自己返回的 renderer;标了 @pytest.mark.keep_guard 的用例保留
    真实 guard(验证装配后仍是 GuardedAiRenderAdapter)。
    """
    if request.node.get_closest_marker("keep_guard") is not None:
        return
    monkeypatch.setattr(
        worker_tasks,
        "build_renderer_for_config",
        lambda db_session, tenant_id, model_config: (
            worker_tasks.build_ai_renderer_from_model(model_config)
        ),
    )


def create_render_job(
    db_session: Session,
    user: db_models.User,
    room_types: tuple[str, ...] = ("living_room", "master_bedroom"),
    tenant_id: str = "tenant-worker-default",
) -> str:
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(
            db_session=db_session,
            adapter=MockKujialeAdapter(),
            cache=KujialeCache(db_session),
        ),
        quota_service=QuotaService(db_session=db_session, daily_limit=3),
        queue=FakeRenderJobQueue(),
    )
    job = service.create_render_job(
        user.id,
        CreateRenderJobRequest(
            plan_id="kjl-sz-sunshine-a2",
            style_template_id="style-modern-minimal",
        ),
        tenant_id=tenant_id,
    )
    existing_scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job.id)
    ).all()
    for scene in existing_scenes:
        db_session.delete(scene)
    db_session.flush()
    for room_type in room_types:
        db_session.add(
            db_models.RenderScene(
                id=str(uuid4()),
                render_job_id=job.id,
                room_type=room_type,
                status=RenderSceneStatus.PENDING.value,
            )
        )
    db_session.commit()
    return job.id


def seed_default_ai_model(
    db_session: Session,
    *,
    tenant_id: str,
    model_id: str = "model-default",
) -> AiModelConfig:
    entity = AiModelConfig(
        id=model_id,
        tenant_id=tenant_id,
        name=f"Default {tenant_id}",
        provider_preset="openai",
        protocol="openai_images",
        endpoint_mode="base_url",
        endpoint="https://api.example.com/v1",
        model_id="gpt-image-2",
        api_key_ciphertext=secret_crypto.encrypt("stored-key"),
        parameters_json={"quality": "low"},
        is_default=True,
        verification_status="passed",
    )
    db_session.add(entity)
    db_session.commit()
    return entity


def test_render_pipeline_marks_job_succeeded_when_all_scenes_succeed(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)
    pipeline = RenderPipeline(db_session=db_session, renderer=FakeAiRenderAdapter())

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
        renderer=FakeAiRenderAdapter(failing_room_types={"master_bedroom"}),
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
    assert scene_by_room["master_bedroom"].failure_reason == "render failed for master_bedroom"
    # OPT3-2:供应商渲染失败结构化归因 provider;A8 起 failure_code 分组落库
    from app.domains.rendering import error_codes

    assert scene_by_room["master_bedroom"].failure_code == error_codes.PROVIDER_ERROR
    assert scene_by_room["master_bedroom"].failure_origin == "provider"
    assert asset_count == 1


def test_render_pipeline_marks_job_failed_when_all_scenes_fail(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=FakeAiRenderAdapter(failing_room_types={"living_room", "master_bedroom"}),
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


def test_render_pipeline_stores_renderer_image_bytes_when_available(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)
    stored_objects: list[tuple[str, str, bytes]] = []

    class BytesRenderer:
        protocol = "ali_multimodal"

        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            return AiRenderResult(
                image_url=f"openai://images/{request.scene_id}",
                image_bytes=b"real-image-bytes",
                mime_type="image/png",
                width=1024,
                height=1024,
                provider_request_id=f"openai-{request.scene_id}",
            )

    class RecordingStorage:
        def put_json(self, path: str, data: object) -> StorageObject:
            raise AssertionError("put_json should not be used by render pipeline")

        def put_bytes(
            self,
            path: str,
            content_type: str,
            data: bytes,
            *,
            public_read: bool = False,
        ) -> StorageObject:
            stored_objects.append((path, content_type, data))
            return StorageObject(
                path=path,
                url=f"http://assets.test/{path}",
                content_type=content_type,
                size_bytes=len(data),
            )

        def signed_url(self, path: str, expires_seconds: int) -> str:
            # #2:多图协议(ali_multimodal)经 control_maps 发图 → 签名必须可用,
            # 否则场景以 input_control_map_failed 失败;单图降级协议走 bytes 不受影响
            return f"https://assets.test/{path}"

    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=BytesRenderer(),
        storage=RecordingStorage(),
    )

    pipeline.run(job_id)

    assets = db_session.scalars(select(db_models.RenderAsset)).all()
    scene_objects = [
        stored_object for stored_object in stored_objects if "/scenes/" in stored_object[0]
    ]

    assert len(scene_objects) == 2
    assert all(content_type == "image/png" for _, content_type, _ in scene_objects)
    assert all(data == b"real-image-bytes" for _, _, data in scene_objects)
    assert all(path.endswith(".png") for path, _, _ in scene_objects)
    assert {asset.image_url for asset in assets} == {
        f"http://assets.test/{path}" for path, _, _ in scene_objects
    }


class _MemStorage:
    """最简存储:记录 put_bytes,signed_url 返回 https(供控制图 URL 路径)。"""

    def put_json(self, path: str, data: object) -> StorageObject:
        raise AssertionError("unused")

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
    ) -> StorageObject:
        return StorageObject(
            path=path, url=f"https://assets.test/{path}",
            content_type=content_type, size_bytes=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.test/{path}"


class _FixedRenderer:


    protocol = "ali_multimodal"

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.seen: list[AiRenderRequest] = []

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        self.seen.append(request)
        return AiRenderResult(
            image_url=f"{self.tag}://{request.scene_id}",
            image_bytes=f"{self.tag}-image".encode(),
            mime_type="image/png", width=1280, height=1280,
            provider_request_id=f"{self.tag}-{request.scene_id}",
        )


def test_render_pipeline_two_stage_delivers_refined_keeps_base(
    db_session: Session, user: db_models.User
) -> None:
    job_id = create_render_job(db_session, user)
    refiner = _FixedRenderer("B")
    pipeline = RenderPipeline(
        db_session=db_session, renderer=_FixedRenderer("A"), storage=_MemStorage(),
        refiner=refiner, refiner_snapshot={"protocol": "ali_multimodal", "model": "wan2.7"},
    )
    pipeline.run(job_id)

    # 精修跳收到 A 底图 bytes + 家具精修 prompt
    assert refiner.seen and refiner.seen[0].control_image_bytes == b"A-image"
    assert "家具" in refiner.seen[0].prompt
    # 交付 B(selected),A 留 candidate;各 2 场景
    assets = db_session.scalars(select(db_models.RenderAsset)).all()
    assert len([a for a in assets if a.status == "selected"]) == 2
    assert len([a for a in assets if a.status == "candidate"]) == 2
    assert all(
        a.image_url.endswith("-image") is False for a in assets
    )  # url 是路径不是内容
    # 两跳 attempt:generation(A) + refine(B,记 refiner 快照)
    attempts = db_session.scalars(select(db_models.RenderAttempt)).all()
    refine = [a for a in attempts if a.attempt_type == "refine"]
    assert len([a for a in attempts if a.attempt_type == "generation"]) == 2
    assert len(refine) == 2
    assert all(a.status == "SUCCEEDED" for a in attempts)
    assert all(a.model_name == "wan2.7" for a in refine)
    # scene 交付 B:selected 资产指向 refine attempt 的 asset
    scenes = db_session.scalars(select(db_models.RenderScene)).all()
    selected_ids = {s.selected_asset_id for s in scenes}
    assert selected_ids == {a.asset_id for a in refine}


def test_render_pipeline_refine_failure_degrades_to_base(
    db_session: Session, user: db_models.User
) -> None:
    from app.integrations.ai_render.base import AiRenderError

    job_id = create_render_job(db_session, user)

    class FailingRefiner:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            raise AiRenderError("refiner down")

    pipeline = RenderPipeline(
        db_session=db_session, renderer=_FixedRenderer("A"), storage=_MemStorage(),
        refiner=FailingRefiner(), refiner_snapshot={"model": "wan2.7"},
    )
    pipeline.run(job_id)

    # 降级:场景仍 SUCCEEDED,交付 A(无 candidate)
    job = db_session.get(db_models.RenderJob, job_id)
    assert job.status == "SUCCEEDED"
    assets = db_session.scalars(select(db_models.RenderAsset)).all()
    assert len([a for a in assets if a.status == "selected"]) == 2
    assert [a for a in assets if a.status == "candidate"] == []
    # refine attempt 记 FAILED;generation SUCCEEDED
    attempts = db_session.scalars(select(db_models.RenderAttempt)).all()
    refine = [a for a in attempts if a.attempt_type == "refine"]
    assert len(refine) == 2 and all(a.status == "FAILED" for a in refine)
    assert all(
        a.status == "SUCCEEDED" for a in attempts if a.attempt_type == "generation"
    )


def test_render_pipeline_commits_rendering_progress_for_polling(
    tmp_path,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'render-progress.db'}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    setup_session = session_factory()
    try:
        user = db_models.User(id="user-progress-001", openid="wechat-openid-progress-001")
        setup_session.add(user)
        setup_session.commit()
        seed_default_ai_model(setup_session, tenant_id="tenant-worker-default")
        job_id = create_render_job(setup_session, user)
    finally:
        setup_session.close()

    observed_progress: list[tuple[str, dict[str, str]]] = []

    class ObservingRenderer:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            observer_session = session_factory()
            try:
                job = observer_session.get(db_models.RenderJob, job_id)
                scenes = observer_session.scalars(
                    select(db_models.RenderScene)
                    .where(db_models.RenderScene.render_job_id == job_id)
                    .order_by(db_models.RenderScene.room_type)
                ).all()
                assert job is not None
                observed_progress.append(
                    (
                        job.status,
                        {scene.room_type: scene.status for scene in scenes},
                    )
                )
            finally:
                observer_session.close()

            return AiRenderResult(
                image_url=f"openai://images/{request.scene_id}",
                image_bytes=b"real-image-bytes",
                mime_type="image/jpeg",
                width=1024,
                height=768,
                provider_request_id=f"openai-{request.scene_id}",
            )

    pipeline_session = session_factory()
    try:
        RenderPipeline(db_session=pipeline_session, renderer=ObservingRenderer()).run(job_id)
    finally:
        pipeline_session.close()
        engine.dispose()

    assert observed_progress == [
        (
            RenderJobStatus.RENDERING.value,
            {
                "living_room": RenderSceneStatus.RENDERING.value,
                "master_bedroom": RenderSceneStatus.PENDING.value,
            },
        ),
        (
            RenderJobStatus.RENDERING.value,
            {
                "living_room": RenderSceneStatus.SUCCEEDED.value,
                "master_bedroom": RenderSceneStatus.RENDERING.value,
            },
        ),
    ]


def test_render_pipeline_uses_uuid_sized_asset_ids(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)
    pipeline = RenderPipeline(db_session=db_session, renderer=FakeAiRenderAdapter())

    pipeline.run(job_id)

    assets = db_session.scalars(select(db_models.RenderAsset)).all()

    assert len(assets) == 2
    assert all(len(asset.id) == 36 for asset in assets)
    assert all(str(UUID(asset.id)) == asset.id for asset in assets)


def test_render_pipeline_generates_wireframe_and_passes_control_image(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)
    stored_objects: list[tuple[str, str, bytes]] = []
    captured_requests: list[AiRenderRequest] = []

    class CapturingRenderer:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            captured_requests.append(request)
            return AiRenderResult(
                image_url=f"wanxiang://images/{request.scene_id}",
                image_bytes=b"scene-image-bytes",
                mime_type="image/png",
                width=1024,
                height=1024,
                provider_request_id=f"req-{request.scene_id}",
            )

    class RecordingStorage:
        def put_json(self, path: str, data: object) -> StorageObject:
            raise AssertionError("put_json should not be used by render pipeline")

        def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
    ) -> StorageObject:
            stored_objects.append((path, content_type, data))
            return StorageObject(
                path=path, url=f"http://assets.test/{path}",
                content_type=content_type, size_bytes=len(data),
            )

        def signed_url(self, path: str, expires_seconds: int) -> str:
            # #2:多图协议(ali_multimodal)经 control_maps 发图 → 签名必须可用,
            # 否则场景以 input_control_map_failed 失败;单图降级协议走 bytes 不受影响
            return f"https://assets.test/{path}?expires={expires_seconds}"

    pipeline = RenderPipeline(
        db_session=db_session, renderer=CapturingRenderer(), storage=RecordingStorage(),
    )
    pipeline.run(job_id)

    # A8:whitebox+semantic 双图全量留档上传(每场景 2 张);发包按协议降级另测
    control_paths = [p for p, _, _ in stored_objects if "/control-maps/" in p]
    assert len(control_paths) == 4
    assert all(p.endswith(".png") for p in control_paths)
    assert any(p.endswith("-whitebox.png") for p in control_paths)
    assert any(p.endswith("-semantic.png") for p in control_paths)
    assert len(captured_requests) == 2
    for request in captured_requests:
        assert request.control_image_bytes is not None
        assert request.control_image_bytes[:8] == b"\x89PNG\r\n\x1a\n"
        assert "参考图" in request.prompt
        assert "现代简约" in request.prompt


def test_render_pipeline_control_canvas_follows_configured_size(
    db_session: Session,
    user: db_models.User,
) -> None:
    import struct

    job_id = create_render_job(db_session, user, room_types=("living_room",))
    stored_objects: list[tuple[str, bytes]] = []

    class CanvasRecordingStorage:
        def put_json(self, path: str, data: object) -> StorageObject:
            raise AssertionError("put_json should not be used by render pipeline")

        def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
    ) -> StorageObject:
            stored_objects.append((path, data))
            return StorageObject(
                path=path, url=f"http://assets.test/{path}",
                content_type=content_type, size_bytes=len(data),
            )

        def signed_url(self, path: str, expires_seconds: int) -> str:
            # #2:多图协议(ali_multimodal)经 control_maps 发图 → 签名必须可用,
            # 否则场景以 input_control_map_failed 失败;单图降级协议走 bytes 不受影响
            return f"https://assets.test/{path}"

    # A8:控制图尺寸取 job 冻结的 size_contract(§6.3),control_image_size 仅作
    # 无冻结时的运行时回退——该 job 经 service 创建已带冻结,清掉以测回退路径
    job = db_session.get(db_models.RenderJob, job_id)
    job.renderer_config_snapshot_json = None
    db_session.commit()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=FakeAiRenderAdapter(),
        storage=CanvasRecordingStorage(),
        control_image_size=(1280, 853),  # 模拟 image_size=1536x1024 推导结果
    )
    pipeline.run(job_id)

    control_pngs = [data for path, data in stored_objects if "/control-maps/" in path]
    assert len(control_pngs) == 2  # whitebox + semantic
    for control_png in control_pngs:
        # PNG IHDR: 8 字节签名 + 4 长度 + 4 "IHDR",宽高在偏移 16..24
        width, height = struct.unpack(">II", control_png[16:24])
        assert (width, height) == (1280, 853)


def test_render_pipeline_marks_scene_failed_when_quality_rejects_invalid_dimensions(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)

    class TinyRenderer:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            return AiRenderResult(
                image_url=f"openai://images/{request.scene_id}",
                width=64,
                height=64,
                provider_request_id=f"tiny-{request.scene_id}",
            )

    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=TinyRenderer(),
        quality_checker=BasicQualityChecker(min_width=512, min_height=512),
    )

    pipeline.run(job_id)

    job = db_session.get(db_models.RenderJob, job_id)
    scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).all()
    asset_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAsset))

    assert job is not None
    assert job.status == RenderJobStatus.FAILED.value
    assert asset_count == 0
    assert [scene.status for scene in scenes] == [
        RenderSceneStatus.FAILED.value,
        RenderSceneStatus.FAILED.value,
    ]
    assert all("asset_dimensions_invalid" in scene.failure_reason for scene in scenes)


def test_render_pipeline_marks_scene_failed_when_quality_rejects_missing_image_data(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user)

    class MissingImageRenderer:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            return AiRenderResult(
                image_url="",
                image_bytes=None,
                width=1024,
                height=768,
                provider_request_id=f"missing-{request.scene_id}",
            )

    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=MissingImageRenderer(),
        quality_checker=BasicQualityChecker(),
    )

    pipeline.run(job_id)

    job = db_session.get(db_models.RenderJob, job_id)
    scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).all()
    asset_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAsset))

    assert job is not None
    assert job.status == RenderJobStatus.FAILED.value
    assert asset_count == 0
    assert all("asset_missing" in scene.failure_reason for scene in scenes)


def test_celery_app_uses_redis_broker_and_declares_worker_queues() -> None:
    queue_names = {queue.name for queue in celery_app.conf.task_queues}

    assert celery_app.conf.broker_url == Settings().redis_url
    assert set(WORKER_QUEUE_NAMES) == {
        "default",
        "kujiale",
        "render",
        "ai",
        "quality",
    }
    assert set(WORKER_QUEUE_NAMES).issubset(queue_names)
    assert celery_app.conf.task_default_queue == "default"


def test_celery_app_declares_expiry_beat_schedule() -> None:
    schedule = celery_app.conf.beat_schedule

    assert "expire-stale-render-jobs" in schedule
    assert schedule["expire-stale-render-jobs"]["task"] == (
        "app.workers.tasks.expire_stale_render_jobs"
    )
    assert schedule["expire-stale-render-jobs"]["options"]["queue"] == "default"


def test_celery_app_declares_outbox_dispatch_beat_schedule() -> None:
    schedule = celery_app.conf.beat_schedule

    assert "dispatch-outbox-events" in schedule
    assert schedule["dispatch-outbox-events"]["task"] == (
        "app.workers.tasks.dispatch_outbox_events"
    )
    assert schedule["dispatch-outbox-events"]["options"]["queue"] == "default"


def test_expire_stale_render_jobs_task_expires_active_jobs(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = create_render_job(db_session, user)
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    job.updated_at = datetime.now(UTC) - timedelta(minutes=45)
    db_session.commit()
    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(
        worker_tasks,
        "get_settings",
        lambda: Settings(render_job_expire_after_minutes=30),
    )
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True

    try:
        expired_count = worker_tasks.expire_stale_render_jobs.delay().get()
    finally:
        celery_app.conf.task_always_eager = False
        celery_app.conf.task_eager_propagates = False

    assert expired_count == 1
    assert db_session.get(db_models.RenderJob, job_id).status == RenderJobStatus.EXPIRED.value


def test_expire_stale_render_jobs_survives_kujiale_misconfiguration(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # real 模式缺密钥:expire/reclaim 不触 adapter,懒构建使 beat 照常过期无进展 job
    job_id = create_render_job(db_session, user)
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    job.updated_at = datetime.now(UTC) - timedelta(minutes=45)
    db_session.commit()
    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(
        worker_tasks,
        "get_effective_config",
        lambda session, *args: Settings(
            kujiale_mode="real",
            kujiale_app_key=None,
            kujiale_app_secret=None,
            render_job_expire_after_minutes=30,
        ),
    )
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True

    try:
        expired_count = worker_tasks.expire_stale_render_jobs.delay().get()
    finally:
        celery_app.conf.task_always_eager = False
        celery_app.conf.task_eager_propagates = False

    assert expired_count == 1
    assert db_session.get(db_models.RenderJob, job_id).status == RenderJobStatus.EXPIRED.value


def test_process_render_job_task_runs_pipeline_in_eager_mode(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = create_render_job(db_session, user)
    # A9:job 经 service 创建带冻结配置,worker 装配走冻结路径——这里验证的是
    # 任务端到端跑通,清掉冻结走运行时回退路径(A9 前旧数据的口径)。
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    job.renderer_config_snapshot_json = None
    db_session.commit()
    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(worker_tasks, "get_settings", lambda: Settings())
    monkeypatch.setattr(
        worker_tasks,
        "build_tenant_default_renderer",
        lambda db_session, tenant_id: FakeAiRenderAdapter(),
    )
    monkeypatch.setattr(worker_tasks, "build_storage", lambda settings: RecordingStorage())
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


@pytest.mark.keep_guard
def test_worker_uses_render_job_tenant_default_ai_model(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_default_ai_model(db_session, tenant_id="tenant-alpha", model_id="model-alpha")
    seed_default_ai_model(db_session, tenant_id="tenant-beta", model_id="model-beta")
    job_id = create_render_job(db_session, user, tenant_id="tenant-alpha")
    # A9:冻结路径按 job 快照定位模型;本测验运行时回退路径按租户默认模型装配
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    job.renderer_config_snapshot_json = None
    db_session.commit()
    captured: dict[str, object] = {}

    class FakePipeline:
        def __init__(self, **kwargs) -> None:
            captured["renderer"] = kwargs["renderer"]

        def run(self, _job_id: str) -> None:
            return None

    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(worker_tasks, "get_settings", lambda: Settings())
    monkeypatch.setattr(worker_tasks, "get_effective_config", lambda session, *args: Settings())

    def fake_build_ai_renderer_from_model(entity):
        captured["model_id"] = entity.id
        return FakeAiRenderAdapter()

    monkeypatch.setattr(
        worker_tasks,
        "build_ai_renderer_from_model",
        fake_build_ai_renderer_from_model,
    )
    monkeypatch.setattr(worker_tasks, "build_storage", lambda settings: object())
    monkeypatch.setattr(worker_tasks, "build_quality_checker", lambda settings: object())
    monkeypatch.setattr(worker_tasks, "RenderPipeline", FakePipeline)
    monkeypatch.setattr(worker_tasks, "build_subscribe_message_client", lambda settings: None)
    monkeypatch.setattr(worker_tasks, "record_worker_job", lambda status: None)
    monkeypatch.setattr(worker_tasks, "log_event", lambda *args, **kwargs: None)

    worker_tasks._run_render_job_pipeline(job_id, Settings())

    assert captured["model_id"] == "model-alpha"
    assert isinstance(captured["renderer"], GuardedAiRenderAdapter)
    assert isinstance(captured["renderer"].delegate, FakeAiRenderAdapter)


def test_worker_does_not_fall_back_to_admin_config_ai_provider(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = create_render_job(db_session, user)
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    job.tenant_id = "tenant-no-model"
    db_session.add(
        db_models.AdminConfig(
            id="legacy-ai-provider-config",
            tenant_id="tenant-no-model",
            key="ai_providers",
            value_json={"ai_render_provider": "wanxiang"},
        )
    )
    db_session.commit()

    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(worker_tasks, "get_settings", lambda: Settings())
    monkeypatch.setattr(worker_tasks, "get_effective_config", lambda session, *args: Settings())
    monkeypatch.setattr(
        worker_tasks,
        "build_ai_renderer_from_model",
        lambda entity: (_ for _ in ()).throw(
            AssertionError("must not build renderer without default model")
        ),
    )
    monkeypatch.setattr(worker_tasks, "build_storage", lambda settings: object())
    monkeypatch.setattr(worker_tasks, "build_quality_checker", lambda settings: object())
    monkeypatch.setattr(worker_tasks, "build_subscribe_message_client", lambda settings: None)
    monkeypatch.setattr(worker_tasks, "record_worker_job", lambda status: None)
    monkeypatch.setattr(worker_tasks, "log_event", lambda *args, **kwargs: None)

    with pytest.raises(RendererConfigError, match="尚未配置默认 AI 模型"):
        worker_tasks.build_tenant_default_renderer(db_session, "tenant-no-model")

    # 端到端(第五轮审核 P1 起):默认模型缺失不再向外重抛(Celery 无自动重试,
    # 重抛 = job 悬停非终态),worker 直接收敛——场景 input_snapshot_invalid
    # (failure_origin=system)+ job FAILED 终态,且不构建任何 renderer。
    worker_tasks._run_render_job_pipeline(job_id, Settings())  # 不向外抛

    scenes = db_session.scalars(
        select(db_models.RenderScene).where(
            db_models.RenderScene.render_job_id == job_id
        )
    ).all()
    assert scenes
    for scene in scenes:
        assert scene.status == RenderSceneStatus.FAILED.value
        assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
        assert scene.failure_origin == "system"
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    assert job.status == RenderJobStatus.FAILED.value


@pytest.mark.parametrize("pipeline_fails", [False, True])
def test_run_render_job_pipeline_closes_renderer_on_success_and_failure(
    monkeypatch: pytest.MonkeyPatch,
    pipeline_fails: bool,
) -> None:
    close_calls = 0

    class ClosingRenderer:
        def close(self) -> None:
            nonlocal close_calls
            close_calls += 1

    class FakeSession:
        def get(self, _model, _job_id: str):
            # A9:worker 取 job 实体(冻结判断);None 快照 → 运行时回退路径
            return SimpleNamespace(
                tenant_id="tenant-1", renderer_config_snapshot_json=None
            )

        def close(self) -> None:
            pass

    class FakePipeline:
        def __init__(self, **kwargs) -> None:
            pass

        def run(self, job_id: str) -> None:
            if pipeline_fails:
                raise RuntimeError("pipeline failed")

    renderer = ClosingRenderer()
    monkeypatch.setattr(worker_tasks, "SessionLocal", FakeSession)
    monkeypatch.setattr(
        worker_tasks,
        "get_render_job_tenant_id",
        lambda db_session, job_id: "tenant-1",
    )
    monkeypatch.setattr(worker_tasks, "get_effective_config", lambda session, *args: Settings())
    monkeypatch.setattr(
        worker_tasks,
        "build_tenant_default_renderer",
        lambda db_session, tenant_id: renderer,
    )
    monkeypatch.setattr(
        worker_tasks,
        "build_model_snapshot",
        lambda db_session, tenant_id: None,
    )
    monkeypatch.setattr(worker_tasks, "build_storage", lambda settings: object())
    monkeypatch.setattr(worker_tasks, "build_quality_checker", lambda settings: object())
    monkeypatch.setattr(worker_tasks, "RenderPipeline", FakePipeline)
    monkeypatch.setattr(worker_tasks, "build_subscribe_message_client", lambda settings: None)
    monkeypatch.setattr(worker_tasks, "record_worker_job", lambda status: None)
    monkeypatch.setattr(worker_tasks, "log_event", lambda *args, **kwargs: None)

    if pipeline_fails:
        with pytest.raises(RuntimeError, match="pipeline failed"):
            worker_tasks._run_render_job_pipeline("job-1", Settings())
    else:
        worker_tasks._run_render_job_pipeline("job-1", Settings())

    assert close_calls == 1



def test_process_render_job_sends_subscribe_message_when_job_succeeds(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = create_render_job(db_session, user)
    # A9:冻结路径会按 job 快照从 DB 重建 renderer(真工厂),而本测验通知逻辑——
    # 清掉冻结走运行时回退,沿用 build_tenant_default_renderer 桩
    _clear_frozen_snapshot(db_session, job_id)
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
        "build_tenant_default_renderer",
        lambda db_session, tenant_id: FakeAiRenderAdapter(),
    )
    monkeypatch.setattr(worker_tasks, "build_storage", lambda settings: RecordingStorage())
    # 渲染完成通知的开关/模板由 DB 配置(单一来源)经 get_effective_config 解析, 不再来自 env Settings
    monkeypatch.setattr(
        worker_tasks,
        "get_effective_config",
        lambda db_session, *args, **kwargs: Settings(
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


def test_process_render_job_notifies_only_once_when_message_is_delivered_twice(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = create_render_job(db_session, user)
    _clear_frozen_snapshot(db_session, job_id)  # A9:回退路径,见上一条用例注释
    sent_messages: list[object] = []

    class RecordingSubscribeMessageClient:
        def send_render_done(self, message: object) -> None:
            sent_messages.append(message)

    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(
        worker_tasks,
        "build_subscribe_message_client",
        lambda _settings: RecordingSubscribeMessageClient(),
    )
    monkeypatch.setattr(
        worker_tasks,
        "build_tenant_default_renderer",
        lambda _db_session, _tenant_id: FakeAiRenderAdapter(),
    )
    monkeypatch.setattr(worker_tasks, "build_storage", lambda _settings: RecordingStorage())
    monkeypatch.setattr(
        worker_tasks,
        "get_effective_config",
        lambda *_args, **_kwargs: Settings(
            wechat_subscribe_message_enabled=True,
            wechat_subscribe_template_render_done="template-render-done",
        ),
    )
    monkeypatch.setattr(worker_tasks, "record_worker_job", lambda _status: None)
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True

    try:
        worker_tasks.process_render_job.delay(job_id)
        worker_tasks.process_render_job.delay(job_id)
    finally:
        celery_app.conf.task_always_eager = False
        celery_app.conf.task_eager_propagates = False

    assert len(sent_messages) == 1
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None and job.render_done_notified_at is not None


def test_process_render_job_skips_subscribe_message_when_disabled(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = create_render_job(db_session, user)
    _clear_frozen_snapshot(db_session, job_id)  # A9:回退路径,见上一条用例注释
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
        "build_tenant_default_renderer",
        lambda db_session, tenant_id: FakeAiRenderAdapter(),
    )
    monkeypatch.setattr(worker_tasks, "build_storage", lambda settings: RecordingStorage())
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


def test_run_render_job_pipeline_skips_when_lock_held(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = create_render_job(db_session, user)
    monkeypatch.setattr(redis_lock, "acquire", lambda job_id, token, ttl: False)
    build_called = {"value": False}

    def fake_build(db_session, tenant_id):
        build_called["value"] = True
        return FakeAiRenderAdapter()

    monkeypatch.setattr(worker_tasks, "build_tenant_default_renderer", fake_build)
    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)

    worker_tasks._run_render_job_pipeline(job_id, Settings())

    # 锁被占用 → 直接退出,不构建 renderer、不渲染
    assert build_called["value"] is False
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    assert job.status == RenderJobStatus.QUEUED.value


def test_render_pipeline_fences_out_reclaimed_scene(tmp_path) -> None:
    # worker 崩溃恢复的对偶场景:场景租约在 AI 调用期间被 watchdog 回收(claim_token 变更),
    # 旧执行者返回时必须被 fencing 拦下——不得写资产。
    engine = create_engine(f"sqlite:///{tmp_path / 'fence.db'}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    setup_session = session_factory()
    try:
        user = db_models.User(id="user-fence-001", openid="wechat-openid-fence-001")
        setup_session.add(user)
        setup_session.commit()
        seed_default_ai_model(setup_session, tenant_id="tenant-worker-default")
        job_id = create_render_job(setup_session, user, room_types=("living_room",))
    finally:
        setup_session.close()

    class ReclaimingRenderer:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            # 模拟 watchdog 在调用期间夺走租约
            hijack_session = session_factory()
            try:
                hijack_session.execute(
                    update(db_models.RenderScene)
                    .where(db_models.RenderScene.id == request.scene_id)
                    .values(claim_token="reclaimed-by-watchdog")
                )
                hijack_session.commit()
            finally:
                hijack_session.close()
            return AiRenderResult(
                image_url="x://1", image_bytes=b"x", mime_type="image/png",
                width=8, height=8, provider_request_id="r",
            )

    pipeline_session = session_factory()
    try:
        RenderPipeline(db_session=pipeline_session, renderer=ReclaimingRenderer()).run(job_id)
    finally:
        pipeline_session.close()
        engine.dispose()

    check_session = session_factory()
    try:
        asset_count = check_session.scalar(
            select(func.count()).select_from(db_models.RenderAsset)
        )
        scene = check_session.scalars(
            select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
        ).first()
    finally:
        check_session.close()

    assert asset_count == 0  # fencing 阻止了旧执行者写资产
    assert scene is not None
    assert scene.claim_token == "reclaimed-by-watchdog"  # 旧执行者未清租约字段


def test_scene_claim_and_finalize_refresh_job_heartbeat(
    db_session: Session,
    user: db_models.User,
) -> None:
    job_id = create_render_job(db_session, user, room_types=("living_room",))
    job = db_session.get(db_models.RenderJob, job_id)
    scene = db_session.scalar(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    )
    assert job is not None and scene is not None
    job.status = RenderJobStatus.RENDERING.value
    db_session.commit()

    pipeline = RenderPipeline(db_session=db_session, renderer=FakeAiRenderAdapter())
    token = "token-heartbeat"
    # sqlite 的 DateTime(timezone=True) 回读为 naive,故用 naive 陈旧值比较(生产 Postgres 为 aware)
    stale = datetime(2020, 1, 1)  # noqa: DTZ001

    # 抢占心跳:updated_at 从陈旧值被刷新到当前
    job.updated_at = stale
    db_session.commit()
    assert pipeline._claim_scene(scene, token) is True
    db_session.refresh(job)
    assert job.updated_at > stale

    # 收尾心跳:再次从陈旧值刷新
    job.updated_at = stale
    db_session.commit()
    result = AiRenderResult(
        image_url="x://1", image_bytes=b"x", mime_type="image/png",
        width=8, height=8, provider_request_id="r",
    )
    attempt = pipeline._start_attempt(scene.id, 1, "prompt", "", None)
    pipeline._finalize_scene_succeeded(
        scene,
        token,
        "http://assets.test/img.png",
        result,
        generation_attempt=attempt,
        generation_result=result,
        generation_base_asset_id=None,
        refine_attempt=None,
    )
    db_session.refresh(job)
    assert job.updated_at > stale
    assert db_session.get(db_models.RenderScene, scene.id).status == (
        RenderSceneStatus.SUCCEEDED.value
    )


def test_render_pipeline_short_circuits_when_job_expired_mid_render(tmp_path) -> None:
    # job 在渲染期间被 expire beat(另一 session)置 EXPIRED:_summarize_job 必须短路,
    # 保留场景结果、不做 EXPIRED->SUCCEEDED 非法转移、不覆写"已过期"文案。
    engine = create_engine(f"sqlite:///{tmp_path / 'expire.db'}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    setup_session = session_factory()
    try:
        user = db_models.User(id="user-expire-001", openid="wechat-openid-expire-001")
        setup_session.add(user)
        setup_session.commit()
        seed_default_ai_model(setup_session, tenant_id="tenant-worker-default")
        job_id = create_render_job(setup_session, user, room_types=("living_room",))
    finally:
        setup_session.close()

    expired_summary = "任务超过 30 分钟无进展，已过期"

    class ExpiringRenderer:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            beat_session = session_factory()
            try:
                beat_session.execute(
                    update(db_models.RenderJob)
                    .where(db_models.RenderJob.id == job_id)
                    .values(
                        status=RenderJobStatus.EXPIRED.value,
                        failure_summary=expired_summary,
                    )
                )
                beat_session.commit()
            finally:
                beat_session.close()
            return AiRenderResult(
                image_url="x://1", image_bytes=b"x", mime_type="image/png",
                width=8, height=8, provider_request_id="r",
            )

    pipeline_session = session_factory()
    try:
        # 不得抛 InvalidRenderJobStatusTransitionError
        RenderPipeline(db_session=pipeline_session, renderer=ExpiringRenderer()).run(job_id)
    finally:
        pipeline_session.close()
        engine.dispose()

    check_session = session_factory()
    try:
        job = check_session.get(db_models.RenderJob, job_id)
        scene = check_session.scalars(
            select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
        ).first()
        asset_count = check_session.scalar(
            select(func.count()).select_from(db_models.RenderAsset)
        )
    finally:
        check_session.close()

    assert job is not None
    assert job.status == RenderJobStatus.EXPIRED.value       # 短路:未被覆写为 SUCCEEDED
    assert job.failure_summary == expired_summary             # "已过期"文案保留
    assert scene is not None
    assert scene.status == RenderSceneStatus.SUCCEEDED.value  # 场景结果保留(fencing 放行)
    assert asset_count == 1


def test_render_pipeline_conditions_each_scene_on_its_own_room(
    db_session: Session,
    user: db_models.User,
) -> None:
    from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel

    job_id = create_render_job(db_session, user, room_types=("X",))
    for scene in db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).all():
        db_session.delete(scene)
    db_session.flush()
    db_session.add(db_models.RenderScene(
        id=str(uuid4()), render_job_id=job_id, room_type="客厅",
        structure_room_id="A", status=RenderSceneStatus.PENDING.value,
    ))
    db_session.add(db_models.RenderScene(
        id=str(uuid4()), render_job_id=job_id, room_type="主卧",
        structure_room_id="B", status=RenderSceneStatus.PENDING.value,
    ))
    db_session.commit()

    captured: list[AiRenderRequest] = []

    class CapturingRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            captured.append(request)
            return AiRenderResult(
                image_url="x://1", image_bytes=b"x", mime_type="image/png",
                width=8, height=8, provider_request_id="r",
            )

    two = SpatialModel(
        rooms=[
            RoomGeometry(
                id="A", name="客厅", room_type="x", area=4.0,
                polygon=[Point2D(0, 0), Point2D(2000, 0), Point2D(2000, 2000), Point2D(0, 2000)],
            ),
            RoomGeometry(
                id="B", name="主卧", room_type="y", area=24.0,
                polygon=[Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 4000), Point2D(0, 4000)],
            ),
        ],
        walls=[], openings=[], structural_elements=[],
    )
    pipeline = RenderPipeline(db_session=db_session, renderer=CapturingRenderer())
    pipeline._prepare_spatial_model = lambda job: two  # type: ignore[method-assign]
    pipeline.run(job_id)

    by_room = {r.room_type: r for r in captured}
    assert "2.0m×2.0m" in by_room["客厅"].prompt   # scene A → room A footprint
    assert "6.0m×4.0m" in by_room["主卧"].prompt   # scene B → room B footprint


def _preflight_pass(renderer_class):
    """A8:pipeline 接 preflight——测试 renderer 需声明放行双图 bundle 的协议,
    否则被 capability_* 干净拦截(见 test_pipeline_frozen_input.py 专项)。"""
    return type(
        f"PreflightPass{renderer_class.__name__}",
        (renderer_class,),
        {"protocol": "ali_multimodal"},
    )


class _CountingRenderer:


    protocol = "ali_multimodal"

    def __init__(self) -> None:
        self.calls = 0

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        self.calls += 1
        return AiRenderResult(
            image_url="x://1", image_bytes=b"x", mime_type="image/png",
            width=8, height=8, provider_request_id="r",
        )


def _direct_job_and_scene(
    db_session: Session,
    *,
    room_type: str = "客厅",
    structure_room_id: str | None = None,
) -> tuple[str, str]:
    style = db_models.StyleTemplate(
        id="st-direct", code="modern_minimal", name="现代简约",
        description="d", enabled=True, prompt_config={},
    )
    job = db_models.RenderJob(
        id="job-direct", tenant_id="tenant-worker-default", user_id="user-direct",
        style_template_id="st-direct", status=RenderJobStatus.QUEUED.value,
    )
    scene = db_models.RenderScene(
        id="scene-direct", render_job_id="job-direct", room_type=room_type,
        structure_room_id=structure_room_id, status=RenderSceneStatus.PENDING.value,
    )
    db_session.add_all(
        [db_models.User(id="user-direct", openid="openid-direct"), style, job, scene]
    )
    db_session.commit()
    return job.id, scene.id


def test_structure_empty_fails_scene_without_calling_renderer(db_session: Session) -> None:
    job_id, scene_id = _direct_job_and_scene(db_session)
    renderer = _CountingRenderer()
    pipeline = RenderPipeline(db_session=db_session, renderer=renderer)
    pipeline._prepare_spatial_model = lambda job: None  # type: ignore[method-assign]
    pipeline.run(job_id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    attempt_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAttempt))
    assert scene is not None
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_reason.startswith("structure_empty")
    # A8:旧码 structure_empty 分组落库(§11.1)
    assert scene.failure_code == "input_structure_empty"
    assert renderer.calls == 0          # 无外部调用
    assert attempt_count == 0           # 无 attempt 留痕(无 HTTP 调用)
    assert db_session.get(db_models.RenderJob, job_id).status == RenderJobStatus.FAILED.value


def test_structure_room_missing_fails_scene(db_session: Session) -> None:
    from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel

    job_id, scene_id = _direct_job_and_scene(
        db_session, room_type="书房", structure_room_id="Z"
    )
    square = [Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 4000), Point2D(0, 4000)]
    two_rooms = SpatialModel(
        rooms=[
            RoomGeometry(id="A", name="客厅", room_type="living_room", area=16, polygon=square),
            RoomGeometry(id="B", name="主卧", room_type="bedroom", area=16, polygon=square),
        ],
        walls=[], openings=[], structural_elements=[],
    )
    renderer = _CountingRenderer()
    pipeline = RenderPipeline(db_session=db_session, renderer=renderer)
    pipeline._prepare_spatial_model = lambda job: two_rooms  # type: ignore[method-assign]
    pipeline.run(job_id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_reason.startswith("structure_room_missing")
    assert renderer.calls == 0


def test_structure_room_invalid_fails_scene(db_session: Session) -> None:
    from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel

    job_id, scene_id = _direct_job_and_scene(db_session)
    tiny = [Point2D(0, 0), Point2D(100, 0), Point2D(100, 100), Point2D(0, 100)]
    degenerate = SpatialModel(
        rooms=[RoomGeometry(id="A", name="客厅", room_type="living_room", area=None, polygon=tiny)],
        walls=[], openings=[], structural_elements=[],
    )
    renderer = _CountingRenderer()
    pipeline = RenderPipeline(db_session=db_session, renderer=renderer)
    pipeline._prepare_spatial_model = lambda job: degenerate  # type: ignore[method-assign]
    pipeline.run(job_id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_reason.startswith("structure_room_invalid")
    assert renderer.calls == 0


def _square_room_model():
    from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel

    square = [Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 4000), Point2D(0, 4000)]
    room = RoomGeometry(id="A", name="客厅", room_type="living_room", area=16.0, polygon=square)
    return SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[]), Point2D


def test_pipeline_uses_semantic_renderer_when_configured(db_session: Session) -> None:
    from app.domains.rendering.semantic_map import render_room_semantic

    job_id, _ = _direct_job_and_scene(db_session, room_type="客厅", structure_room_id="A")
    model, _ = _square_room_model()
    captured: dict[str, bytes] = {}

    class CapturingStorage:
        def put_bytes(
            self,
            path: str,
            content_type: str,
            data: bytes,
            *,
            public_read: bool = False,
        ):
            if "control-maps" in path:
                captured["control"] = data
            return StorageObject(
                path=path, url="x", content_type=content_type, size_bytes=len(data)
            )

        def signed_url(self, path: str, expires_seconds: int) -> str:
            # #2:多图协议经 control_maps 发图 → 签名必须可用,否则场景显式失败
            return f"https://assets.test/{path}"

    pipeline = RenderPipeline(
        db_session=db_session, renderer=FakeAiRenderAdapter(), storage=CapturingStorage(),
        control_image_size=(128, 128), control_map_style="semantic",
    )
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run(job_id)

    expected = render_room_semantic(model, "客厅", 128, 128, room_id="A")
    assert captured["control"] == expected  # 语义分支确实调了 render_room_semantic


def test_pipeline_semantic_injects_palette_legend_into_prompt(db_session: Session) -> None:
    model, _ = _square_room_model()
    job_id, _ = _direct_job_and_scene(db_session, room_type="客厅", structure_room_id="A")
    captured: list[AiRenderRequest] = []

    class CapturingRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            captured.append(request)
            return AiRenderResult(
                image_url="x://1", image_bytes=b"x", mime_type="image/png",
                width=8, height=8, provider_request_id="r",
            )

    pipeline = RenderPipeline(
        db_session=db_session, renderer=CapturingRenderer(),
        control_image_size=(128, 128), control_map_style="semantic",
    )
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run(job_id)

    assert "语义分区图" in captured[0].prompt  # semantic 控制图 → prompt 带色板图例


def test_pipeline_prompt_only_describes_visible_openings(db_session: Session) -> None:
    from app.domains.rendering.control_maps import OpeningGeometry, RoomGeometry, SpatialModel

    job_id, _ = _direct_job_and_scene(db_session, room_type="客厅", structure_room_id="A")
    _, Point2D = _square_room_model()
    square = [Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 4000), Point2D(0, 4000)]
    # 相机落左下角:门在左墙(近,不可见)、窗在顶墙(远,可见)
    door = OpeningGeometry(
        id="d", kind="door", points=[Point2D(0, 1000), Point2D(0, 2200)], host_ids=[]
    )
    window = OpeningGeometry(
        id="w", kind="window", points=[Point2D(1000, 4000), Point2D(2200, 4000)], host_ids=[]
    )
    room = RoomGeometry(
        id="A", name="客厅", room_type="living_room", area=16.0, polygon=square
    )
    model = SpatialModel(
        rooms=[room], walls=[], openings=[door, window], structural_elements=[]
    )
    captured: list[AiRenderRequest] = []

    class CapturingRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            captured.append(request)
            return AiRenderResult(
                image_url="x://1", image_bytes=b"x", mime_type="image/png",
                width=8, height=8, provider_request_id="r",
            )

    pipeline = RenderPipeline(db_session=db_session, renderer=CapturingRenderer())
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run(job_id)

    prompt = captured[0].prompt
    assert "1处窗" in prompt      # 可见的顶墙窗计入
    assert "处门" not in prompt   # 不可见的左墙门被过滤,图文一致


def test_pipeline_render_mode_edit_reaches_prompt(db_session: Session) -> None:
    model, _ = _square_room_model()
    job_id, _ = _direct_job_and_scene(db_session, room_type="客厅", structure_room_id="A")
    captured: list[AiRenderRequest] = []

    class CapturingRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            captured.append(request)
            return AiRenderResult(
                image_url="x://1", image_bytes=b"x", mime_type="image/png",
                width=8, height=8, provider_request_id="r",
            )

    pipeline = RenderPipeline(
        db_session=db_session, renderer=CapturingRenderer(), render_mode="edit"
    )
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run(job_id)

    assert "重绘" in captured[0].prompt  # edit 模式指令式口吻传导至 prompt


def test_pipeline_records_renderer_seed_in_attempt(db_session: Session) -> None:
    model, _ = _square_room_model()
    job_id, _ = _direct_job_and_scene(db_session, room_type="客厅", structure_room_id="A")

    class SeedRenderer:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            return AiRenderResult(
                image_url="x://1", image_bytes=b"x", mime_type="image/png",
                width=8, height=8, provider_request_id="r", seed=777,
            )

    pipeline = RenderPipeline(
        db_session=db_session, renderer=SeedRenderer(),
        model_snapshot={"protocol": "p", "model": "m"},
    )
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run(job_id)

    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None
    assert attempt.seed == 777  # 适配器回显的 seed 落库(OPT1-13 遗留闭合)


def test_pipeline_heartbeats_and_keeps_provider_id_when_poll_fails(
    db_session: Session,
) -> None:
    model, _ = _square_room_model()
    job_id, scene_id = _direct_job_and_scene(
        db_session, room_type="客厅", structure_room_id="A"
    )
    heartbeats: list[tuple[str, str]] = []

    class ReceiptThenFailureRenderer:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            assert request.on_provider_request_id is not None
            request.on_provider_request_id("provider-task-before-poll")
            raise AiRenderError("provider poll timeout")

    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=ReceiptThenFailureRenderer(),
        on_scene_heartbeat=lambda current_scene_id, claim_token: (
            heartbeats.append((current_scene_id, claim_token)) or True
        ),
    )
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run(job_id)

    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None
    assert attempt.status == "FAILED"
    assert attempt.provider_request_id == "provider-task-before-poll"
    assert len(heartbeats) >= 2  # 调用前 + 调用退出时各一次
    assert {item[0] for item in heartbeats} == {scene_id}
    assert len({item[1] for item in heartbeats}) == 1


def test_pipeline_resumes_interrupted_provider_task_without_resubmit(
    db_session: Session,
) -> None:
    model, _ = _square_room_model()
    job_id, scene_id = _direct_job_and_scene(
        db_session, room_type="客厅", structure_room_id="A"
    )
    db_session.add(
        db_models.RenderAttempt(
            id="attempt-interrupted-provider",
            render_scene_id=scene_id,
            attempt_type="generation",
            attempt_no=1,
            status="INTERRUPTED",
            provider_request_id="provider-existing-task",
            started_at=datetime.now(UTC) - timedelta(minutes=5),
            finished_at=datetime.now(UTC) - timedelta(minutes=1),
        )
    )
    db_session.commit()
    resumed: list[str] = []

    class ResumeOnlyRenderer:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            raise AssertionError("interrupted provider task must not be resubmitted")

        def resume_scene(self, provider_request_id: str) -> AiRenderResult:
            resumed.append(provider_request_id)
            return AiRenderResult(
                image_url="x://resumed",
                image_bytes=b"resumed",
                mime_type="image/png",
                width=8,
                height=8,
                provider_request_id=provider_request_id,
            )

    pipeline = RenderPipeline(db_session=db_session, renderer=ResumeOnlyRenderer())
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run(job_id)

    attempts = db_session.scalars(
        select(db_models.RenderAttempt).order_by(db_models.RenderAttempt.attempt_no)
    ).all()
    assert resumed == ["provider-existing-task"]
    assert [attempt.status for attempt in attempts] == ["INTERRUPTED", "SUCCEEDED"]
    assert attempts[1].provider_request_id == "provider-existing-task"


def test_pipeline_persists_provider_guard_failure_usage(db_session: Session) -> None:
    model, _ = _square_room_model()
    job_id, _ = _direct_job_and_scene(
        db_session, room_type="客厅", structure_room_id="A"
    )

    class CapacityLimitedRenderer:

        protocol = "ali_multimodal"
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            raise AiRenderCapacityError("tenant:model")

    pipeline = RenderPipeline(db_session=db_session, renderer=CapacityLimitedRenderer())
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run(job_id)

    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None
    assert attempt.status == "FAILED"
    assert attempt.error_code == "AiRenderCapacityError"
    assert attempt.usage_json is not None
    assert attempt.usage_json["provider_guard"]["capacity_timeout"] is True


def test_worker_heartbeat_renews_scene_job_and_redis_lock(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id, scene_id = _direct_job_and_scene(db_session)
    old = datetime.now(UTC) - timedelta(minutes=10)
    claim_token = "claim-heartbeat"
    db_session.execute(
        update(db_models.RenderJob)
        .where(db_models.RenderJob.id == job_id)
        .values(status=RenderJobStatus.RENDERING.value, updated_at=old)
    )
    db_session.execute(
        update(db_models.RenderScene)
        .where(db_models.RenderScene.id == scene_id)
        .values(
            status=RenderSceneStatus.RENDERING.value,
            claim_token=claim_token,
            heartbeat_at=old,
            lease_expires_at=old,
        )
    )
    db_session.commit()
    redis_calls: list[tuple[str, str, int]] = []
    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(
        redis_lock,
        "renew",
        lambda current_job_id, lock_token, ttl: (
            redis_calls.append((current_job_id, lock_token, ttl)) or True
        ),
    )

    renewed = worker_tasks.renew_render_scene_execution(
        job_id=job_id,
        scene_id=scene_id,
        claim_token=claim_token,
        lock_token="lock-heartbeat",
        lease_seconds=420,
        active_session=db_session,
    )

    scene = db_session.get(db_models.RenderScene, scene_id)
    job = db_session.get(db_models.RenderJob, job_id)
    assert renewed is True
    assert scene is not None and scene.heartbeat_at is not None
    assert scene.lease_expires_at is not None
    heartbeat_at = scene.heartbeat_at.replace(tzinfo=scene.heartbeat_at.tzinfo or UTC)
    lease_expires_at = scene.lease_expires_at.replace(
        tzinfo=scene.lease_expires_at.tzinfo or UTC
    )
    assert heartbeat_at > old
    assert lease_expires_at > heartbeat_at
    assert job is not None and job.updated_at is not None
    job_updated_at = job.updated_at.replace(tzinfo=job.updated_at.tzinfo or UTC)
    assert job_updated_at > old
    assert redis_calls == [(job_id, "lock-heartbeat", 420)]


def test_load_layout_overrides_applies_and_falls_back(db_session: Session) -> None:
    """LI-4:渲染读取用户布局覆盖→fixed_items;结构快照内容变更致失效则回退(不静默套用)。"""
    from app.domains.rendering.furniture_layout import layout_structure_hash
    from app.domains.rendering.structure_validation import structure_snapshot_source

    snapshot = db_models.StructureSnapshot(
        id="snap-li4", floor_plan_snapshot_id="fp-li4",
        rooms=[{"id": "A"}], walls=[], openings=[], element_mesh_summary=[],
    )
    job = db_models.RenderJob(
        id="job-li4", tenant_id="tenant-li4", user_id="user-li4",
        structure_snapshot_id="snap-li4", style_template_id="st-li4",
        status=RenderJobStatus.QUEUED.value,
    )
    db_session.add_all([
        db_models.FloorPlanSnapshot(
            id="fp-li4", source_plan_id="p", city="c", community_name="cc",
            name="n", area_square_meters=50, room_summary="s",
        ),
        db_models.User(id="user-li4", openid="openid-li4"),
        db_models.StyleTemplate(
            id="st-li4", code="m", name="现代简约", description="d", prompt_config={}
        ),
        snapshot, job,
    ])
    db_session.commit()

    struct_hash = layout_structure_hash(structure_snapshot_source(snapshot))
    item = {
        "slot_id": "A:primary:0", "name": "沙发", "role": "primary",
        "x_mm": 2000.0, "y_mm": 2000.0, "width_mm": 2200, "depth_mm": 900,
        "height_mm": 800, "orientation_deg": 90.0,
    }
    db_session.add(db_models.FurnitureLayoutOverride(
        id="ov-li4", tenant_id="tenant-li4", user_id="user-li4",
        structure_snapshot_id="snap-li4", structure_hash=struct_hash,
        layout_revision=1, overrides={"A": [item]},
    ))
    db_session.commit()

    pipeline = RenderPipeline(db_session=db_session, renderer=FakeAiRenderAdapter())
    fixed = pipeline._load_layout_overrides(job)
    assert "A" in fixed and fixed["A"][0].slot_id == "A:primary:0"  # 覆盖被消费

    snapshot.rooms = [{"id": "A", "changed": True}]  # 结构变更 → hash 不匹配
    db_session.commit()
    assert pipeline._load_layout_overrides(job) == {}  # 失效回退,不静默套用


def test_load_layout_overrides_absent_returns_empty(db_session: Session) -> None:
    job_id, _ = _direct_job_and_scene(db_session, structure_room_id="A")
    job = db_session.get(db_models.RenderJob, job_id)
    pipeline = RenderPipeline(db_session=db_session, renderer=FakeAiRenderAdapter())
    assert pipeline._load_layout_overrides(job) == {}  # 无快照/无覆盖 → 纯求解器兜底


class _OkRenderer:


    protocol = "ali_multimodal"

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        return AiRenderResult(
            image_url="x://1", image_bytes=b"x", mime_type="image/png",
            width=8, height=8, provider_request_id="r", seed=1,
        )


def _capture_solid(monkeypatch: pytest.MonkeyPatch) -> dict:
    from app.domains.rendering import control_bundle as bundle_mod
    from app.domains.rendering.control_maps import RasterCanvas

    captured: dict = {}

    def fake_solid(model, room_type, *, width, height, ceiling_height=2.8, room_id,
                   furniture_layout=None, furniture_style="none", camera_xy=None):
        captured["style"] = furniture_style
        captured["has_layout"] = furniture_layout is not None
        captured["layout"] = furniture_layout
        captured["camera_xy"] = camera_xy
        return RasterCanvas(width, height, (255, 255, 255)).to_png()

    # A8:pipeline 经 build_control_bundle 调 solid;spy 打在 bundle 模块引用上
    monkeypatch.setattr(bundle_mod, "render_room_solid", fake_solid)
    return captured


def test_furniture_control_style_feeds_blocks_into_solid_map(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # LI-4 产线化:开关 wireframe → 求解布局(家具体块)喂进 solid 控制图
    model, _ = _square_room_model()
    job_id, _ = _direct_job_and_scene(db_session, room_type="客厅", structure_room_id="A")
    captured = _capture_solid(monkeypatch)

    pipeline = RenderPipeline(
        db_session=db_session, renderer=_OkRenderer(),
        control_map_style="solid", furniture_control_style="wireframe",
    )
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run(job_id)

    assert captured["style"] == "wireframe" and captured["has_layout"] is True


def test_furniture_none_keeps_solid_map_furniture_free(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 默认 none:不喂布局,OPT4-2 定稿配方不变
    model, _ = _square_room_model()
    job_id, _ = _direct_job_and_scene(db_session, room_type="客厅", structure_room_id="A")
    captured = _capture_solid(monkeypatch)

    pipeline = RenderPipeline(
        db_session=db_session, renderer=_OkRenderer(), control_map_style="solid",
    )
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run(job_id)

    assert captured["style"] == "none" and captured["has_layout"] is False


def test_user_override_flows_end_to_end_into_control_map(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LI-4 端到端(回退路径):用户布局覆盖 → pipeline.run → 家具体块进 solid 控制图。

    覆盖消费/家具进控制图/双模型各有单测,本测验三者在完整 run 里串通——用户覆盖真的
    从 _load_layout_overrides 流经 solve_room_layout 到 render_room_solid(集成点)。
    A8 起该路径仅服务无 SceneSpecSnapshot 的旧数据/直构 job;新建任务冻结布局
    (含用户覆盖)进 SceneSpec,pipeline 直接消费冻结值、不重解——冻结路径的对偶
    钉住在 tests/domains/rendering/test_pipeline_frozen_input.py。
    """
    from app.domains.rendering.furniture_layout import layout_structure_hash
    from app.domains.rendering.structure_validation import structure_snapshot_source

    snapshot = db_models.StructureSnapshot(
        id="snap-e2e", floor_plan_snapshot_id="fp-e2e",
        rooms=[{"id": "A"}], walls=[], openings=[], element_mesh_summary=[],
    )
    db_session.add_all([
        db_models.FloorPlanSnapshot(
            id="fp-e2e", source_plan_id="p", city="c", community_name="cc",
            name="n", area_square_meters=50, room_summary="s",
        ),
        db_models.User(id="user-e2e", openid="openid-e2e"),
        db_models.StyleTemplate(
            id="st-e2e", code="m", name="现代简约", description="d", prompt_config={}
        ),
        snapshot,
        db_models.RenderJob(
            id="job-e2e", tenant_id="tenant-e2e", user_id="user-e2e",
            structure_snapshot_id="snap-e2e", style_template_id="st-e2e",
            status=RenderJobStatus.QUEUED.value,
        ),
        db_models.RenderScene(
            id="scene-e2e", render_job_id="job-e2e", room_type="客厅",
            structure_room_id="A", status=RenderSceneStatus.PENDING.value,
        ),
    ])
    db_session.commit()

    struct_hash = layout_structure_hash(structure_snapshot_source(snapshot))
    db_session.add(db_models.FurnitureLayoutOverride(
        id="ov-e2e", tenant_id="tenant-e2e", user_id="user-e2e",
        structure_snapshot_id="snap-e2e", structure_hash=struct_hash, layout_revision=1,
        overrides={"A": [{
            "slot_id": "A:primary:0", "name": "沙发", "role": "primary",
            "x_mm": 2000.0, "y_mm": 2000.0, "width_mm": 2200, "depth_mm": 900,
            "height_mm": 800, "orientation_deg": 90.0,
        }]},
    ))
    db_session.commit()

    model, _ = _square_room_model()  # room id "A",匹配覆盖 slot + scene
    captured = _capture_solid(monkeypatch)
    refiner = _FixedRenderer("B")
    pipeline = RenderPipeline(
        db_session=db_session, renderer=_FixedRenderer("A"), storage=_MemStorage(),
        control_map_style="solid", furniture_control_style="wireframe",
        refiner=refiner, refiner_snapshot={"protocol": "ali_multimodal", "model": "wan2.7"},
    )
    pipeline._prepare_spatial_model = lambda job: model  # type: ignore[method-assign]
    pipeline.run("job-e2e")

    # ① 用户覆盖流到控制图:家具体块在用户钉住位置(非求解器默认摆位)
    layout = captured["layout"]
    assert layout is not None
    sofa = next(item for item in layout.items if item.slot_id == "A:primary:0")
    assert (sofa.x_mm, sofa.y_mm) == (2000.0, 2000.0)
    # ② 双模型走通:B 精修收到 A 底图 bytes
    assert refiner.seen and refiner.seen[0].control_image_bytes == b"A-image"
    # ③ 场景 + 整 job 成功交付
    assert db_session.get(db_models.RenderScene, "scene-e2e").status == (
        RenderSceneStatus.SUCCEEDED.value
    )
    assert db_session.get(db_models.RenderJob, "job-e2e").status == (
        RenderJobStatus.SUCCEEDED.value
    )
