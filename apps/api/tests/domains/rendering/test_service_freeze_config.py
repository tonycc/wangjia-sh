"""渲染任务创建时的配置冻结测试(阶段 A / Task A7,设计 §4 原则 #10)。

「配置变更只影响新任务」:create_render_job 必须把创建时刻的链路/模型/质量/尺寸
配置冻结进 job.renderer_config_snapshot_json,排队中的任务不受运营配置变化影响。

冻结配置的来源与 worker 运行时取数同源:
- effective 配置(get_effective_config):control_map_style / furniture_control_style /
  refiner 模型名;
- 租户默认模型实体(AiModelService.get_default_entity):protocol/model/params/unit_price
  (只存非密钥字段,绝不落 api_key_ciphertext)、render_mode、image_size;
- 质量阈值(settings):blank 检测阈值与尺寸/URL 约束,带 config_version;
- 尺寸契约:由主模型 image_size 经 build_size_contract 派生三尺寸。
"""

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.runtime_config import invalidate_cache
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.config_freeze import (
    QUALITY_CONFIG_V1,
    RENDER_CONFIG_SNAPSHOT_V1,
)
from app.domains.rendering.schemas import CreateRenderJobRequest
from app.domains.rendering.service import RenderJobService
from app.domains.rendering.size_contract import RESIZE_POLICY_V1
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
    user = db_models.User(id="user-001", openid="mock-openid-001")
    db_session.add(user)
    db_session.commit()
    return user


def build_service(db_session: Session) -> tuple[RenderJobService, FakeRenderJobQueue]:
    queue = FakeRenderJobQueue()
    floorplan_service = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        cache=KujialeCache(db_session),
    )
    quota_service = QuotaService(db_session=db_session, daily_limit=10)
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=floorplan_service,
        quota_service=quota_service,
        queue=queue,
    )
    return service, queue


def create_request(
    plan_id: str = "kjl-sz-sunshine-a2",
    style_template_id: str = "style-modern-minimal",
) -> CreateRenderJobRequest:
    return CreateRenderJobRequest(
        plan_id=plan_id,
        style_template_id=style_template_id,
    )


def create_frozen_job(
    db_session: Session,
    user: db_models.User,
) -> db_models.RenderJob:
    service, _ = build_service(db_session)
    created = service.create_render_job(
        user.id, create_request(), tenant_id=DEFAULT_TENANT_ID
    )
    job = db_session.get(db_models.RenderJob, created.id)
    assert job is not None
    return job


def _walk_strings(value: object):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _walk_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _walk_strings(item)


def seed_refiner_model(
    db_session: Session,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
    name: str = "refiner-pro",
) -> db_models.AiModelConfig:
    from app.core import secret_crypto
    from app.domains.ai_models.models import AiModelConfig

    entity = AiModelConfig(
        id="refiner-model-001",
        tenant_id=tenant_id,
        name=name,
        provider_preset="openai",
        protocol="openai_images",
        endpoint_mode="base_url",
        endpoint="https://api.example.com/v1",
        model_id="refiner-image-1",
        api_key_ciphertext=secret_crypto.encrypt("test-refiner-key"),
        parameters_json={"image_size": "1024*768", "unit_price": "0.02"},
        is_default=False,
        verification_status="passed",
    )
    db_session.add(entity)
    db_session.commit()
    return entity


def seed_quality_vlm_model(
    db_session: Session,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
    name: str = "quality-vlm",
) -> db_models.AiModelConfig:
    from app.core import secret_crypto
    from app.domains.ai_models.models import AiModelConfig

    entity = AiModelConfig(
        id="quality-vlm-model-001",
        tenant_id=tenant_id,
        name=name,
        provider_preset="ali",
        protocol="ali_multimodal",
        endpoint_mode="base_url",
        endpoint="https://api.example.com/v1",
        model_id="qwen-vl-max",
        api_key_ciphertext=secret_crypto.encrypt("test-quality-vlm-key"),
        parameters_json={
            "quality_vlm": {
                "supports_multi_image": True,
                "supports_structured_json": True,
                "max_images": 4,
                "max_pixels_per_image": 1048576,
                "region": "cn-beijing",
            },
            "unit_price": "0.01",
        },
        is_default=False,
        verification_status="passed",
    )
    db_session.add(entity)
    db_session.commit()
    return entity


def write_rendering_overrides(
    db_session: Session,
    values: dict,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
) -> None:
    db_session.add(
        db_models.AdminConfig(
            id=f"admin-config-rendering-{tenant_id}",
            tenant_id=tenant_id,
            key="rendering",
            value_json=values,
        )
    )
    db_session.commit()
    invalidate_cache(tenant_id)


class TestFreezeConfigSnapshotShape:
    """创建后 job 落库的冻结快照必须覆盖链路/模型/质量/尺寸四块,且只含非密钥字段。"""

    def test_snapshot_persisted_with_version_and_link_config(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        seed_default_ai_model(db_session)
        job = create_frozen_job(db_session, user)

        snapshot = job.renderer_config_snapshot_json
        assert snapshot is not None
        assert snapshot["version"] == RENDER_CONFIG_SNAPSHOT_V1
        assert snapshot["control_map_style"] == "lineart"
        assert snapshot["furniture_control_style"] == "none"
        assert snapshot["render_mode"] == "reference"

    def test_model_snapshot_matches_default_model_non_secret_fields(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        entity = seed_default_ai_model(
            db_session,
            parameters={
                "image_size": "2048*1024",
                "render_mode": "edit",
                "unit_price": "0.04",
            },
        )
        job = create_frozen_job(db_session, user)

        model = job.renderer_config_snapshot_json["model"]
        assert model == {
            "config_id": entity.id,  # A9:worker 按主键回取实体拿密钥重建 renderer
            "protocol": entity.protocol,
            "model": entity.model_id,
            "params": entity.parameters_json,
            "unit_price": "0.04",
        }
        assert job.renderer_config_snapshot_json["render_mode"] == "edit"

    def test_refiner_is_null_when_not_configured(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        seed_default_ai_model(db_session)
        job = create_frozen_job(db_session, user)
        assert job.renderer_config_snapshot_json["refiner"] is None

    def test_quality_thresholds_match_creation_settings(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        seed_default_ai_model(db_session)
        job = create_frozen_job(db_session, user)

        assert job.renderer_config_snapshot_json["quality"] == {
            "config_version": QUALITY_CONFIG_V1,
            "blank_min_variance": 16.0,
            "blank_max_single_color_ratio": 0.92,
            "min_width": 256,
            "min_height": 256,
            "require_public_url": True,
        }
        assert job.renderer_config_snapshot_json["quality_vlm"]["status"] == "disabled"

    def test_size_contract_derived_from_model_image_size(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        seed_default_ai_model(
            db_session,
            parameters={"image_size": "2048*1024", "render_mode": "reference"},
        )
        job = create_frozen_job(db_session, user)

        size_contract = job.renderer_config_snapshot_json["size_contract"]
        assert size_contract["requested_output"] == [2048, 1024]
        assert size_contract["logical_viewport"] == [1280, 640]
        assert size_contract["provider_input"] == [1280, 640]
        assert size_contract["resize_policy_version"] == RESIZE_POLICY_V1

    def test_size_contract_falls_back_to_square_without_image_size(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        seed_default_ai_model(db_session)  # 默认 parameters 无 image_size
        job = create_frozen_job(db_session, user)

        size_contract = job.renderer_config_snapshot_json["size_contract"]
        assert size_contract["requested_output"] == [1280, 1280]
        assert size_contract["logical_viewport"] == [1280, 1280]

    def test_snapshot_is_json_serializable(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        seed_default_ai_model(db_session)
        job = create_frozen_job(db_session, user)
        json.dumps(job.renderer_config_snapshot_json)

    def test_snapshot_contains_no_secret(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        seed_default_ai_model(db_session)
        job = create_frozen_job(db_session, user)

        serialized = json.dumps(job.renderer_config_snapshot_json)
        assert "api_key" not in serialized
        assert "ciphertext" not in serialized
        for value in _walk_strings(job.renderer_config_snapshot_json):
            assert value != "test-default-ai-key"


class TestFreezeCapturesCreationTimeConfig:
    """冻结值必须取创建时刻的 effective 配置——之后的运营变更不回溯影响已建任务。"""

    def test_freezes_effective_styles_refiner_and_quality_at_creation(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        seed_default_ai_model(db_session)
        seed_refiner_model(db_session)
        write_rendering_overrides(
            db_session,
            {
                "render_control_map_style": "solid",
                "render_furniture_control_style": "wireframe",
                "render_refiner_model_name": "refiner-pro",
            },
        )

        job = create_frozen_job(db_session, user)

        snapshot = job.renderer_config_snapshot_json
        assert snapshot["control_map_style"] == "solid"
        assert snapshot["furniture_control_style"] == "wireframe"
        assert snapshot["refiner"] == {
            "config_id": "refiner-model-001",
            "protocol": "openai_images",
            "model": "refiner-image-1",
            "params": {"image_size": "1024*768", "unit_price": "0.02"},
            "unit_price": "0.02",
        }

    def test_refiner_missing_degrades_to_none(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        # 运营配了精修名但模型不存在:与 worker 同语义降级为单模型,不阻断建单
        seed_default_ai_model(db_session)
        write_rendering_overrides(
            db_session, {"render_refiner_model_name": "no-such-model"}
        )

        job = create_frozen_job(db_session, user)

        assert job.renderer_config_snapshot_json["refiner"] is None

    def test_quality_vlm_is_frozen_from_creation_time_config(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        seed_default_ai_model(db_session)
        quality_model = seed_quality_vlm_model(db_session)
        write_rendering_overrides(
            db_session, {"render_quality_model_name": quality_model.name}
        )

        job = create_frozen_job(db_session, user)

        assert job.renderer_config_snapshot_json["quality_vlm"] == {
            "config_version": "quality-vlm-config-v1",
            "policy_version": "q3-semantic-shadow-v2",
            "status": "ready",
            "model": {
                "config_id": quality_model.id,
                "protocol": "ali_multimodal",
                "model": "qwen-vl-max",
                "params": quality_model.parameters_json,
                "unit_price": "0.01",
            },
            "capabilities": {
                "supports_multi_image": True,
                "supports_structured_json": True,
                "max_images": 4,
                "max_pixels_per_image": 1048576,
                "region": "cn-beijing",
            },
        }

    def test_later_admin_change_does_not_mutate_frozen_job(
        self,
        db_session: Session,
        user: db_models.User,
    ) -> None:
        seed_default_ai_model(db_session)
        job = create_frozen_job(db_session, user)
        frozen_before = json.loads(json.dumps(job.renderer_config_snapshot_json))

        write_rendering_overrides(
            db_session,
            {
                "render_control_map_style": "semantic",
                "render_furniture_control_style": "filled",
            },
        )

        reloaded = db_session.get(db_models.RenderJob, job.id)
        assert reloaded is not None
        assert reloaded.renderer_config_snapshot_json == frozen_before
        assert reloaded.renderer_config_snapshot_json["control_map_style"] == "lineart"
