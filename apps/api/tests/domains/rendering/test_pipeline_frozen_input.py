"""阶段 A / Task A8:pipeline 消费冻结输入(SceneSpec + 尺寸契约)+ ControlBundle + preflight。

家具布局测试统一使用当前 ``semantic_footprint_v1`` 配方，控制图直接钉住冻结摆位。

钉住的行为契约(设计 §4 原则 #1/#6、§5、§6):

- **冻结布局不被重解**:scene 挂了 scene_spec_snapshot_id 时,pipeline 从 SceneSpec
  的 design 层重建 FurnitureLayout,**不重跑 solve_room_layout**——用户确认过的
  摆位(layout_revision 已固化进 spec)不得被静默重排(§3.1)。
- **冻结机位**:相机只取用户提交后冻结在 SceneSpec V2 viewport contract
  中的完整相机；无快照、旧相机合同和运行时回退均不再支持。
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
    CONTROL_RENDERER_VERSION_V6,
    CONTROL_RENDERER_VERSION_V7,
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
from app.domains.rendering.instance_map import render_instance_map
from app.domains.rendering.layout_model import FurnitureItem, FurnitureLayout
from app.domains.rendering.perspective import CAMERA_CONTRACT_VERSION
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.prompt import (
    RENDER_PROMPT_TEMPLATE_HASH,
    RENDER_PROMPT_TEMPLATE_VERSION,
)
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.semantic_map import SEMANTIC_PALETTE_VERSION
from app.domains.rendering.viewport_contract import (
    CAMERA_VIEWPORT_CONTRACT_VERSION,
    build_camera_viewport_contract,
    render_size_contract,
)
from app.domains.scenes.schemas_v2 import (
    ArtifactRefSnapshotV1,
    FrozenInputContractV2,
    SceneSpecV2,
    StyleReferenceSnapshotV1,
)
from app.domains.scenes.service import SceneSpecSnapshotService
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest, AiRenderResult

TENANT = "tenant-frozen"
ROOM_ID = "A"
SQUARE = [Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 4000), Point2D(0, 4000)]
USER_CAMERA_XY = ((500.0, 3500.0), (3200.0, 2500.0))
USER_CAMERA_PARAMS = {
    "v": 3,
    "eye": [500.0, 3500.0],
    "target": [3200.0, 2500.0],
    "eye_height_mm": 1600.0,
    "target_height_mm": 1000.0,
    "fov_horizontal_deg": 65.0,
    "selection_mode": "user",
}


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
    room = RoomGeometry(id=ROOM_ID, name="客厅", room_type="living_room", area=16.0, polygon=SQUARE)
    return SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[])


def _persist_spec(
    db_session: Session,
    scene: db_models.RenderScene,
    *,
    structure_snapshot: db_models.StructureSnapshot,
    layout: FurnitureLayout,
    camera_xy=USER_CAMERA_XY,
) -> db_models.SceneSpecSnapshot:
    """按当前唯一 SceneSpec V2 合同冻结完整用户相机。"""
    row, _prompt = _persist_spec_v2(
        db_session,
        scene,
        structure_snapshot=structure_snapshot,
        layout=layout,
        camera_xy=camera_xy,
        control_map_style="solid",
        furniture_control_style="semantic_footprint_v1",
    )
    return row


def _v2_contract(
    layout: FurnitureLayout,
    *,
    camera_contract_version: str = CAMERA_CONTRACT_VERSION,
    style_reference_recipe_version: str | None = None,
    control_map_style: str = "solid",
    furniture_control_style: str = "semantic_footprint_v1",
    render_mode: str = "edit",
    semantic_palette_version: str = SEMANTIC_PALETTE_VERSION,
    control_renderer_version: str = CONTROL_RENDERER_VERSION,
) -> FrozenInputContractV2:
    from app.domains.rendering.control_bundle import uses_geometry_control_maps
    from app.domains.rendering.glb_rasterizer import GEOMETRY_CONTROL_RECIPE_VERSION

    size = render_size_contract()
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
        viewport_contract_version=CAMERA_VIEWPORT_CONTRACT_VERSION,
        control_bundle_schema_version=CONTROL_BUNDLE_SCHEMA_VERSION,
        control_renderer_version=control_renderer_version,
        geometry_control_recipe_version=(
            GEOMETRY_CONTROL_RECIPE_VERSION
            if uses_geometry_control_maps(control_renderer_version)
            else None
        ),
        semantic_palette_version=semantic_palette_version,
        control_map_style=control_map_style,
        furniture_control_style=furniture_control_style,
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
    control_map_style: str = "solid",
    furniture_control_style: str = "semantic_footprint_v1",
    render_mode: str = "edit",
    semantic_palette_version: str = SEMANTIC_PALETTE_VERSION,
    camera_xy=USER_CAMERA_XY,
    control_renderer_version: str = CONTROL_RENDERER_VERSION,
    slot_bindings: dict | None = None,
) -> tuple[db_models.SceneSpecSnapshot, str]:
    contract = _v2_contract(
        layout,
        camera_contract_version=camera_contract_version,
        style_reference_recipe_version=(
            "style-reference-recipe-v2" if style_reference is not None else None
        ),
        control_map_style=control_map_style,
        furniture_control_style=furniture_control_style,
        render_mode=render_mode,
        semantic_palette_version=semantic_palette_version,
        control_renderer_version=control_renderer_version,
    )
    viewport_contract = build_camera_viewport_contract(
        room=_model().rooms[0],
        spatial_model=_model(),
        layout=layout,
        structure_hash=layout.structure_hash,
        layout_revision=layout.layout_revision,
        camera_preset_id="user-selected",
        camera_xy=camera_xy,
        eye_height_mm=1600.0,
        target_height_mm=1000.0,
        fov_horizontal_deg=65.0,
    )
    from app.domains.rendering.prompt_preview import build_frozen_scene_prompt_preview
    from app.domains.scenes.schemas import SceneRoom
    from app.domains.scenes.schemas_v2 import AppearanceDeliveryItemV1
    from tests.helpers.frozen_scene import frozen_scene, rehash, set_camera, set_layout

    spec = frozen_scene()
    spec.metadata.structure_snapshot_id = structure_snapshot.id
    spec.metadata.style_template_id = "st-frozen"
    spec.metadata.input_contract = contract
    spec.structure.rooms = [
        SceneRoom(
            id=ROOM_ID,
            name="客厅",
            room_type="living_room", area_m2=16,
            polygon=[{"x": p.x, "y": p.y} for p in SQUARE],
            is_target=True,
        )
    ]
    spec.structure.walls = []
    spec.structure.openings = []
    spec.structure.structural_elements = []
    set_layout(spec, layout)
    set_camera(spec, viewport_contract)
    spec.design.style_reference = style_reference
    spec.design.style_prompt_config = {"style_keywords": ["冻结风格"]}
    spec.design.furniture_artifacts = slot_bindings or {}
    for slot, artifacts in spec.design.furniture_artifacts.items():
        item = next(item for item in spec.design.furniture_instances if item.slot_id == slot)
        item.asset_id = artifacts[0].asset_id
        item.resolution_status = type(item.resolution_status)("resolved")
        spec.design.appearance_delivery_plan.append(
            AppearanceDeliveryItemV1(
                map_id="appearance_ref:primary:" + slot,
                delivery_kind="primary",
                slot_ids=[slot],
                furniture_names=[item.name],
            )
        )
    preview = build_frozen_scene_prompt_preview(
        spec,
        style_name="现代简约",
        style_prompt_config=spec.design.style_prompt_config,
        style_kit_config=None,
    )
    spec.design.frozen_prompt = preview.prompt
    spec.design.frozen_negative_prompt = preview.negative_prompt
    rehash(spec)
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
            slot_id="A:primary:0",
            name="沙发",
            role="primary",
            x_mm=1700.0,
            y_mm=1200.0,
            width_mm=2200,
            depth_mm=900,
            height_mm=800,
            orientation_deg=90.0,
        ),
        FurnitureItem(
            slot_id="A:secondary:0",
            name="茶几",
            role="secondary",
            x_mm=2050.0,
            y_mm=2000.0,
            width_mm=1200,
            depth_mm=600,
            height_mm=450,
            orientation_deg=180.0,
        ),
    ]
    if not with_user_sofa:
        items = items[1:]
    return FurnitureLayout(
        room_id=ROOM_ID,
        items=items,
        structure_hash=structure_hash,
        origin_world_x=0.0,
        origin_world_y=0.0,
        layout_revision=3,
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
                id="st-frozen",
                code="modern_minimal",
                name="现代简约",
                description="d",
                enabled=True,
                prompt_config={},
            )
        )
    job = db_models.RenderJob(
        id=f"job-frozen{id_suffix}",
        tenant_id=TENANT,
        user_id="user-frozen",
        structure_snapshot_id=(structure_snapshot.id if structure_snapshot is not None else None),
        style_template_id="st-frozen",
        status=RenderJobStatus.QUEUED.value,
        renderer_config_snapshot_json=renderer_config_snapshot,
    )
    scene = db_models.RenderScene(
        id=f"scene-frozen{id_suffix}",
        render_job_id=job.id,
        room_type="客厅",
        structure_room_id=ROOM_ID,
        status=RenderSceneStatus.PENDING.value,
        camera_params=(dict(USER_CAMERA_PARAMS) if camera_params is None else camera_params),
    )
    db_session.add_all([job, scene])
    db_session.commit()
    return job, scene.id


def _structure_snapshot(db_session: Session) -> db_models.StructureSnapshot:
    db_session.add(
        db_models.FloorPlanSnapshot(
            id="fp-frozen",
            source_plan_id="p",
            city="c",
            community_name="cc",
            name="n",
            area_square_meters=50,
            room_summary="s",
        )
    )
    snapshot = db_models.StructureSnapshot(
        id="snap-frozen",
        floor_plan_snapshot_id="fp-frozen",
        rooms=[{"id": ROOM_ID}],
        walls=[],
        openings=[],
        element_mesh_summary=[],
    )
    db_session.add(snapshot)
    db_session.commit()
    return snapshot


def _frozen_job_with_scene(
    db_session: Session,
    *,
    id_suffix: str = "",
) -> tuple[db_models.RenderJob, str]:
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(
        db_session,
        structure_snapshot=snapshot,
        id_suffix=id_suffix,
    )
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    _persist_spec_v2(
        db_session,
        scene,
        structure_snapshot=snapshot,
        layout=_frozen_layout(
            structure_hash=f"struct-hash{id_suffix or '-current'}",
            with_user_sofa=True,
        ),
        control_map_style="solid",
        furniture_control_style="semantic_footprint_v1",
    )
    return job, scene_id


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
            path=path,
            url=f"https://assets.test/{path}",
            content_type=content_type,
            size_bytes=len(data),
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
            image_bytes=b"rendered-image",
            mime_type="image/png",
            width=1280,
            height=1280,
            provider_request_id=f"req-{request.scene_id}",
        )


def _model_snapshot(protocol: str) -> dict:
    return {"protocol": protocol, "model": "test-model", "params": {}, "unit_price": None}


# ---------------------------------------------------------------------------
# 1. 冻结 SceneSpec:布局不重解、机位取冻结值
# ---------------------------------------------------------------------------


def test_v2_pipeline_and_retry_use_frozen_structure_prompt_and_style(
    db_session: Session,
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
        control_map_style="solid",
        furniture_control_style="semantic_footprint_v1",
        render_mode="edit",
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


def test_v2_pipeline_overlays_appearance_region_on_sent_prompt(
    db_session: Session,
) -> None:
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(
        db_session,
        structure_snapshot=snapshot,
        id_suffix="-appearance-region",
    )
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    layout = _frozen_layout(
        structure_hash="struct-hash-appearance-region",
        with_user_sofa=True,
    )
    appearance_bytes = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 30, 30)).save(appearance_bytes, format="PNG")
    sofa_png = appearance_bytes.getvalue()
    sofa_path = "assets/A-primary-0.png"
    slot_bindings = {
        "A:primary:0": [
            ArtifactRefSnapshotV1(
                asset_id="asset-sofa",
                design_asset_version_id="ver-sofa",
                purpose="appearance_ref",
                content_hash=hashlib.sha256(sofa_png).hexdigest(),
                object_path=sofa_path,
                mime_type="image/png",
                byte_size=len(sofa_png),
            )
        ]
    }
    _row, frozen_prompt = _persist_spec_v2(
        db_session,
        scene,
        structure_snapshot=snapshot,
        layout=layout,
        control_renderer_version=CONTROL_RENDERER_VERSION_V7,
        slot_bindings=slot_bindings,
    )
    assert "沙发的外观参考图" in frozen_prompt
    assert "该家具约在画面区域" not in frozen_prompt

    storage = _MemStorage()
    storage.objects[sofa_path] = sofa_png
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=storage,
        model_snapshot=_model_snapshot("ali_multimodal"),
        control_map_style="solid",
        furniture_control_style="semantic_footprint_v1",
        render_mode="edit",
    )
    pipeline.run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_id)
    assert reloaded is not None
    assert len(renderer.requests) == 1, (
        reloaded.failure_code,
        reloaded.failure_reason,
    )
    size = render_size_contract()
    instance = render_instance_map(
        _model(),
        scene.room_type,
        layout,
        size.provider_input[0],
        size.provider_input[1],
        room_id=ROOM_ID,
        camera_xy=USER_CAMERA_XY,
        camera_eye_height_m=USER_CAMERA_PARAMS["eye_height_mm"] / 1000,
        camera_target_height_m=USER_CAMERA_PARAMS["target_height_mm"] / 1000,
        camera_fov_horizontal_deg=USER_CAMERA_PARAMS["fov_horizontal_deg"],
    )
    assert instance is not None
    bbox = next(record.bbox for record in instance.instances if record.slot_id == "A:primary:0")
    assert bbox is not None
    sent_prompt = renderer.requests[0].prompt
    assert "该家具约在画面区域" in sent_prompt
    assert f"({bbox[0]},{bbox[1]})-({bbox[2]},{bbox[3]})" in sent_prompt
    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None
    assert attempt.prompt == sent_prompt
    loaded = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=TENANT,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    assert loaded.design.frozen_prompt == frozen_prompt
    assert "该家具约在画面区域" not in loaded.design.frozen_prompt


def test_v2_pipeline_keeps_v6_sent_prompt_without_region(
    db_session: Session,
) -> None:
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(
        db_session,
        structure_snapshot=snapshot,
        id_suffix="-appearance-region-v6",
    )
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene is not None
    layout = _frozen_layout(
        structure_hash="struct-hash-appearance-region-v6",
        with_user_sofa=True,
    )
    appearance_bytes = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 30, 30)).save(appearance_bytes, format="PNG")
    sofa_png = appearance_bytes.getvalue()
    sofa_path = "assets/A-primary-0-v6.png"
    slot_bindings = {
        "A:primary:0": [
            ArtifactRefSnapshotV1(
                asset_id="asset-sofa-v6",
                design_asset_version_id="ver-sofa-v6",
                purpose="appearance_ref",
                content_hash=hashlib.sha256(sofa_png).hexdigest(),
                object_path=sofa_path,
                mime_type="image/png",
                byte_size=len(sofa_png),
            )
        ]
    }
    _row, frozen_prompt = _persist_spec_v2(
        db_session,
        scene,
        structure_snapshot=snapshot,
        layout=layout,
        control_renderer_version=CONTROL_RENDERER_VERSION_V6,
        slot_bindings=slot_bindings,
    )
    assert "沙发的外观参考图" in frozen_prompt
    storage = _MemStorage()
    storage.objects[sofa_path] = sofa_png
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=storage,
        model_snapshot=_model_snapshot("ali_multimodal"),
        control_map_style="solid",
        furniture_control_style="semantic_footprint_v1",
        render_mode="edit",
    )
    pipeline.run(job.id)
    reloaded = db_session.get(db_models.RenderScene, scene_id)
    assert reloaded is not None
    assert len(renderer.requests) == 1, (
        reloaded.failure_code,
        reloaded.failure_reason,
    )
    sent_prompt = renderer.requests[0].prompt
    assert sent_prompt == frozen_prompt
    assert "该家具约在画面区域" not in sent_prompt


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
        furniture_control_style="semantic_footprint_v1",
        render_mode="edit",
    )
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
    assert "图3仅用于未被家具外观参考锁定的表面材质、颜色及环境光照" in frozen_prompt
    assert "不得照搬图3中的家具、软装、摆位或机位" in frozen_prompt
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
        control_map_style="solid",
        furniture_control_style="semantic_footprint_v1",
        render_mode="edit",
    ).run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_id)
    assert reloaded is not None
    assert reloaded.status == RenderSceneStatus.FAILED.value
    assert reloaded.failure_code == error_codes.INPUT_SNAPSHOT_INVALID
    assert renderer.requests == []


def test_pipeline_uses_frozen_layout_without_resolving(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = _structure_snapshot(db_session)
    job, scene_id = _job_with_scene(db_session, structure_snapshot=snapshot)
    scene = db_session.get(db_models.RenderScene, scene_id)
    layout = _frozen_layout(structure_hash="struct-hash-frozen", with_user_sofa=True)
    _persist_spec(db_session, scene, structure_snapshot=snapshot, layout=layout)

    from app.domains.rendering import pipeline as pipeline_mod

    bundle_layouts: list[FurnitureLayout | None] = []

    real_build_bundle = pipeline_mod.build_control_bundle

    def spy_build_bundle(spatial_model, room_type, size_contract, **kwargs):
        bundle_layouts.append(kwargs.get("furniture_layout"))
        return real_build_bundle(spatial_model, room_type, size_contract, **kwargs)

    monkeypatch.setattr(pipeline_mod, "build_control_bundle", spy_build_bundle)

    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        furniture_control_style="semantic_footprint_v1",
    )
    pipeline.run(job.id)

    reloaded = db_session.get(db_models.RenderScene, scene_id)
    assert reloaded.status == RenderSceneStatus.SUCCEEDED.value, (
        reloaded.failure_code,
        reloaded.failure_reason,
    )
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
    # scene.camera_params 存完整用户机位；冻结 spec 的 viewport 与之同源。
    camera_params = dict(USER_CAMERA_PARAMS)
    job, scene_id = _job_with_scene(
        db_session, structure_snapshot=snapshot, camera_params=camera_params
    )
    scene = db_session.get(db_models.RenderScene, scene_id)
    layout = _frozen_layout(structure_hash="struct-hash-frozen", with_user_sofa=True)
    spec_row = _persist_spec(
        db_session,
        scene,
        structure_snapshot=snapshot,
        layout=layout,
        camera_xy=USER_CAMERA_XY,
    )

    from app.domains.rendering import pipeline as pipeline_mod
    from app.domains.scenes.service import SceneSpecSnapshotService

    spec = SceneSpecSnapshotService(db_session).load_spec(tenant_id=TENANT, snapshot_id=spec_row.id)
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
        db_session=db_session,
        renderer=_RecordingRenderer(),
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        furniture_control_style="semantic_footprint_v1",
    )
    pipeline.run(job.id)

    assert bundle_cameras == [(frozen_eye, frozen_target)]


# ---------------------------------------------------------------------------
# 2. ControlBundle:双图、真实 role、§7.1 字段、bundle_hash → attempt.input_hash
# ---------------------------------------------------------------------------


def test_pipeline_sends_control_bundle_with_real_roles_and_trace_fields(
    db_session: Session,
) -> None:
    job, _scene = _frozen_job_with_scene(db_session)
    storage = _MemStorage()
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=storage,
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline.run(job.id)

    assert len(renderer.requests) == 1
    request = renderer.requests[0]
    # whitebox + semantic 双图、真实角色(lineart 硬编码已退役)
    roles = [control.role for control in request.control_maps]
    assert roles == [ROLE_WHITEBOX, ROLE_SEMANTIC]
    # §7.1 字段:object_path / signed_url / delivery 全部落齐；未消费的 strength 已删除
    for control in request.control_maps:
        assert control.object_path.startswith(f"render-jobs/{job.id}/control-maps/")
        # v3 路径 {attempt}-{order:02d}-{role}-{map_hash}.png：含 role 段、以 map_hash 收尾。
        assert f"-{control.role}-" in control.object_path
        assert control.object_path.endswith(".png")
        assert control.url.startswith("https://assets.test/")
        assert control.url == pipeline._control_signed_url(control.object_path)
        assert control.content_type == "image/png"
        assert control.size_bytes > 0
        assert control.delivery == "model_input"
        assert "strength" not in type(control).model_fields
    # 两张模型输入图和一张质检 instance 图均上传对象存储。
    control_puts = [put for put in storage.puts if "/control-maps/" in put[0]]
    assert len(control_puts) == 3
    # bundle_hash 参与 attempt.input_hash(可追溯/对账)
    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None
    assert attempt.input_hash
    bundle_hashes = {hashlib.sha256(put[2]).hexdigest() for put in control_puts}
    assert attempt.control_image_hash in bundle_hashes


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

    job, scene_id = _frozen_job_with_scene(db_session)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    # 模拟能力矩阵收紧:ali_multimodal 不再声明 semantic → preflight 必拦
    from app.integrations.ai_render.capabilities import ProtocolCapabilities

    monkeypatch.setattr(
        pipeline_mod,
        "get_capabilities",
        lambda protocol: ProtocolCapabilities(
            roles=frozenset({"whitebox"}),
            supports_multi_image=True,
            max_control_images=9,
        ),
    )
    monkeypatch.setattr(
        "app.domains.rendering.preflight.get_capabilities",
        lambda protocol: ProtocolCapabilities(
            roles=frozenset({"whitebox"}),
            supports_multi_image=True,
            max_control_images=9,
        ),
    )
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert renderer.requests == []  # preflight 拦截,不调模型
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.CAPABILITY_CONTROL_ROLE_UNSUPPORTED
    assert scene.failure_origin == "system"
    assert scene.failure_reason.startswith(error_codes.CAPABILITY_CONTROL_ROLE_UNSUPPORTED)
    # preflight 失败无 HTTP 调用 → 无 attempt 留痕(与结构闸同语义)
    attempt_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAttempt))
    assert attempt_count == 0
    assert db_session.get(db_models.RenderJob, job.id).status == (RenderJobStatus.FAILED.value)


def test_preflight_passes_ali_multimodal_bundle(db_session: Session) -> None:
    job, scene_id = _frozen_job_with_scene(db_session)
    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert scene.status == RenderSceneStatus.SUCCEEDED.value
    assert len(renderer.requests) == 1


def test_pipeline_sends_only_model_input_maps_to_provider(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """quality_only/archive_only 控制图上传留档但不进供应商请求(阶段 C 前置钉住)。

    构造含 quality_only(instance)/archive_only(depth) 图的 bundle:三张图全部
    上传留档,但 AiRenderRequest.control_maps 只含 DELIVERY_MODEL_INPUT 的
    whitebox+semantic——留档图误发供应商会让阶段 C 的质检图被当成模型输入。
    """
    from app.domains.rendering import pipeline as pipeline_mod

    job, scene_id = _frozen_job_with_scene(db_session)
    storage = _MemStorage()
    renderer = _RecordingRenderer()

    real_build_bundle = pipeline_mod.build_control_bundle

    def build_with_extra_deliveries(spatial_model, room_type, size_contract, **kwargs):
        bundle = real_build_bundle(spatial_model, room_type, size_contract, **kwargs)
        width, height = size_contract.provider_input
        extras = (
            ControlMapAsset(
                map_id="instance",
                role="instance",
                delivery=DELIVERY_QUALITY_ONLY,
                png_bytes=b"instance-png",
                width=width,
                height=height,
                content_hash="hash-instance",
            ),
            ControlMapAsset(
                map_id="depth",
                role="depth",
                delivery=DELIVERY_ARCHIVE_ONLY,
                png_bytes=b"depth-png",
                width=width,
                height=height,
                content_hash="hash-depth",
            ),
        )
        return replace(bundle, control_maps=bundle.control_maps + extras)

    monkeypatch.setattr(pipeline_mod, "build_control_bundle", build_with_extra_deliveries)

    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=storage,
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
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
    # 留档上传不受影响：基础三图加测试附加的 instance/depth 均落对象存储。
    control_puts = [put for put in storage.puts if "/control-maps/" in put[0]]
    assert len(control_puts) == 5
    # v3 路径 {attempt}-{order:02d}-{role}-{map_hash}.png：role 在倒数第二段。
    uploaded_roles = {put[0].removesuffix(".png").rsplit("-", 2)[-2] for put in control_puts}
    assert uploaded_roles == {ROLE_WHITEBOX, ROLE_SEMANTIC, "instance", "depth"}


# ---------------------------------------------------------------------------
# 4. 错误码分组:旧码经 to_grouped_code 落库
# ---------------------------------------------------------------------------


def test_provider_exception_class_names_land_grouped(db_session: Session) -> None:
    job, scene_id = _frozen_job_with_scene(db_session)

    class _TimeoutRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            from app.integrations.ai_render.base import AiRenderTimeoutError

            raise AiRenderTimeoutError("poll timeout")

    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=_TimeoutRenderer(),
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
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
    job, scene_id = _frozen_job_with_scene(db_session)

    class _WeirdError(AiRenderError):
        pass

    class _WeirdRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            raise _WeirdError("strange provider failure")

    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=_WeirdRenderer(),
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    # 未在映射表内的 AiRenderError 子类 → provider_error,不再裸泄露 Python 类名
    assert scene.failure_code == error_codes.PROVIDER_ERROR


# ---------------------------------------------------------------------------
# 5. 同源性:冻结/回退两路出同一份控制图(A10 的前置不变量)
# ---------------------------------------------------------------------------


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

    semantic_layouts: list[FurnitureLayout | None] = []
    real_semantic = semantic_mod.render_room_semantic

    def spy_semantic(model_arg, room_type, **kwargs):
        semantic_layouts.append(kwargs.get("furniture_layout"))
        return real_semantic(model_arg, room_type, **kwargs)

    monkeypatch.setattr("app.domains.rendering.control_bundle.render_room_semantic", spy_semantic)

    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=_RecordingRenderer(),
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
        furniture_control_style="semantic_footprint_v1",
    )
    pipeline.run(job.id)

    assert len(semantic_layouts) == 1
    used = semantic_layouts[0]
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
    job, scene_id = _frozen_job_with_scene(db_session)

    def _broken_solid(*args, **kwargs):
        return None  # 渲染器返回 None → ControlMapBuildError

    monkeypatch.setattr("app.domains.rendering.control_bundle.render_room_solid", _broken_solid)

    renderer = _RecordingRenderer()
    pipeline = RenderPipeline(
        db_session=db_session,
        renderer=renderer,
        storage=_MemStorage(),
        model_snapshot=_model_snapshot("ali_multimodal"),
    )
    pipeline.run(job.id)

    scene = db_session.get(db_models.RenderScene, scene_id)
    assert renderer.requests == []
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.failure_code == error_codes.INPUT_CONTROL_MAP_FAILED
    assert scene.failure_origin == "system"
