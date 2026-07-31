"""quality worker 异步 shadow 集成测试(阶段 B1 / Task B1.6,设计 §4/§5.4/§10)。

钉住的契约:

- 端到端:真实 pipeline 产出的资产 → ``process_quality_evaluation`` 产出
  **一份**合并的 deterministic 报告(Q0+Q1+Q2 issues/metrics/rule_versions
  合一,decision 取最差),provenance 挂接报告引用;对 pipeline 补齐全量
  留痕的在线资产,Q0 不再报 quality_input_provenance_missing;
- 幂等:同一事件重复投递返回既有报告,不产生重复行、不重复挂 provenance;
- 过期任务:评测期间资产 content_hash 变化 → 不写 provenance(报告已落库,
  评测结论仍属被评测字节),不撞库重试;
- 竞态回退:save_report 的 flush 时唯一冲突(预置报告 + 会话过期使
  pre-SELECT 未命中)→ IntegrityError 回退返回既有行,会话仍可用
  (B1.2 评审 minor #1 遗留的强制覆盖);
- 失败隔离:评测爆炸不改 asset status/selected、scene/job 状态、配额账本
  与通知字段;爆炸经 outbox dispatcher 走退避重试、上限后 failed;
- 死信:资产/场景/job 已不存在 → 干净收敛(不重抛,不制造重试风暴);
- outbox:派发处理器注册、事件 pending→published 生命周期;
- P1 回归:声明 hash ≠ 实际字节 hash 时合并取实际值、FAIL 报告落库
  (合并器曾 ValueError 吞报告);同源 hash 冲突(Q1 vs Q2 实际值、
  quality_config_hash)仍显式 ValueError;存储读取失败(字节缺、对象
  路径在)产出 quality_technical_bytes_unavailable 的 FAIL 报告而非 PASS;
- P1-2 原子可见性:资产、generation attempt 终态/关联与质量事件同一事务
  提交；worker 通过 asset provenance 的显式 generation attempt 锚点解析，
  legacy 资产无 attempt 时仍如实报告 quality_input_provenance_missing。
"""

import hashlib
import io
import json
import random
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import create_engine, delete, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

import app.workers.quality_tasks as quality_tasks
from app.core import secret_crypto
from app.core.storage import StorageDownload, StorageObject
from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.floorplans.service import FloorPlanService
from app.domains.identity.models import Tenant
from app.domains.outbox import dispatcher as outbox_dispatcher
from app.domains.outbox.models import OutboxEvent
from app.domains.quotas.service import QuotaService
from app.domains.rendering import error_codes
from app.domains.rendering.config_freeze import (
    Q3_SEMANTIC_POLICY_V1,
    Q3_SEMANTIC_POLICY_VERSION,
    QUALITY_VLM_CONFIG_V1,
    QUALITY_VLM_READY,
)
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.pipeline import RenderPipeline, _layout_from_spec
from app.domains.rendering.quality_report import (
    DECISION_FAIL,
    DECISION_PASS,
    INPUT_HASH_FIELDS,
    INPUT_HASH_UNKNOWN_PLACEHOLDER,
    POLICY_VERSION_Q0_Q2_SHADOW_V1,
    QUALITY_REPORT_SCHEMA_VERSION,
    REPORT_TYPE_DETERMINISTIC,
    QualityReportV1,
    canonical_json_sha256,
    derive_quality_input_hash,
)
from app.domains.rendering.quality_service import (
    QualityReportService,
    report_from_row,
)
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderJobStatus,
    RenderSceneStatus,
)
from app.domains.rendering.semantic_quality import SemanticQualityReportV1
from app.domains.rendering.service import RenderJobService
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.rendering.viewport_contract import (
    CAMERA_VIEWPORT_OUTPUT_SIZE,
    build_camera_viewport_contract,
)
from app.domains.scenes.canonical import with_content_hash
from app.domains.scenes.schemas_v2 import SceneSpecV2
from app.domains.scenes.service import SceneSpecSnapshotService
from app.integrations.ai_render.base import AiRenderRequest, AiRenderResult
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.integrations.quality_vlm.base import (
    Q3_PROMPT_TEMPLATE_V1,
    Q3_PROMPT_TEMPLATE_V3,
    QualityVlmError,
    QualityVlmResponseInvalidError,
    QualityVlmResult,
    QualityVlmTransientError,
)

TENANT_ID = "tenant-quality-worker"


def _png_bytes(
    seed: int = 7,
    width: int = CAMERA_VIEWPORT_OUTPUT_SIZE[0],
    height: int = CAMERA_VIEWPORT_OUTPUT_SIZE[1],
) -> bytes:
    """确定性非空白 PNG:随机渐变带(种子固定),直方图方差远离 blank 阈值。"""
    rng = random.Random(seed)
    image = Image.new("RGB", (width, height))
    base = tuple(rng.randint(0, 255) for _ in range(3))
    for y in range(height):
        shade = y * 255 // height
        image.paste(
            (
                (base[0] + shade) % 256,
                (base[1] + 2 * shade) % 256,
                (base[2] + 3 * shade) % 256,
            ),
            (0, y, width, y + 1),
        )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


ASSET_BYTES = _png_bytes()


class FakeRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        pass


class PngRenderAdapter:
    """返回真实 960×1280 PNG 字节，与冻结的 3:4 竖版视口同画幅。"""

    protocol = "ali_multimodal"

    def __init__(self, payload: bytes = ASSET_BYTES) -> None:
        self.payload = payload

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        return AiRenderResult(
            image_url=f"openai://images/{request.scene_id}",
            image_bytes=self.payload,
            mime_type="image/png",
            width=CAMERA_VIEWPORT_OUTPUT_SIZE[0],
            height=CAMERA_VIEWPORT_OUTPUT_SIZE[1],
            provider_request_id=f"openai-{request.scene_id}",
        )


class _MemStorage:
    """内存对象存储:open_object 支持 worker 侧字节回放。"""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, bytes]] = {}

    def open_object(self, path: str) -> StorageDownload:
        content_type, data = self.objects[path]
        return StorageDownload(
            body=io.BytesIO(data),
            content_type=content_type,
            content_length=len(data),
        )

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
        self.objects[path] = (content_type, data)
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
    event.listens_for(engine, "connect")(
        lambda dbapi_conn, _: dbapi_conn.execute("PRAGMA foreign_keys=ON")
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _bind_sessionlocal(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """worker 的 SessionLocal 绑到测试会话(与 tests/workers 既定隔离方式一致)。"""
    monkeypatch.setattr(quality_tasks, "SessionLocal", lambda: db_session)


@pytest.fixture(autouse=True)
def _seed_default_model(db_session: Session) -> None:
    if db_session.get(Tenant, TENANT_ID) is None:
        db_session.add(
            Tenant(
                id=TENANT_ID,
                code=TENANT_ID,
                name="Quality worker test tenant",
            )
        )
    if db_session.get(AiModelConfig, "model-quality-worker") is None:
        db_session.add(
            AiModelConfig(
                id="model-quality-worker",
                tenant_id=TENANT_ID,
                name="Default quality worker",
                provider_preset="aliyun",
                protocol="ali_multimodal",
                endpoint_mode="base_url",
                endpoint="https://api.example.com/v1",
                model_id="wan2.7-image-pro",
                api_key_ciphertext=secret_crypto.encrypt("stored-key"),
                parameters_json={"image_size": "1024x1024"},
                is_default=True,
                verification_status="passed",
            )
        )
        db_session.commit()


@pytest.fixture
def user(db_session: Session) -> db_models.User:
    user = db_models.User(id="user-quality-worker", openid="openid-quality-worker")
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture
def storage() -> _MemStorage:
    return _MemStorage()


def _render_one_asset(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    *,
    payload: bytes = ASSET_BYTES,
    renderer: PngRenderAdapter | None = None,
    model_protocol: str | None = None,
) -> dict[str, object]:
    """真实 pipeline 跑一个场景到成功,返回 job/scene/asset 对象。

    保留建单生成的首个场景及其 SceneSpec 冻结(SCENE-002 生产在线路径),
    只删除多余场景——quality worker 的 Q0 回放上下文依赖这条冻结链；
    当前合同要求完整用户相机和 SceneSpec V2，测试不再提供解除冻结的旧回退。
    renderer 可替换渲染适配器(默认 ali_multimodal 多图协议);
    model_protocol 在建单后改写冻结快照与模型配置的 protocol——单图协议
    变体用它把整条链路(pipeline 降级 + worker 回放)切到同一协议。
    """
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
            structure_room_ids=["843"],
            room_cameras=[{
                "room_id": "843",
                "eye_x_mm": -17800,
                "eye_y_mm": -1700,
                "target_x_mm": -14500,
                "target_y_mm": 500,
                "eye_height_mm": 1600,
                "target_height_mm": 1000,
                "fov_horizontal_deg": 65,
            }],
        ),
        tenant_id=TENANT_ID,
    )
    existing_scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job.id)
    ).all()
    for scene in existing_scenes[1:]:
        db_session.delete(scene)
    db_session.flush()
    if model_protocol is not None:
        job_row = db_session.get(db_models.RenderJob, job.id)
        assert job_row is not None
        snapshot = dict(job_row.renderer_config_snapshot_json or {})
        snapshot["model"] = {**(snapshot.get("model") or {}), "protocol": model_protocol}
        job_row.renderer_config_snapshot_json = snapshot
        model_config = db_session.get(AiModelConfig, "model-quality-worker")
        assert model_config is not None
        model_config.protocol = model_protocol
    db_session.commit()

    job_row = db_session.get(db_models.RenderJob, job.id)
    assert job_row is not None
    frozen = job_row.renderer_config_snapshot_json or {}
    RenderPipeline(
        db_session=db_session,
        renderer=renderer if renderer is not None else PngRenderAdapter(payload),
        storage=storage,
        control_map_style=str(frozen.get("control_map_style", "solid")),
        furniture_control_style=str(
            frozen.get("furniture_control_style", "none")
        ),
        render_mode=str(frozen.get("render_mode", "reference")),
    ).run(job.id)

    scene = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job.id)
    ).one()
    asset = db_session.scalars(
        select(db_models.RenderAsset).where(db_models.RenderAsset.render_scene_id == scene.id)
    ).one()
    return {"job": job, "scene": scene, "asset": asset}


def _payload(graph: dict[str, object]) -> dict[str, str]:
    scene = graph["scene"]
    asset = graph["asset"]
    assert isinstance(scene, db_models.RenderScene)
    assert isinstance(asset, db_models.RenderAsset)
    return {
        "tenant_id": TENANT_ID,
        "render_scene_id": scene.id,
        "render_asset_id": asset.id,
    }


def _reports(db_session: Session) -> list[db_models.RenderQualityReport]:
    return db_session.scalars(select(db_models.RenderQualityReport)).all()


def _enable_q3_quality_model(db_session: Session, graph: dict[str, object]) -> None:
    scene = graph["scene"]
    assert isinstance(scene, db_models.RenderScene)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None
    model = AiModelConfig(
        id="model-q3-quality-worker",
        tenant_id=TENANT_ID,
        name="Q3 quality worker",
        provider_preset="aliyun",
        protocol="ali_multimodal",
        endpoint_mode="base_url",
        endpoint="https://quality.example/v1",
        model_id="qwen-vl-max",
        api_key_ciphertext=secret_crypto.encrypt("q3-key"),
        parameters_json={
            "timeout_seconds": 30,
            "quality_vlm": {
                "supports_multi_image": True,
                "supports_structured_json": True,
                "max_images": 4,
                "max_pixels_per_image": 1048576,
                "region": "cn-beijing",
            },
        },
        is_default=False,
        verification_status="passed",
    )
    db_session.add(model)
    snapshot = dict(job.renderer_config_snapshot_json or {})
    snapshot["quality_vlm"] = {
        "config_version": QUALITY_VLM_CONFIG_V1,
        "policy_version": Q3_SEMANTIC_POLICY_VERSION,
        "status": QUALITY_VLM_READY,
        "model": {
            "config_id": model.id,
            "protocol": model.protocol,
            "model": model.model_id,
            "params": model.parameters_json,
            "unit_price": None,
        },
        "capabilities": dict(model.parameters_json["quality_vlm"]),
    }
    job.renderer_config_snapshot_json = snapshot
    db_session.commit()


def test_q3_prompt_template_follows_frozen_policy_version() -> None:
    assert (
        quality_tasks._q3_prompt_template_version(
            {"policy_version": Q3_SEMANTIC_POLICY_V1}
        )
        == Q3_PROMPT_TEMPLATE_V1
    )
    assert (
        quality_tasks._q3_prompt_template_version(
            {"policy_version": Q3_SEMANTIC_POLICY_VERSION}
        )
        == Q3_PROMPT_TEMPLATE_V3
    )


def _q3_pass_report() -> SemanticQualityReportV1:
    return SemanticQualityReportV1(
        room_type_match=True,
        visible_opening_recall=1.0,
        unexpected_opening_count=0,
        opening_position_match=True,
        core_furniture_recall=1.0,
        furniture_position_match=True,
        camera_composition_match=True,
        wireframe_or_placeholder_detected=False,
        severe_structure_drift=False,
        aesthetic_score=0.8,
        confidence=0.9,
        issues=(),
        decision=DECISION_PASS,
    )


# ---------------------------------------------------------------------------
# 端到端:报告合并、落库、provenance 挂接
# ---------------------------------------------------------------------------


def test_worker_produces_merged_report_and_attaches_provenance(
    db_session: Session, user: db_models.User, storage: _MemStorage
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    asset = graph["asset"]
    assert isinstance(asset, db_models.RenderAsset)

    quality_tasks.run_quality_evaluation(
        _payload(graph), db_session=db_session, storage=storage
    )

    rows = _reports(db_session)
    assert len(rows) == 1
    row = rows[0]
    assert row.report_type == REPORT_TYPE_DETERMINISTIC
    assert row.schema_version == QUALITY_REPORT_SCHEMA_VERSION
    assert row.policy_version == POLICY_VERSION_Q0_Q2_SHADOW_V1
    assert row.mode == "shadow"
    assert row.decision == DECISION_PASS
    assert row.render_asset_id == asset.id
    assert row.source_attempt_id is None
    # 合并报告:三族规则版本齐全,input 六分量完整且非占位
    assert {"q0_reconciliation", "q1_technical", "q2_artifacts"} <= set(
        row.rule_versions_json
    )
    assert set(row.input_hashes_json) == set(INPUT_HASH_FIELDS)
    assert all(
        value != INPUT_HASH_UNKNOWN_PLACEHOLDER
        for value in row.input_hashes_json.values()
    )
    # input_hash 从报告 input_hashes 按固定顺序派生(装配统一项 2)
    assert row.input_hash == derive_quality_input_hash(report_from_row(row))
    # runtime 留痕:Pillow 版本在列(B1.4 评审遗留),不得含 URL/密钥材料
    runtime = row.runtime_version_json or {}
    assert runtime.get("pillow")
    assert "assets.test" not in json.dumps(runtime)

    # 对补齐全量留痕的在线资产,Q0 不得再报 provenance missing(装配统一项 3)
    issue_codes = [entry["code"] for entry in row.issues_json]
    assert error_codes.QUALITY_INPUT_PROVENANCE_MISSING not in issue_codes

    # provenance 挂接:引用字段齐,既有键(control_maps_sent)保留
    db_session.refresh(asset)
    provenance = asset.provenance_manifest_json or {}
    refs = provenance.get("quality_reports") or []
    assert [ref["id"] for ref in refs] == [row.id]
    ref = refs[0]
    assert ref["report_hash"] == row.report_hash
    assert ref["decision"] == row.decision
    assert ref["type"] == REPORT_TYPE_DETERMINISTIC
    assert ref["schema_version"] == QUALITY_REPORT_SCHEMA_VERSION
    assert ref["policy_version"] == POLICY_VERSION_Q0_Q2_SHADOW_V1
    assert provenance.get("control_maps_sent")


# ---------------------------------------------------------------------------
# B2.5: Q3 write-ahead attempt, idempotency and shadow isolation
# ---------------------------------------------------------------------------


def test_q3_write_ahead_attempt_is_idempotent_and_preserves_delivery_state(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    _enable_q3_quality_model(db_session, graph)
    scene = graph["scene"]
    asset = graph["asset"]
    assert isinstance(scene, db_models.RenderScene)
    assert isinstance(asset, db_models.RenderAsset)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None
    delivery_state = (scene.status, scene.selected_asset_id, job.status)
    calls: list[str] = []

    class RecordingAdapter:
        def evaluate(self, request: object) -> QualityVlmResult:
            assert db_session.scalar(
                select(db_models.RenderQualityReport).where(
                    db_models.RenderQualityReport.report_type == "deterministic"
                )
            ) is not None
            attempt = db_session.scalar(
                select(db_models.RenderAttempt).where(
                    db_models.RenderAttempt.attempt_type == "quality_vlm"
                )
            )
            assert attempt is not None
            assert attempt.status == "RUNNING"  # provider sees the committed write-ahead row
            calls.append(attempt.id)
            return QualityVlmResult(
                report=_q3_pass_report(),
                provider_request_id="q3-provider-request",
                usage_json={"input_tokens": 12, "output_tokens": 3},
                response_hash="f" * 64,
            )

    monkeypatch.setattr(
        quality_tasks,
        "build_quality_vlm_adapter",
        lambda **kwargs: RecordingAdapter(),
    )

    quality_tasks.run_quality_evaluation(_payload(graph), db_session=db_session, storage=storage)
    quality_tasks.run_quality_evaluation(_payload(graph), db_session=db_session, storage=storage)

    attempts = db_session.scalars(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.attempt_type == "quality_vlm"
        )
    ).all()
    assert len(attempts) == 1
    attempt = attempts[0]
    assert attempt.status == "SUCCEEDED"
    assert attempt.provider_request_id == "q3-provider-request"
    assert attempt.usage_json == {"input_tokens": 12, "output_tokens": 3}
    assert calls == [attempt.id]

    semantic_rows = db_session.scalars(
        select(db_models.RenderQualityReport).where(
            db_models.RenderQualityReport.report_type == "semantic"
        )
    ).all()
    assert len(semantic_rows) == 1
    assert semantic_rows[0].source_attempt_id == attempt.id
    assert semantic_rows[0].decision == DECISION_PASS
    policy_normalization = (
        semantic_rows[0].runtime_version_json or {}
    )["q3_policy_normalization"]
    assert policy_normalization["provider_decision"] == "PASS"
    assert policy_normalization["raw_observation"] == {
        "wireframe_or_placeholder_detected": False,
        "wireframe_issue_present": False,
        "wireframe_issue_confidences": [],
    }
    with pytest.raises(IntegrityError):
        db_session.execute(
            delete(db_models.RenderAttempt).where(db_models.RenderAttempt.id == attempt.id)
        )
        db_session.commit()
    db_session.rollback()
    db_session.refresh(asset)
    report_refs = (asset.provenance_manifest_json or {}).get("quality_reports") or []
    assert {entry["type"] for entry in report_refs} == {"deterministic", "semantic"}
    db_session.refresh(scene)
    db_session.refresh(job)
    assert (scene.status, scene.selected_asset_id, job.status) == delivery_state


@pytest.mark.parametrize(
    ("error_type", "error_code"),
    [
        (QualityVlmError, error_codes.QUALITY_VLM_RESPONSE_INVALID),
        (QualityVlmTransientError, error_codes.QUALITY_VLM_TIMEOUT),
    ],
)
def test_q3_provider_failure_converges_to_failed_attempt_and_unknown_report(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[QualityVlmError],
    error_code: str,
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    _enable_q3_quality_model(db_session, graph)
    scene = graph["scene"]
    asset = graph["asset"]
    assert isinstance(scene, db_models.RenderScene)
    assert isinstance(asset, db_models.RenderAsset)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None
    delivery_state = (scene.status, scene.selected_asset_id, job.status)

    class InvalidResponseAdapter:
        def evaluate(self, request: object) -> QualityVlmResult:
            raise error_type(error_code, "provider failed")

    monkeypatch.setattr(
        quality_tasks,
        "build_quality_vlm_adapter",
        lambda **kwargs: InvalidResponseAdapter(),
    )
    quality_tasks.run_quality_evaluation(_payload(graph), db_session=db_session, storage=storage)

    attempt = db_session.scalar(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.attempt_type == "quality_vlm"
        )
    )
    assert attempt is not None
    assert attempt.status == "FAILED"
    assert attempt.error_code == error_code
    report = db_session.scalar(
        select(db_models.RenderQualityReport).where(
            db_models.RenderQualityReport.source_attempt_id == attempt.id
        )
    )
    assert report is not None
    assert report.decision == "UNKNOWN"
    assert report.metrics_json["unknown_reason"]["value"] in {
        "response_invalid",
        "provider_unavailable",
    }
    assert (report.runtime_version_json or {}).get("quality_vlm_error_code") == error_code
    db_session.refresh(scene)
    db_session.refresh(job)
    assert (scene.status, scene.selected_asset_id, job.status) == delivery_state


def test_q3_response_invalid_retries_once_with_independent_write_ahead_attempt(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    _enable_q3_quality_model(db_session, graph)
    scene = graph["scene"]
    asset = graph["asset"]
    assert isinstance(scene, db_models.RenderScene)
    assert isinstance(asset, db_models.RenderAsset)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None
    delivery_state = (scene.status, scene.selected_asset_id, job.status)
    calls: list[str] = []

    class FlakyStrictJsonAdapter:
        def evaluate(self, request: object) -> QualityVlmResult:
            attempts = db_session.scalars(
                select(db_models.RenderAttempt)
                .where(db_models.RenderAttempt.attempt_type == "quality_vlm")
                .order_by(db_models.RenderAttempt.attempt_no)
            ).all()
            assert len(attempts) == len(calls) + 1
            assert attempts[-1].status == "RUNNING"
            calls.append(attempts[-1].id)
            if len(calls) == 1:
                raise QualityVlmResponseInvalidError(
                    "strict JSON failed",
                    response_hash="a" * 64,
                    provider_request_id="invalid-request",
                    usage_json={"input_tokens": 11, "output_tokens": 2},
                )
            return QualityVlmResult(
                report=_q3_pass_report(),
                provider_request_id="valid-request",
                usage_json={"input_tokens": 12, "output_tokens": 3},
                response_hash="b" * 64,
            )

    monkeypatch.setattr(
        quality_tasks,
        "build_quality_vlm_adapter",
        lambda **kwargs: FlakyStrictJsonAdapter(),
    )
    quality_tasks.run_quality_evaluation(_payload(graph), db_session=db_session, storage=storage)

    attempts = db_session.scalars(
        select(db_models.RenderAttempt)
        .where(db_models.RenderAttempt.attempt_type == "quality_vlm")
        .order_by(db_models.RenderAttempt.attempt_no)
    ).all()
    assert [attempt.status for attempt in attempts] == ["FAILED", "SUCCEEDED"]
    assert [attempt.error_code for attempt in attempts] == [
        error_codes.QUALITY_VLM_RESPONSE_INVALID,
        None,
    ]
    assert attempts[0].provider_request_id == "invalid-request"
    assert attempts[0].usage_json == {"input_tokens": 11, "output_tokens": 2}
    assert attempts[0].output_manifest_hash == "a" * 64
    assert attempts[1].provider_request_id == "valid-request"
    semantic_report = db_session.scalar(
        select(db_models.RenderQualityReport).where(
            db_models.RenderQualityReport.report_type == "semantic"
        )
    )
    assert semantic_report is not None
    assert semantic_report.source_attempt_id == attempts[1].id
    assert calls == [attempt.id for attempt in attempts]
    db_session.refresh(scene)
    db_session.refresh(job)
    assert (scene.status, scene.selected_asset_id, job.status) == delivery_state


def test_q3_v1_snapshot_does_not_retry_invalid_response(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    _enable_q3_quality_model(db_session, graph)
    scene = graph["scene"]
    assert isinstance(scene, db_models.RenderScene)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None
    snapshot = dict(job.renderer_config_snapshot_json or {})
    quality_vlm_snapshot = dict(snapshot["quality_vlm"])
    quality_vlm_snapshot["policy_version"] = Q3_SEMANTIC_POLICY_V1
    snapshot["quality_vlm"] = quality_vlm_snapshot
    job.renderer_config_snapshot_json = snapshot
    db_session.commit()
    calls = 0

    class InvalidStrictJsonAdapter:
        def evaluate(self, request: object) -> QualityVlmResult:
            nonlocal calls
            calls += 1
            raise QualityVlmResponseInvalidError(
                "strict JSON failed",
                response_hash="c" * 64,
                provider_request_id="legacy-invalid-request",
                usage_json={"input_tokens": 11, "output_tokens": 2},
            )

    monkeypatch.setattr(
        quality_tasks,
        "build_quality_vlm_adapter",
        lambda **kwargs: InvalidStrictJsonAdapter(),
    )
    quality_tasks.run_quality_evaluation(_payload(graph), db_session=db_session, storage=storage)

    attempts = db_session.scalars(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.attempt_type == "quality_vlm"
        )
    ).all()
    assert len(attempts) == 1
    assert attempts[0].status == "FAILED"
    assert attempts[0].error_code == error_codes.QUALITY_VLM_RESPONSE_INVALID
    assert calls == 1


def test_q3_fresh_running_attempt_retries_without_recalling_provider(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    _enable_q3_quality_model(db_session, graph)

    class CrashingAdapter:
        def evaluate(self, request: object) -> QualityVlmResult:
            raise KeyboardInterrupt

    monkeypatch.setattr(
        quality_tasks,
        "build_quality_vlm_adapter",
        lambda **kwargs: CrashingAdapter(),
    )
    with pytest.raises(KeyboardInterrupt):
        quality_tasks.run_quality_evaluation(
            _payload(graph), db_session=db_session, storage=storage
        )

    running = db_session.scalar(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.attempt_type == "quality_vlm"
        )
    )
    assert running is not None
    assert running.status == "RUNNING"

    class MustNotRunAdapter:
        def evaluate(self, request: object) -> QualityVlmResult:
            pytest.fail("replayed Q3 input must not issue a second provider call")

    monkeypatch.setattr(
        quality_tasks,
        "build_quality_vlm_adapter",
        lambda **kwargs: MustNotRunAdapter(),
    )
    with pytest.raises(quality_tasks.QualityVlmAttemptInProgressError):
        quality_tasks.run_quality_evaluation(
            _payload(graph), db_session=db_session, storage=storage
        )

    db_session.refresh(running)
    assert running.status == "RUNNING"
    assert running.error_code is None
    report = db_session.scalar(
        select(db_models.RenderQualityReport).where(
            db_models.RenderQualityReport.source_attempt_id == running.id
        )
    )
    assert report is None


def test_q3_stale_running_attempt_settles_unknown_without_recalling_provider(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    _enable_q3_quality_model(db_session, graph)

    class CrashingAdapter:
        def evaluate(self, request: object) -> QualityVlmResult:
            raise KeyboardInterrupt

    monkeypatch.setattr(
        quality_tasks,
        "build_quality_vlm_adapter",
        lambda **kwargs: CrashingAdapter(),
    )
    with pytest.raises(KeyboardInterrupt):
        quality_tasks.run_quality_evaluation(
            _payload(graph), db_session=db_session, storage=storage
        )
    running = db_session.scalar(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.attempt_type == "quality_vlm"
        )
    )
    assert running is not None
    running.started_at = datetime.now(UTC) - timedelta(minutes=10)
    db_session.commit()

    class MustNotRunAdapter:
        def evaluate(self, request: object) -> QualityVlmResult:
            pytest.fail("stale Q3 replay must not issue a second provider call")

    monkeypatch.setattr(
        quality_tasks,
        "build_quality_vlm_adapter",
        lambda **kwargs: MustNotRunAdapter(),
    )
    quality_tasks.run_quality_evaluation(
        _payload(graph), db_session=db_session, storage=storage
    )

    db_session.refresh(running)
    assert running.status == "FAILED"
    assert running.error_code == quality_tasks.QUALITY_VLM_INTERRUPTED
    report = db_session.scalar(
        select(db_models.RenderQualityReport).where(
            db_models.RenderQualityReport.source_attempt_id == running.id
        )
    )
    assert report is not None
    assert report.decision == "UNKNOWN"


# ---------------------------------------------------------------------------
# P1-2:质量事件先于 attempt.asset_id 提交的时序窗
# ---------------------------------------------------------------------------


def _capture_log_events(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    """替换 quality_tasks 的 log_event 为收集器,返回捕获的事件载荷列表。"""
    captured: list[dict[str, object]] = []

    def recording_log_event(event_name: str, **fields: object) -> None:
        captured.append({"event": event_name, **fields})

    monkeypatch.setattr(quality_tasks, "log_event", recording_log_event)
    return captured


def test_worker_race_attempt_asset_id_not_yet_committed(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
) -> None:
    """P1-2:worker 可见 selected 资产时，同事务的 attempt 终态/关联也已可见。

    这条不变量替代过去按“本场景最近终态 generation attempt”的猜测回退。
    质量事件只能在 commit 后派发，因此消费端无需也不得修复半提交状态。
    """
    graph = _render_one_asset(db_session, user, storage)
    asset = graph["asset"]
    assert isinstance(asset, db_models.RenderAsset)
    attempt = db_session.scalar(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.asset_id == asset.id,
            db_models.RenderAttempt.attempt_type == "generation",
        )
    )
    assert attempt is not None
    assert attempt.status == "SUCCEEDED"
    assert attempt.asset_id == asset.id
    assert (asset.provenance_manifest_json or {}).get("generation_attempt_id") == attempt.id

    quality_tasks.run_quality_evaluation(
        _payload(graph), db_session=db_session, storage=storage
    )

    rows = _reports(db_session)
    assert len(rows) == 1
    row = rows[0]
    assert row.decision == DECISION_PASS, row.issues_json
    issue_codes = [entry["code"] for entry in row.issues_json]
    assert error_codes.QUALITY_INPUT_PROVENANCE_MISSING not in issue_codes


def test_worker_legacy_asset_without_attempt_still_reports_missing(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
) -> None:
    """真缺失(B1.6 前的 legacy 资产:无任何 attempt)仍报 provenance missing。"""
    graph = _render_one_asset(db_session, user, storage)
    asset = graph["asset"]
    assert isinstance(asset, db_models.RenderAsset)
    for attempt in db_session.scalars(select(db_models.RenderAttempt)).all():
        db_session.delete(attempt)
    db_session.commit()

    quality_tasks.run_quality_evaluation(
        _payload(graph), db_session=db_session, storage=storage
    )

    rows = _reports(db_session)
    assert len(rows) == 1
    issue_codes = [entry["code"] for entry in rows[0].issues_json]
    assert error_codes.QUALITY_INPUT_PROVENANCE_MISSING in issue_codes


# ---------------------------------------------------------------------------
# P2:质量队列等待时长埋点(queue_wait_ms)
# ---------------------------------------------------------------------------


def test_worker_logs_queue_wait_ms_from_event_created_at(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P2 埋点:载荷带 outbox 事件 created_at(直投路径于提交时写入,
    beat 重投复用同值)→ 完成日志含 queue_wait_ms(事件入队 → worker
    开始评测);缺/坏字段 → None,不阻断评测。该指标衡量分钟级最终一致
    性,明确不计入渲染主链 P95(见模块 docstring)。"""
    graph = _render_one_asset(db_session, user, storage)
    payload = _payload(graph)
    payload["event_created_at"] = (
        datetime.now(UTC) - timedelta(milliseconds=1500)
    ).isoformat()
    captured = _capture_log_events(monkeypatch)

    quality_tasks.run_quality_evaluation(payload, db_session=db_session, storage=storage)

    completed = [
        entry for entry in captured if entry.get("event") == "quality.report.completed"
    ]
    assert len(completed) == 1
    queue_wait_ms = completed[0]["queue_wait_ms"]
    assert isinstance(queue_wait_ms, int)
    assert queue_wait_ms >= 1400  # 留出评测耗时窗


def test_worker_queue_wait_ms_none_without_event_created_at(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """无 event_created_at(手工回放/旧载荷)→ queue_wait_ms=None,评测照常。"""
    graph = _render_one_asset(db_session, user, storage)
    captured = _capture_log_events(monkeypatch)

    quality_tasks.run_quality_evaluation(
        _payload(graph), db_session=db_session, storage=storage
    )

    completed = [
        entry for entry in captured if entry.get("event") == "quality.report.completed"
    ]
    assert len(completed) == 1
    assert completed[0]["queue_wait_ms"] is None


def test_direct_dispatch_enriches_payload_with_event_created_at(
    db_session: Session, user: db_models.User, storage: _MemStorage
) -> None:
    """直投路径(pipeline._commit_succeeded_asset)落库的 outbox 事件载荷
    自带 event_created_at——beat 重投同源复用,两端埋点基准一致。"""
    _render_one_asset(db_session, user, storage)
    event_row = db_session.scalar(
        select(OutboxEvent).where(
            OutboxEvent.event_type == "render_asset.quality_requested"
        )
    )
    assert event_row is not None
    assert event_row.payload.get("event_created_at")
    # 与行 created_at 同值(提交时刻),beat 重投不再改写
    assert event_row.created_at is not None
    payload_created = datetime.fromisoformat(event_row.payload["event_created_at"])
    row_created = event_row.created_at
    if row_created.tzinfo is None:
        row_created = row_created.replace(tzinfo=UTC)
    assert abs((payload_created - row_created).total_seconds()) < 1


def test_worker_redelivery_is_idempotent(
    db_session: Session, user: db_models.User, storage: _MemStorage
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    payload = _payload(graph)

    quality_tasks.run_quality_evaluation(payload, db_session=db_session, storage=storage)
    quality_tasks.run_quality_evaluation(payload, db_session=db_session, storage=storage)

    rows = _reports(db_session)
    assert len(rows) == 1
    asset = graph["asset"]
    assert isinstance(asset, db_models.RenderAsset)
    db_session.refresh(asset)
    refs = (asset.provenance_manifest_json or {}).get("quality_reports") or []
    assert len(refs) == 1


def test_worker_stale_content_hash_skips_provenance_attach(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
) -> None:
    """资产内容变化后(重渲染新产物),旧事件不写 provenance、不爆重试。

    真实序列:第一版渲染成功(事件 E 生成、未消费)→ 用户调整完整冻结相机
    (重渲染的正常语义:输入已演进,新 input_hash 不与 260721 唯一约束
    冲突)→ 第二版渲染产出新资产(新字节、新
    content_hash)→ 迟到的 E 此时消费:报告仍属被评测旧字节(落库
    保留,唯一键含 asset_id 与新资产不冲突),旧资产的 provenance 挂接
    合法;selected/状态不被 shadow 回写(§10)。
    """
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    old_asset = graph["asset"]
    assert isinstance(scene, db_models.RenderScene)
    assert isinstance(old_asset, db_models.RenderAsset)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None
    old_event_payload = _payload(graph)

    # 用一份新的、完整的 SceneSpec V2 冻结用户相机模拟「用户调整视角后
    # 重新渲染」：只调整合法 FOV，保持原 eye/target 和结构/布局不变。
    # 新 viewport camera_hash 与 SceneSpec content_hash 会让 render_input_hash
    # 演进，从而不依赖已删除的 scene.camera_params/无快照回退。
    snapshot_service = SceneSpecSnapshotService(db_session)
    assert scene.scene_spec_snapshot_id is not None
    old_spec = snapshot_service.load_spec(
        tenant_id=TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    assert isinstance(old_spec, SceneSpecV2)
    old_viewport = old_spec.presentation.viewport_contract
    assert old_viewport is not None
    layout = _layout_from_spec(old_spec)
    assert layout is not None
    spatial_model = SpatialModelBuilder().build(
        structure_snapshot_source(job.structure_snapshot)
    )
    room = next(item for item in spatial_model.rooms if item.id == scene.structure_room_id)
    rerender_fov = old_viewport.fov_horizontal_deg + 1
    new_viewport = build_camera_viewport_contract(
        room=room,
        spatial_model=spatial_model,
        layout=layout,
        structure_hash=layout.structure_hash,
        layout_revision=layout.layout_revision,
        camera_preset_id=old_viewport.camera_preset_id,
        camera_xy=old_viewport.camera_xy,
        eye_height_mm=old_viewport.eye_mm.y,
        target_height_mm=old_viewport.target_mm.y,
        fov_horizontal_deg=rerender_fov,
    )
    old_camera = old_spec.presentation.camera
    new_camera = old_camera.model_copy(
        update={
            "fov_horizontal_deg": old_camera.fov_horizontal_deg.model_copy(
                update={"value": rerender_fov}
            )
        }
    )
    new_spec = with_content_hash(
        old_spec.model_copy(
            update={
                "metadata": old_spec.metadata.model_copy(
                    update={"content_hash": None}
                ),
                "presentation": old_spec.presentation.model_copy(
                    update={
                        "camera": new_camera,
                        "viewport_contract": new_viewport,
                    }
                ),
            }
        )
    )
    new_snapshot = snapshot_service.create(tenant_id=TENANT_ID, spec=new_spec)

    # retry 重置场景(生产 retry_failed_scene 的状态面:场景回 PENDING、
    # job 回 RENDERING;selected_asset_id 保留至新资产落库时替换)
    scene.status = RenderSceneStatus.PENDING.value
    scene.failure_reason = None
    scene.failure_code = None
    scene.failure_origin = None
    scene.scene_spec_snapshot_id = new_snapshot.id
    job.status = RenderJobStatus.RENDERING.value
    db_session.commit()
    frozen = job.renderer_config_snapshot_json or {}
    RenderPipeline(
        db_session=db_session,
        renderer=PngRenderAdapter(_png_bytes(seed=42)),
        storage=storage,
        control_map_style=str(frozen.get("control_map_style", "solid")),
        furniture_control_style=str(
            frozen.get("furniture_control_style", "none")
        ),
        render_mode=str(frozen.get("render_mode", "reference")),
    ).run(job.id)

    db_session.expire_all()  # 二版渲染后按 DB 提交态断言(会话缓存会掩盖新资产)
    db_session.refresh(scene)
    assert scene.status == RenderSceneStatus.SUCCEEDED.value, (
        scene.failure_code,
        scene.failure_reason,
    )
    new_asset = db_session.get(db_models.RenderAsset, scene.selected_asset_id)
    assert new_asset is not None
    assert new_asset.id != old_asset.id
    assert new_asset.content_hash != old_asset.content_hash
    assert new_asset.render_input_hash != old_asset.render_input_hash

    # 迟到的旧事件:评测旧资产字节 → 报告落库;纯 shadow,不回写
    # selected/状态;新资产行不受影响
    quality_tasks.run_quality_evaluation(
        old_event_payload, db_session=db_session, storage=storage
    )
    old_reports = [
        row for row in _reports(db_session) if row.render_asset_id == old_asset.id
    ]
    assert len(old_reports) == 1
    db_session.refresh(scene)
    assert scene.selected_asset_id == new_asset.id
    db_session.refresh(new_asset)
    assert new_asset.status == "selected"


def test_rerender_same_input_collides_with_identity_constraint(
    db_session: Session, user: db_models.User, storage: _MemStorage
) -> None:
    """同输入重渲染(未演进布局)撞 260721 唯一约束:显式收敛失败,不留
    半成品资产/事件——该幂等身份语义为既有设计,B1.6 只是让留痕列真正
    参与约束;需要新身份的重渲染由 variant/输入演进承担(评审遗留)。"""
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    assert isinstance(scene, db_models.RenderScene)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None

    scene.status = RenderSceneStatus.PENDING.value
    job.status = RenderJobStatus.RENDERING.value
    db_session.commit()
    frozen = job.renderer_config_snapshot_json or {}

    with pytest.raises(RuntimeError, match="render asset identity conflict"):
        RenderPipeline(
            db_session=db_session,
            renderer=PngRenderAdapter(_png_bytes(seed=42)),
            storage=storage,
            control_map_style=str(frozen.get("control_map_style", "solid")),
            furniture_control_style=str(
                frozen.get("furniture_control_style", "none")
            ),
            render_mode=str(frozen.get("render_mode", "reference")),
        ).run(job.id)

    db_session.rollback()
    assert db_session.scalar(
        select(func.count()).select_from(db_models.RenderAsset)
    ) == 1


def test_worker_stale_hash_mutation_blocks_provenance_attach(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """评测期间资产 content_hash 被并发改写(换内容同 id):旧任务不写
    provenance(条件 UPDATE 未命中),报告仍保留(§10 后半句)。"""
    graph = _render_one_asset(db_session, user, storage)
    asset = graph["asset"]
    assert isinstance(asset, db_models.RenderAsset)
    original_evaluate = quality_tasks.evaluate_q1_technical

    def mutate_then_evaluate(**kwargs):
        # Q1 评估前(报告未落库)资产内容已变化:模拟重渲染覆盖
        asset.content_hash = "00" * 32
        db_session.commit()
        return original_evaluate(**kwargs)

    monkeypatch.setattr(quality_tasks, "evaluate_q1_technical", mutate_then_evaluate)

    quality_tasks.run_quality_evaluation(
        _payload(graph), db_session=db_session, storage=storage
    )

    rows = _reports(db_session)
    assert len(rows) == 1  # 报告仍属被评测字节,落库保留
    db_session.refresh(asset)
    provenance = asset.provenance_manifest_json or {}
    assert not provenance.get("quality_reports")


def test_worker_forced_flush_race_falls_back_to_existing_row(
    db_session: Session, user: db_models.User, storage: _MemStorage
) -> None:
    """B1.2 评审 minor #1:强制覆盖 flush 时唯一冲突的竞态回退分支。

    预置同一唯一键报告行并 expire 清掉 identity map(等价另一 worker
    已先行提交),再以 ``_assume_unique_key_raced=True`` 跳过 pre-SELECT
    直走 insert:flush 撞真实 IntegrityError → 回退路径必须 rollback →
    重查 → 返回既有行,且 rollback 后会话仍可用(provenance 挂接继续成功)。
    """
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    asset = graph["asset"]
    assert isinstance(scene, db_models.RenderScene)
    assert isinstance(asset, db_models.RenderAsset)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None
    quality_snapshot = (job.renderer_config_snapshot_json or {}).get("quality") or {}
    seeded_report = QualityReportV1(
        decision=DECISION_PASS,
        rule_versions={"q0_reconciliation": "q0-reconciliation-v1"},
        input_hashes={
            "scene_spec_hash": asset.render_input_hash or "",
            "quality_config_hash": canonical_json_sha256(quality_snapshot),
        },
    )
    seeded_service = QualityReportService(db_session)
    seeded_row = seeded_service.save_report(
        seeded_report,
        tenant_id=TENANT_ID,
        render_scene_id=scene.id,
        render_asset_id=asset.id,
        input_hash=derive_quality_input_hash(seeded_report),
    )
    db_session.commit()
    db_session.expire_all()  # 清 identity map:等价"并发执行者先提交,本会话未见"

    original_rollback = db_session.rollback
    calls = {"rollback": 0}

    def counting_rollback() -> None:
        calls["rollback"] += 1
        original_rollback()

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(db_session, "rollback", counting_rollback)
        raced_service = QualityReportService(db_session)
        raced_row = raced_service.save_report(
            seeded_report,  # 同一报告 → 同一 input_hash 与 report_hash
            tenant_id=TENANT_ID,
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            input_hash=derive_quality_input_hash(seeded_report),
            _assume_unique_key_raced=True,
        )

    assert calls["rollback"] == 1  # 竞态回退分支确实走了 rollback
    assert raced_row.id == seeded_row.id
    assert db_session.scalar(
        select(func.count()).select_from(db_models.RenderQualityReport)
    ) == 1
    # 竞态回退 rollback 后会话仍可用:继续挂接 provenance
    attached = raced_service.attach_report_to_asset_provenance(
        asset_id=asset.id,
        expected_content_hash=asset.content_hash,
        report_ref={
            "id": raced_row.id,
            "type": REPORT_TYPE_DETERMINISTIC,
            "schema_version": QUALITY_REPORT_SCHEMA_VERSION,
            "policy_version": POLICY_VERSION_Q0_Q2_SHADOW_V1,
            "report_hash": raced_row.report_hash,
            "decision": raced_row.decision,
        },
    )
    assert attached is True
    db_session.commit()


# ---------------------------------------------------------------------------
# 失败隔离与死信
# ---------------------------------------------------------------------------


def _state_snapshot(
    db_session: Session, graph: dict[str, object]
) -> dict[str, object]:
    scene = graph["scene"]
    asset = graph["asset"]
    assert isinstance(scene, db_models.RenderScene)
    assert isinstance(asset, db_models.RenderAsset)
    db_session.refresh(scene)
    db_session.refresh(asset)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None
    quota_rows = db_session.scalars(select(db_models.DailyQuotaLedger)).all()
    return {
        "scene_status": scene.status,
        "scene_failure_code": scene.failure_code,
        "selected_asset_id": scene.selected_asset_id,
        "job_status": job.status,
        "job_failure_summary": job.failure_summary,
        "render_done_notified_at": job.render_done_notified_at,
        "asset_status": asset.status,
        "asset_content_hash": asset.content_hash,
        "quota_ledger": sorted((row.id, row.delta) for row in quota_rows),
    }


def test_worker_explosion_leaves_main_chain_untouched(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    before = _state_snapshot(db_session, graph)

    def explode(**kwargs):
        raise RuntimeError("q0 engine exploded")

    monkeypatch.setattr(quality_tasks, "evaluate_q0_input_consistency", explode)

    with pytest.raises(RuntimeError, match="q0 engine exploded"):
        quality_tasks.run_quality_evaluation(
            _payload(graph), db_session=db_session, storage=storage
        )
    db_session.rollback()

    assert _reports(db_session) == []
    assert _state_snapshot(db_session, graph) == before


def test_worker_dead_letters_cleanly_on_missing_graph(db_session: Session) -> None:
    """资产/场景/job 缺失:干净收敛,不重抛(事件被消化,不制造重试风暴)。"""
    quality_tasks.run_quality_evaluation(
        {
            "tenant_id": TENANT_ID,
            "render_scene_id": "scene-gone",
            "render_asset_id": "asset-gone",
        },
        db_session=db_session,
    )
    assert _reports(db_session) == []


def test_worker_dead_letters_on_asset_scene_mismatch(
    db_session: Session, user: db_models.User, storage: _MemStorage
) -> None:
    """归属链断裂(P1-4):事件把 A 场景的资产指到 B 场景——载荷与 DB 留痕
    不符属 permanent(重放同载荷永不自愈),死信收敛:日志 + 返回 None,
    不重抛、不产生报告行、资产 provenance 不被挂接。"""
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    asset = graph["asset"]
    assert isinstance(scene, db_models.RenderScene)
    assert isinstance(asset, db_models.RenderAsset)
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    assert job is not None

    # 同一 job 下另起一个场景(真实双链):资产仍挂在原场景,事件错指新场景。
    other_scene = db_models.RenderScene(
        id="scene-quality-other", render_job_id=job.id, room_type="卧室"
    )
    db_session.add(other_scene)
    db_session.commit()

    result = quality_tasks.run_quality_evaluation(
        {
            "tenant_id": TENANT_ID,
            "render_scene_id": other_scene.id,
            "render_asset_id": asset.id,
        },
        db_session=db_session,
        storage=storage,
    )

    assert result is None
    assert _reports(db_session) == []
    db_session.refresh(asset)
    assert not (asset.provenance_manifest_json or {}).get("quality_reports")


def test_worker_dispatch_handler_registered_and_routed() -> None:
    handler = outbox_dispatcher.HANDLERS.get("render_asset.quality_requested")
    assert handler is not None
    assert handler.__name__ == "dispatch_quality_evaluation"


def test_extension_of_prefers_object_path_over_declared_mime() -> None:
    """对象路径是实际存储对象的身份，声明 MIME 只能作为无路径时的回退。"""
    asset = db_models.RenderAsset(
        id="asset-extension-check",
        render_scene_id="scene-extension-check",
        image_url="https://assets.test/render.jpg",
        width=8,
        height=8,
        status="selected",
        object_path="render-jobs/job/scenes/scene/1.jpg",
        mime_type="image/png",
    )

    assert quality_tasks._extension_of(asset) == ".jpg"


def test_outbox_dispatch_marks_event_published(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    event_row = OutboxEvent(
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        event_type="render_asset.quality_requested",
        aggregate_id="asset-x",
        payload={
            "tenant_id": TENANT_ID,
            "render_scene_id": "scene-x",
            "render_asset_id": "asset-x",
        },
    )
    db_session.add(event_row)
    db_session.commit()

    delivered: list[dict] = []

    def record(payload: dict) -> None:
        delivered.append(payload)

    monkeypatch.setitem(
        outbox_dispatcher.HANDLERS, "render_asset.quality_requested", record
    )

    from datetime import UTC, datetime

    dispatched = outbox_dispatcher.dispatch_pending(db_session, datetime.now(UTC))
    assert dispatched == 1
    assert delivered == [event_row.payload]
    db_session.refresh(event_row)
    assert event_row.status == "published"


def test_outbox_dispatch_retries_then_fails_on_persistent_error(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    event_row = OutboxEvent(
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        event_type="render_asset.quality_requested",
        aggregate_id="asset-y",
        payload={
            "tenant_id": TENANT_ID,
            "render_scene_id": "scene-y",
            "render_asset_id": "asset-y",
        },
    )
    db_session.add(event_row)
    db_session.commit()

    def explode(payload: dict) -> None:
        raise RuntimeError("quality evaluation exploded")

    monkeypatch.setitem(
        outbox_dispatcher.HANDLERS, "render_asset.quality_requested", explode
    )
    from datetime import UTC, datetime

    outbox_dispatcher.dispatch_pending(db_session, datetime.now(UTC), max_attempts=2)
    db_session.refresh(event_row)
    assert event_row.status == "pending"
    assert event_row.attempt_count == 1
    assert event_row.next_attempt_at is not None  # 退避已排程

    event_row.next_attempt_at = None
    db_session.commit()
    outbox_dispatcher.dispatch_pending(db_session, datetime.now(UTC), max_attempts=2)
    db_session.refresh(event_row)
    assert event_row.status == "failed"
    assert event_row.attempt_count == 2


def test_worker_report_decision_rolls_up_worst(
    db_session: Session, user: db_models.User, storage: _MemStorage
) -> None:
    """任一规则族 FAIL → 合并报告 FAIL;provenance 如实挂接该裁决。"""
    # 声明 webp 的 PNG 字节走完整 worker:Q1 format_mismatch 必 FAIL
    graph = _render_one_asset(db_session, user, storage)
    asset = graph["asset"]
    assert isinstance(asset, db_models.RenderAsset)
    asset.mime_type = "image/webp"  # 声明与真实 PNG 不符 → Q1 format mismatch FAIL
    db_session.commit()

    quality_tasks.run_quality_evaluation(
        _payload(graph), db_session=db_session, storage=storage
    )

    rows = _reports(db_session)
    assert len(rows) == 1
    assert rows[0].decision == DECISION_FAIL
    issue_codes = [entry["code"] for entry in rows[0].issues_json]
    assert error_codes.QUALITY_TECHNICAL_FORMAT_MISMATCH in issue_codes
    db_session.refresh(asset)
    refs = (asset.provenance_manifest_json or {}).get("quality_reports") or []
    assert len(refs) == 1
    assert refs[0]["decision"] == DECISION_FAIL


# ---------------------------------------------------------------------------
# P1 回归:hash 分歧与字节缺失必须产出 FAIL 报告,绝不吞报告/误判 PASS
# ---------------------------------------------------------------------------


class _FailingStorage(_MemStorage):
    """open_object 抛错:模拟对象已清理/存储故障(worker 吞异常 → bytes=None)。"""

    def open_object(self, path: str) -> StorageDownload:
        raise KeyError(path)


def _minimal_reports(
    *,
    q0_asset_hash: str,
    q1_asset_hash: str,
    q2_asset_hash: str,
) -> dict[str, QualityReportV1]:
    """构造只带 input_hashes 分歧的最小 Q0/Q1/Q2 报告(合并器单测输入)。"""
    return {
        "q0_report": QualityReportV1(
            decision=DECISION_PASS,
            rule_versions={"q0_reconciliation": "q0-reconciliation-v1"},
            input_hashes={
                "scene_spec_hash": "s" * 64,
                "camera_hash": "c" * 64,
                "layout_hash": "l" * 64,
                "control_bundle_hash": "b" * 64,
                "asset_content_hash": q0_asset_hash,
                "quality_config_hash": "q" * 64,
            },
        ),
        "q1_report": QualityReportV1(
            decision=DECISION_FAIL,
            rule_versions={"q1_technical": "q1-technical-v1"},
            input_hashes={
                "asset_content_hash": q1_asset_hash,
                "quality_config_hash": "q" * 64,
            },
        ),
        "q2_report": QualityReportV1(
            decision=DECISION_PASS,
            rule_versions={"q2_artifacts": "q2-artifacts-v1"},
            input_hashes={
                "asset_content_hash": q2_asset_hash,
                "quality_config_hash": "q" * 64,
            },
        ),
    }


def test_merge_takes_actual_bytes_hash_over_q0_declared() -> None:
    """Q0 声明 hash(DB 留痕)≠ Q1/Q2 实际字节 hash:合并取实际值,不抛错。

    P1-5 回归:这是「声明 vs 实际」的双源质量事实(Q1 的
    quality_technical_hash_mismatch 才是裁决落点),不是装配 bug;
    合并器曾 ValueError 吞掉整份 FAIL 报告。
    """
    declared = "d" * 64
    actual = hashlib.sha256(b"real bytes").hexdigest()
    reports = _minimal_reports(
        q0_asset_hash=declared, q1_asset_hash=actual, q2_asset_hash=actual
    )

    merged = quality_tasks._merge_reports(**reports)

    assert merged.decision == DECISION_FAIL
    assert merged.input_hashes["asset_content_hash"] == actual
    assert merged.input_hashes["scene_spec_hash"] == "s" * 64


def test_merge_still_raises_on_same_source_actual_hash_conflict() -> None:
    """Q1 vs Q2 同为实际字节 hash 却不一致 → 装配 bug,仍显式 ValueError。"""
    reports = _minimal_reports(
        q0_asset_hash="d" * 64,
        q1_asset_hash="1" * 64,
        q2_asset_hash="2" * 64,
    )

    with pytest.raises(ValueError, match="input hash 分量冲突"):
        quality_tasks._merge_reports(**reports)


def test_merge_falls_back_to_q0_declared_when_bytes_unavailable() -> None:
    """Q1/Q2 算不出实际 hash(字节缺,空串占位)→ 回退 Q0 声明值,不抛错。"""
    declared = "d" * 64
    reports = _minimal_reports(
        q0_asset_hash=declared,
        q1_asset_hash=INPUT_HASH_UNKNOWN_PLACEHOLDER,
        q2_asset_hash=INPUT_HASH_UNKNOWN_PLACEHOLDER,
    )

    merged = quality_tasks._merge_reports(**reports)

    assert merged.input_hashes["asset_content_hash"] == declared


def test_merge_still_raises_on_config_hash_conflict() -> None:
    """quality_config_hash 同源(同一冻结快照)冲突仍是装配 bug。"""
    reports = _minimal_reports(
        q0_asset_hash="d" * 64, q1_asset_hash="a" * 64, q2_asset_hash="a" * 64
    )
    tampered = QualityReportV1(
        decision=DECISION_PASS,
        rule_versions={"q2_artifacts": "q2-artifacts-v1"},
        input_hashes={
            "asset_content_hash": "a" * 64,
            "quality_config_hash": "z" * 64,
        },
    )
    reports["q2_report"] = tampered

    with pytest.raises(ValueError, match="input hash 分量冲突"):
        quality_tasks._merge_reports(**reports)


def test_worker_persists_fail_report_on_declared_hash_tampering(
    db_session: Session, user: db_models.User, storage: _MemStorage
) -> None:
    """端到端 P1-5 回归:DB 声明 content_hash 被改(≠ 存储字节实际 hash)。

    合并器不得爆炸吞报告——必须落一份 FAIL 报告:含
    quality_technical_hash_mismatch issue,input 分量取实际字节 hash。
    """
    graph = _render_one_asset(db_session, user, storage)
    asset = graph["asset"]
    assert isinstance(asset, db_models.RenderAsset)
    asset.content_hash = "ab" * 32  # 声明 hash 篡改:与实际字节 SHA-256 不符
    db_session.commit()

    quality_tasks.run_quality_evaluation(
        _payload(graph), db_session=db_session, storage=storage
    )

    rows = _reports(db_session)
    assert len(rows) == 1
    row = rows[0]
    assert row.decision == DECISION_FAIL
    issue_codes = [entry["code"] for entry in row.issues_json]
    assert error_codes.QUALITY_TECHNICAL_HASH_MISMATCH in issue_codes
    assert row.input_hashes_json["asset_content_hash"] == hashlib.sha256(
        ASSET_BYTES
    ).hexdigest()


def test_worker_storage_read_failure_produces_fail_report_not_pass(
    db_session: Session, user: db_models.User, storage: _MemStorage
) -> None:
    """端到端 P1-6 回归:存储读取失败(bytes=None,对象路径在)。

    合并报告必须 FAIL 且含 quality_technical_bytes_unavailable,而不是
    把一份技术上破损的资产评成 PASS。
    """
    graph = _render_one_asset(db_session, user, storage)

    quality_tasks.run_quality_evaluation(
        _payload(graph), db_session=db_session, storage=_FailingStorage()
    )

    rows = _reports(db_session)
    assert len(rows) == 1
    row = rows[0]
    assert row.decision == DECISION_FAIL
    issue_codes = [entry["code"] for entry in row.issues_json]
    assert error_codes.QUALITY_TECHNICAL_BYTES_UNAVAILABLE in issue_codes


def test_worker_skips_q2_and_q3_when_frozen_modes_are_off(
    db_session: Session,
    user: db_models.User,
    storage: _MemStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _render_one_asset(db_session, user, storage)
    job_response = graph["job"]
    job = db_session.get(db_models.RenderJob, job_response.id)
    assert job is not None
    snapshot = dict(job.renderer_config_snapshot_json or {})
    snapshot["quality_gate"] = {
        "config_version": "quality-gate-v1",
        "q0_mode": "enforce",
        "q1_mode": "enforce",
        "q2_mode": "off",
        "q3_mode": "off",
    }
    job.renderer_config_snapshot_json = snapshot
    db_session.commit()

    def unexpected(*args, **kwargs):
        raise AssertionError("关闭的质检级别不应执行")

    monkeypatch.setattr(quality_tasks, "evaluate_q2_artifacts", unexpected)
    monkeypatch.setattr(quality_tasks, "_run_q3_shadow", unexpected)

    row = quality_tasks.run_quality_evaluation(
        _payload(graph), db_session=db_session, storage=storage
    )

    assert row is not None
    assert "q2_artifacts" not in row.rule_versions_json
