"""pipeline 质量留痕补齐与质量 outbox 事件测试(阶段 B1 / Task B1.6,
设计 §4「异步 shadow」、§6.1「已提交 provenance」、§10)。

钉住的契约:

- selected 资产落库同事务补齐 Q0/Q1 对账留痕:content_hash(产物字节
  SHA-256)、object_path、mime_type、render_input_hash(实发口径 =
  generation attempt.input_hash)、renderer_config_hash(job 冻结快照
  canonical hash)、provenance.control_maps_sent(role/delivery/
  content_hash,与实发集合一致);
- generation attempt 落库补齐 renderer_config_hash(与资产同口径);
- 资产提交成功才产生 ``render_asset.quality_requested`` outbox 事件
  (同一事务);落库回滚则不产生事件;
- 事件只对完成既有选择流程的 selected 终态资产发一次(refine 底图
  candidate 与质检 rejected 资产不发,见 pipeline 模块内决策记录);
- 补齐是**纯增量**:不改 selected、状态机、配额与调用顺序。
"""

import hashlib

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core import redis_lock, secret_crypto
from app.core.storage import StorageObject
from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.floorplans.service import FloorPlanService
from app.domains.outbox.models import OutboxEvent
from app.domains.outbox.service import OutboxService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.control_bundle import uses_geometry_control_maps
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.prompt import planned_control_figures_from_spec
from app.domains.rendering.quality import (
    QualityChecker,
    QualityCheckError,
    QualityIssue,
)
from app.domains.rendering.quality_report import canonical_json_sha256
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderJobStatus,
    RenderSceneStatus,
)
from app.domains.rendering.service import RenderJobService
from app.domains.scenes.service import SceneSpecSnapshotService
from app.integrations.ai_render.base import AiRenderRequest, AiRenderResult
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from tests.helpers.rendering import frozen_pipeline_kwargs

TENANT_ID = "tenant-quality-backfill"


class FakeRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        pass


class FakeAiRenderAdapter:
    """协议声明 ali_multimodal：preflight 按冻结版本放行 model_input 控制图。"""

    protocol = "ali_multimodal"

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        return AiRenderResult(
            image_url=f"openai://images/{request.scene_id}",
            image_bytes=b"backfill-image-bytes",
            mime_type="image/jpeg",
            width=1024,
            height=1024,
            provider_request_id=f"openai-{request.scene_id}",
        )


class RejectingQualityChecker(QualityChecker):
    """无条件质检拒绝:走 rejected 候选资产路径(不发质量事件)。"""

    def check_render_result(self, scene_id: str, result: AiRenderResult) -> None:
        return None

    def check_asset(
        self, scene_id: str, image_url: str, width: int, height: int
    ) -> None:
        raise QualityCheckError(
            [QualityIssue(scene_id=scene_id, code="blank_or_solid_image", message="blank")]
        )

    def check_job(self, job: db_models.RenderJob) -> None:
        return None


class _MemStorage:
    """记录 put_bytes 的内存存储;signed_url 返回 https(多图协议需要)。"""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, bytes]] = {}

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
def _seed_default_model(db_session: Session) -> None:
    if db_session.get(AiModelConfig, "model-quality-backfill") is None:
        db_session.add(
            AiModelConfig(
                id="model-quality-backfill",
                tenant_id=TENANT_ID,
                name="Default quality backfill",
                provider_preset="openai",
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


@pytest.fixture(autouse=True)
def _stub_render_job_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(redis_lock, "acquire", lambda job_id, token, ttl: True)
    monkeypatch.setattr(redis_lock, "renew", lambda job_id, token, ttl: True)
    monkeypatch.setattr(redis_lock, "release", lambda job_id, token: None)


@pytest.fixture
def user(db_session: Session) -> db_models.User:
    user = db_models.User(id="user-quality-backfill", openid="openid-quality-backfill")
    db_session.add(user)
    db_session.commit()
    return user


def _create_job(
    db_session: Session,
    user: db_models.User,
    room_types: tuple[str, ...] = ("living_room",),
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
    if room_types != ("living_room",):
        raise AssertionError("当前夹具只支持一个已冻结场景")
    for scene in existing_scenes[1:]:
        db_session.delete(scene)
    db_session.commit()
    return job.id


def _quality_events(db_session: Session) -> list[OutboxEvent]:
    return db_session.scalars(
        select(OutboxEvent).where(
            OutboxEvent.event_type == "render_asset.quality_requested"
        )
    ).all()


def test_selected_asset_carries_full_quality_provenance(
    db_session: Session, user: db_models.User
) -> None:
    job_id = _create_job(db_session, user)
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    expected_config_hash = canonical_json_sha256(job.renderer_config_snapshot_json)

    RenderPipeline(
        db_session=db_session,
        renderer=FakeAiRenderAdapter(),
        storage=_MemStorage(),
        **frozen_pipeline_kwargs(job),
    ).run(job_id)

    scene = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).one()
    asset = db_session.scalars(
        select(db_models.RenderAsset).where(db_models.RenderAsset.render_scene_id == scene.id)
    ).one()
    attempt = db_session.scalars(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.render_scene_id == scene.id,
            db_models.RenderAttempt.attempt_type == "generation",
        )
    ).one()

    expected_content_hash = hashlib.sha256(b"backfill-image-bytes").hexdigest()
    assert scene.status == RenderSceneStatus.SUCCEEDED.value
    assert asset.status == "selected"
    assert asset.content_hash == expected_content_hash
    assert asset.mime_type == "image/jpeg"
    assert asset.object_path is not None and asset.object_path.startswith(
        f"render-jobs/{job_id}/scenes/{scene.id}/"
    )
    assert asset.render_input_hash == attempt.input_hash
    assert asset.renderer_config_hash == expected_config_hash
    assert attempt.renderer_config_hash == expected_config_hash

    # control_maps_sent 与实发集合一致(多图协议:bundle 全量 model_input 图)
    provenance = asset.provenance_manifest_json or {}
    sent = provenance.get("control_maps_sent")
    assert isinstance(sent, list) and len(sent) >= 1
    assert provenance.get("control_maps_sent_schema_version") == "control-maps-sent-v3"
    # M4-5/D4 + v3：条目 = order/map_id/role/delivery/content_hash
    # + 实际上传 object_path + 可选 source 来源语义块。
    required = {"order", "map_id", "role", "delivery", "content_hash", "object_path"}
    assert all(required <= set(entry) for entry in sent)
    assert all(set(entry) <= required | {"source"} for entry in sent)
    assert all(
        str(entry["object_path"]).startswith(f"render-jobs/{job_id}/control-maps/")
        for entry in sent
    )
    # v3：map_id 唯一且与 order 单调（appearance_ref 多图可区分）。
    assert len({entry["map_id"] for entry in sent}) == len(sent)
    assert [entry["order"] for entry in sent] == list(range(len(sent)))
    # semantic 图必须带真几何/footprint 来源清单（D4 逐实例可区分，spec §10 红线）。
    semantic_entries = [e for e in sent if e["role"] == "semantic"]
    assert semantic_entries, "实发集合应含 semantic 图"
    for entry in semantic_entries:
        source = entry.get("source") or {}
        assert "real_geometry_slot_ids" in source
        assert "footprint_slot_ids" in source
    input_contract = (job.renderer_config_snapshot_json or {}).get("input_contract") or {}
    frozen_version = str(input_contract.get("control_renderer_version") or "")
    assert frozen_version, "建单必须冻结 control_renderer_version"
    assert scene.scene_spec_snapshot_id is not None
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    assert spec.metadata.input_contract.control_renderer_version == frozen_version
    expected_roles = [item.role for item in planned_control_figures_from_spec(spec)]
    geometry_roles = {"depth", "normal", "silhouette"}
    if uses_geometry_control_maps(frozen_version):
        assert geometry_roles <= set(expected_roles)
    else:
        assert geometry_roles.isdisjoint(expected_roles)
    assert [entry["role"] for entry in sent] == expected_roles
    assert all(entry["delivery"] == "model_input" for entry in sent)
    assert all(len(entry["content_hash"]) == 64 for entry in sent)


def test_quality_outbox_event_written_only_on_selected_commit(
    db_session: Session, user: db_models.User
) -> None:
    job_id = _create_job(db_session, user)
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    RenderPipeline(
        db_session=db_session,
        renderer=FakeAiRenderAdapter(),
        storage=_MemStorage(),
        **frozen_pipeline_kwargs(job),
    ).run(job_id)

    events = _quality_events(db_session)
    scene = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).one()
    asset = db_session.scalars(
        select(db_models.RenderAsset).where(db_models.RenderAsset.render_scene_id == scene.id)
    ).one()

    assert len(events) == 1
    event = events[0]
    assert event.aggregate_id == asset.id
    assert event.tenant_id == TENANT_ID
    # P2 埋点:event_created_at(事件提交时刻)随载荷传递,worker 据此算
    # queue_wait_ms;其余身份字段不变。
    assert event.payload.keys() == {
        "tenant_id",
        "render_scene_id",
        "render_asset_id",
        "event_created_at",
    }
    assert event.payload["tenant_id"] == TENANT_ID
    assert event.payload["render_scene_id"] == scene.id
    assert event.payload["render_asset_id"] == asset.id
    assert event.payload["event_created_at"]


def test_rejected_candidate_does_not_emit_quality_event(
    db_session: Session, user: db_models.User
) -> None:
    job_id = _create_job(db_session, user)
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    RenderPipeline(
        db_session=db_session,
        renderer=FakeAiRenderAdapter(),
        storage=_MemStorage(),
        quality_checker=RejectingQualityChecker(),
        **frozen_pipeline_kwargs(job),
    ).run(job_id)

    assets = db_session.scalars(
        select(db_models.RenderAsset).where(
            db_models.RenderAsset.render_scene_id.in_(
                select(db_models.RenderScene.id).where(
                    db_models.RenderScene.render_job_id == job_id
                )
            )
        )
    ).all()
    assert len(assets) == 1
    assert assets[0].status == "rejected"
    # rejected 候选同样补齐字节留痕(评测上下文需要),但不发质量事件
    assert assets[0].content_hash == hashlib.sha256(b"backfill-image-bytes").hexdigest()
    assert _quality_events(db_session) == []


def test_quality_event_rolled_back_with_failed_asset_commit(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """资产落库 flush 爆炸 → 回滚后 outbox 不得残留质量事件(事务测试)。

    直接调内部提交段(等价生产调用点,跳过 _release_scene 的 claim fencing
    UPDATE——单测场景未持租约,fencing 会先于资产写入短路)。
    """
    job_id = _create_job(db_session, user)
    scene = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).one()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=FakeAiRenderAdapter(),
        storage=_MemStorage(),
    )
    monkeypatch.setattr(RenderPipeline, "_release_scene", lambda *args, **kwargs: True)

    original_write_event = OutboxService.write_event
    write_calls = {"count": 0}

    def counting_write_event(self, *args, **kwargs):
        write_calls["count"] += 1
        return original_write_event(self, *args, **kwargs)

    def exploding_flush(*args, **kwargs):
        raise RuntimeError("simulated asset flush failure")

    result = AiRenderResult(
        image_url="openai://images/x",
        image_bytes=b"rolled-back-bytes",
        mime_type="image/jpeg",
        width=1024,
        height=1024,
        provider_request_id="openai-x",
    )
    attempt = pipeline._start_attempt(scene.id, 1, "prompt", "", None)
    monkeypatch.setattr(OutboxService, "write_event", counting_write_event)
    monkeypatch.setattr(db_session, "flush", exploding_flush)

    with pytest.raises(RuntimeError, match="simulated asset flush failure"):
        pipeline._commit_succeeded_asset(
            scene,
            "https://assets.test/rolled-back.jpg",
            result,
            asset_quality_context=None,
            generation_attempt=attempt,
            generation_result=result,
            generation_base_asset_id=None,
            refine_attempt=None,
        )

    db_session.rollback()
    assert write_calls["count"] == 0  # flush 先于 outbox 写入:事件从未产生
    assert _quality_events(db_session) == []
    asset_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAsset))
    assert asset_count == 0


def test_quality_backfill_does_not_change_selection_or_status(
    db_session: Session, user: db_models.User
) -> None:
    """补齐是纯增量:job/scene 终态与 selected 语义与补齐前完全一致。"""
    job_id = _create_job(db_session, user)
    job = db_session.get(db_models.RenderJob, job_id)
    assert job is not None
    RenderPipeline(
        db_session=db_session,
        renderer=FakeAiRenderAdapter(),
        storage=_MemStorage(),
        **frozen_pipeline_kwargs(job),
    ).run(job_id)

    job = db_session.get(db_models.RenderJob, job_id)
    scene = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job_id)
    ).one()
    assert job is not None and job.status == RenderJobStatus.SUCCEEDED.value
    assert scene.status == RenderSceneStatus.SUCCEEDED.value
    assert scene.selected_asset_id is not None
    selected = db_session.get(db_models.RenderAsset, scene.selected_asset_id)
    assert selected is not None and selected.status == "selected"
