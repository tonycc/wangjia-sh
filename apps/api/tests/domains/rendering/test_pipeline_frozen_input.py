"""阶段 A / Task A8:pipeline 消费冻结输入(SceneSpec + 尺寸契约)+ ControlBundle + preflight。

家具布局测试统一带 furniture_control_style="wireframe":bundle 的 furniture_layout
参数在家具开关打开时才非 None(pipeline 现状语义,控制图叠块钉摆位)。

钉住的行为契约(设计 §4 原则 #1/#6、§5、§6):

- **冻结布局不被重解**:scene 挂了 scene_spec_snapshot_id 时,pipeline 从 SceneSpec
  的 design 层重建 FurnitureLayout,**不重跑 solve_room_layout**——用户确认过的
  摆位(layout_revision 已固化进 spec)不得被静默重排(§3.1)。无快照(旧数据/
  直接构造)才回退现状的运行时求解。
- **冻结机位**:相机取 spec.presentation.camera.plan_eye/plan_target(冻结时经
  camera_for_room 验证/回退),不再运行时重解 scene.camera_params。
- **ControlBundle 替换单图分支**:whitebox+semantic 双图、真实 role(非 lineart
  硬编码),上传后 AiRenderControlMap 带 object_path/signed_url/delivery(§7.1),
  bundle_hash 参与 attempt.input_hash。
- **尺寸契约**:控制图尺寸取 job.renderer_config_snapshot_json.size_contract
  (A7 冻结);无冻结回退运行时推导(control_image_size 参数 → SizeContract)。
- **preflight**:调模型前 run_preflight,失败不调模型、不写 attempt,场景以
  拦截是**预期行为**(A9b 才切在线默认模型到 wan2.7)。
- **错误码分组**:旧码(structure_*/异常类名/质检码)经 to_grouped_code 落库,
  消费方只认分组码。
"""

import hashlib
import io
import json
import struct
from dataclasses import replace

import pytest
from PIL import Image
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.storage import StorageDownload, StorageObject
from app.db import models as db_models
from app.db.base import Base
from app.domains.rendering import error_codes
from app.domains.rendering.control_bundle import (
    CONTROL_BUNDLE_SCHEMA_VERSION,
    CONTROL_RENDERER_VERSION,
    DELIVERY_ARCHIVE_ONLY,
    DELIVERY_MODEL_INPUT,
    DELIVERY_QUALITY_ONLY,
    ROLE_SEMANTIC,
    ROLE_WHITEBOX,
    ControlMapAsset,
)
from app.domains.rendering.control_maps import (
    Point2D,
    RoomGeometry,
    SpatialModel,
)
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.perspective import CAMERA_CONTRACT_VERSION
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.prompt import (
    RENDER_PROMPT_TEMPLATE_HASH,
    RENDER_PROMPT_TEMPLATE_VERSION,
)
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.semantic_map import (
    SEMANTIC_PALETTE_V1,
    SEMANTIC_PALETTE_VERSION,
)
from app.domains.rendering.size_contract import build_size_contract
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from app.domains.scenes.schemas_v2 import (
    FrozenInputContractV2,
    SceneSpecV2,
    StyleReferenceSnapshotV1,
)
from app.domains.scenes.service import SceneSpecSnapshotService
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest, AiRenderResult

TENANT = "tenant-frozen"
ROOM_ID = "A"
SQUARE = [Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 4000), Point2D(0, 4000)]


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


def _persist_spec(
    db_session: Session,
    scene: db_models.RenderScene,
    *,
    structure_snapshot: db_models.StructureSnapshot,
    layout: FurnitureLayout,
    camera_xy=None,
) -> db_models.SceneSpecSnapshot:
    """与 freeze_job_scenes 同路径构建并落库 SceneSpecSnapshot,绑到 scene。"""
    spec = build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id=structure_snapshot.id,
            structure_hash=layout.structure_hash,
            spatial_model=_model(),
            target_room_id=ROOM_ID,
            furniture_layout=layout,
            style_template_id="st-frozen",
            style_template_code="modern_minimal",
            style_prompt_config={},
            camera_xy=camera_xy,
        )
    )
    row = SceneSpecSnapshotService(db_session).create(tenant_id=TENANT, spec=spec)
    scene.scene_spec_snapshot_id = row.id
    db_session.commit()
    return row


def _v2_contract(
    layout: FurnitureLayout,
    *,
    camera_contract_version: str = CAMERA_CONTRACT_VERSION,
    style_reference_recipe_version: str | None = None,
    control_map_style: str = "lineart",
    render_mode: str = "reference",
    semantic_palette_version: str = SEMANTIC_PALETTE_VERSION,
) -> FrozenInputContractV2:
    size = build_size_contract("1280x1280")
    size_payload = size.to_dict()
    size_hash = hashlib.sha256(
        json.dumps(
            size_payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return FrozenInputContractV2(
        structure_parser_version="kujiale-opening-parser-v2",
        layout_schema_version=layout.schema_version,
        layout_catalog_version=layout.catalog_version,
        layout_ruleset_version=layout.ruleset_version,
        camera_contract_version=camera_contract_version,
        control_bundle_schema_version=CONTROL_BUNDLE_SCHEMA_VERSION,
        control_renderer_version=CONTROL_RENDERER_VERSION,
        semantic_palette_version=semantic_palette_version,
        control_map_style=control_map_style,
        furniture_control_style="none",
        render_mode=render_mode,
        prompt_template_version=RENDER_PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=RENDER_PROMPT_TEMPLATE_HASH,
        size_contract=size_payload,
        size_contract_hash=size_hash,
        style_reference_recipe_version=style_reference_recipe_version,
    )


def _persist_spec_v2(
    db_session: Session,
    scene: db_models.RenderScene,
    *,
    structure_snapshot: db_models.StructureSnapshot,
    layout: FurnitureLayout,
    camera_contract_version: str = CAMERA_CONTRACT_VERSION,
    style_reference: StyleReferenceSnapshotV1 | None = None,
    control_map_style: str = "lineart",
    render_mode: str = "reference",
    semantic_palette_version: str = SEMANTIC_PALETTE_VERSION,
) -> tuple[db_models.SceneSpecSnapshot, str]:
    contract = _v2_contract(
        layout,
        camera_contract_version=camera_contract_version,
        style_reference_recipe_version=(
            "style-reference-recipe-v1" if style_reference is not None else None
        ),
        control_map_style=control_map_style,
        render_mode=render_mode,
        semantic_palette_version=semantic_palette_version,
    )
    spec = build_scene_spec_v2(
        SceneSpecBuildInput(
            structure_snapshot_id=structure_snapshot.id,
            structure_hash=layout.structure_hash,
            spatial_model=_model(),
            target_room_id=ROOM_ID,
            furniture_layout=layout,
            style_template_id="st-frozen",
            style_template_code="modern_minimal",
            style_prompt_config={"style_keywords": ["冻结风格"]},
        ),
        input_contract=contract,
        style_name="现代简约",
        room_type="客厅",
        style_reference=style_reference,
    )
    row = SceneSpecSnapshotService(db_session).create(tenant_id=TENANT, spec=spec)
    scene.scene_spec_snapshot_id = row.id
    scene.render_job.renderer_config_snapshot_json = {
        "version": "render-config-v1",
        "size_contract": contract.size_contract.model_dump(mode="json"),
        "input_contract": contract.model_dump(mode="json"),
    }
    db_session.commit()
    return row, spec.design.frozen_prompt


def _frozen_layout(*, structure_hash: str, with_user_sofa: bool) -> FurnitureLayout:
    """构造冻结布局:with_user_sofa 时沙发钉在用户确认位(1700,1200)——
    求解器默认摆位不同,据此可区分 pipeline 用的是冻结布局还是重解结果。"""
    items = [
        FurnitureItem(
            slot_id="A:primary:0", name="沙发", role="primary",
            x_mm=1700.0, y_mm=1200.0, width_mm=2200, depth_mm=900,
            height_mm=800, orientation_deg=90.0,
        ),
        FurnitureItem(
            slot_id="A:secondary:0", name="茶几", role="secondary",
            x_mm=2050.0, y_mm=2000.0, width_mm=1200, depth_mm=600,
            height_mm=450, orientation_deg=180.0,
        ),
    ]
    if not with_user_sofa:
        items = items[1:]
    return FurnitureLayout(
        room_id=ROOM_ID, items=items, structure_hash=structure_hash,
        origin_world_x=0.0, origin_world_y=0.0, layout_revision=3,
    )


def _job_with_scene(
    db_session: Session,
    *,
    structure_snapshot: db_models.StructureSnapshot | None = None,
    renderer_config_snapshot: dict | None = None,
    camera_params: dict | None = None,
    id_suffix: str = "",
) -> tuple[db_models.RenderJob, str]:
    if db_session.get(db_models.User, "user-frozen") is None:
        db_session.add(db_models.User(id="user-frozen", openid="openid-frozen"))
    if db_session.get(db_models.StyleTemplate, "st-frozen") is None:
        db_session.add(
            db_models.StyleTemplate(
                id="st-frozen", code="modern_minimal", name="现代简约",
                description="d", enabled=True, prompt_config={},
            )
        )
    job = db_models.RenderJob(
        id=f"job-frozen{id_suffix}", tenant_id=TENANT, user_id="user-frozen",
        structure_snapshot_id=(
            structure_snapshot.id if structure_snapshot is not None else None
        ),
        style_template_id="st-frozen", status=RenderJobStatus.QUEUED.value,
        renderer_config_snapshot_json=renderer_config_snapshot,
    )
    scene = db_models.RenderScene(
        id=f"scene-frozen{id_suffix}", render_job_id=job.id, room_type="客厅",
        structure_room_id=ROOM_ID, status=RenderSceneStatus.PENDING.value,
        camera_params=camera_params,
    )
    db_session.add_all([job, scene])
    db_session.commit()
    return job, scene.id


def _structure_snapshot(db_session: Session) -> db_models.StructureSnapshot:
    db_session.add(
        db_models.FloorPlanSnapshot(
            id="fp-frozen", source_plan_id="p", city="c", community_name="cc",
            name="n", area_square_meters=50, room_summary="s",
        )
    )
    snapshot = db_models.StructureSnapshot(
        id="snap-frozen", floor_plan_snapshot_id="fp-frozen",
        rooms=[{"id": ROOM_ID}], walls=[], openings=[], element_mesh_summary=[],
    )
    db_session.add(snapshot)
    db_session.commit()
    return snapshot




def _use_square_model(pipeline: RenderPipeline) -> None:
    """直构 job 的 rooms=[{"id": "A"}] 载荷建不出有效房间;测试用方厅模型旁路。"""
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]


class _MemStorage:
    """记录 put_bytes;signed_url 返回 https 公网 URL。"""

    def __init__(self) -> None:
        self.puts: list[tuple[str, str, bytes]] = []
        self.objects: dict[str, bytes] = {}

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
    ) -> StorageObject:
        self.puts.append((path, content_type, data))
        self.objects[path] = data
        return StorageObject(
            path=path, url=f"https://assets.test/{path}",
            content_type=content_type, size_bytes=len(data),
        )

    def open_object(self, path: str) -> StorageDownload:
        data = self.objects[path]
        return StorageDownload(
            body=io.BytesIO(data),
            content_type="image/png",
            content_length=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.test/{path}?expires={expires_seconds}"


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


def _png_size(png: bytes) -> tuple[int, int]:
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", png[16:24])


# ---------------------------------------------------------------------------
# 1. 冻结 SceneSpec:布局不重解、机位取冻结值
# ---------------------------------------------------------------------------


def test_v2_pipeline_and_retry_use_frozen_structure_prompt_and_style(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(db_session, structure_snapshot=snapshot)
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    layout = _frozen_layout(
        structure_hash="struct-hash-v2",
        with_user_sofa=True,
    )
    _row, frozen_prompt = _persist_spec_v2(
        db_session,
        scene,
        structure_snapshot=snapshot,
        layout=layout,
    )
    assert scene.scene_spec_snapshot_id is not None
    loaded = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=TENANT,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    assert isinstance(loaded, SceneSpecV2)
    assert loaded.structure.rooms

    template = db_session.get(db_models.StyleTemplate, "st-frozen")
    assert template is not None
    template.code = "mutated-style-code"
    template.name = "事后修改"
    template.prompt_config = {"style_keywords": ["事后修改"]}
    db_session.commit()
    monkeypatch.setattr(
        "app.domains.rendering.pipeline.RenderPromptBuilder.build",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("V2 pipeline must not rebuild prompt")
        ),
    )

    class _FailOnceRenderer(_RecordingRenderer):
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            if not self.requests:
                self.requests.append(request)
                raise AiRenderError("首次调用模拟失败")
            return super().render_scene(request)

    renderer = _FailOnceRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        control_map_style="lineart",
        furniture_control_style="none",
        render_mode="reference",
    )
    pipeline._prepare_spatial_model = lambda current_job: SpatialModel(  # type: ignore[method-assign]
        rooms=[],
        walls=[],
        openings=[],
        structural_elements=[],
    )
    pipeline.run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_id)
    assert reloaded is not None
    assert reloaded.status == RenderSceneStatus.FAILED.value
    assert len(renderer.requests) == 1
    assert renderer.requests[0].prompt == frozen_prompt
    assert renderer.requests[0].style_code == "modern_minimal"

    reloaded.status = RenderSceneStatus.PENDING.value
    reloaded.failure_code = None
    reloaded.failure_reason = None
    reloaded.failure_origin = None
    job = db_session.get(db_models.RenderJob, job.id)
    assert job is not None
    job.status = RenderJobStatus.QUEUED.value
    db_session.commit()
    pipeline.run(job.id)

    assert len(renderer.requests) == 2
    assert [request.prompt for request in renderer.requests] == [
        frozen_prompt,
        frozen_prompt,
    ]
    assert [request.style_code for request in renderer.requests] == [
        "modern_minimal",
        "modern_minimal",
    ]


def test_v2_pipeline_sends_frozen_style_reference_as_third_image(
    db_session: Session,
) -> None:
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(
        db_session,
        structure_snapshot=snapshot,
        id_suffix="-style-ref",
    )
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    layout = _frozen_layout(
        structure_hash="struct-hash-style-ref",
        with_user_sofa=True,
    )
    output = io.BytesIO()
    Image.new("RGB", (320, 256), (198, 172, 145)).save(output, format="PNG")
    style_bytes = output.getvalue()
    style_path = "style-references/tenant-frozen/st-frozen/all/r1.png"
    style_snapshot = StyleReferenceSnapshotV1(
        asset_id="style-ref-1",
        revision=1,
        content_hash=hashlib.sha256(style_bytes).hexdigest(),
        object_path=style_path,
        mime_type="image/png",
        width=320,
        height=256,
        byte_size=len(style_bytes),
        room_family="all",
        status="active",
        quality_status="approved",
        license_status="approved",
        license_name="fixture",
    )
    _row, frozen_prompt = _persist_spec_v2(
        db_session,
        scene,
        structure_snapshot=snapshot,
        layout=layout,
        style_reference=style_snapshot,
        control_map_style="solid",
        render_mode="edit",
    )
    storage = _MemStorage()
    storage.objects[style_path] = style_bytes
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=storage,
        model_snapshot=_model_snapshot("ali_multimodal"),
        control_map_style="solid",
        furniture_control_style="none",
        render_mode="edit",
    )
    _use_square_model(pipeline)

    pipeline.run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_id)
    assert reloaded is not None
    assert len(renderer.requests) == 1, (
        reloaded.failure_code,
        reloaded.failure_reason,
    )
    request = renderer.requests[0]
    assert [control.role for control in request.control_maps] == [
        "whitebox",
        "semantic",
        "style_ref",
    ]
    assert "图3仅用于材质、颜色、灯光、软装和家具审美参考" in frozen_prompt
    assert [control.delivery for control in request.control_maps] == [
        "model_input",
        "model_input",
        "model_input",
    ]


def test_v2_pipeline_rejects_job_contract_drift_without_calling_provider(
    db_session: Session,
) -> None:
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(db_session, structure_snapshot=snapshot)
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    layout = _frozen_layout(
        structure_hash="struct-hash-v2-drift",
        with_user_sofa=True,
    )
    _persist_spec_v2(
        db_session,
        scene,
        structure_snapshot=snapshot,
        layout=layout,
    )
    renderer_config = dict(job.renderer_config_snapshot_json or {})
    input_contract = dict(renderer_config["input_contract"])
    input_contract["control_renderer_version"] = "mutated-after-freeze"
    renderer_config["input_contract"] = input_contract
    job.renderer_config_snapshot_json = renderer_config
    db_session.commit()

    renderer = _RecordingRenderer()
    RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        control_map_style="lineart",
        furniture_control_style="none",
        render_mode="reference",
    ).run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_id)
    assert reloaded is not None
    assert reloaded.status == RenderSceneStatus.FAILED.value
    assert reloaded.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
    assert renderer.requests == []


def test_v2_pipeline_accepts_frozen_camera_contract_v1(
    db_session: Session,
) -> None:
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(
        db_session,
        structure_snapshot=snapshot,
        id_suffix="-camera-v1",
    )
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    layout = _frozen_layout(
        structure_hash="struct-hash-camera-v1",
        with_user_sofa=True,
    )
    _persist_spec_v2(
        db_session,
        scene,
        structure_snapshot=snapshot,
        layout=layout,
        camera_contract_version="camera-contract-v1",
    )
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=_RecordingRenderer(),
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        control_map_style="lineart",
        furniture_control_style="none",
        render_mode="reference",
    )

    loaded = pipeline._load_frozen_scene_spec(job, scene)

    assert isinstance(loaded, SceneSpecV2)
    assert (
        loaded.metadata.input_contract.camera_contract_version
        == "camera-contract-v1"
    )


def test_v2_pipeline_accepts_frozen_semantic_palette_v1(
    db_session: Session,
) -> None:
    """运行时升级 v2 后，存量 v1 SceneSpec 仍按冻结语义色板回放。"""
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(
        db_session,
        structure_snapshot=snapshot,
        id_suffix="-semantic-v1",
    )
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    layout = _frozen_layout(
        structure_hash="struct-hash-semantic-v1",
        with_user_sofa=True,
    )
    _persist_spec_v2(
        db_session,
        scene,
        structure_snapshot=snapshot,
        layout=layout,
        semantic_palette_version=SEMANTIC_PALETTE_V1,
    )
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=_RecordingRenderer(),
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        control_map_style="lineart",
        furniture_control_style="none",
        render_mode="reference",
    )

    loaded = pipeline._load_frozen_scene_spec(job, scene)

    assert isinstance(loaded, SceneSpecV2)
    assert (
        loaded.metadata.input_contract.semantic_palette_version
        == SEMANTIC_PALETTE_V1
    )


def test_pipeline_uses_frozen_layout_without_resolving(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(db_session, structure_snapshot=snapshot)
    scene = db_session.get(db_models.RenderScene, scene_id)
    layout = _frozen_layout(structure_hash="struct-hash-frozen", with_user_sofa=True)
    _persist_spec(db_session, scene, structure_snapshot=snapshot, layout=layout)

    from app.domains.rendering import pipeline as pipeline_mod

    def _solve_forbidden(*args, **kwargs):  # 冻结路径不得重解布局(§3.1)
        raise AssertionError("frozen scene must not re-solve room layout")

    monkeypatch.setattr(pipeline_mod, "solve_room_layout", _solve_forbidden)

    bundle_layouts: list[FurnitureLayout | None] = []

    real_build_bundle = pipeline_mod.build_control_bundle

    def spy_build_bundle(spatial_model, room_type, size_contract, **kwargs):
        bundle_layouts.append(kwargs.get("furniture_layout"))
        return real_build_bundle(spatial_model, room_type, size_contract, **kwargs)

    monkeypatch.setattr(pipeline_mod, "build_control_bundle", spy_build_bundle)

    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        furniture_control_style="wireframe",
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_id)
    assert reloaded.status == RenderSceneStatus.SUCCEEDED.value
    assert len(renderer.requests) == 1
    # 冻结布局(用户确认位 1700/1200 + revision 3)原样进 bundle——不是求解器重解结果
    assert len(bundle_layouts) == 1
    used = bundle_layouts[0]
    assert used is not None
    assert used.layout_revision == 3
    sofa = next(item for item in used.items if item.slot_id == "A:primary:0")
    assert (sofa.x_mm, sofa.y_mm) == (1700.0, 1200.0)


def test_pipeline_uses_frozen_camera_from_scene_spec(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = _structure_snapshot(db_session)
    # scene.camera_params 存了用户原始机位;冻结 spec 的 presentation.camera 与之同源。
    camera_params = {"v": 1, "eye": [500.0, 500.0], "target": [3500.0, 3500.0]}
    job, scene_id = _job_with_scene(
        db_session, structure_snapshot=snapshot, camera_params=camera_params
    )
    scene = db_session.get(db_models.RenderScene, scene_id)
    layout = _frozen_layout(structure_hash="struct-hash-frozen", with_user_sofa=True)
    spec_row = _persist_spec(
        db_session, scene, structure_snapshot=snapshot, layout=layout,
        camera_xy=((500.0, 500.0), (3500.0, 3500.0)),
    )

    from app.domains.rendering import pipeline as pipeline_mod
    from app.domains.scenes.service import SceneSpecSnapshotService

    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=TENANT, snapshot_id=spec_row.id
    )
    # pipeline 对冻结机位取整到毫米(canonical 3 位小数往返的浮点抖动抹平)
    frozen_eye = (
        round(spec.presentation.camera.plan_eye.x),
        round(spec.presentation.camera.plan_eye.y),
    )
    frozen_target = (
        round(spec.presentation.camera.plan_target.x),
        round(spec.presentation.camera.plan_target.y),
    )

    bundle_cameras: list = []
    real_build_bundle = pipeline_mod.build_control_bundle

    def spy_build_bundle(spatial_model, room_type, size_contract, **kwargs):
        bundle_cameras.append(kwargs.get("camera_xy"))
        return real_build_bundle(spatial_model, room_type, size_contract, **kwargs)

    monkeypatch.setattr(pipeline_mod, "build_control_bundle", spy_build_bundle)

    pipeline = RenderPipeline(
        db_session=db_session, renderer=_RecordingRenderer(), storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    assert bundle_cameras == [(frozen_eye, frozen_target)]


def test_pipeline_without_snapshot_falls_back_to_runtime_solve(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """旧数据/直接构造的 job(无 scene_spec_snapshot_id)保持现状:运行时求解布局。"""
    snapshot = _structure_snapshot(db_session)
    job, _scene = _job_with_scene(db_session, structure_snapshot=snapshot)

    from app.domains.rendering import pipeline as pipeline_mod

    solve_calls: list = []
    real_solve = pipeline_mod.solve_room_layout

    def spy_solve(*args, **kwargs):
        solve_calls.append(True)
        return real_solve(*args, **kwargs)

    monkeypatch.setattr(pipeline_mod, "solve_room_layout", spy_solve)

    pipeline = RenderPipeline(
        db_session=db_session, renderer=_RecordingRenderer(), storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]
    pipeline.run(job.id)

    assert solve_calls  # 回退路径确实重解
    scene = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job.id)
    ).one()
    assert scene.status == RenderSceneStatus.SUCCEEDED.value


# ---------------------------------------------------------------------------
# 2. ControlBundle:双图、真实 role、§7.1 字段、bundle_hash → attempt.input_hash
# ---------------------------------------------------------------------------


def test_pipeline_sends_control_bundle_with_real_roles_and_trace_fields(
    db_session: Session,
) -> None:
    job, _scene = _job_with_scene(db_session)
    storage = _MemStorage()
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=storage,
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    assert len(renderer.requests) == 1
    request = renderer.requests[0]
    # whitebox + semantic 双图、真实角色(lineart 硬编码已退役)
    roles = [control.role for control in request.control_maps]
    assert roles == [ROLE_WHITEBOX, ROLE_SEMANTIC]
    # §7.1 字段:object_path / signed_url / delivery 全部落齐；未消费的 strength 已删除
    for control in request.control_maps:
        assert control.object_path.startswith(
            f"render-jobs/{job.id}/control-maps/"
        )
        assert control.object_path.endswith(f"-{control.role}.png")
        assert control.url.startswith("https://assets.test/")
        assert control.url == pipeline._control_signed_url(control.object_path)
        assert control.content_type == "image/png"
        assert control.size_bytes > 0
        assert control.delivery == "model_input"
        assert "strength" not in type(control).model_fields
    # 两张控制图真的上传了对象存储
    control_puts = [put for put in storage.puts if "/control-maps/" in put[0]]
    assert len(control_puts) == 2
    # bundle_hash 参与 attempt.input_hash(可追溯/对账)
    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None
    assert attempt.input_hash
    bundle_hashes = {
        hashlib.sha256(put[2]).hexdigest() for put in control_puts
    }
    assert attempt.control_image_hash in bundle_hashes


def test_pipeline_control_size_comes_from_frozen_size_contract(
    db_session: Session,
) -> None:
    """控制图尺寸取 job 冻结的 size_contract(A7),而非运行时 control_image_size。

    A-fix4 起 pipeline 对快照 version fail-closed:只有 version=render-config-v1
    的冻结才被消费——测试快照须与建单侧 build_renderer_config_snapshot 同形。
    """
    frozen_contract = build_size_contract("1536x1024", long_edge=960)
    job, _scene = _job_with_scene(
        db_session,
        renderer_config_snapshot={
            "version": "render-config-v1",
            "size_contract": frozen_contract.to_dict(),
        },
    )
    storage = _MemStorage()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=_RecordingRenderer(), storage=storage,
        # 运行时推导值与冻结值不同:断言以冻结值为准
        control_image_size=(1280, 853),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]
    pipeline.run(job.id)

    control_puts = [put for put in storage.puts if "/control-maps/" in put[0]]
    assert len(control_puts) == 2
    assert {_png_size(put[2]) for put in control_puts} == {frozen_contract.provider_input}


def test_pipeline_control_size_falls_back_to_runtime_when_unfrozen(
    db_session: Session,
) -> None:
    """无冻结(旧数据/直接构造)→ 回退运行时推导的 SizeContract。"""
    job, _scene = _job_with_scene(db_session)
    storage = _MemStorage()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=_RecordingRenderer(), storage=storage,
        control_image_size=(1280, 853),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]
    pipeline.run(job.id)

    control_puts = [put for put in storage.puts if "/control-maps/" in put[0]]
    assert len(control_puts) == 2
    assert {_png_size(put[2]) for put in control_puts} == {(1280, 853)}


# ---------------------------------------------------------------------------
# 3. preflight:失败不调模型、分组码落 scene
# ---------------------------------------------------------------------------


def test_capability_blocked_when_multi_role_unsupported(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """多图协议但 role 未声明 → capability_* 干净拦截,不调模型、不写 attempt。

    (Liblib 单图场景已被降级路径覆盖;本测验直接打 run_preflight 的 fail-closed
    role 校验——语义图 role 不在能力矩阵时拦在模型调用之前。)
    """
    from app.domains.rendering import pipeline as pipeline_mod

    job, scene_id = _job_with_scene(db_session)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)

    # 模拟能力矩阵收紧:ali_multimodal 不再声明 semantic → preflight 必拦
    from app.integrations.ai_render.capabilities import ProtocolCapabilities

    monkeypatch.setattr(
        pipeline_mod,
        "get_capabilities",
        lambda protocol: ProtocolCapabilities(
            roles=frozenset({"whitebox"}), supports_multi_image=True,
            max_control_images=9,
        ),
    )
    monkeypatch.setattr(
        "app.domains.rendering.preflight.get_capabilities",
        lambda protocol: ProtocolCapabilities(
            roles=frozenset({"whitebox"}), supports_multi_image=True,
            max_control_images=9,
        ),
    )
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert renderer.requests == []  # preflight 拦截,不调模型
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.CAPABILITY_CONTROL_ROLE_UNSUPPORTED
    assert scene.failure_origin == "system"
    assert scene.failure_reason.startswith(
        error_codes.CAPABILITY_CONTROL_ROLE_UNSUPPORTED
    )
    # preflight 失败无 HTTP 调用 → 无 attempt 留痕(与结构闸同语义)
    attempt_count = db_session.scalar(
        select(func.count()).select_from(db_models.RenderAttempt)
    )
    assert attempt_count == 0
    assert db_session.get(db_models.RenderJob, job.id).status == (
        RenderJobStatus.FAILED.value
    )


def test_preflight_passes_ali_multimodal_bundle(db_session: Session) -> None:
    job, scene_id = _job_with_scene(db_session)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene.status == RenderSceneStatus.SUCCEEDED.value
    assert len(renderer.requests) == 1


def test_preflight_rejects_out_of_bounds_camera(db_session: Session) -> None:
    camera_params = {
        "v": 1, "eye": [2.0e8, 0.0], "target": [0.0, 0.0],  # |x| > MAX_COORD_MM
    }
    job, scene_id = _job_with_scene(db_session, camera_params=camera_params)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert renderer.requests == []
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.INPUT_CAMERA_INVALID
    assert scene.failure_origin == "system"


def test_preflight_rejects_camera_outside_target_room(db_session: Session) -> None:
    """数值有限但未越 MAX_COORD_MM、而 eye 在目标房间外的用户机位 →
    input_camera_invalid 硬失败(§6.2「相机位于合法区域」),不再由
    camera_for_room 静默替换成启发式机位(用户冻结的视角不得被改道)。"""
    camera_params = {
        "v": 1, "eye": [-500.0, -500.0], "target": [2000.0, 2000.0],
    }
    job, scene_id = _job_with_scene(db_session, camera_params=camera_params)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert renderer.requests == []
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.INPUT_CAMERA_INVALID
    assert scene.failure_origin == "system"


def test_pipeline_sends_only_model_input_maps_to_provider(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """quality_only/archive_only 控制图上传留档但不进供应商请求(阶段 C 前置钉住)。

    构造含 quality_only(instance)/archive_only(depth) 图的 bundle:三张图全部
    上传留档,但 AiRenderRequest.control_maps 只含 DELIVERY_MODEL_INPUT 的
    whitebox+semantic——留档图误发供应商会让阶段 C 的质检图被当成模型输入。
    """
    from app.domains.rendering import pipeline as pipeline_mod

    job, scene_id = _job_with_scene(db_session)
    storage = _MemStorage()
    renderer = _RecordingRenderer()

    real_build_bundle = pipeline_mod.build_control_bundle

    def build_with_extra_deliveries(spatial_model, room_type, size_contract, **kwargs):
        bundle = real_build_bundle(spatial_model, room_type, size_contract, **kwargs)
        width, height = size_contract.provider_input
        extras = (
            ControlMapAsset(
                role="instance", delivery=DELIVERY_QUALITY_ONLY,
                png_bytes=b"instance-png", width=width, height=height,
                content_hash="hash-instance",
            ),
            ControlMapAsset(
                role="depth", delivery=DELIVERY_ARCHIVE_ONLY,
                png_bytes=b"depth-png", width=width, height=height,
                content_hash="hash-depth",
            ),
        )
        return replace(bundle, control_maps=bundle.control_maps + extras)

    monkeypatch.setattr(pipeline_mod, "build_control_bundle", build_with_extra_deliveries)

    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=storage,
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene.status == RenderSceneStatus.SUCCEEDED.value
    assert len(renderer.requests) == 1
    request = renderer.requests[0]
    # 供应商只收到 model_input 图;quality_only/archive_only 不进发包
    assert [(c.role, c.delivery) for c in request.control_maps] == [
        (ROLE_WHITEBOX, DELIVERY_MODEL_INPUT),
        (ROLE_SEMANTIC, DELIVERY_MODEL_INPUT),
    ]
    # 留档上传不受影响:四张图全部落对象存储
    control_puts = [put for put in storage.puts if "/control-maps/" in put[0]]
    assert len(control_puts) == 4
    uploaded_roles = {put[0].rsplit("-", 1)[-1].removesuffix(".png") for put in control_puts}
    assert uploaded_roles == {ROLE_WHITEBOX, ROLE_SEMANTIC, "instance", "depth"}


def test_fallback_path_rejects_degenerate_camera_separation(
    db_session: Session,
) -> None:
    """无 SceneSpec 快照的回退路径:eye/target 间距 < 300mm → input_camera_invalid
    硬失败(与建单校验/preflight 同阈值),不再由 camera_for_room 静默改道。"""
    camera_params = {
        "v": 1, "eye": [2000.0, 2000.0], "target": [2100.0, 2100.0],  # 间距约 141mm
    }
    job, scene_id = _job_with_scene(db_session, camera_params=camera_params)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert renderer.requests == []
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.INPUT_CAMERA_INVALID
    assert scene.failure_origin == "system"


# ---------------------------------------------------------------------------
# 4. 错误码分组:旧码经 to_grouped_code 落库
# ---------------------------------------------------------------------------


def test_structure_failure_codes_land_grouped(db_session: Session) -> None:
    job, scene_id = _job_with_scene(db_session)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(db_session=db_session, renderer=renderer)
    pipeline._prepare_spatial_model = lambda current_job: None  # type: ignore[method-assign]
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene.status == RenderSceneStatus.FAILED.value
    # 旧码 structure_empty → input_structure_empty;reason 仍以旧码开头(排障口径不变)
    assert scene.failure_code == error_codes.INPUT_STRUCTURE_EMPTY
    assert scene.failure_reason.startswith("structure_empty")
    assert renderer.requests == []


def test_provider_exception_class_names_land_grouped(db_session: Session) -> None:
    job, scene_id = _job_with_scene(db_session)

    class _TimeoutRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            from app.integrations.ai_render.base import AiRenderTimeoutError

            raise AiRenderTimeoutError("poll timeout")

    pipeline = RenderPipeline(
        db_session=db_session, renderer=_TimeoutRenderer(), storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.PROVIDER_TIMEOUT
    assert scene.failure_origin == "provider"
    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None and attempt.status == "FAILED"


def test_unknown_provider_error_lands_provider_error_not_raw_name(
    db_session: Session,
) -> None:
    job, scene_id = _job_with_scene(db_session)

    class _WeirdError(AiRenderError):
        pass

    class _WeirdRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            raise _WeirdError("strange provider failure")

    pipeline = RenderPipeline(
        db_session=db_session, renderer=_WeirdRenderer(), storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    # 未在映射表内的 AiRenderError 子类 → provider_error,不再裸泄露 Python 类名
    assert scene.failure_code == error_codes.PROVIDER_ERROR


# ---------------------------------------------------------------------------
# 5. 同源性:冻结/回退两路出同一份控制图(A10 的前置不变量)
# ---------------------------------------------------------------------------


def test_frozen_and_fallback_paths_produce_identical_bundles(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同一份结构 + 无用户覆盖:冻结 spec 布局 == 求解器布局 → 两条路径的
    bundle(逐图 content_hash)必须逐字节一致。"""
    from app.domains.rendering import pipeline as pipeline_mod
    from app.domains.rendering.furniture_layout import (
        kitchen_hint_from_rooms,
        layout_structure_hash,
        solve_room_layout,
    )
    from app.domains.rendering.structure_validation import structure_snapshot_source

    snapshot = _structure_snapshot(db_session)
    structure_hash = layout_structure_hash(structure_snapshot_source(snapshot))
    model = _model()
    solved = solve_room_layout(
        model.rooms[0], structure_hash=structure_hash, room_label="客厅",
        openings=model.openings, kitchen_hint=kitchen_hint_from_rooms(model.rooms),
    )

    # 冻结路:spec 里钉的就是求解器布局
    job_frozen, scene_frozen_id = _job_with_scene(
        db_session, structure_snapshot=snapshot
    )
    scene_frozen = db_session.get(db_models.RenderScene, scene_frozen_id)
    _persist_spec(
        db_session, scene_frozen, structure_snapshot=snapshot, layout=solved
    )

    captured: list = []
    real_build_bundle = pipeline_mod.build_control_bundle

    def spy_build_bundle(spatial_model, room_type, size_contract, **kwargs):
        bundle = real_build_bundle(spatial_model, room_type, size_contract, **kwargs)
        captured.append(bundle)
        return bundle

    monkeypatch.setattr(pipeline_mod, "build_control_bundle", spy_build_bundle)

    pipeline = RenderPipeline(
        db_session=db_session, renderer=_RecordingRenderer(), storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        furniture_control_style="wireframe",
    )
    _use_square_model(pipeline)
    pipeline.run(job_frozen.id)

    # 回退路:同结构另起一个无快照 job(回退路径不消费 renderer_config_snapshot,
    # 尺寸契约推导与冻结 job 的 runtime-derived 一致)
    job_fallback, _fallback_scene_id = _job_with_scene(
        db_session, structure_snapshot=snapshot, id_suffix="-fallback"
    )
    pipeline.run(job_fallback.id)

    assert len(captured) == 2
    frozen_bundle, fallback_bundle = captured
    assert frozen_bundle.camera_hash == fallback_bundle.camera_hash
    # layout_hash 两路不追求一致:回退路 layout_revision=0 + structure_hash 绑定
    # 结构快照 id,冻结路是 spec 原样搬运(revision/hash 口径来自冻结时)——布局
    # 同源性由下面逐图 content_hash 相等钉住(几何/家具/机位逐字节一致)。
    assert frozen_bundle.control_maps[0].content_hash == (
        fallback_bundle.control_maps[0].content_hash
    )
    assert frozen_bundle.control_maps[1].content_hash == (
        fallback_bundle.control_maps[1].content_hash
    )


def test_frozen_layout_survives_pipeline_when_solver_would_differ(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """冻结布局与求解器默认摆位不同(用户拖过沙发)→ 控制图里必须是冻结位。

    重解会把沙发挪回默认墙位——本测验证明 pipeline 用冻结布局渲染控制图。
    """
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(db_session, structure_snapshot=snapshot)
    scene = db_session.get(db_models.RenderScene, scene_id)
    layout = _frozen_layout(structure_hash="struct-hash-frozen", with_user_sofa=True)
    _persist_spec(db_session, scene, structure_snapshot=snapshot, layout=layout)

    from app.domains.rendering import semantic_map as semantic_mod

    solid_layouts: list[FurnitureLayout | None] = []
    real_solid = semantic_mod.render_room_solid

    def spy_solid(model_arg, room_type, **kwargs):
        solid_layouts.append(kwargs.get("furniture_layout"))
        return real_solid(model_arg, room_type, **kwargs)

    monkeypatch.setattr(
        "app.domains.rendering.control_bundle.render_room_solid", spy_solid
    )

    pipeline = RenderPipeline(
        db_session=db_session, renderer=_RecordingRenderer(), storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        furniture_control_style="wireframe",
    )
    _use_square_model(pipeline)
    pipeline.run(job.id)

    assert len(solid_layouts) == 1
    used = solid_layouts[0]
    assert used is not None
    sofa = next(item for item in used.items if item.slot_id == "A:primary:0")
    assert (sofa.x_mm, sofa.y_mm) == (1700.0, 1200.0)  # 用户冻结位,非求解器默认位
    assert used.layout_revision == 3


# ---------------------------------------------------------------------------
# 6. 杂项:控制图渲染失败 → 分组码;bundle 构建不留半成品
# ---------------------------------------------------------------------------


def test_control_map_build_failure_lands_input_grouped_code(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, scene_id = _job_with_scene(db_session)

    def _broken_solid(*args, **kwargs):
        return None  # 渲染器返回 None → ControlMapBuildError

    monkeypatch.setattr(
        "app.domains.rendering.control_bundle.render_room_solid", _broken_solid
    )

    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session, renderer=renderer, storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline._prepare_spatial_model = lambda current_job: _model()  # type: ignore[method-assign]
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert renderer.requests == []
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.INPUT_CONTROL_MAP_FAILED
    assert scene.failure_origin == "system"
