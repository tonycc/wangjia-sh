"""阶段 A 修复:冻结快照损坏硬失败(#3)+ attempt.input_hash 实发口径(#2)。

钉住的行为契约(设计 §4 原则 #10「配置变更只影响新任务」、§6.1「不允许在运行中
修改输入」):

- **fail-closed 边界只看快照字段是否 NULL**:scene_spec_snapshot_id IS NULL
  (旧数据/直接构造)→ 回退运行时求解,兼容性不变;id 非 NULL 而读取/校验
  失败——无论快照行物理缺失还是行在但内容损坏、无论 scene 是否曾渲染过
  (无豁免)——一律以 ``input_snapshot_invalid`` 显式失败,**不回退运行时
  重解布局、不调模型、不写 attempt**。
- **尺寸契约冻结但残缺 → 硬失败**:renderer_config_snapshot_json 非 NULL
  (含 ``{}``,即视为"有冻结")而 size_contract 缺失/非 dict/解析失败/非法值
  → 全部场景以 ``input_snapshot_invalid`` 失败;仅字段为 NULL(旧数据)
  才回退运行时推导。
- **input_hash = 实发口径,与传输方式无关**:attempt.input_hash 精确还原
  "供应商实际收到的控制输入"——URL 投递(多图协议)写完整 bundle_hash;
  output_size 上下文)——同一份实发输入无论传输方式得到同一个可追溯 hash;
  model_input 控制图签名 URL 失败(实发不了该图)→ 场景以
  的假痕。
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.storage import StorageObject
from app.db import models as db_models
from app.db.base import Base
from app.domains.rendering import error_codes
from app.domains.rendering.control_bundle import bundle_for_delivery
from app.domains.rendering.control_maps import (
    Point2D,
    RoomGeometry,
    SpatialModel,
)
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.integrations.ai_render.base import AiRenderRequest, AiRenderResult
from tests.helpers.rendering import freeze_scene_for_test

TENANT = "tenant-integrity"
ROOM_ID = "A"
SQUARE = [Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 4000), Point2D(0, 4000)]
_UNSET = object()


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


def _model() -> SpatialModel:
    room = RoomGeometry(
        id=ROOM_ID, name="客厅", room_type="living_room", area=16.0, polygon=SQUARE
    )
    return SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[])


def _job_with_scene(
    db_session: Session,
    *,
    renderer_config_snapshot: dict | None | object = _UNSET,
    scene_count: int = 1,
    id_suffix: str = "",
    freeze_scenes: bool = True,
) -> tuple[db_models.RenderJob, list[str]]:
    if db_session.get(db_models.User, "user-integrity") is None:
        db_session.add(db_models.User(id="user-integrity", openid="openid-integrity"))
    if db_session.get(db_models.StyleTemplate, "st-integrity") is None:
        db_session.add(
            db_models.StyleTemplate(
                id="st-integrity", code="modern_minimal", name="现代简约",
                description="d", enabled=True, prompt_config={},
            )
        )
    floorplan = db_models.FloorPlanSnapshot(
        id=f"fp-integrity{id_suffix}",
        source_plan_id=f"plan-integrity{id_suffix}",
        city="深圳",
        community_name="测试小区",
        name="测试户型",
        area_square_meters=16,
        room_summary="1室",
    )
    structure = db_models.StructureSnapshot(
        id=f"snap-integrity{id_suffix}",
        floor_plan_snapshot_id=floorplan.id,
        rooms=[
            {
                "roomId": ROOM_ID,
                "name": "客厅",
                "roomType": "living_room",
                "area": 16.0,
                "roomContour": {
                    "curves": [
                        {
                            "tp": "LS2",
                            "p0": {"x": a[0], "y": a[1]},
                            "p1": {"x": b[0], "y": b[1]},
                        }
                        for a, b in zip(
                            [(0, 0), (4000, 0), (4000, 4000), (0, 4000), (0, 0)],
                            [(4000, 0), (4000, 4000), (0, 4000), (0, 0)],
                            strict=False,
                        )
                    ]
                },
            }
        ],
        walls=[],
        openings=[],
        element_mesh_summary=[],
    )
    job = db_models.RenderJob(
        id=f"job-integrity{id_suffix}", tenant_id=TENANT, user_id="user-integrity",
        floor_plan_snapshot_id=floorplan.id,
        structure_snapshot_id=structure.id,
        style_template_id="st-integrity", status=RenderJobStatus.QUEUED.value,
    )
    scene_ids = []
    for index in range(scene_count):
        scene = db_models.RenderScene(
            id=f"scene-integrity{id_suffix}-{index}", render_job_id=job.id,
            room_type="客厅", structure_room_id=ROOM_ID,
            status=RenderSceneStatus.PENDING.value,
        )
        db_session.add(scene)
        scene_ids.append(scene.id)
    db_session.add_all([floorplan, structure, job])
    db_session.commit()
    if freeze_scenes:
        for scene_id in scene_ids:
            scene = db_session.get(db_models.RenderScene, scene_id)
            assert scene is not None
            freeze_scene_for_test(
                db_session,
                job,
                scene,
                camera_xy=None,
                render_mode="edit",
                model_snapshot=_model_snapshot("ali_multimodal"),
            )
    if renderer_config_snapshot is not _UNSET:
        job.renderer_config_snapshot_json = renderer_config_snapshot
        db_session.commit()
    return job, scene_ids


def _persist_spec(
    db_session: Session,
    scene: db_models.RenderScene,
) -> db_models.SceneSpecSnapshot:
    """与 freeze_job_scenes 同路径构建并落库 SceneSpecSnapshot,绑到 scene。

    布局/家具与求解器默认摆位不同(沙发钉 1700,1200),据此可区分 pipeline
    用的是冻结布局还是运行时重解结果。
    """
    assert scene.scene_spec_snapshot_id is not None
    row = db_session.get(
        db_models.SceneSpecSnapshot,
        scene.scene_spec_snapshot_id,
    )
    assert row is not None
    return row


def _use_square_model(pipeline: RenderPipeline) -> None:
    """直构 job 无结构快照;测试用方厅模型旁路。"""
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]


class _MemStorage:
    """记录 put_bytes;signed_url 返回 https 公网 URL。"""

    def __init__(self) -> None:
        self.puts: list[tuple[str, str, bytes]] = []

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
    ) -> StorageObject:
        self.puts.append((path, content_type, data))
        return StorageObject(
            path=path, url=f"https://assets.test/{path}",
            content_type=content_type, size_bytes=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.test/{path}?expires={expires_seconds}"


class _UnsignedStorage(_MemStorage):
    """签名 URL 失败的存储:模拟签名服务异常(返回 None → 该图发不出去)。"""

    def signed_url(self, path: str, expires_seconds: int) -> str:
        raise RuntimeError("signing service unavailable")


class _UnreadableStorage(_MemStorage):
    def open_object(self, path: str):
        raise RuntimeError(
            "https://assets.test/private?signature=must-not-leak"
        )


class _RecordingRenderer:
    def __init__(self, *, protocol: str = "ali_multimodal") -> None:
        self.protocol = protocol
        self.requests: list[AiRenderRequest] = []

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        self.requests.append(request)
        return AiRenderResult(
            image_url=f"{self.protocol}://images/{request.scene_id}",
            image_bytes=b"rendered-image", mime_type="image/png",
            width=1280, height=1280,
            provider_request_id=f"req-{request.scene_id}",
        )


def _model_snapshot(protocol: str) -> dict:
    return {"protocol": protocol, "model": "test-model", "params": {}, "unit_price": None}


def _attempt_count(db_session: Session) -> int:
    return db_session.scalar(select(func.count()).select_from(db_models.RenderAttempt))


def _spy_pipeline_bundle(pipeline: RenderPipeline, monkeypatch: pytest.MonkeyPatch):
    """在 build_control_bundle 上挂间谍,返回 pipeline 真实构建的 bundle。

    input_hash 断言不再重建 bundle 输入(layout_hash/camera_hash 口径易与
    pipeline 漂移),直接以 pipeline 真实产物为基准核对实发口径。
    """
    from app.domains.rendering import pipeline as pipeline_mod

    captured: list = []
    real_build = pipeline_mod.build_control_bundle

    def spy_build(spatial_model, room_type, size_contract, **kwargs):
        bundle = real_build(spatial_model, room_type, size_contract, **kwargs)
        captured.append(bundle)
        return bundle

    monkeypatch.setattr(pipeline_mod, "build_control_bundle", spy_build)
    return captured


# ---------------------------------------------------------------------------
# 1. #3A:scene 快照存在但损坏 → input_snapshot_invalid 硬失败
# ---------------------------------------------------------------------------


def test_corrupt_scene_spec_snapshot_fails_scene_without_runtime_fallback(
    db_session: Session,
) -> None:
    """快照行在但 canonical_json 损坏(校验失败)→ input_snapshot_invalid,
    不重解布局、不调模型、不写 attempt(§4 原则 #10:已冻结任务不受后续数据影响)。

    若错误回退运行时路径，控制图会使用求解器默认摆位，与冻结 spec 的用户摆位
    (1700,1200)不同，回退在视觉上也必然露馅。
    """
    job, scene_ids = _job_with_scene(db_session)
    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    spec_row = _persist_spec(db_session, scene)
    spec_row.canonical_json = "{not-valid-json"
    db_session.commit()

    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        furniture_control_style="semantic_footprint_v1",
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_ids[0])
    assert reloaded.status == RenderSceneStatus.FAILED.value
    assert reloaded.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
    assert reloaded.failure_origin == "system"
    assert renderer.requests == []  # 不调模型
    assert _attempt_count(db_session) == 0  # 无 HTTP 调用 → 无 attempt
    assert db_session.get(db_models.RenderJob, job.id).status == (
        RenderJobStatus.FAILED.value
    )


def test_missing_storage_fails_closed_without_inventing_sent_maps(
    db_session: Session,
) -> None:
    """无 storage 时 model_input 无法投递，禁止把完整 bundle 记成实发。"""
    job, scene_ids = _job_with_scene(db_session)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        model_snapshot=_model_snapshot("ali_multimodal"),
        furniture_control_style="semantic_footprint_v1",
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_ids[0])
    assert reloaded.status == RenderSceneStatus.FAILED.value
    assert reloaded.failure_code == error_codes.INPUT_CONTROL_MAP_FAILED
    assert renderer.requests == []
    assets = db_session.scalars(
        select(db_models.RenderAsset).where(
            db_models.RenderAsset.render_scene_id == scene_ids[0]
        )
    ).all()
    assert assets == []


def test_missing_snapshot_row_after_first_render_fails_hard(
    db_session: Session,
) -> None:
    """首次渲染成功(已消费冻结输入)→ 快照行丢失 → 重试必须硬失败,
    绝不拿运行时重解冒充原冻结输入(§6.1 不允许在运行中修改输入)。"""
    job, scene_ids = _job_with_scene(db_session)
    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    _persist_spec(db_session, scene)

    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)
    reloaded = db_session.get(db_models.RenderScene, scene_ids[0])
    assert reloaded.status == RenderSceneStatus.SUCCEEDED.value
    assert len(renderer.requests) == 1

    # 快照丢失后重试(等价 retry_failed_scene 的显式重置路径)。
    # 注:scene 对快照是 SET NULL 外键,删行会清空 scene.scene_spec_snapshot_id——
    # 先记下 id,删后重新钉回,模拟"任务创建后快照被物理清出"的悬挂引用。
    snapshot_id = reloaded.scene_spec_snapshot_id
    db_session.delete(
        db_session.get(db_models.SceneSpecSnapshot, snapshot_id)
    )
    db_session.commit()
    reloaded.scene_spec_snapshot_id = snapshot_id
    reloaded.status = RenderSceneStatus.PENDING.value
    db_session.commit()

    job2 = db_session.get(db_models.RenderJob, job.id)
    job2.status = RenderJobStatus.QUEUED.value
    db_session.commit()
    pipeline.run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_ids[0])
    assert reloaded.status == RenderSceneStatus.FAILED.value
    assert reloaded.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
    assert reloaded.failure_origin == "system"
    assert len(renderer.requests) == 1  # 重试未调模型
    assert _attempt_count(db_session) == 1  # 仅首次渲染的 attempt


def test_missing_snapshot_row_before_first_render_fails_hard(
    db_session: Session,
) -> None:
    """无豁免:scene 仍 PENDING、从未渲染(无 attempt)而快照行物理缺失 →
    同样 input_snapshot_invalid 硬失败。fail-closed 边界只看快照字段是否
    NULL——id 已绑定即语义已绑定,丢失快照回退运行时会静默改道(§4 原则 #10),
    即使是首渲也不例外(旧"首渲豁免"已移除)。"""
    job, scene_ids = _job_with_scene(db_session)
    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    _persist_spec(db_session, scene)
    # SET NULL 外键:删行会清空 FK——先记下 id,删后重新钉回(悬挂引用)
    snapshot_id = scene.scene_spec_snapshot_id
    db_session.delete(db_session.get(db_models.SceneSpecSnapshot, snapshot_id))
    db_session.commit()
    scene.scene_spec_snapshot_id = snapshot_id
    db_session.commit()

    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_ids[0])
    assert reloaded.status == RenderSceneStatus.FAILED.value
    assert reloaded.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
    assert reloaded.failure_origin == "system"
    assert renderer.requests == []  # 不调模型
    assert _attempt_count(db_session) == 0  # 无 HTTP 调用 → 无 attempt


def test_missing_snapshot_id_fails_closed(
    db_session: Session,
) -> None:
    """缺少 SceneSpec V2 一律硬失败，不再运行时重解。"""
    job, scene_ids = _job_with_scene(db_session, freeze_scenes=False)

    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_ids[0])
    assert reloaded.status == RenderSceneStatus.FAILED.value
    assert reloaded.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
    assert renderer.requests == []


# ---------------------------------------------------------------------------
# 2. #3B:job 冻结尺寸契约残缺 → input_snapshot_invalid;字段为 NULL → 运行时推导
# ---------------------------------------------------------------------------


def test_corrupt_frozen_size_contract_fails_all_scenes(
    db_session: Session,
) -> None:
    """job 有 renderer_config_snapshot_json 但 size_contract 缺字段 → 所有
    PENDING 场景以 input_snapshot_invalid 失败,不调模型(§6.1 不允许运行中改输入)。"""
    job, scene_ids = _job_with_scene(
        db_session,
        renderer_config_snapshot={
            "size_contract": {
                "logical_viewport": [960, 640],
                # provider_input / requested_output / resize_policy_version 残缺
            }
        },
        scene_count=2,
    )
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        control_image_size=(1280, 853),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    assert renderer.requests == []
    for scene_id in scene_ids:
        scene = db_session.get(db_models.RenderScene, scene_id)
        assert scene.status == RenderSceneStatus.FAILED.value
        assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
        assert scene.failure_origin == "system"
    assert _attempt_count(db_session) == 0
    assert db_session.get(db_models.RenderJob, job.id).status == (
        RenderJobStatus.FAILED.value
    )


def test_malformed_frozen_size_contract_values_fail_hard(
    db_session: Session,
) -> None:
    """size_contract 字段齐全但值非法(非二元组)→ 同样 input_snapshot_invalid。"""
    job, scene_ids = _job_with_scene(
        db_session,
        renderer_config_snapshot={
            "size_contract": {
                "logical_viewport": [960, 640],
                "provider_input": "not-a-size",
                "requested_output": [960, 640],
                "resize_policy_version": "resize-policy-v1",
            }
        },
    )
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    assert renderer.requests == []
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID


@pytest.mark.parametrize(
    "size_contract_payload",
    [
        pytest.param("missing-key", id="size-contract-key-missing"),
        pytest.param("not-a-size", id="size-contract-is-string"),
        pytest.param([960, 640], id="size-contract-is-list"),
    ],
)
def test_snapshot_with_invalid_size_contract_fails_hard(
    db_session: Session, size_contract_payload: object
) -> None:
    """fail-closed 边界只看字段是否 NULL:renderer_config_snapshot_json 非 NULL
    (含"有冻结但 size_contract 缺失/非 dict")→ 一律硬失败,绝不拿运行时推导
    冒充冻结值。"""
    snapshot = (
        {"version": "render-config-snapshot-v1"}
        if size_contract_payload == "missing-key"
        else {
            "version": "render-config-snapshot-v1",
            "size_contract": size_contract_payload,
        }
    )
    job, scene_ids = _job_with_scene(db_session, renderer_config_snapshot=snapshot)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        control_image_size=(1280, 853),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    assert renderer.requests == []
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
    assert scene.failure_origin == "system"
    assert _attempt_count(db_session) == 0


def test_empty_dict_snapshot_fails_hard(db_session: Session) -> None:
    """``{}`` 是"有冻结但内容残缺"(≠ NULL)→ input_snapshot_invalid,
    不回退运行时推导。区分:``{}``(非 NULL)→ 硬失败;None(NULL)→ 回退。"""
    job, scene_ids = _job_with_scene(db_session, renderer_config_snapshot={})
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        control_image_size=(1280, 853),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    assert renderer.requests == []
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
    assert scene.failure_origin == "system"


def test_unsupported_snapshot_version_fails_hard(db_session: Session) -> None:
    """快照 version 非空但非 render-config-v1(未来版本/未知版本,即使
    size_contract 字段完整合法)→ pipeline 同样 fail-closed:全部场景
    input_snapshot_invalid、不调模型,绝不按未知版本消费冻结字段(第四轮
    审核 P1:worker 与 pipeline 共用同一三态边界,杜绝混用)。"""
    job, scene_ids = _job_with_scene(
        db_session,
        renderer_config_snapshot={
            "version": "render-config-v9",  # 未知未来版本
            "size_contract": {
                "logical_viewport": [960, 640],
                "provider_input": [960, 640],
                "requested_output": [960, 640],
                "resize_policy_version": "resize-policy-v1",
            },
        },
        scene_count=2,
    )
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        control_image_size=(1280, 853),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    assert renderer.requests == []
    for scene_id in scene_ids:
        scene = db_session.get(db_models.RenderScene, scene_id)
        assert scene.status == RenderSceneStatus.FAILED.value
        assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
        assert scene.failure_origin == "system"
    assert _attempt_count(db_session) == 0
    assert db_session.get(db_models.RenderJob, job.id).status == (
        RenderJobStatus.FAILED.value
    )


def test_unfrozen_job_fails_closed_without_runtime_size_derivation(
    db_session: Session,
) -> None:
    """缺少 renderer 快照不再运行时推导尺寸。"""
    job, scene_ids = _job_with_scene(db_session, renderer_config_snapshot=None)
    storage = _MemStorage()
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=storage,
        control_image_size=(1280, 853),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
    assert renderer.requests == []
    assert storage.puts == []


# ---------------------------------------------------------------------------
# 3. #2:attempt.input_hash = 实发口径
# ---------------------------------------------------------------------------


def test_input_hash_is_full_bundle_hash_for_multi_image_protocol(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """主模型实发 whitebox+semantic，input_hash 仍取完整 bundle_hash。"""
    job, scene_ids = _job_with_scene(db_session)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    captured = _spy_pipeline_bundle(pipeline, monkeypatch)
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    assert scene.status == RenderSceneStatus.SUCCEEDED.value
    assert len(renderer.requests[0].control_maps) == 2
    assert len(captured) == 1
    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None
    assert attempt.input_hash == bundle_for_delivery(captured[0]).bundle_hash


def test_control_map_signing_failure_fails_scene_consistently(
    db_session: Session,
) -> None:
    """model_input 控制图签名失败 → 实发必然缺图 → 场景以稳定签名失败码
    显式失败,不调模型、不写 attempt(不留"声称多图实发少图"的假痕)。"""
    job, scene_ids = _job_with_scene(db_session)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_UnsignedStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    assert renderer.requests == []
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.INPUT_CONTROL_MAP_SIGNATURE_FAILED
    assert scene.failure_origin == "system"
    assert _attempt_count(db_session) == 0
    assert "https://" not in (scene.failure_reason or "")


def test_control_map_unreadable_fails_before_provider_without_url_leak(
    db_session: Session,
) -> None:
    job, scene_ids = _job_with_scene(db_session, id_suffix="-unreadable")
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=_UnreadableStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    assert renderer.requests == []
    assert scene.failure_code == error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE
    assert "https://" not in (scene.failure_reason or "")
    assert _attempt_count(db_session) == 0


def test_pre_provider_input_failure_reverses_quota_once(
    db_session: Session,
) -> None:
    job, _scene_ids = _job_with_scene(db_session, id_suffix="-quota")
    debit = db_models.DailyQuotaLedger(
        id="debit-input-failure",
        user_id=job.user_id,
        render_job_id=job.id,
        quota_date=datetime.now(UTC).date(),
        delta=-1,
        reason="render_job_create",
        entry_type="debit",
        idempotency_key=f"debit:{job.id}",
    )
    db_session.add(debit)
    db_session.commit()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=_RecordingRenderer(),
        storage=_UnsignedStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)

    pipeline.run(job.id)
    pipeline.run(job.id)

    entries = db_session.scalars(
        select(db_models.DailyQuotaLedger).where(
            db_models.DailyQuotaLedger.render_job_id == job.id
        )
    ).all()
    assert [(entry.entry_type, entry.delta) for entry in entries] == [
        ("debit", -1),
        ("reversal", 1),
    ]


def test_generation_attempt_keeps_existing_billing_semantics(
    db_session: Session,
) -> None:
    job, scene_ids = _job_with_scene(db_session, id_suffix="-accepted")
    scene = db_session.get(db_models.RenderScene, scene_ids[0])
    scene.status = RenderSceneStatus.FAILED.value
    scene.failure_code = error_codes.INPUT_CONTROL_BUNDLE_INVALID
    scene.failure_origin = "system"
    job.status = RenderJobStatus.FAILED.value
    db_session.add_all(
        [
            db_models.DailyQuotaLedger(
                id="debit-provider-accepted",
                user_id=job.user_id,
                render_job_id=job.id,
                quota_date=datetime.now(UTC).date(),
                delta=-1,
                reason="render_job_create",
                entry_type="debit",
                idempotency_key=f"debit:{job.id}",
            ),
            db_models.RenderAttempt(
                id="attempt-provider-accepted",
                render_scene_id=scene.id,
                attempt_type="generation",
                attempt_no=1,
                status="FAILED",
                provider_request_id="provider-request-accepted",
            ),
        ]
    )
    db_session.commit()
    pipeline = RenderPipeline(db_session=db_session, renderer=_RecordingRenderer())

    pipeline._reverse_quota_if_pre_provider_input_failure(job)

    entries = db_session.scalars(
        select(db_models.DailyQuotaLedger).where(
            db_models.DailyQuotaLedger.render_job_id == job.id
        )
    ).all()
    assert [(entry.entry_type, entry.delta) for entry in entries] == [
        ("debit", -1)
    ]


@pytest.mark.parametrize("status", ["SUCCEEDED", "FAILED"])
def test_effective_request_survives_attempt_finalization(db_session: Session, status: str) -> None:
    _job, scene_ids = _job_with_scene(db_session, freeze_scenes=False)
    pipeline = RenderPipeline(db_session=db_session, renderer=_RecordingRenderer())
    attempt = pipeline._start_attempt(scene_ids[0], 1, "冻结正文", "冻结负面词", None)
    record = {
        "transform_version": "ali-multimodal-request-v1", "model": "wan2.7-image-pro",
        "prompt": "冻结正文及转换后的禁止事项", "parameters": {"n": 1, "size": "960*1280"},
        "image_roles": ["whitebox"],
    }
    pipeline._record_provider_request(attempt, record)
    db_session.expire_all()
    assert db_session.get(db_models.RenderAttempt, attempt.id).usage_json == {
        "provider_request": record,
    }
    result = AiRenderResult(
        image_url="test://image", width=960, height=1280, provider_request_id="provider-1",
        usage_json={"image_count": 1},
    ) if status == "SUCCEEDED" else None
    pipeline._finalize_attempt(
        attempt, status, result=result,
        usage_json={"provider_guard": {"attempts": 1}} if status == "FAILED" else None,
    )
    db_session.expire_all()
    stored = db_session.get(db_models.RenderAttempt, attempt.id)
    assert stored.usage_json["provider_request"] == record
    assert stored.prompt == "冻结正文"
    assert stored.negative_prompt == "冻结负面词"
    if status == "SUCCEEDED":
        assert stored.usage_json["image_count"] == 1
    else:
        assert stored.usage_json["provider_guard"] == {"attempts": 1}
