"""worker 装配优先读 job 冻结渲染配置的测试(阶段 A / Task A9,设计 §4 原则 #10)。

「配置变更只影响新任务」:job 带 ``renderer_config_snapshot_json``(A7 冻结)时,
worker 的 renderer/control_map_style/furniture_control_style/render_mode/quality
一律取冻结值;快照不含密钥材料(api_key_ciphertext),主 renderer 按冻结的
``model.config_id`` 从 DB 取实体重建(密钥仍走实体密文解密),运营切换默认模型/
修改模型参数不影响进行中的 job。无冻结(旧数据)→ 回退现状运行时取数。
"""

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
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
from app.domains.rendering.config_freeze import QUALITY_CONFIG_V1
from app.domains.rendering.schemas import CreateRenderJobRequest, RenderSceneStatus
from app.domains.rendering.service import RenderJobService
from app.integrations.ai_render.base import AiRenderRequest, AiRenderResult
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


class TestFrozenEdgeCases:
    """冻结快照残缺/模型被删的边界语义(直接打 worker 装配函数)。"""

    def test_frozen_main_model_deleted_fails_job(
        self, db_session: Session
    ) -> None:
        # 冻结后运营删除模型 → 主链显式失败(不静默降级到别的模型)
        with pytest.raises(RuntimeError, match="无法重建渲染器"):
            worker_tasks.build_renderer_from_frozen_snapshot(
                db_session, TENANT, {"model": {"config_id": "model-gone"}}
            )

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
