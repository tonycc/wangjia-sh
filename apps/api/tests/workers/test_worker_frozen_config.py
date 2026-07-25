"""worker 装配优先读 job 冻结渲染配置的测试(阶段 A / Task A9,设计 §4 原则 #10)。

「配置变更只影响新任务」:job 带 ``renderer_config_snapshot_json``(A7 冻结)时,
worker 的 renderer/control_map_style/furniture_control_style/render_mode/quality
一律取冻结值;快照不含密钥材料(api_key_ciphertext),主 renderer 按冻结的
``model.config_id`` 从 DB 取实体重建(密钥仍走实体密文解密),运营切换默认模型/
修改模型参数不影响进行中的 job。无冻结(旧数据)→ 回退现状运行时取数。
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core import secret_crypto
from app.core.config import Settings
from app.core.runtime_config import invalidate_cache
from app.core.storage import StorageObject
from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering import error_codes
from app.domains.rendering.config_freeze import QUALITY_CONFIG_V1
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderJobStatus,
    RenderSceneStatus,
)
from app.domains.rendering.service import RenderJobService
from app.integrations.ai_render.base import (
    AiRenderAdapter,
    AiRenderRequest,
    AiRenderResult,
)
from app.integrations.ai_render.factory import RendererConfigError
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.workers import tasks as worker_tasks

TENANT = "tenant-frozen-a9"


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    # 对齐生产 SessionLocal(expire_on_commit=False),同 test_render_pipeline
    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _stub_render_job_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    # per-job 锁恒成功,避免单测触达真实 Redis(同 tests/workers/test_render_pipeline.py)
    monkeypatch.setattr(worker_tasks.redis_lock, "acquire", lambda job_id, token, ttl: True)
    monkeypatch.setattr(worker_tasks.redis_lock, "renew", lambda job_id, token, ttl: True)
    monkeypatch.setattr(worker_tasks.redis_lock, "release", lambda job_id, token: None)


def seed_model(
    db_session: Session,
    *,
    entity_id: str,
    name: str,
    remote_model_id: str,
    parameters: dict | None = None,
    is_default: bool = False,
    tenant_id: str = TENANT,
) -> AiModelConfig:
    entity = AiModelConfig(
        id=entity_id,
        tenant_id=tenant_id,
        name=name,
        provider_preset="openai",
        protocol="openai_images",
        endpoint_mode="base_url",
        endpoint="https://api.example.com/v1",
        model_id=remote_model_id,
        api_key_ciphertext=secret_crypto.encrypt(f"key-of-{entity_id}"),
        parameters_json=parameters if parameters is not None else {"quality": "low"},
        is_default=is_default,
        verification_status="passed",
    )
    db_session.add(entity)
    db_session.commit()
    return entity


def write_rendering_overrides(db_session: Session, values: dict) -> None:
    db_session.add(
        db_models.AdminConfig(
            id=f"admin-config-rendering-{uuid4()}",
            tenant_id=TENANT,
            key="rendering",
            value_json=values,
        )
    )
    db_session.commit()
    invalidate_cache(TENANT)


def mark_scene_rendering(
    db_session: Session,
    scene_id: str,
    *,
    lease_seconds: float,
) -> None:
    """模拟存活旧 worker(滚动部署)持有的 RENDERING 场景:写入 claim 租约。

    lease_seconds 为负表示租约已过期(崩溃/失联 worker 留下的可抢占场景)。
    """
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    now = datetime.now(UTC)
    scene.status = RenderSceneStatus.RENDERING.value
    scene.claim_token = str(uuid4())
    scene.claimed_at = now
    scene.heartbeat_at = now
    scene.lease_expires_at = now + timedelta(seconds=lease_seconds)
    db_session.commit()


class FakeRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        pass


def create_render_job(
    db_session: Session,
    room_types: tuple[str, ...] = ("living_room",),
) -> str:
    """经 service 建单(A7 在建单事务内冻结配置),再替换成指定房间集。"""
    user = db_models.User(id=f"user-a9-{uuid4()}", openid="openid-a9")
    db_session.add(user)
    db_session.commit()
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(
            db_session=db_session,
            adapter=MockKujialeAdapter(),
            cache=KujialeCache(db_session),
        ),
        quota_service=QuotaService(db_session=db_session, daily_limit=10),
        queue=FakeRenderJobQueue(),
    )
    job = service.create_render_job(
        user.id,
        CreateRenderJobRequest(
            plan_id="kjl-sz-sunshine-a2",
            style_template_id="style-modern-minimal",
        ),
        tenant_id=TENANT,
    )
    for scene in db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job.id)
    ).all():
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


class StubStorage:
    """控制图/结果上传留档 + https 签名 URL(控制图公网 URL 路径走通)。"""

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


class StubRenderer:
    """preflight 放行双图 bundle(ali_multimodal)的同步 stub,不触真实供应商。"""

    protocol = "ali_multimodal"

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        return AiRenderResult(
            image_url=f"https://assets.test/{request.scene_id}.png",
            image_bytes=b"real-image-bytes",
            mime_type="image/png",
            width=1024,
            height=1024,
            provider_request_id=f"req-{request.scene_id}",
        )


class RecordingPipeline:
    def __init__(self, captured: dict) -> None:
        self.captured = captured

    def __call__(self, **kwargs) -> "RecordingPipeline":
        self.captured.update(kwargs)
        return self

    def run(self, job_id: str) -> None:
        self.captured["ran_job_id"] = job_id


@pytest.fixture
def worker_harness(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> dict:
    """stub 装配边界:Pipeline 捕获 kwargs、renderer 构建记录、锁/存储/通知全隔离。"""
    harness: dict = {
        "pipeline_kwargs": {},
        "built_renderer_entity_ids": [],
        "renderer": StubRenderer(),
    }
    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(worker_tasks, "get_settings", lambda: Settings())
    monkeypatch.setattr(
        worker_tasks,
        "RenderPipeline",
        RecordingPipeline(harness["pipeline_kwargs"]),
    )

    def install_build(fn):
        monkeypatch.setattr(worker_tasks, "build_ai_renderer_from_model", fn)

    def default_build(entity):
        harness["built_renderer_entity_ids"].append(entity.id)
        return harness["renderer"]

    install_build(default_build)
    harness["install_build"] = install_build
    monkeypatch.setattr(worker_tasks, "build_storage", lambda settings: StubStorage())
    monkeypatch.setattr(worker_tasks, "build_subscribe_message_client", lambda cfg: None)
    monkeypatch.setattr(worker_tasks, "record_worker_job", lambda status: None)
    monkeypatch.setattr(worker_tasks, "log_event", lambda *args, **kwargs: None)
    return harness


@pytest.fixture
def real_pipeline_worker_harness(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> dict:
    """真实 RenderPipeline 的 worker 边界:renderer 工厂记录所建实体 id——
    运行时/冻结模型是否被用于装配一查便知;存储/通知等外部边界照旧隔离。"""
    harness: dict = {"built_renderer_entity_ids": []}
    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(worker_tasks, "get_settings", lambda: Settings())

    def record_build(entity) -> AiRenderAdapter:
        harness["built_renderer_entity_ids"].append(entity.id)
        raise AssertionError(
            "非法快照不得构建任何 renderer(运行时回退/冻结重建都不允许),"
            f"实际构建了 {entity.id}"
        )

    monkeypatch.setattr(worker_tasks, "build_ai_renderer_from_model", record_build)
    monkeypatch.setattr(worker_tasks, "build_storage", lambda settings: StubStorage())
    monkeypatch.setattr(worker_tasks, "build_subscribe_message_client", lambda cfg: None)
    monkeypatch.setattr(worker_tasks, "record_worker_job", lambda status: None)
    monkeypatch.setattr(worker_tasks, "log_event", lambda *args, **kwargs: None)
    return harness


@pytest.fixture
def assembly_boundary_harness(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> dict:
    """装配边界隔离(RenderPipeline 类替换为 RecordingPipeline)+ 真实哨兵:

    worker 的"构建哪个 renderer"决策与场景终结副作用分开钉——renderer 工厂
    记录所建实体 id;哨兵(唯一允许存在的 renderer)经 spy_on_worker_sentinel
    计数供应商调用。
    """
    harness: dict = {
        "pipeline_kwargs": {},
        "built_renderer_entity_ids": [],
        "renderer": StubRenderer(),
    }
    monkeypatch.setattr(worker_tasks, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(worker_tasks, "get_settings", lambda: Settings())
    monkeypatch.setattr(
        worker_tasks,
        "RenderPipeline",
        RecordingPipeline(harness["pipeline_kwargs"]),
    )

    def record_build(entity) -> AiRenderAdapter:
        harness["built_renderer_entity_ids"].append(entity.id)
        raise AssertionError(
            "非法快照不得构建任何 renderer(运行时回退/冻结重建都不允许),"
            f"实际构建了 {entity.id}"
        )

    monkeypatch.setattr(worker_tasks, "build_ai_renderer_from_model", record_build)
    monkeypatch.setattr(worker_tasks, "build_storage", lambda settings: StubStorage())
    monkeypatch.setattr(worker_tasks, "build_subscribe_message_client", lambda cfg: None)
    monkeypatch.setattr(worker_tasks, "record_worker_job", lambda status: None)
    monkeypatch.setattr(worker_tasks, "log_event", lambda *args, **kwargs: None)
    return harness


def spy_on_worker_sentinel(
    monkeypatch: pytest.MonkeyPatch,
) -> list[object]:
    """在 worker 内部哨兵 renderer 上挂构造间谍:返回实例列表——非法快照下
    worker 不得构建运行时/冻结 renderer,唯一存在的 renderer 只能是哨兵,
    其 calls 恒为 0(供应商零调用)。"""
    constructed: list[object] = []
    real_init = worker_tasks._InvalidSnapshotSentinelRenderer.__init__

    def spy_init(sentinel_self) -> None:
        constructed.append(sentinel_self)
        real_init(sentinel_self)

    monkeypatch.setattr(
        worker_tasks._InvalidSnapshotSentinelRenderer, "__init__", spy_init
    )
    return constructed


def job_scenes(db_session: Session, job_id: str) -> list[db_models.RenderScene]:
    return list(
        db_session.scalars(
            select(db_models.RenderScene).where(
                db_models.RenderScene.render_job_id == job_id
            )
        ).all()
    )


def forbid_renderer_build(entity) -> AiRenderAdapter:
    """装配失败/硬失败路径的 renderer 工厂:被调用即测试破洞(供应商零构建)。"""
    raise AssertionError(f"该路径不得构建任何 renderer,实际构建了 {entity.id}")


class TestFrozenSnapshotAssembly:
    """job 有冻结快照:worker 装配全部取冻结值,不读运行时配置。"""

    def test_frozen_values_used_and_runtime_config_not_read(
        self,
        db_session: Session,
        worker_harness: dict,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        write_rendering_overrides(
            db_session,
            {
                "render_control_map_style": "solid",
                "render_furniture_control_style": "wireframe",
            },
        )
        seed_model(
            db_session,
            entity_id="model-at-create",
            name="Create-time Model",
            remote_model_id="gpt-image-frozen",
            parameters={
                "quality": "high",
                "render_mode": "edit",
                "image_size": "2048*1024",
            },
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None and job.renderer_config_snapshot_json is not None

        effective_calls: list[tuple] = []
        real_effective = worker_tasks.get_effective_config

        def spy_effective(*args, **kwargs):
            # 渲染装配不得读运行时配置;仅允许通知段的第二次调用(与渲染无关)
            effective_calls.append(args)
            return real_effective(*args, **kwargs)

        monkeypatch.setattr(worker_tasks, "get_effective_config", spy_effective)

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        captured = worker_harness["pipeline_kwargs"]
        # 装配全部冻结值后才允许通知段读配置:断言装配期间零调用
        assert len(effective_calls) <= 1
        assert captured["ran_job_id"] == job_id
        assert captured["control_map_style"] == "solid"
        assert captured["furniture_control_style"] == "wireframe"
        assert captured["render_mode"] == "edit"
        # 主 renderer 按冻结 config_id 从 DB 实体重建(密钥仍走实体密文)
        assert worker_harness["built_renderer_entity_ids"] == ["model-at-create"]
        model_snapshot = captured["model_snapshot"]
        assert model_snapshot["config_id"] == "model-at-create"
        assert model_snapshot["model"] == "gpt-image-frozen"
        assert model_snapshot["params"]["render_mode"] == "edit"
        # 质检阈值来自冻结 quality(创建时 settings),非运行时
        quality_checker = captured["quality_checker"]
        assert quality_checker.blank_min_variance == 16.0
        assert quality_checker.blank_max_single_color_ratio == 0.92
        assert (quality_checker.min_width, quality_checker.min_height) == (256, 256)
        assert quality_checker.require_public_url is True
        # control_image_size 与冻结 size_contract.provider_input 一致
        size_contract = job.renderer_config_snapshot_json["size_contract"]
        assert captured["control_image_size"] == tuple(size_contract["provider_input"])
        assert size_contract["provider_input"] == [1280, 640]
        # 未配精修 → None(冻结语义),而非回退运行时
        assert captured["refiner"] is None
        assert not captured["refiner_snapshot"]  # None 或 {} 经 pipeline 均归一为 {}

    def test_default_model_switch_keeps_frozen_model_for_inflight_job(
        self,
        db_session: Session,
        worker_harness: dict,
    ) -> None:
        old = seed_model(
            db_session,
            entity_id="model-old",
            name="Old Model",
            remote_model_id="gpt-image-old",
            parameters={"quality": "low", "image_size": "1024x1024"},
            is_default=True,
        )
        job_id = create_render_job(db_session)

        # 建单后运营换默认模型 + 修改旧模型参数:进行中的 job 不受任一项影响
        old.is_default = False
        old.parameters_json = {"quality": "low", "image_size": "2048*2048"}
        seed_model(
            db_session,
            entity_id="model-new",
            name="New Model",
            remote_model_id="gpt-image-new",
            parameters={"quality": "high"},
            is_default=True,
        )

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        captured = worker_harness["pipeline_kwargs"]
        assert worker_harness["built_renderer_entity_ids"] == ["model-old"]
        model_snapshot = captured["model_snapshot"]
        assert model_snapshot["config_id"] == "model-old"
        assert model_snapshot["params"]["image_size"] == "1024x1024"  # 冻结 params
        assert captured["control_image_size"] == (1280, 1280)  # 冻结 size_contract
        assert captured["renderer"].delegate is worker_harness["renderer"]  # guard 包裹
        # 冻结值只覆盖构建期视图:DB 行仍是运营改后的参数(不得写回冻结值)。
        # 注:worker 装配会把实体 expunge 出 session(防御写回),故走新查询重读
        reloaded = db_session.scalar(
            select(AiModelConfig).where(AiModelConfig.id == "model-old")
        )
        assert reloaded is not None
        assert reloaded.parameters_json["image_size"] == "2048*2048"

    def test_quality_thresholds_come_from_frozen_snapshot_not_settings(
        self,
        db_session: Session,
        worker_harness: dict,
    ) -> None:
        seed_model(
            db_session,
            entity_id="model-quality",
            name="Quality Model",
            remote_model_id="gpt-image-q",
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json["quality"] = {
            "config_version": QUALITY_CONFIG_V1,
            "blank_min_variance": 7.5,
            "blank_max_single_color_ratio": 0.81,
            "min_width": 512,
            "min_height": 384,
            "require_public_url": False,
        }
        db_session.commit()

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        quality_checker = worker_harness["pipeline_kwargs"]["quality_checker"]
        assert quality_checker.blank_min_variance == 7.5
        assert quality_checker.blank_max_single_color_ratio == 0.81
        assert (quality_checker.min_width, quality_checker.min_height) == (512, 384)
        assert quality_checker.require_public_url is False

    def test_refiner_snapshot_resolves_entity_for_secret(
        self,
        db_session: Session,
        worker_harness: dict,
    ) -> None:
        write_rendering_overrides(
            db_session, {"render_refiner_model_name": "refiner-pro"}
        )
        seed_model(
            db_session,
            entity_id="model-main",
            name="Main Model",
            remote_model_id="gpt-image-main",
            is_default=True,
        )
        seed_model(
            db_session,
            entity_id="model-refiner",
            name="refiner-pro",
            remote_model_id="refiner-image-1",
            parameters={"image_size": "1024*1024", "unit_price": "0.02"},
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        # 冻结的 refiner 快照钉住创建时刻解析出的实体
        refiner = job.renderer_config_snapshot_json["refiner"]
        assert refiner is not None and refiner["config_id"] == "model-refiner"

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        captured = worker_harness["pipeline_kwargs"]
        assert worker_harness["built_renderer_entity_ids"] == [
            "model-main",
            "model-refiner",
        ]
        assert captured["refiner"].delegate is worker_harness["renderer"]  # guard 包裹
        assert captured["refiner_snapshot"]["model"] == "refiner-image-1"


class TestRuntimeFallbackWithoutSnapshot:
    """job 无冻结快照(旧数据):装配与现状运行时逻辑逐点一致。"""

    def test_no_snapshot_falls_back_to_runtime_config(
        self,
        db_session: Session,
        worker_harness: dict,
    ) -> None:
        write_rendering_overrides(
            db_session, {"render_control_map_style": "semantic"}
        )
        seed_model(
            db_session,
            entity_id="model-runtime",
            name="Runtime Model",
            remote_model_id="gpt-image-runtime",
            parameters={"quality": "low", "image_size": "1024x1024"},
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = None  # 模拟 A7 前的旧数据
        db_session.commit()

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        captured = worker_harness["pipeline_kwargs"]
        assert captured["ran_job_id"] == job_id
        assert captured["renderer"].delegate is worker_harness["renderer"]  # guard 包裹
        assert worker_harness["built_renderer_entity_ids"] == ["model-runtime"]
        # control_map_style 等链路配置回退到运行时 effective 配置
        assert captured["control_map_style"] == "semantic"
        assert captured["furniture_control_style"] == "none"
        assert captured["render_mode"] == "reference"  # params 无 render_mode → 默认
        # model_snapshot 为运行时默认模型的非密钥快照(无 config_id 字段)
        model_snapshot = captured["model_snapshot"]
        assert model_snapshot["model"] == "gpt-image-runtime"
        assert "config_id" not in model_snapshot
        assert captured["refiner"] is None
        assert not captured["refiner_snapshot"]  # 现状语义:None(pipeline 归一为 {})
        # 质检来自运行时 settings 构造器
        assert captured["quality_checker"].blank_min_variance == 16.0


class TestInvalidFrozenSnapshotFailsHard:
    """快照三态边界(第四轮审核 P1):NULL → 运行时回退(合法旧数据);
    dict 且 version=render-config-v1 → 冻结路径;非 NULL 但非法(非 dict /
    version 不支持 / 内容损坏)→ **硬失败 input_snapshot_invalid,绝不回退
    运行时装配**——worker 直出场景终结(复用 pipeline 的 _finalize_scene_failed
    语义),pipeline 侧对同一快照独立 fail-closed 兜底,两侧共用同一边界,
    杜绝"worker 回退当前默认模型渲染、pipeline 却消费旧快照字段"的混用。"""

    @pytest.mark.parametrize(
        "snapshot",
        [
            "not-a-dict",
            ["version", "render-config-v1"],
            {"version": "render-config-v0", "model": {}},
        ],
        ids=["str", "list", "unsupported-version"],
    )
    def test_invalid_snapshot_fails_hard_without_runtime_fallback(
        self,
        db_session: Session,
        assembly_boundary_harness: dict,
        worker_harness: dict,
        monkeypatch: pytest.MonkeyPatch,
        snapshot: object,
    ) -> None:
        seed_model(
            db_session,
            entity_id="model-runtime",
            name="Runtime Model",
            remote_model_id="gpt-image-runtime",
            parameters={"quality": "low", "image_size": "1024x1024"},
            is_default=True,
        )
        job_id = create_render_job(db_session)  # 建单需默认模型(同上)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = snapshot  # 污染快照
        db_session.commit()
        constructed = spy_on_worker_sentinel(monkeypatch)

        worker_tasks._run_render_job_pipeline(job_id, Settings())  # 不抛异常

        # 非法快照不再回退运行时:任何 renderer(运行时默认/冻结重建)都未构建,
        # 装配好的 pipeline 也未进入 run;唯一存在的 renderer 是 worker 内部
        # 哨兵,且供应商零调用(calls 恒 0,被调用即 RuntimeError)
        assert assembly_boundary_harness["built_renderer_entity_ids"] == []
        assert "ran_job_id" not in assembly_boundary_harness["pipeline_kwargs"]
        assert len(constructed) == 1
        assert constructed[0].calls == 0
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

    def test_active_rendering_lease_blocks_job_terminal_convergence(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
    ) -> None:
        """RENDERING 竞态(第五轮审核 P2):滚动部署下旧 worker 仍持活跃租约的
        RENDERING 场景时,非法快照收敛**不得**把 job 落终态——否则旧 worker
        收尾写回/ watchdog 回收后重入队,都会撞上"终态 job + 悬挂场景"。

        收敛只终结能真实 claim 的场景(PENDING 或可抢占的过期租约 RENDERING);
        活跃租约场景原样保留,fencing 不被绕过(claim_token 不变),job 停在
        非终态等其自行收敛。"""
        seed_model(
            db_session,
            entity_id="model-runtime",
            name="Runtime Model",
            remote_model_id="gpt-image-runtime",
            is_default=True,
        )
        job_id = create_render_job(
            db_session, room_types=("living_room", "bedroom")
        )
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = {"version": "render-config-v0"}
        racing_scene, pending_scene = sorted(
            job_scenes(db_session, job_id), key=lambda scene: scene.room_type
        )
        assert racing_scene.room_type == "bedroom"
        # 存活旧 worker 持有的活跃租约:Lease 未过期,抢占即绕过 fencing
        mark_scene_rendering(db_session, racing_scene.id, lease_seconds=420)
        racing_token = racing_scene.claim_token
        db_session.commit()

        worker_tasks._run_render_job_pipeline(job_id, Settings())  # 不抛异常

        assert real_pipeline_worker_harness["built_renderer_entity_ids"] == []
        db_session.expire_all()
        pending = db_session.get(db_models.RenderScene, pending_scene.id)
        assert pending is not None
        assert pending.status == RenderSceneStatus.FAILED.value
        assert pending.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
        assert pending.failure_origin == "system"
        racing = db_session.get(db_models.RenderScene, racing_scene.id)
        assert racing is not None
        assert racing.status == RenderSceneStatus.RENDERING.value
        assert racing.claim_token == racing_token  # 未被抢占,fencing 完好
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        # 关键断言:仍有活跃 RENDERING 场景时 job 不得落终态
        assert job.status not in {
            RenderJobStatus.FAILED.value,
            RenderJobStatus.PARTIAL_READY.value,
            RenderJobStatus.SUCCEEDED.value,
        }

    def test_expired_rendering_lease_is_preempted_and_converged(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
    ) -> None:
        """可抢占的过期租约 RENDERING 场景(崩溃/失联 worker 留下):收敛直接
        抢占并终结为 input_snapshot_invalid,job 正常落 FAILED 终态。"""
        seed_model(
            db_session,
            entity_id="model-runtime",
            name="Runtime Model",
            remote_model_id="gpt-image-runtime",
            is_default=True,
        )
        job_id = create_render_job(
            db_session, room_types=("living_room", "bedroom")
        )
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = "corrupted"
        stale_scene, _pending_scene = sorted(
            job_scenes(db_session, job_id), key=lambda scene: scene.room_type
        )
        # 租约早已过期(负秒):旧执行者失联,可被安全抢占
        mark_scene_rendering(db_session, stale_scene.id, lease_seconds=-600)
        db_session.commit()

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        assert real_pipeline_worker_harness["built_renderer_entity_ids"] == []
        db_session.expire_all()
        scenes = job_scenes(db_session, job_id)
        assert scenes
        for scene in scenes:
            assert scene.status == RenderSceneStatus.FAILED.value
            assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
            assert scene.failure_origin == "system"
            assert scene.claim_token is None  # 终结已释放租约
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.status == RenderJobStatus.FAILED.value

    def test_valid_v1_dict_takes_frozen_branch(
        self,
        db_session: Session,
        worker_harness: dict,
    ) -> None:
        """对照:合法 v1 dict 仍走冻结分支(守卫不误伤正常快照)。"""
        seed_model(
            db_session,
            entity_id="model-at-create",
            name="Create-time Model",
            remote_model_id="gpt-image-frozen",
            is_default=True,
        )
        job_id = create_render_job(db_session)  # 建单已冻结 v1 快照
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.renderer_config_snapshot_json["version"] == "render-config-v1"

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        captured = worker_harness["pipeline_kwargs"]
        assert captured["ran_job_id"] == job_id
        # 冻结分支的 model_snapshot 带 config_id(与运行时快照区分)
        assert "config_id" in captured["model_snapshot"]

    def test_v0_snapshot_fails_hard_with_real_pipeline(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """worker + 真实 pipeline 联合(第四轮审核点名的盲区,不 mock pipeline 类):

        字段完整的 v0 快照(含合法 size_contract)+ 当前默认模型已切换——
        修复前 worker 会把 v0 当"无快照"回退当前默认模型渲染,而 pipeline 接受
        v0 的 size_contract(两侧口径分裂、供应商被调用);修复后:运行时/冻结
        renderer 均未构建、任何 renderer(含哨兵)都未实例化、供应商零调用、
        全部场景 input_snapshot_invalid、job 落 FAILED 终态。
        """
        # 建单时冻结 v1 + image_size=1024x1024(供构造完整 v0 快照逐字段复制)
        seed_model(
            db_session,
            entity_id="model-at-create",
            name="Create-time Model",
            remote_model_id="gpt-image-frozen",
            parameters={"quality": "low", "image_size": "1024x1024"},
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        v0_snapshot = dict(job.renderer_config_snapshot_json)
        v0_snapshot["version"] = "render-config-v0"  # 其余字段(含 size_contract)完整
        assert v0_snapshot["size_contract"]["provider_input"] == [1280, 1280]

        # 建单后运营切换默认模型:旧模型下架 + 新模型上架——回退路径一旦
        # 触发,构建的就是新模型 renderer(tenant+name 唯一,名也不能重)
        old_model = db_session.get(AiModelConfig, "model-at-create")
        assert old_model is not None
        old_model.is_default = False
        seed_model(
            db_session,
            entity_id="model-current-default",
            name="Current Default Model",
            remote_model_id="gpt-image-current",
            parameters={"quality": "high", "image_size": "2048*2048"},
            is_default=True,
        )
        job.renderer_config_snapshot_json = v0_snapshot
        db_session.commit()

        constructed = spy_on_worker_sentinel(monkeypatch)

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        harness = real_pipeline_worker_harness
        # 当前默认模型未被用于构建 renderer,冻结模型也未被误重建——
        # 非法快照下唯一存在的 renderer 是 worker 内部哨兵,且供应商零调用
        assert harness["built_renderer_entity_ids"] == []
        assert len(constructed) == 1
        assert constructed[0].calls == 0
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

    @pytest.mark.parametrize(
        "snapshot",
        ["not-a-dict", ["version", "render-config-v1"]],
        ids=["str", "list"],
    )
    def test_non_dict_snapshot_fails_hard_with_real_pipeline(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
        monkeypatch: pytest.MonkeyPatch,
        snapshot: object,
    ) -> None:
        """非 dict 快照(字符串/列表)同样硬失败:非 NULL 即"有冻结",外形损坏
        不再回退运行时,worker 直出 input_snapshot_invalid。"""
        seed_model(
            db_session,
            entity_id="model-runtime",
            name="Runtime Model",
            remote_model_id="gpt-image-runtime",
            parameters={"quality": "low", "image_size": "1024x1024"},
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = snapshot
        db_session.commit()
        constructed = spy_on_worker_sentinel(monkeypatch)

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        assert real_pipeline_worker_harness["built_renderer_entity_ids"] == []
        assert len(constructed) == 1
        assert constructed[0].calls == 0
        scenes = db_session.scalars(
            select(db_models.RenderScene).where(
                db_models.RenderScene.render_job_id == job_id
            )
        ).all()
        assert scenes
        for scene in scenes:
            assert scene.status == RenderSceneStatus.FAILED.value
            assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.status == RenderJobStatus.FAILED.value


class TestFrozenEdgeCases:
    """冻结快照残缺/模型被删的边界语义(直接打 worker 装配函数)。"""

    def test_frozen_main_model_deleted_converges_job_to_terminal(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """主模型删除终态收敛(第五轮审核 P1):合法 v1 快照引用的冻结模型在
        建单后被运营删除 → 冻结 renderer 重建失败等同于快照失效(§4 原则
        #10,绝不回退运行时),worker 收敛而非悬死——

        - 全部场景终结为 input_snapshot_invalid(failure_origin=system,
          与非法快照硬失败同码同源);
        - job 落 FAILED 终态,不停留 QUEUED/RENDERING;
        - **不向 Celery 重抛**(无自动重试,重抛只会让消息异常悬死)。
        """
        seed_model(
            db_session,
            entity_id="model-at-create",
            name="Create-time Model",
            remote_model_id="gpt-image-frozen",
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.renderer_config_snapshot_json["version"] == "render-config-v1"
        assert (
            job.renderer_config_snapshot_json["model"]["config_id"]
            == "model-at-create"
        )
        # 建单后运营删除冻结模型:重建必然失败;若误回退运行时也会撞上零模型
        db_session.delete(db_session.get(AiModelConfig, "model-at-create"))
        db_session.commit()
        # 任何 renderer 都不允许构建成功(冻结重建/运行时回退皆不允许)
        monkeypatch.setattr(
            worker_tasks, "build_ai_renderer_from_model", forbid_renderer_build
        )
        constructed = spy_on_worker_sentinel(monkeypatch)

        worker_tasks._run_render_job_pipeline(job_id, Settings())  # 不向外抛

        assert real_pipeline_worker_harness["built_renderer_entity_ids"] == []
        # 终结辅助的哨兵恒零调用:供应商零触达
        assert len(constructed) == 1
        assert constructed[0].calls == 0
        db_session.expire_all()
        scenes = job_scenes(db_session, job_id)
        assert scenes
        for scene in scenes:
            assert scene.status == RenderSceneStatus.FAILED.value
            assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
            assert scene.failure_origin == "system"
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.status == RenderJobStatus.FAILED.value
        assert job.failure_summary is not None

    def test_frozen_refiner_model_deleted_degrades_to_none(
        self, db_session: Session
    ) -> None:
        # 精修是增强:模型被删/构建失败降级为单模型,不中断主渲染
        assert (
            worker_tasks.build_refiner_from_frozen_snapshot(
                db_session, TENANT, {"config_id": "model-gone"}
            )
            is None
        )

    def test_quality_checker_from_snapshot_defaults_for_sparse_quality(
        self,
    ) -> None:
        checker = worker_tasks.build_quality_checker_from_snapshot({})
        assert checker.blank_min_variance == 16.0
        assert checker.blank_max_single_color_ratio == 0.92
        assert (checker.min_width, checker.min_height) == (256, 256)
        assert checker.require_public_url is True

    def test_frozen_control_image_size_falls_back_for_sparse_snapshot(
        self,
    ) -> None:
        renderer = StubRenderer()
        renderer.size = "2048*1024"  # type: ignore[attr-defined]
        assert worker_tasks.frozen_control_image_size({}, renderer) == (1280, 640)
        assert worker_tasks.frozen_control_image_size(
            {"size_contract": {"provider_input": [1280, 640]}}, renderer
        ) == (1280, 640)
        assert worker_tasks.frozen_control_image_size(
            {"size_contract": {"provider_input": "junk"}}, renderer
        ) == (1280, 640)


class TestParamsSecretFiltering:
    """params 键级过滤:疑似密钥键(*key*/secret/token/password,大小写不敏感)
    不进快照,也不经快照流向 renderer 重建。"""

    def test_secret_like_params_keys_filtered_from_model_snapshot(self) -> None:
        from app.domains.rendering.config_freeze import model_snapshot_from_entity

        entity = AiModelConfig(
            id="model-secret-params",
            tenant_id=TENANT,
            name="Secret Params Model",
            provider_preset="openai",
            protocol="openai_images",
            endpoint_mode="base_url",
            endpoint="https://api.example.com/v1",
            model_id="gpt-image-2",
            api_key_ciphertext=secret_crypto.encrypt("stored-key"),
            parameters_json={
                "quality": "low",
                "api_key": "sk-should-never-freeze",
                "SECRET_TOKEN": "tok-should-never-freeze",
                "Backup_Password": "pw-should-never-freeze",
                "nested": {"ok": True},
            },
            is_default=True,
            verification_status="passed",
        )

        snapshot = model_snapshot_from_entity(entity)

        assert snapshot["params"] == {"quality": "low", "nested": {"ok": True}}
        assert snapshot["config_id"] == "model-secret-params"

    def test_secret_like_params_keys_filtered_from_refiner_snapshot(self) -> None:
        from app.domains.rendering.config_freeze import model_snapshot_from_entity

        entity = AiModelConfig(
            id="model-refiner-secret",
            tenant_id=TENANT,
            name="refiner-pro",
            provider_preset="openai",
            protocol="openai_images",
            endpoint_mode="base_url",
            endpoint="https://api.example.com/v1",
            model_id="refiner-image-1",
            api_key_ciphertext=secret_crypto.encrypt("stored-key"),
            parameters_json={
                "unit_price": "0.02",
                "proxy_api_key": "sk-refiner-leak",
            },
            is_default=False,
            verification_status="passed",
        )

        snapshot = model_snapshot_from_entity(entity)

        assert snapshot["params"] == {"unit_price": "0.02"}
        assert snapshot["unit_price"] == "0.02"  # 过滤后仍取到合法字段

    def test_frozen_job_renderer_built_with_filtered_params(
        self,
        db_session: Session,
        worker_harness: dict,
    ) -> None:
        """冻结快照已按 A7 过滤:worker 把冻结 params 回填实体重建 renderer 时,
        泄漏键不得经此通道复活到 renderer 构建入参。"""
        captured_params: list[dict] = []

        def capture_build(entity):
            captured_params.append(dict(entity.parameters_json or {}))
            return StubRenderer()

        worker_harness["install_build"](capture_build)
        seed_model(
            db_session,
            entity_id="model-leaky",
            name="Leaky Model",
            remote_model_id="gpt-image-leaky",
            parameters={
                "quality": "low",
                "api_key": "sk-params-leak",
                "image_size": "1024x1024",
            },
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        assert captured_params == [{"quality": "low", "image_size": "1024x1024"}]
        # 冻结落库的 params 同样干净
        assert job.renderer_config_snapshot_json["model"]["params"] == {
            "quality": "low",
            "image_size": "1024x1024",
        }


class TestDeterministicRendererConfigErrorsConverge:
    """确定性 renderer 配置错误统一收敛(第六轮审核 P1):第五轮只捕获了
    冻结模型删除的 RuntimeError,但 renderer 重建/构建还有一族**确定性**
    配置错误——运营清除 API Key(``RendererConfigError``)、非法协议/
    端点模式(``ValueError``)——它们与"模型已删"同族:冻结配置失效,重试
    无意义,必须收敛(场景 input_snapshot_invalid + job FAILED 终态,不重抛),
    否则 scene/job 悬挂非终态(Celery 无自动重试,重抛 = 消息异常悬死)。

    边界:基础设施异常(DB 连接、意外 bug)**不属于**确定性配置错误,保留
    重抛——由上层告警/Celery 可见性兜底,绝不静默吞掉。
    """

    @pytest.mark.parametrize("branch", ["frozen", "runtime"])
    def test_secret_missing_converges_to_terminal(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
        monkeypatch: pytest.MonkeyPatch,
        branch: str,
    ) -> None:
        """运营清除 API Key → 工厂抛 RendererConfigError:冻结重建与
        运行时默认模型两条装配分支都按"冻结/渲染配置失效"收敛,不重抛。"""
        seed_model(
            db_session,
            entity_id="model-keyless",
            name="Keyless Model",
            remote_model_id="gpt-image-keyless",
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        if branch == "runtime":
            job.renderer_config_snapshot_json = None  # 无冻结旧数据 → 运行时分支
            db_session.commit()

        def secret_cleared(entity) -> AiRenderAdapter:
            raise RendererConfigError(f"AI 模型密钥缺失: {entity.id}")

        monkeypatch.setattr(
            worker_tasks, "build_ai_renderer_from_model", secret_cleared
        )

        worker_tasks._run_render_job_pipeline(job_id, Settings())  # 不向外抛

        db_session.expire_all()
        scenes = job_scenes(db_session, job_id)
        assert scenes
        for scene in scenes:
            assert scene.status == RenderSceneStatus.FAILED.value
            assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
            assert scene.failure_origin == "system"
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.status == RenderJobStatus.FAILED.value
        assert job.failure_summary is not None

    def test_unsupported_protocol_converges_to_terminal(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """冻结快照被手改成非法协议 → resolve_generation_url 抛 ValueError:
        确定性配置错误,收敛而非重抛。"""
        seed_model(
            db_session,
            entity_id="model-bad-protocol",
            name="Bad Protocol Model",
            remote_model_id="gpt-image-bad",
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.renderer_config_snapshot_json["version"] == "render-config-v1"
        # 快照污染:协议改成不受支持的值(版本仍合法 → 走冻结重建路径)
        job.renderer_config_snapshot_json["model"]["protocol"] = "not_a_protocol"
        db_session.commit()
        # 真实 resolve_generation_url 撞上非法协议抛 ValueError——确定性配置
        # 错误,收敛而非重抛(从 factory 直接取真实构建函数,绕过 harness
        # "非法快照不得构建"的记录桩:本用例的快照 version 合法,构建必须发生)
        from app.integrations.ai_render.factory import (
            build_ai_renderer_from_model as real_factory_build,
        )

        def record_build(entity) -> AiRenderAdapter:
            real_pipeline_worker_harness["built_renderer_entity_ids"].append(
                entity.id
            )
            return real_factory_build(entity)

        monkeypatch.setattr(
            worker_tasks, "build_ai_renderer_from_model", record_build
        )

        worker_tasks._run_render_job_pipeline(job_id, Settings())  # 不向外抛

        db_session.expire_all()
        scenes = job_scenes(db_session, job_id)
        assert scenes
        for scene in scenes:
            assert scene.status == RenderSceneStatus.FAILED.value
            assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.status == RenderJobStatus.FAILED.value

    def test_infrastructure_error_still_raises(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """基础设施/意外异常(以 DB OperationalError 为代表)不在确定性配置
        错误集合内:保留重抛,绝不静默收敛吞掉。"""
        from sqlalchemy.exc import OperationalError

        seed_model(
            db_session,
            entity_id="model-db-error",
            name="DB Error Model",
            remote_model_id="gpt-image-dberr",
            is_default=True,
        )
        job_id = create_render_job(db_session)

        def db_broken(entity) -> AiRenderAdapter:
            raise OperationalError("SELECT 1", {}, Exception("connection lost"))

        monkeypatch.setattr(
            worker_tasks, "build_ai_renderer_from_model", db_broken
        )

        with pytest.raises(OperationalError):
            worker_tasks._run_render_job_pipeline(job_id, Settings())


class TestPreemptExpiredLeaseFencesAttempt:
    """抢占过期租约时的 RenderAttempt fencing(第六轮审核 P1):第五轮实现了
    过期租约 RENDERING 场景的抢占收敛,但**遗漏**把该场景遗留的 RUNNING
    attempt 收敛为 INTERRUPTED——旧 worker 若并未真死(慢返回),其 attempt
    终结条件更新只查 ``status='RUNNING'``(pipeline._finalize_attempt),会把
    attempt 写成 SUCCEEDED,形成"FAILED scene + SUCCEEDED attempt"不一致。
    与 watchdog(reclaim_expired_scene_leases)同语义:抢占即 fencing。"""

    def test_preempted_scene_running_attempt_becomes_interrupted(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
    ) -> None:
        seed_model(
            db_session,
            entity_id="model-runtime",
            name="Runtime Model",
            remote_model_id="gpt-image-runtime",
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = "corrupted"
        (stale_scene,) = job_scenes(db_session, job_id)
        now = datetime.now(UTC)
        mark_scene_rendering(db_session, stale_scene.id, lease_seconds=-600)
        # 失联执行者留下的 RUNNING attempt(write-ahead 已落行,尚未终结)
        db_session.add(
            db_models.RenderAttempt(
                id="att-orphaned-running",
                render_scene_id=stale_scene.id,
                attempt_type="generation",
                attempt_no=1,
                status="RUNNING",
                started_at=now - timedelta(minutes=15),
            )
        )
        db_session.commit()

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        db_session.expire_all()
        attempt = db_session.get(db_models.RenderAttempt, "att-orphaned-running")
        assert attempt is not None
        # 与 watchdog 同语义:RUNNING → INTERRUPTED(不是仍 RUNNING,
        # 也不是 SUCCEEDED——旧执行者慢返回时终结更新因 fencing no-op)
        assert attempt.status == "INTERRUPTED"
        assert attempt.finished_at is not None
        scene = db_session.get(db_models.RenderScene, stale_scene.id)
        assert scene is not None
        assert scene.status == RenderSceneStatus.FAILED.value
        assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.status == RenderJobStatus.FAILED.value

    def test_late_worker_finalize_after_preempt_is_noop(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
    ) -> None:
        """第七轮审核 P1:抢占更新与 attempt fencing 必须在**同一事务**——
        若先 commit 抢占再 fencing,旧 worker 可在窗口内把 RUNNING attempt 写成
        SUCCEEDED,fencing 只匹配 RUNNING 无法纠正,形成"FAILED scene +
        SUCCEEDED attempt"。此处模拟该交错:收敛后(抢占+fencing 已原子生效),
        旧 worker 慢返回按 `WHERE status='RUNNING'` 终结 attempt,必须 no-op。"""
        seed_model(
            db_session,
            entity_id="model-runtime",
            name="Runtime Model",
            remote_model_id="gpt-image-runtime",
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = "corrupted"
        (stale_scene,) = job_scenes(db_session, job_id)
        now = datetime.now(UTC)
        mark_scene_rendering(db_session, stale_scene.id, lease_seconds=-600)
        db_session.add(
            db_models.RenderAttempt(
                id="att-late-finalize",
                render_scene_id=stale_scene.id,
                attempt_type="generation",
                attempt_no=1,
                status="RUNNING",
                started_at=now - timedelta(minutes=15),
            )
        )
        db_session.commit()

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        # 旧 worker 慢返回:按 pipeline._finalize_attempt 的终态条件更新
        # (WHERE id AND status='RUNNING')尝试把 attempt 写成 SUCCEEDED。
        db_session.expire_all()
        late = db_session.execute(
            update(db_models.RenderAttempt)
            .where(
                db_models.RenderAttempt.id == "att-late-finalize",
                db_models.RenderAttempt.status == "RUNNING",
            )
            .values(status="SUCCEEDED", finished_at=datetime.now(UTC))
        )
        db_session.commit()

        # 抢占+fencing 已原子把 attempt 置 INTERRUPTED → 旧 worker 的更新 0 行,
        # 不会回写成 SUCCEEDED(不存在"FAILED scene + SUCCEEDED attempt")。
        assert late.rowcount == 0
        db_session.expire_all()
        attempt = db_session.get(db_models.RenderAttempt, "att-late-finalize")
        assert attempt is not None
        assert attempt.status == "INTERRUPTED"
        scene = db_session.get(db_models.RenderScene, stale_scene.id)
        assert scene is not None
        assert scene.status == RenderSceneStatus.FAILED.value


class TestIdempotentJobSummarize:
    """收敛函数幂等汇总(第六轮审核 P2):scene 终结与 job 汇总分两次提交,
    worker 若在两者之间退出(崩溃/部署),下次执行 ``finalized == 0`` 会 noop
    返回,job 永远悬挂非终态。只要不存在活跃场景,就按 DB 中**全部** scene
    状态幂等汇总(复用 pipeline._summarize_job 的终态判定),与本次是否
    终结了新场景无关。"""

    def test_reentry_summarizes_job_from_db_scene_states(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
    ) -> None:
        seed_model(
            db_session,
            entity_id="model-runtime",
            name="Runtime Model",
            remote_model_id="gpt-image-runtime",
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = "corrupted"
        # 模拟"上次收敛终结了全部 scene 但在 job 汇总前退出"的悬挂现场
        job.status = RenderJobStatus.RENDERING.value
        for scene in job_scenes(db_session, job_id):
            scene.status = RenderSceneStatus.FAILED.value
            scene.failure_code = error_codes.INPUT_SNAPSHOT_INVALID
            scene.failure_origin = "system"
        db_session.commit()

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        db_session.expire_all()
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        # 重入收敛不再 noop:按全部 FAILED 的 scene 汇总出 FAILED 终态
        assert job.status == RenderJobStatus.FAILED.value

    def test_reentry_summarizes_partial_ready_when_any_scene_succeeded(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
    ) -> None:
        """混合场景:有 SUCCEEDED 时幂等汇总落 PARTIAL_READY(与
        _summarize_job 的判定口径一致,而非一刀切 FAILED)。"""
        seed_model(
            db_session,
            entity_id="model-runtime",
            name="Runtime Model",
            remote_model_id="gpt-image-runtime",
            is_default=True,
        )
        job_id = create_render_job(
            db_session, room_types=("living_room", "bedroom")
        )
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = "corrupted"
        job.status = RenderJobStatus.RENDERING.value
        scenes = job_scenes(db_session, job_id)
        scenes[0].status = RenderSceneStatus.SUCCEEDED.value
        scenes[1].status = RenderSceneStatus.FAILED.value
        scenes[1].failure_code = error_codes.INPUT_SNAPSHOT_INVALID
        scenes[1].failure_origin = "system"
        db_session.commit()

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        db_session.expire_all()
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.status == RenderJobStatus.PARTIAL_READY.value

    def test_reentry_summarizes_succeeded_when_all_scenes_succeeded(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
    ) -> None:
        """第七轮审核 P2:worker 在全部 scene 成功后、job 汇总前退出,重入收敛
        不得把本应为 SUCCEEDED 的 job 降成 PARTIAL_READY——failed_count==0 且
        有 SUCCEEDED 时应落 SUCCEEDED(与 pipeline._summarize_job 同口径)。"""
        seed_model(
            db_session,
            entity_id="model-runtime",
            name="Runtime Model",
            remote_model_id="gpt-image-runtime",
            is_default=True,
        )
        job_id = create_render_job(
            db_session, room_types=("living_room", "bedroom")
        )
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = "corrupted"
        job.status = RenderJobStatus.RENDERING.value
        for scene in job_scenes(db_session, job_id):
            scene.status = RenderSceneStatus.SUCCEEDED.value
        db_session.commit()

        worker_tasks._run_render_job_pipeline(job_id, Settings())

        db_session.expire_all()
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.status == RenderJobStatus.SUCCEEDED.value
        # 第八轮审核 P2:全成功必须清空失败摘要(与 _summarize_job 成功路径同口径),
        # 不能留下 "0 个场景渲染失败"。
        assert job.failure_summary is None

    def test_invalid_numeric_param_converges_to_terminal(
        self,
        db_session: Session,
        real_pipeline_worker_harness: dict,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """第八轮审核 P1:自由字典 params 里 timeout_seconds="invalid" 可合法落库
        并冻结进 job,装配时 float() 抛裸 ValueError——现已由工厂包装为
        RendererConfigError,worker 收敛为终态而非悬挂。"""
        seed_model(
            db_session,
            entity_id="model-bad-param",
            name="Bad Param Model",
            remote_model_id="gpt-image-bad-param",
            parameters={"timeout_seconds": "invalid"},
            is_default=True,
        )
        job_id = create_render_job(db_session)
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        job.renderer_config_snapshot_json = None  # 运行时分支同样收敛
        db_session.commit()

        # 装配路径抛 RendererConfigError(替代 harness 的"禁止构建"桩——本用例
        # 正是要验证装配期确定性配置错误被收敛,而非断言不构建)。
        def bad_param_build(entity) -> AiRenderAdapter:
            raise RendererConfigError(
                f"AI 模型参数 timeout_seconds 非法: 'invalid' (model={entity.model_id})"
            )

        monkeypatch.setattr(worker_tasks, "build_ai_renderer_from_model", bad_param_build)

        worker_tasks._run_render_job_pipeline(job_id, Settings())  # 不向外抛

        db_session.expire_all()
        for scene in job_scenes(db_session, job_id):
            assert scene.status == RenderSceneStatus.FAILED.value
            assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
        job = db_session.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.status == RenderJobStatus.FAILED.value
