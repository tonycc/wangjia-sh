"""户型方案单房间 → SceneSpec V2（RENDER-DOC，2026-10-11 新写）。

只做一件事：把已经确定的输入（结构快照解析出的空间模型、方案文档家具布局、
冻结机位、风格、资产绑定、风格参考）原样组装成渲染 worker 消费的 SceneSpec V2。
不求解布局、不推导机位、不回退默认机位；任何不一致直接抛 SceneSpecValidationError。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from app.domains.rendering.control_bundle import (
    appearance_primary_map_id,
    appearance_ref_top_k,
    appearance_sheet_map_id,
    uses_ai_control_renderer,
    uses_geometry_control_maps,
)
from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
    WallGeometry,
)
from app.domains.rendering.layout_model import FurnitureLayout, layout_to_prompt_text
from app.domains.rendering.perspective import furniture_screen_spots, visible_openings
from app.domains.rendering.prompt import RenderPromptBuilder
from app.domains.rendering.semantic_map import BOX_VOLUME_CATEGORIES, control_camera_for_room
from app.domains.rendering.viewport_contract import CameraViewportContractV2
from app.domains.scenes.canonical import CanonicalError, with_content_hash
from app.domains.scenes.schemas import (
    DEFAULT_CEILING_HEIGHT_MM,
    DEFAULTS_RULE_VERSION,
    DOOR_HEAD_MM,
    DOOR_SILL_MM,
    OPENING_HEIGHTS_RULE_VERSION,
    WINDOW_HEAD_MM,
    WINDOW_SILL_MM,
    AssumedValue,
    CameraSpec,
    CoordinateSystem,
    FurnitureInstance,
    FurnitureResolutionStatus,
    OutputSize,
    PlanPointMm,
    SceneAssumptions,
    SceneRoom,
    SceneStructuralElement,
    SceneWall,
    ValueSource,
    Vec3Mm,
)
from app.domains.scenes.schemas_v2 import (
    REQUIRED_RULE_VERSIONS_V2,
    AppearanceDeliveryItemV1,
    ArtifactRefSnapshotV1,
    CanonicalOpeningV2,
    DesignLayerV2,
    FrozenInputContractV2,
    PresentationLayerV2,
    SceneSpecMetadataV2,
    SceneSpecV2,
    StructureLayerV2,
    StyleReferenceSnapshotV1,
)
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec

PLAN_SCENE_RULE_VERSION = "plan-scene-builder-v1"

# 追加在 Prompt 末尾的方案出图约束。首轮出图中客厅沙发被画成靛紫色、茶几青绿色、
# 厨房柜门橙紫色——模型把语义分区图的标注色当成了材质色，这里再明确约束一次。
PLAN_PROMPT_SUFFIX = (
    "再次强调：语义分区图中家具的标注色（紫、靛紫、青绿、玫红、橙、黄绿、金棕等）只用于标明"
    "家具类别和位置，家具、柜体、软装的材质与颜色必须按所选风格和风格参考图选择，"
    "画面中不得出现这些标注色。水槽、灶台嵌在橱柜台面上，不放在地面。"
    "家具外观图只参考外形、结构与细节（扶手、靠垫、桌腿、柜门分格等），颜色与材质按所选风格"
    "统一搭配；外观图的颜色材质与风格不一致时以风格为准。"
)


@dataclass(frozen=True)
class PlanStyle:
    template_id: str
    code: str
    name: str
    prompt_config: dict[str, Any] | None
    kit_config: dict[str, Any] | None = None
    kit_revision: int | None = None
    kit_content_hash: str | None = None


@dataclass(frozen=True)
class SlotBinding:
    """单件家具绑定的设计资产；artifacts 至少含 ai_control，最多一张 appearance_ref。"""

    asset_id: str
    design_asset_version_id: str
    default_orientation_deg: float
    artifacts: tuple[ArtifactRefSnapshotV1, ...]

    @property
    def has_geometry(self) -> bool:
        return any(a.purpose == "ai_control" for a in self.artifacts)

    @property
    def has_appearance(self) -> bool:
        return any(a.purpose == "appearance_ref" for a in self.artifacts)


@dataclass(frozen=True)
class PlanSceneInput:
    structure_snapshot_id: str
    structure_hash: str
    spatial_model: SpatialModel
    room: RoomGeometry
    room_type: str  # 场景房型名（中文，与 RenderScene.room_type 一致）
    layout: FurnitureLayout
    viewport: CameraViewportContractV2
    camera_source: ValueSource  # 自动取景 SYSTEM_DEFAULT；用户机位 USER_OVERRIDE
    input_contract: FrozenInputContractV2
    style: PlanStyle
    bindings: dict[str, SlotBinding] = field(default_factory=dict)
    style_reference: StyleReferenceSnapshotV1 | None = None


def _value(value: Any, source: ValueSource, confidence: float, rule: str) -> AssumedValue:
    return AssumedValue(
        value=value,
        source=source,
        confidence=confidence,
        user_confirmed=source == ValueSource.USER_OVERRIDE,
        rule_version=rule,
    )


def _point(point: Point2D) -> PlanPointMm:
    return PlanPointMm(x=point.x, y=point.y)


def _ceiling(room: RoomGeometry) -> AssumedValue:
    if room.ceiling is None:
        return _value(
            DEFAULT_CEILING_HEIGHT_MM, ValueSource.SYSTEM_DEFAULT, 0.6, DEFAULTS_RULE_VERSION
        )
    source = ValueSource(room.ceiling.source)
    confidence = 0.9 if source == ValueSource.SOURCE_SNAPSHOT else 0.6
    return _value(room.ceiling.height_mm, source, confidence, room.ceiling.rule_version)


def _wall(wall: WallGeometry) -> SceneWall:
    source = ValueSource(wall.vertical_source or ValueSource.SYSTEM_DEFAULT.value)
    confidence = 0.9 if source == ValueSource.SOURCE_SNAPSHOT else 0.6

    def vertical(value: float | None) -> AssumedValue | None:
        return None if value is None else _value(value, source, confidence, "room-ceiling-v1")

    return SceneWall(
        id=wall.id,
        curve_type=wall.curve_type,
        points=[_point(p) for p in wall.points],
        thickness_mm=(
            None if wall.thickness is None
            else _value(
                float(wall.thickness), ValueSource.SOURCE_SNAPSHOT, 0.9,
                PLAN_SCENE_RULE_VERSION,
            )
        ),
        bottom_mm=vertical(wall.bottom_mm),
        top_mm=vertical(wall.top_mm),
    )


def _opening(
    opening: OpeningGeometry,
    walls: dict[str, WallGeometry],
    ceiling_mm: float,
    *,
    structure_hash: str,
    parser_version: str,
) -> CanonicalOpeningV2:
    """开口标高：快照给出且落在宿主墙高内时照用，否则按门/窗缺省并截到墙顶。"""
    wall_top = max(
        (walls[h].top_mm for h in opening.host_ids if h in walls and walls[h].top_mm),
        default=ceiling_mm,
    )
    sill, head = opening.sill_mm, opening.head_mm
    if sill is not None and head is not None and 0 <= sill < head <= wall_top:
        source, confidence, rule = ValueSource.SOURCE_SNAPSHOT, 0.95, PLAN_SCENE_RULE_VERSION
    else:
        is_window = opening.kind == "window"
        sill = WINDOW_SILL_MM if is_window else DOOR_SILL_MM
        head = min(WINDOW_HEAD_MM if is_window else DOOR_HEAD_MM, wall_top)
        source, confidence, rule = (
            ValueSource.SYSTEM_DEFAULT, 0.55 if is_window else 0.6, OPENING_HEIGHTS_RULE_VERSION
        )
    kind = opening.kind if opening.kind in {"door", "window", "opening"} else "opening"
    return CanonicalOpeningV2(
        id=opening.id,
        kind=kind,
        subtype=opening.subtype or opening.kind,
        raw_type=opening.raw_type,
        host_wall_ids=list(opening.host_ids),
        segment_xy=[_point(p) for p in opening.points],
        bottom_z_m=float(sill) / 1000,
        top_z_m=float(head) / 1000,
        vertical_source=source,
        vertical_confidence=confidence,
        vertical_rule_version=rule,
        source_snapshot_hash=structure_hash,
        parser_version=parser_version,
    )


def _structure(inp: PlanSceneInput, ceiling: AssumedValue) -> StructureLayerV2:
    model = inp.spatial_model
    walls = {wall.id: wall for wall in model.walls}
    return StructureLayerV2(
        coordinate_system=CoordinateSystem(),
        rooms=[
            SceneRoom(
                id=room.id,
                name=room.name,
                room_type=room.room_type,
                area_m2=room.area,
                polygon=[_point(p) for p in room.polygon],
                is_target=room.id == inp.room.id,
                ceiling=room.ceiling,
            )
            for room in model.rooms
        ],
        walls=[_wall(wall) for wall in model.walls],
        openings=[
            _opening(
                opening, walls, float(ceiling.value),
                structure_hash=inp.structure_hash,
                parser_version=inp.input_contract.structure_parser_version,
            )
            for opening in model.openings
        ],
        structural_elements=[
            SceneStructuralElement(
                id=element.id, kind=element.kind, polygon=[_point(p) for p in element.polygon]
            )
            for element in model.structural_elements
        ],
        ceiling_height_mm=ceiling,
        wall_height_mm=ceiling.model_copy(),
    )


def _furniture(inp: PlanSceneInput) -> list[FurnitureInstance]:
    layout = inp.layout
    instances = []
    for item in layout.items:
        binding = inp.bindings.get(item.slot_id)
        bound = binding is not None and binding.has_geometry
        instances.append(
            FurnitureInstance(
                slot_id=item.slot_id,
                name=item.name,
                role=item.role,
                required_category=item.required_category,
                group_id=item.group_id,
                parent_slot_id=item.parent_slot_id,
                seat_index=item.seat_index,
                dining_rule_version=item.dining_rule_version,
                asset_id=binding.asset_id if bound else None,
                resolution_status=(
                    FurnitureResolutionStatus.RESOLVED if bound
                    else FurnitureResolutionStatus.UNRESOLVED
                ),
                x_mm=item.x_mm,
                y_mm=item.y_mm,
                world_x_mm=layout.origin_world_x + item.x_mm,
                world_z_mm=layout.origin_world_y + item.y_mm,
                width_mm=float(item.width_mm),
                depth_mm=float(item.depth_mm),
                height_mm=float(item.height_mm),
                orientation_deg=item.orientation_deg,
                default_orientation_deg=binding.default_orientation_deg if bound else 0.0,
                # 方案家具全部来自用户在编辑器确认的文档。
                source=ValueSource.USER_OVERRIDE,
            )
        )
    return instances


def _appearance_plan(inp: PlanSceneInput) -> list[AppearanceDeliveryItemV1]:
    """面积大的家具外观图单独投递（top-K），其余拼成一张联系表；顺序即投递顺序。"""
    items = [
        item for item in inp.layout.items
        if (b := inp.bindings.get(item.slot_id)) is not None
        and b.has_geometry and b.has_appearance
    ]
    items.sort(key=lambda it: (-(float(it.width_mm) * float(it.depth_mm)), it.slot_id))
    top_k = appearance_ref_top_k(inp.input_contract.control_renderer_version)
    plan = [
        AppearanceDeliveryItemV1(
            map_id=appearance_primary_map_id(it.slot_id),
            delivery_kind="primary",
            slot_ids=[it.slot_id],
            furniture_names=[it.name],
        )
        for it in items[:top_k]
    ]
    rest = sorted(items[top_k:], key=lambda it: it.slot_id)
    if rest:
        plan.append(
            AppearanceDeliveryItemV1(
                map_id=appearance_sheet_map_id([it.slot_id for it in rest]),
                delivery_kind="contact_sheet",
                slot_ids=[it.slot_id for it in rest],
                furniture_names=[it.name for it in rest],
            )
        )
    return plan


def _style_keywords(config: dict[str, Any] | None) -> list[str]:
    config = config or {}
    words = [str(w) for key in ("keywords", "tags", "style_keywords")
             for w in (config.get(key) if isinstance(config.get(key), list) else []) if w]
    words += [config[key].strip() for key in ("style", "mood", "palette")
              if isinstance(config.get(key), str) and config[key].strip()]
    return list(dict.fromkeys(words))


def _style_config_version(config: dict[str, Any] | None) -> str | None:
    if config is None:
        return None
    blob = json.dumps(config, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def build_plan_scene_spec(inp: PlanSceneInput) -> SceneSpecV2:
    layout, room, viewport, contract = inp.layout, inp.room, inp.viewport, inp.input_contract
    if layout.room_id != room.id:
        raise SceneSpecValidationError("layout_room_mismatch", "布局房间与目标房间不一致")
    hashes = {layout.structure_hash, viewport.structure_hash}
    if hashes != {inp.structure_hash}:
        raise SceneSpecValidationError(
            "layout_structure_hash_mismatch", "布局/机位与结构快照不一致"
        )
    unknown = sorted(set(inp.bindings) - {item.slot_id for item in layout.items})
    if unknown:
        raise SceneSpecValidationError("unknown_binding_slot_ids", f"绑定了不存在的家具 {unknown}")

    ceiling = _ceiling(room)
    structure = _structure(inp, ceiling)

    # Prompt 与控制图必须用同一冻结相机与画幅（含水平视场）。
    width, height = contract.size_contract.provider_input
    camera_xy = viewport.camera_xy
    eye_m, target_m = viewport.eye_mm.y / 1000, viewport.target_mm.y / 1000
    fov = viewport.fov_horizontal_deg
    render_camera = control_camera_for_room(
        room, width, height, camera_xy=camera_xy, eye_height_m=eye_m,
        target_height_m=target_m, fov_horizontal_deg=fov,
    )
    online = uses_ai_control_renderer(contract.control_renderer_version)
    plan = _appearance_plan(inp) if online else []
    geometry_slots = {
        slot for slot, b in inp.bindings.items() if online and b.has_geometry
    }
    # 控制图里画成实体的家具：绑定网格的，以及按长方体体量绘制的厨房台面件与冰箱。
    solid_slots = geometry_slots | {
        item.slot_id
        for item in layout.items
        if online and item.required_category in BOX_VOLUME_CATEGORIES
    }
    prompt = RenderPromptBuilder().build(
        model=inp.spatial_model,
        room_type=inp.room_type,
        style_name=inp.style.name,
        style_prompt_config=inp.style.prompt_config,
        style_kit_config=inp.style.kit_config,
        has_control_image=True,
        room_id=room.id,
        furniture_plan_text=layout_to_prompt_text(layout, inp.room_type),
        visible_openings=visible_openings(
            inp.spatial_model, room, width, height,
            ceiling_height=float(ceiling.value) / 1000,
            camera_xy=camera_xy, camera=render_camera,
        ),
        furniture_spots=furniture_screen_spots(
            room, layout.items, width, height, camera_xy=camera_xy,
            camera_eye_height_m=eye_m, camera_target_height_m=target_m,
            camera_fov_horizontal_deg=fov,
        ),
        furniture_names=[item.name for item in layout.items],
        furniture_items=layout.items,
        has_style_reference=inp.style_reference is not None,
        semantic_palette_version=contract.semantic_palette_version,
        appearance_primary_names=[
            name for it in plan if it.delivery_kind == "primary" for name in it.furniture_names
        ],
        appearance_sheet_count=sum(
            len(it.slot_ids) for it in plan if it.delivery_kind == "contact_sheet"
        ),
        include_geometry_maps=uses_geometry_control_maps(contract.control_renderer_version),
        real_geometry_names=[i.name for i in layout.items if i.slot_id in solid_slots],
        footprint_names=[i.name for i in layout.items if i.slot_id not in solid_slots],
    )

    style = inp.style
    design = DesignLayerV2(
        furniture_instances=_furniture(inp),
        layout_schema_version=layout.schema_version,
        layout_catalog_version=layout.catalog_version,
        layout_ruleset_version=layout.ruleset_version,
        layout_revision=layout.layout_revision,
        layout_structure_hash=layout.structure_hash,
        layout_origin_world_x_mm=layout.origin_world_x,
        layout_origin_world_y_mm=layout.origin_world_y,
        style_keywords=_style_keywords(style.prompt_config),
        style_prompt_config=style.prompt_config,
        style_source=ValueSource.STYLE_TEMPLATE,
        style_kit=style.kit_config,
        style_name=style.name,
        frozen_prompt=f"{prompt.prompt}\n{PLAN_PROMPT_SUFFIX}",
        frozen_negative_prompt=prompt.negative_prompt,
        style_reference=inp.style_reference,
        furniture_artifacts={
            slot: list(binding.artifacts)
            for slot, binding in sorted(inp.bindings.items())
            if slot in geometry_slots
        },
        appearance_delivery_plan=plan,
    )

    camera_rule = viewport.version

    def camera_value(value: float) -> AssumedValue:
        return _value(value, inp.camera_source, 1.0, camera_rule)

    eye_h = camera_value(viewport.eye_mm.y)
    target_h = camera_value(viewport.target_mm.y)
    fov_v = camera_value(viewport.fov_horizontal_deg)
    near = _value(viewport.near_mm, ValueSource.SYSTEM_DEFAULT, 0.8, camera_rule)
    far = _value(viewport.far_mm, ValueSource.SYSTEM_DEFAULT, 0.8, camera_rule)
    presentation = PresentationLayerV2(
        camera=CameraSpec(
            eye_mm=Vec3Mm(x=viewport.eye_mm.x, y=viewport.eye_mm.y, z=viewport.eye_mm.z),
            target_mm=Vec3Mm(
                x=viewport.target_mm.x, y=viewport.target_mm.y, z=viewport.target_mm.z
            ),
            eye_height_mm=eye_h,
            target_height_mm=target_h,
            fov_horizontal_deg=fov_v,
            near_mm=near,
            far_mm=far,
            plan_eye=PlanPointMm(x=viewport.eye_mm.x, y=viewport.eye_mm.z),
            plan_target=PlanPointMm(x=viewport.target_mm.x, y=viewport.target_mm.z),
            source=inp.camera_source,
        ),
        output_size=OutputSize(
            width=viewport.logical_viewport.width,
            height=viewport.logical_viewport.height,
            source=ValueSource.SYSTEM_DEFAULT,
        ),
        viewport_contract=viewport,
    )

    def opening_default(value: float, confidence: float) -> AssumedValue:
        return _value(value, ValueSource.SYSTEM_DEFAULT, confidence, OPENING_HEIGHTS_RULE_VERSION)

    assumptions = SceneAssumptions(
        ceiling_height_mm=ceiling,
        wall_height_mm=ceiling.model_copy(),
        door_sill_mm=opening_default(DOOR_SILL_MM, 0.6),
        door_head_mm=opening_default(DOOR_HEAD_MM, 0.6),
        window_sill_mm=opening_default(WINDOW_SILL_MM, 0.55),
        window_head_mm=opening_default(WINDOW_HEAD_MM, 0.55),
        eye_height_mm=eye_h,
        target_height_mm=target_h,
        fov_horizontal_deg=fov_v,
        near_mm=near,
        far_mm=far,
    )
    metadata = SceneSpecMetadataV2(
        structure_snapshot_id=inp.structure_snapshot_id,
        structure_hash=inp.structure_hash,
        layout_revision=layout.layout_revision,
        style_template_id=style.template_id,
        style_template_code=style.code,
        style_config_version=_style_config_version(style.prompt_config),
        style_kit_revision=style.kit_revision,
        style_kit_content_hash=style.kit_content_hash,
        rule_versions=dict(REQUIRED_RULE_VERSIONS_V2),
        input_contract=contract,
    )
    spec = SceneSpecV2(
        metadata=metadata,
        structure=structure,
        design=design,
        presentation=presentation,
        assumptions=assumptions,
    )
    validate_scene_spec(spec)
    try:
        hashed = with_content_hash(spec)
    except CanonicalError as exc:
        raise SceneSpecValidationError("canonical_failed", str(exc)) from exc
    validate_scene_spec(hashed)
    return hashed


__all__ = ["PlanSceneInput", "PlanStyle", "SlotBinding", "build_plan_scene_spec"]
