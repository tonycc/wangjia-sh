"""RENDER-DOC：方案文档 → 冻结布局 → 资产绑定 → 自动取景 → SceneSpec V2。"""

from __future__ import annotations

import hashlib
import json
import math
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from shapely.geometry import Polygon
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.design_assets import constants as C
from app.domains.design_assets.models import (
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetStyleBinding,
)
from app.domains.plan_documents.schemas import PlanDocument
from app.domains.rendering.control_bundle import (
    CONTROL_BUNDLE_SCHEMA_VERSION,
    CONTROL_RENDERER_VERSION_V7,
)
from app.domains.rendering.glb_rasterizer import GEOMETRY_CONTROL_RECIPE_VERSION
from app.domains.rendering.layout_model import item_polygon
from app.domains.rendering.perspective import (
    CAMERA_CONTRACT_VERSION,
    camera_obstacles_for_layout,
    structural_camera_obstacles,
    validate_user_camera,
)
from app.domains.rendering.prompt import (
    RENDER_PROMPT_TEMPLATE_HASH,
    RENDER_PROMPT_TEMPLATE_VERSION,
)
from app.domains.rendering.semantic_map import SEMANTIC_PALETTE_VERSION
from app.domains.rendering.viewport_contract import (
    CAMERA_VIEWPORT_CONTRACT_VERSION,
    build_camera_viewport_contract,
    render_size_contract,
)
from app.domains.scenes.document_freezing import (
    DocumentRoomContext,
    auto_camera_params,
    freeze_document_scene,
)
from app.domains.scenes.document_layout import (
    DocumentLayoutError,
    document_room_layout,
    match_document_room,
)
from app.domains.scenes.document_spatial import document_structure_hash
from app.domains.scenes.plan_assets import asset_fits_item, bind_layout_assets
from app.domains.scenes.plan_camera import FOV_HORIZONTAL_DEG, auto_camera
from app.domains.scenes.plan_scene_builder import (
    PlanSceneInput,
    PlanStyle,
    SlotBinding,
    build_plan_scene_spec,
)
from app.domains.scenes.schemas import ValueSource, validate_dining_members
from app.domains.scenes.schemas_v2 import ArtifactRefSnapshotV1, FrozenInputContractV2
from app.domains.scenes.service import SceneSpecSnapshotService
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec
from tests.domains.design_assets._ready_asset import seed_ready_asset
from tests.domains.scenes.conftest import rect_room, rect_spatial_model

SNAPSHOT_ID = "6f1c2c1e-6a43-4a0e-9a53-0c1f7f2b9a10"
TENANT = "system_default"


def _furniture(category: str, x: float, y: float, rotation: float, size: tuple) -> dict:
    width, depth, height = size
    return {
        "categoryId": category, "presetId": f"{category}-1", "x": x, "y": y,
        "rotation": rotation, "width": width, "depth": depth, "height": height,
        "locked": False, "origin": "auto",
    }


def _document(furniture: dict[str, dict]) -> PlanDocument:
    return PlanDocument.model_validate({
        "schemaVersion": 1, "catalogVersion": "1", "generatorVersion": "1", "name": "测试方案",
        "source": {"kujialePlanId": "plan-1", "structureSnapshotId": SNAPSHOT_ID},
        "nodes": {}, "walls": {}, "openings": {}, "structuralElements": {},
        "rooms": {
            "r-living": {
                "type": "living", "name": "客厅", "floorMaterialId": "floor-wood-1",
                "anchor": {"x": 2500, "y": 2000},
            },
            "r-recess": {
                "type": "window_recess", "name": "飘窗", "floorMaterialId": "floor-wood-1",
                "anchor": {"x": 2500, "y": 2000},
            },
        },
        "furniture": furniture,
        "measurements": {},
    })


# 5000×4000 客厅：沙发靠北墙朝南，电视柜靠东墙朝西，茶几居中，西侧一套餐桌椅。
LIVING = {
    "f-sofa": _furniture("sofa", 2500, 3500, 180, (2400, 950, 850)),
    "f-table": _furniture("coffee-table", 2500, 2400, 0, (1100, 600, 450)),
    "f-tv": _furniture("tv-cabinet", 4800, 2000, 90, (1800, 400, 500)),
    "f-rug": _furniture("rug", 2500, 2400, 0, (2400, 1700, 10)),
    "f-dining": _furniture("dining-set", 1200, 1600, 0, (900, 1800, 850)),
    "f-outside": _furniture("bed", 7000, 2000, 0, (1800, 2000, 900)),
}


def _context(furniture: dict[str, dict] | None = None) -> tuple[PlanDocument, DocumentRoomContext]:
    room = rect_room()
    model = rect_spatial_model(room=room)
    document = _document(LIVING if furniture is None else furniture)
    layout = document_room_layout(document, room, structure_hash="struct-hash-1")
    return document, DocumentRoomContext(model, "struct-hash-1", room, "living", layout)


def _contract(context: DocumentRoomContext) -> FrozenInputContractV2:
    size = render_size_contract().to_dict()
    digest = hashlib.sha256(
        json.dumps(size, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    layout = context.layout
    return FrozenInputContractV2(
        structure_parser_version="kujiale-opening-parser-v2",
        layout_schema_version=layout.schema_version,
        layout_catalog_version=layout.catalog_version,
        layout_ruleset_version=layout.ruleset_version,
        camera_contract_version=CAMERA_CONTRACT_VERSION,
        viewport_contract_version=CAMERA_VIEWPORT_CONTRACT_VERSION,
        control_bundle_schema_version=CONTROL_BUNDLE_SCHEMA_VERSION,
        control_renderer_version=CONTROL_RENDERER_VERSION_V7,
        geometry_control_recipe_version=GEOMETRY_CONTROL_RECIPE_VERSION,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION,
        control_map_style="solid",
        furniture_control_style="semantic_footprint_v1",
        render_mode="edit",
        prompt_template_version=RENDER_PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=RENDER_PROMPT_TEMPLATE_HASH,
        size_contract=size,
        size_contract_hash=digest,
    )


def _scene_input(context: DocumentRoomContext, bindings=None) -> PlanSceneInput:
    camera = auto_camera(context.room, context.spatial_model, context.layout, "living")
    viewport = build_camera_viewport_contract(
        room=context.room,
        spatial_model=context.spatial_model,
        layout=context.layout,
        structure_hash=context.structure_hash,
        layout_revision=0,
        camera_preset_id="user-selected-v1:room-living",
        camera_xy=(camera.eye, camera.target),
        eye_height_mm=camera.eye_height_mm,
        target_height_mm=camera.target_height_mm,
        fov_horizontal_deg=camera.fov_horizontal_deg,
    )
    return PlanSceneInput(
        structure_snapshot_id="struct-1",
        structure_hash=context.structure_hash,
        spatial_model=context.spatial_model,
        room=context.room,
        room_type="客厅",
        layout=context.layout,
        viewport=viewport,
        camera_source=ValueSource.SYSTEM_DEFAULT,
        input_contract=_contract(context),
        style=PlanStyle(
            template_id="style-1", code="modern_minimal", name="现代简约",
            prompt_config={"keywords": ["现代", "简约"]},
        ),
        bindings=bindings or {},
    )


def _artifact(asset: str, purpose: str, path: str) -> ArtifactRefSnapshotV1:
    return ArtifactRefSnapshotV1(
        asset_id=asset, design_asset_version_id=f"v-{asset}", purpose=purpose,
        content_hash="a" * 64, object_path=path, mime_type="model/gltf-binary", byte_size=10,
    )


# ── 文档 → 布局 ──


def test_layout_copies_document_furniture_without_solving() -> None:
    _, context = _context()
    items = {item.slot_id: item for item in context.layout.items}
    assert set(items) == {
        "room-living:f-sofa", "room-living:f-table", "room-living:f-tv", "room-living:f-dining",
    }
    sofa = items["room-living:f-sofa"]
    assert (sofa.name, sofa.role, sofa.required_category) == ("沙发", "primary", "sofa")
    assert (sofa.x_mm, sofa.y_mm) == (2500, 3500)
    assert (sofa.width_mm, sofa.depth_mm, sofa.height_mm) == (2400, 950, 850)
    assert sofa.orientation_deg == 270
    assert context.layout.skipped == ["rug"]


def test_wall_decor_is_skipped_by_render_layout() -> None:
    codes = ("wall-art", "wall-mirror", "wall-tv", "wall-shelf", "wall-lamp")
    _, context = _context({
        code: {**_furniture(code, 2500, 3900, 180, (900, 40, 600)), "elevation": 1300}
        for code in codes
    })
    assert context.layout.items == []
    assert sorted(context.layout.skipped) == sorted(codes)


def test_new_catalog_categories_are_skipped_with_their_own_reason() -> None:
    _, context = _context({
        "tub": _furniture("bathtub", 2500, 3900, 180, (1600, 750, 560)),
        "heater": {
            **_furniture("water-heater", 1500, 3900, 180, (800, 450, 880)),
            "elevation": 1300,
        },
    })
    assert context.layout.items == []
    assert sorted(context.layout.skipped) == ["bathtub", "water-heater"]
    assert context.layout.skipped_reasons == {
        "bathtub": "该品类暂不进入效果图",
        "water-heater": "该品类暂不进入效果图",
    }


def test_furniture_elevation_is_optional_and_bounded() -> None:
    piece = _furniture("wall-art", 2500, 3900, 180, (900, 40, 600))
    assert _document({"f": piece}).furniture["f"].elevation is None
    for value in (0, 1300, 4000):
        document = _document({"f": {**piece, "elevation": value}})
        assert document.furniture["f"].elevation == value
    for value in (-1, 4001, float("nan")):
        with pytest.raises(ValidationError):
            _document({"f": {**piece, "elevation": value}})


def test_wall_material_does_not_change_structure_hash() -> None:
    plain = _document({})
    payload = plain.model_dump(mode="json")
    for room in payload["rooms"].values():
        room["wallMaterialId"] = "wall-tile-1"
    tiled = PlanDocument.model_validate(payload)
    assert all(room.wallMaterialId == "wall-tile-1" for room in tiled.rooms.values())
    assert document_structure_hash(tiled) == document_structure_hash(plain)


@pytest.mark.parametrize("rotation", [0, 37, 90, 180, 270, 315])
def test_footprint_and_front_match_editor_box(rotation: float) -> None:
    _, context = _context({"f": _furniture("bed", 2500, 2000, rotation, (1500, 2000, 900))})
    item = context.layout.items[0]
    a = math.radians(rotation)
    u, v = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    editor = Polygon([
        (2500 + u[0] * i * 750 + v[0] * j * 1000, 2000 + u[1] * i * 750 + v[1] * j * 1000)
        for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ])
    assert item_polygon(item).symmetric_difference(editor).area < 1e-6
    front = math.radians(item.orientation_deg)
    assert math.isclose(math.cos(front), v[0], abs_tol=1e-9)
    assert math.isclose(math.sin(front), v[1], abs_tol=1e-9)


def test_dining_set_is_single_grouped_root() -> None:
    _, context = _context()
    dining = next(item for item in context.layout.items if item.required_category == "dining_set")
    assert dining.name == "餐桌" and dining.group_id and dining.parent_slot_id is None
    validate_dining_members(context.layout.items)


def test_room_is_matched_by_anchor_and_recesses_are_rejected() -> None:
    document, context = _context()
    assert match_document_room(document, context.spatial_model, "r-living").id == "room-living"
    with pytest.raises(DocumentLayoutError) as exc:
        match_document_room(document, context.spatial_model, "r-recess")
    assert exc.value.code == "document_room_unrenderable"
    with pytest.raises(DocumentLayoutError):
        match_document_room(document, context.spatial_model, "r-missing")


# ── 自动取景 ──


def test_auto_camera_frames_primary_furniture_from_the_front() -> None:
    _, context = _context()
    camera = auto_camera(context.room, context.spatial_model, context.layout, "living")
    reason = validate_user_camera(
        (camera.eye, camera.target),
        context.room.polygon,
        eye_height_mm=camera.eye_height_mm,
        target_height_mm=camera.target_height_mm,
        fov_horizontal_deg=camera.fov_horizontal_deg,
        obstacles=[
            *camera_obstacles_for_layout(context.layout),
            *structural_camera_obstacles(context.spatial_model, context.room),
        ],
    )
    assert reason is None
    forward = math.atan2(camera.target[1] - camera.eye[1], camera.target[0] - camera.eye[0])
    # 主体家具（沙发）必须完整入画；电视柜等其余核心家具尽量入画，不作硬性要求。
    sofa = [i for i in context.layout.items if i.required_category == "sofa"]
    for item in sofa:
        for x, y in list(item_polygon(item).exterior.coords)[:-1]:
            angle = math.atan2(y - camera.eye[1], x - camera.eye[0]) - forward
            assert abs(math.degrees(math.atan2(math.sin(angle), math.cos(angle)))) <= (
                FOV_HORIZONTAL_DEG / 2
            )
    # 沙发朝南：机位不得在沙发靠背（北）一侧。
    assert camera.eye[1] < 3500
    assert auto_camera_params(context)["selection_mode"] == "auto"


# ── SceneSpec V2 组装 ──


def test_scene_spec_keeps_editor_positions_and_validates() -> None:
    _, context = _context()
    spec = build_plan_scene_spec(_scene_input(context))
    validate_scene_spec(spec)
    instances = {item.slot_id: item for item in spec.design.furniture_instances}
    sofa = instances["room-living:f-sofa"]
    assert (sofa.world_x_mm, sofa.world_z_mm, sofa.orientation_deg) == (2500, 3500, 270)
    assert sofa.source == ValueSource.USER_OVERRIDE
    assert sofa.resolution_status.value == "unresolved" and sofa.asset_id is None
    assert spec.design.furniture_artifacts == {} and spec.design.appearance_delivery_plan == []
    assert spec.presentation.camera.source == ValueSource.SYSTEM_DEFAULT
    assert "沙发" in spec.design.frozen_prompt
    assert [room.id for room in spec.structure.rooms if room.is_target] == ["room-living"]
    # 同一输入两次构建内容 hash 一致。
    assert build_plan_scene_spec(_scene_input(context)).metadata.content_hash == (
        spec.metadata.content_hash
    )


def test_scene_spec_freezes_bound_assets_and_appearance_plan() -> None:
    _, context = _context()
    binding = SlotBinding(
        asset_id="asset-sofa",
        design_asset_version_id="v-asset-sofa",
        default_orientation_deg=90.0,
        artifacts=(
            _artifact("asset-sofa", "ai_control", "assets/sofa/ai_control.glb"),
            _artifact("asset-sofa", "appearance_ref", "assets/sofa/front.png"),
        ),
    )
    spec = build_plan_scene_spec(
        _scene_input(context, bindings={"room-living:f-sofa": binding})
    )
    sofa = next(i for i in spec.design.furniture_instances if i.slot_id == "room-living:f-sofa")
    assert (sofa.asset_id, sofa.resolution_status.value) == ("asset-sofa", "resolved")
    assert sofa.default_orientation_deg == 90.0
    assert [a.purpose for a in spec.design.furniture_artifacts["room-living:f-sofa"]] == [
        "ai_control", "appearance_ref",
    ]
    # 用户决定（2026-10-12）：外观图只管外形，颜色材质以风格为准
    assert "外观图的颜色材质与风格不一致时以风格为准" in spec.design.frozen_prompt
    (plan,) = spec.design.appearance_delivery_plan
    assert (plan.delivery_kind, plan.slot_ids) == ("primary", ["room-living:f-sofa"])


def test_scene_spec_rejects_binding_for_unknown_slot() -> None:
    _, context = _context()
    binding = SlotBinding("a", "v", 0.0, (_artifact("a", "ai_control", "x.glb"),))
    with pytest.raises(SceneSpecValidationError) as exc:
        build_plan_scene_spec(_scene_input(context, bindings={"nope": binding}))
    assert exc.value.code == "unknown_binding_slot_ids"


# ── 资产绑定与落库 ──


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _seed_asset(
    db: Session,
    asset_id: str,
    *,
    size: tuple,
    geometry: bool = True,
    appearance_converter: str | None = None,
    category: str = "sofa",
) -> None:
    seed_ready_asset(
        db, tenant_id=TENANT, asset_id=asset_id, code=asset_id, semantic_category=category,
        width_mm=size[0], depth_mm=size[1], height_mm=size[2],
    )
    if appearance_converter is not None:
        job = db.get(DesignAssetDerivationJob, f"job-{asset_id}")
        job.result_manifest_json = {"toolchain": {"converter_version": appearance_converter}}
        db.add(DesignAssetArtifact(
            id=f"artifact-{asset_id}-appearance_ref", tenant_id=TENANT, design_asset_id=asset_id,
            design_asset_version_id=f"version-{asset_id}", derivation_job_id=f"job-{asset_id}",
            purpose="appearance_ref", variant="front", format="webp",
            object_path=f"assets/{asset_id}/front.webp", mime_type="image/webp",
            content_hash="e" * 64, byte_size=1000, profile_version="p", profile_hash="h",
            quality_status=C.QUALITY_STATUS_PASSED,
        ))
        db.commit()
    if geometry:
        db.add(DesignAssetArtifact(
            id=f"artifact-{asset_id}-ai_control", tenant_id=TENANT, design_asset_id=asset_id,
            design_asset_version_id=f"version-{asset_id}", derivation_job_id=f"job-{asset_id}",
            purpose="ai_control", variant="default", format="glb",
            object_path=f"assets/{asset_id}/ai_control.glb", mime_type="model/gltf-binary",
            content_hash="d" * 64, byte_size=1000, profile_version="p", profile_hash="h",
            quality_status=C.QUALITY_STATUS_PASSED,
        ))
        db.commit()


def test_bind_assets_prefers_style_then_size_and_requires_geometry(db_session: Session) -> None:
    _, context = _context()
    _seed_asset(db_session, "sofa-far", size=(1800, 850, 850))
    _seed_asset(db_session, "sofa-close", size=(2400, 950, 850))
    _seed_asset(db_session, "sofa-no-mesh", size=(2400, 950, 850), geometry=False)
    _seed_asset(db_session, "sofa-other-style", size=(2400, 950, 850))
    db_session.add(DesignAssetStyleBinding(
        id="bind-1", tenant_id=TENANT, design_asset_id="sofa-other-style",
        style_template_id="style-other", priority=0,
    ))
    db_session.commit()

    bindings = bind_layout_assets(
        db_session, tenant_id=TENANT, style_template_id="style-1",
        room_type_code="living", layout=context.layout,
    )
    assert set(bindings) == {"room-living:f-sofa"}
    assert bindings["room-living:f-sofa"].asset_id == "sofa-close"

    db_session.add(DesignAssetStyleBinding(
        id="bind-2", tenant_id=TENANT, design_asset_id="sofa-far",
        style_template_id="style-1", priority=0,
    ))
    db_session.commit()
    bindings = bind_layout_assets(
        db_session, tenant_id=TENANT, style_template_id="style-1",
        room_type_code="living", layout=context.layout,
    )
    assert bindings["room-living:f-sofa"].asset_id == "sofa-far"


def _dims(width: float, depth: float, height: float) -> SimpleNamespace:
    return SimpleNamespace(width_mm=width, depth_mm=depth, height_mm=height)


def test_asset_fits_item_rejects_distorted_meshes() -> None:
    slot = _dims(2000, 900, 850)
    assert asset_fits_item(_dims(2295, 845, 745), slot, boxy=False)
    # 单人沙发/扶手椅被拉成三人沙发：宽度放大 1.86 倍
    assert not asset_fits_item(_dims(1075, 1420, 931), slot, boxy=False)
    # 整套场景当成沙发：5m 高
    assert not asset_fits_item(_dims(5562, 4132, 5035), slot, boxy=False)
    # 各轴都在范围内但宽深比例差过大
    assert not asset_fits_item(_dims(1300, 1300, 850), slot, boxy=False)
    # 87mm 厚的电视机当成电视柜：箱体类也不放行
    tv_cabinet = _dims(1800, 400, 500)
    assert not asset_fits_item(_dims(1661, 87, 1119), tv_cabinet, boxy=True)
    assert asset_fits_item(_dims(2000, 450, 600), tv_cabinet, boxy=True)
    # 尺寸缺失的资产无法缩放
    assert not asset_fits_item(_dims(0, 900, 850), slot, boxy=True)
    # 编辑器没给高度时只校验宽深
    assert asset_fits_item(_dims(2295, 845, 3000), _dims(2000, 900, 0), boxy=False)
    # 高度只校验范围，不参与宽深比例：矮床头的单人床模型仍可用于 900 高的床位
    assert asset_fits_item(_dims(1737, 1967, 634), _dims(1200, 2000, 900), boxy=False)


def test_bind_assets_skips_distorted_assets(db_session: Session) -> None:
    _, context = _context()
    _seed_asset(db_session, "armchair", size=(1075, 1420, 931))
    bindings = bind_layout_assets(
        db_session, tenant_id=TENANT, style_template_id="style-1",
        room_type_code="living", layout=context.layout,
    )
    assert bindings == {}

    _seed_asset(db_session, "sofa-ok", size=(2295, 845, 745))
    bindings = bind_layout_assets(
        db_session, tenant_id=TENANT, style_template_id="style-1",
        room_type_code="living", layout=context.layout,
    )
    assert bindings["room-living:f-sofa"].asset_id == "sofa-ok"


@pytest.mark.parametrize(
    ("converter", "purposes"),
    [
        ("fbx-obj-derivation-v5", ["ai_control"]),
        ("fbx-obj-derivation-v6", ["ai_control", "appearance_ref"]),
        ("unknown", ["ai_control"]),
    ],
)
def test_bind_assets_freezes_appearance_only_from_fixed_converter(
    db_session: Session, converter: str, purposes: list[str]
) -> None:
    _, context = _context()
    _seed_asset(db_session, "sofa-1", size=(2400, 950, 850), appearance_converter=converter)
    bindings = bind_layout_assets(
        db_session, tenant_id=TENANT, style_template_id="style-1",
        room_type_code="living", layout=context.layout,
    )
    artifacts = bindings["room-living:f-sofa"].artifacts
    assert [a.purpose for a in artifacts] == purposes


def test_bind_assets_leaves_kitchen_pieces_as_box_volumes(db_session: Session) -> None:
    from dataclasses import replace

    from app.domains.rendering.layout_model import FurnitureLayout

    _, context = _context()
    sofa = next(i for i in context.layout.items if i.required_category == "sofa")
    pieces = [
        replace(sofa, slot_id=f"room-living:{category}", required_category=category)
        for category in ("kitchen_cabinet", "kitchen_sink", "cooktop")
    ]
    layout = replace(context.layout, items=pieces)
    assert isinstance(layout, FurnitureLayout)
    # 尺寸完全吻合、带控制网格的橱柜资产也不绑定
    _seed_asset(db_session, "cabinet", size=(2400, 950, 850), category="kitchen_cabinet")
    bindings = bind_layout_assets(
        db_session, tenant_id=TENANT, style_template_id="style-1",
        room_type_code="kitchen", layout=layout,
    )
    assert bindings == {}


def test_freeze_document_scene_persists_spec(db_session: Session) -> None:
    _, context = _context()
    plan = db_models.FloorPlanSnapshot(
        id="fps-1", source_plan_id="plan-1", city="深圳", community_name="测试",
        name="A户型", area_square_meters=Decimal("89.0"), room_summary="2室1厅",
    )
    structure = db_models.StructureSnapshot(
        id="struct-1", floor_plan_snapshot_id=plan.id, rooms=[], walls=[], openings=[],
        element_mesh_summary=[],
    )
    style = db_models.StyleTemplate(
        id="style-1", code="modern_minimal", name="现代简约", description="测试风格",
        prompt_config={"keywords": ["现代", "简约"]},
    )
    user = db_models.User(id="user-1", openid="openid-test")
    job = db_models.RenderJob(
        id="job-1", tenant_id=TENANT, user_id=user.id,
        floor_plan_snapshot_id=plan.id, structure_snapshot_id=structure.id,
        style_template_id=style.id, status="QUEUED",
        renderer_config_snapshot_json={
            "input_contract": _contract(context).model_dump(mode="json")
        },
    )
    scene = db_models.RenderScene(
        id="scene-1", render_job_id=job.id, room_type="客厅",
        structure_room_id=context.room.id, camera_params=auto_camera_params(context),
        status="PENDING",
    )
    db_session.add_all([plan, structure, style, user, job, scene])
    db_session.flush()

    row = freeze_document_scene(
        db_session, job=job, structure_snapshot=structure, style_template=style,
        scene=scene, context=context,
    )

    spec = SceneSpecSnapshotService(db_session).load_spec(tenant_id=TENANT, snapshot_id=row.id)
    sofa = next(i for i in spec.design.furniture_instances if i.slot_id == "room-living:f-sofa")
    assert (sofa.world_x_mm, sofa.world_z_mm) == (2500, 3500)
    assert spec.presentation.camera.source == ValueSource.SYSTEM_DEFAULT
    assert scene.scene_spec_snapshot_id == row.id


def _wall_document(
    *,
    include_split: bool,
    split_thickness: float = 120.0,
    wall_top: float = 2800.0,
    include_door_on_split: bool = False,
) -> PlanDocument:
    """8000×4000 矩形户型，可选在 x=4000 处加一堵隔断墙拆成左右两间。"""
    nodes = {
        "n0": {"x": 0, "y": 0},
        "n1": {"x": 4000, "y": 0},
        "n2": {"x": 8000, "y": 0},
        "n3": {"x": 8000, "y": 4000},
        "n4": {"x": 4000, "y": 4000},
        "n5": {"x": 0, "y": 4000},
    }
    def _w(a: str, b: str, thickness: float = 200, structure: str = "load_bearing") -> dict:
        return {
            "a": a, "b": b, "thickness": thickness,
            "bottom": 0, "top": wall_top, "structure": structure,
        }

    walls = {
        "w-s1": _w("n0", "n1"),
        "w-s2": _w("n1", "n2"),
        "w-e": _w("n2", "n3"),
        "w-n2": _w("n3", "n4"),
        "w-n1": _w("n4", "n5"),
        "w-w": _w("n5", "n0"),
    }
    openings: dict[str, dict] = {}
    rooms: dict[str, dict] = {
        "r-left": {
            "type": "living",
            "name": "客厅",
            "floorMaterialId": "floor-wood-1",
            "anchor": {"x": 2000, "y": 2000},
        },
    }
    if include_split:
        walls["w-split"] = {
            "a": "n1",
            "b": "n4",
            "thickness": split_thickness,
            "bottom": 0,
            "top": wall_top,
            "structure": "partition",
        }
        rooms["r-right"] = {
            "type": "study",
            "name": "书房",
            "floorMaterialId": "floor-wood-1",
            "anchor": {"x": 6000, "y": 2000},
        }
        if include_door_on_split:
            openings["o-door"] = {
                "wallId": "w-split",
                "offset": 2000,
                "width": 900,
                "sill": 0,
                "head": 2100,
                "kind": "swing_door",
                "hinge": "start",
                "swingSide": "left",
            }
    return PlanDocument.model_validate({
        "schemaVersion": 1,
        "catalogVersion": "1",
        "generatorVersion": "1",
        "name": "墙体编辑测试",
        "source": {"kujialePlanId": "plan-1", "structureSnapshotId": SNAPSHOT_ID},
        "nodes": nodes,
        "walls": walls,
        "openings": openings,
        "structuralElements": {},
        "rooms": rooms,
        "furniture": {
            "f-sofa": _furniture("sofa", 2000, 3200, 180, (2000, 900, 850)),
            "f-desk": _furniture("desk", 6000, 2000, 0, (1400, 600, 750)),
        },
        "measurements": {},
    })


def test_resolve_document_room_uses_edited_walls_for_split_merge_and_properties(
    db_session: Session,
) -> None:
    from app.domains.scenes.document_freezing import resolve_document_room

    # 空的原始快照，验证完全走 PlanDocument 墙体而不是依赖快照几何
    structure = db_models.StructureSnapshot(
        id="struct-wall-edit",
        floor_plan_snapshot_id="fps-wall-edit",
        rooms=[],
        walls=[],
        openings=[],
        element_mesh_summary=[],
    )

    # 1. 新增隔断墙拆出书房 + 修改厚度 160mm / 高度 3000mm + 附着门洞
    split_doc = _wall_document(
        include_split=True,
        split_thickness=160.0,
        wall_top=3000.0,
        include_door_on_split=True,
    )
    left_ctx = resolve_document_room(structure, split_doc, "r-left")
    right_ctx = resolve_document_room(structure, split_doc, "r-right")

    assert left_ctx.room.id == "r-left"
    assert right_ctx.room.id == "r-right"
    assert left_ctx.room.ceiling is not None and left_ctx.room.ceiling.closed is True
    assert left_ctx.room.ceiling.height_mm == pytest.approx(3000.0)
    # 拆墙前（有隔断墙）：两间各自净面积约 (4000-180)*(4000-200) ≈ 14.5 m²
    assert 13.5 < (left_ctx.room.area or 0) < 15.5
    assert 13.5 < (right_ctx.room.area or 0) < 15.5
    split_wall = next(w for w in left_ctx.spatial_model.walls if w.id == "w-split")
    assert split_wall.thickness == pytest.approx(160.0)
    assert split_wall.top_mm == pytest.approx(3000.0)
    assert any(o.id == "o-door" and o.kind == "door" for o in left_ctx.spatial_model.openings)

    # 自动机位必须落在拆分后的目标房间内，且通过完整的 SceneSpec V2 校验
    cam_left = auto_camera_params(left_ctx)
    left_poly = Polygon([(p.x, p.y) for p in left_ctx.room.polygon])
    assert left_poly.covers(Polygon.from_bounds(
        cam_left["eye"][0], cam_left["eye"][1], cam_left["eye"][0], cam_left["eye"][1]
    ).centroid)

    # 完整走一遍冻结与 SceneSpec V2 校验
    spec = build_plan_scene_spec(_scene_input(left_ctx))
    validate_scene_spec(spec)
    frozen_split = next(w for w in spec.structure.walls if w.id == "w-split")
    assert frozen_split.thickness_mm is not None
    assert frozen_split.thickness_mm.value == pytest.approx(160.0)
    assert frozen_split.top_mm is not None
    assert frozen_split.top_mm.value == pytest.approx(3000.0)

    # 2. 拆除隔断墙合并两间房
    merged_doc = _wall_document(include_split=False, wall_top=2800.0)
    merged_ctx = resolve_document_room(structure, merged_doc, "r-left")
    assert merged_ctx.structure_hash != left_ctx.structure_hash
    assert all(w.id != "w-split" for w in merged_ctx.spatial_model.walls)
    assert merged_ctx.spatial_model.openings == []
    # 合并后净面积约 (8000-200)*(4000-200) ≈ 29.6 m²
    assert 28.0 < (merged_ctx.room.area or 0) < 31.0
    # 合并后两件家具都在合并后的大房间内
    assert {item.slot_id for item in merged_ctx.layout.items} == {"r-left:f-sofa", "r-left:f-desk"}
    spec_merged = build_plan_scene_spec(_scene_input(merged_ctx))
    validate_scene_spec(spec_merged)


def test_moved_partition_wall_updates_room_areas_and_frozen_scene_spec() -> None:
    from app.domains.scenes.document_freezing import resolve_document_room

    structure = db_models.StructureSnapshot(
        id="struct-wall-move",
        floor_plan_snapshot_id="fps-wall-move",
        rooms=[],
        walls=[],
        openings=[],
        element_mesh_summary=[],
    )
    before_doc = _wall_document(include_split=True, split_thickness=120.0)
    before_left = resolve_document_room(structure, before_doc, "r-left")
    before_right = resolve_document_room(structure, before_doc, "r-right")

    # 模拟将隔断墙从 x=4000 向右平移至 x=5000（左房扩大、右房缩小）
    moved_payload = before_doc.model_dump(mode="json")
    moved_payload["nodes"]["n1"]["x"] = 5000
    moved_payload["nodes"]["n4"]["x"] = 5000
    moved_doc = PlanDocument.model_validate(moved_payload)

    after_left = resolve_document_room(structure, moved_doc, "r-left")
    after_right = resolve_document_room(structure, moved_doc, "r-right")

    assert after_left.structure_hash != before_left.structure_hash
    assert (after_left.room.area or 0) > (before_left.room.area or 0) + 3.0
    assert (after_right.room.area or 0) < (before_right.room.area or 0) - 3.0

    spec_after = build_plan_scene_spec(_scene_input(after_left))
    validate_scene_spec(spec_after)
    frozen_split = next(w for w in spec_after.structure.walls if w.id == "w-split")
    assert all(p.x == pytest.approx(5000.0) for p in frozen_split.points)
