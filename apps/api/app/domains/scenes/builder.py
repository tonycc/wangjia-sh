"""SceneSpec V2 builder 使用的内部规范化 Builder。

输出不得持久化或进入生产回放。不读当前时间、随机数、数据库或外部服务，
不修改传入的 SpatialModel / FurnitureLayout。
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any

from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    SpatialModel,
    WallGeometry,
    select_target_room,
)
from app.domains.rendering.furniture_layout import FurnitureLayout
from app.domains.rendering.perspective import (
    CameraObstacle,
    CameraPlacementError,
    CameraXY,
    camera_for_room,
    camera_obstacles_for_layout,
    structural_camera_obstacles,
    validate_user_camera,
    validate_user_camera_xy,
)
from app.domains.rendering.viewport_contract import CameraViewportContractV2
from app.domains.scenes.canonical import CanonicalError, with_content_hash
from app.domains.scenes.schemas import (
    BUILDER_RULE_VERSION,
    DEFAULT_CEILING_HEIGHT_MM,
    DEFAULT_EYE_HEIGHT_MM,
    DEFAULT_FAR_MM,
    DEFAULT_FOV_HORIZONTAL_DEG,
    DEFAULT_NEAR_MM,
    DEFAULT_OUTPUT_HEIGHT,
    DEFAULT_OUTPUT_WIDTH,
    DEFAULT_TARGET_HEIGHT_RATIO,
    DEFAULTS_RULE_VERSION,
    DOOR_HEAD_MM,
    DOOR_SILL_MM,
    OPENING_HEIGHTS_RULE_VERSION,
    REQUIRED_RULE_VERSIONS,
    WINDOW_HEAD_MM,
    WINDOW_SILL_MM,
    AssumedValue,
    CameraSpec,
    CoordinateSystem,
    DesignLayer,
    FurnitureInstance,
    FurnitureResolutionStatus,
    OpeningVerticalRange,
    OutputSize,
    PlanPointMm,
    PresentationLayer,
    SceneAssumptions,
    SceneOpening,
    SceneRoom,
    SceneSpecMetadata,
    SceneSpecV1,
    SceneStructuralElement,
    SceneWall,
    StructureLayer,
    ValueSource,
    Vec3Mm,
)
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec


@dataclass(frozen=True)
class SlotArtifactRef:
    """冻结时钉定的单个派生产物引用（builder 中转，落 ArtifactRefSnapshotV1）。"""

    purpose: str
    content_hash: str
    object_path: str
    mime_type: str
    byte_size: int | None = None
    # M4-6 溯源：产物来源派生任务 / 派生 profile（resolved token 路径填充；re-resolve
    # /unresolved 路径为 None）。供审计回溯「哪次派生、按哪个 profile 生成」。
    derivation_job_id: str | None = None
    derivation_profile_hash: str | None = None


@dataclass(frozen=True)
class SlotAssetResolution:
    """冻结阶段单个 slot 的资产绑定解析结果（D1/D5/M4-6）。

    resolved=True 才能携带 ai_control（真几何）。显式 unresolved 时
    asset_id/design_asset_version_id 为 None、artifacts 不得含真实几何，
    渲染走 footprint。兼容补解析成功时 resolved=True，并记录
    resolution_source=server_compat。
    """

    asset_id: str | None
    design_asset_version_id: str | None
    resolved: bool
    artifacts: tuple[SlotArtifactRef, ...] = ()
    resolution_source: str | None = None
    # 钉定自 prepare / 资产目录；控制图摆放与小程序 LOD 共用。
    default_orientation_deg: float = 0.0

    def __post_init__(self) -> None:
        if self.resolved:
            return
        if any(artifact.purpose == "ai_control" for artifact in self.artifacts):
            raise ValueError("unresolved slot cannot carry ai_control")


@dataclass(frozen=True)
class SceneSpecBuildInput:
    structure_snapshot_id: str
    structure_hash: str
    spatial_model: SpatialModel
    target_room_id: str
    furniture_layout: FurnitureLayout
    style_template_id: str | None = None
    style_template_code: str | None = None
    style_prompt_config: dict[str, Any] | None = None
    style_kit_config: dict[str, Any] | None = None
    style_kit_revision: int | None = None
    style_kit_content_hash: str | None = None
    camera_xy: CameraXY | None = None
    viewport_contract: CameraViewportContractV2 | None = None
    # 免费预览占位机位：密铺房间可能没有可出图安全机位，但仍须编译 GLB。
    relax_camera_validation: bool = False
    output_width: int = DEFAULT_OUTPUT_WIDTH
    output_height: int = DEFAULT_OUTPUT_HEIGHT
    # 仅列出用户覆盖的家具 slot；未列出的保持 layout_solver，避免混合布局误标
    user_override_slot_ids: frozenset[str] = frozenset()
    # 逐 slot 资产绑定解析结果（D1/D5，M4-1）：冻结时由 freezing 填充，
    # builder 据此写入 asset_id/resolution_status，builder_v2 据此落 furniture_artifacts。
    slot_bindings: dict[str, SlotAssetResolution] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.slot_bindings is None:
            object.__setattr__(self, "slot_bindings", {})


def _assumed(
    value: Any,
    source: ValueSource,
    *,
    confidence: float,
    rule_version: str,
    user_confirmed: bool = False,
) -> AssumedValue:
    return AssumedValue(
        value=value,
        source=source,
        confidence=confidence,
        user_confirmed=user_confirmed,
        rule_version=rule_version,
    )


def _plan_point(point: Point2D) -> PlanPointMm:
    return PlanPointMm(x=point.x, y=point.y)


def _style_config_version(prompt_config: dict[str, Any] | None) -> str | None:
    if prompt_config is None:
        return None
    payload = json.dumps(prompt_config, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _style_keywords(prompt_config: dict[str, Any] | None) -> list[str]:
    if not prompt_config:
        return []
    keywords: list[str] = []
    for key in ("keywords", "tags", "style_keywords"):
        raw = prompt_config.get(key)
        if isinstance(raw, list):
            keywords.extend(str(item) for item in raw if item)
    for key in ("style", "mood", "palette"):
        raw = prompt_config.get(key)
        if isinstance(raw, str) and raw.strip():
            keywords.append(raw.strip())
    # 稳定去重保序
    seen: set[str] = set()
    ordered: list[str] = []
    for item in keywords:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def _opening_vertical(
    opening: OpeningGeometry,
    ceiling_mm: float,
) -> OpeningVerticalRange:
    if (
        opening.sill_mm is not None
        and opening.head_mm is not None
        and 0 <= opening.sill_mm < opening.head_mm <= ceiling_mm
    ):
        return OpeningVerticalRange(
            sill_mm=_assumed(
                opening.sill_mm,
                ValueSource.SOURCE_SNAPSHOT,
                confidence=0.95,
                rule_version=BUILDER_RULE_VERSION,
            ),
            head_mm=_assumed(
                opening.head_mm,
                ValueSource.SOURCE_SNAPSHOT,
                confidence=0.95,
                rule_version=BUILDER_RULE_VERSION,
            ),
        )
    if opening.kind == "window":
        sill, head = WINDOW_SILL_MM, min(WINDOW_HEAD_MM, ceiling_mm)
        return OpeningVerticalRange(
            sill_mm=_assumed(
                sill,
                ValueSource.SYSTEM_DEFAULT,
                confidence=0.55,
                rule_version=OPENING_HEIGHTS_RULE_VERSION,
            ),
            head_mm=_assumed(
                head,
                ValueSource.SYSTEM_DEFAULT,
                confidence=0.55,
                rule_version=OPENING_HEIGHTS_RULE_VERSION,
            ),
        )
    sill, head = DOOR_SILL_MM, min(DOOR_HEAD_MM, ceiling_mm)
    return OpeningVerticalRange(
        sill_mm=_assumed(
            sill,
            ValueSource.SYSTEM_DEFAULT,
            confidence=0.6,
            rule_version=OPENING_HEIGHTS_RULE_VERSION,
        ),
        head_mm=_assumed(
            head,
            ValueSource.SYSTEM_DEFAULT,
            confidence=0.6,
            rule_version=OPENING_HEIGHTS_RULE_VERSION,
        ),
    )


def _wall_thickness(thickness: float | None) -> AssumedValue | None:
    if thickness is None:
        return None
    # SpatialModel 厚度来自结构快照；单位沿用现有解析（与坐标同为 mm 语义）
    return _assumed(
        float(thickness),
        ValueSource.SOURCE_SNAPSHOT,
        confidence=0.9,
        rule_version=BUILDER_RULE_VERSION,
    )


def _wall_vertical_value(wall: WallGeometry, value: float | None) -> AssumedValue | None:
    if value is None:
        return None
    return _assumed(
        value, ValueSource(wall.vertical_source or "system_default"),
        confidence=0.9 if wall.vertical_source == "source_snapshot" else 0.6,
        rule_version="room-ceiling-v1",
    )


def _build_structure(
    model: SpatialModel, target_room_id: str, ceiling: AssumedValue, wall_h: AssumedValue
) -> StructureLayer:
    rooms = [
        SceneRoom(
            id=room.id,
            name=room.name,
            room_type=room.room_type,
            area_m2=room.area,
            polygon=[_plan_point(p) for p in room.polygon],
            is_target=room.id == target_room_id,
            ceiling=room.ceiling,
        )
        for room in model.rooms
    ]
    walls = [
        SceneWall(
            id=wall.id,
            curve_type=wall.curve_type,
            points=[_plan_point(p) for p in wall.points],
            thickness_mm=_wall_thickness(wall.thickness),
            bottom_mm=_wall_vertical_value(wall, wall.bottom_mm),
            top_mm=_wall_vertical_value(wall, wall.top_mm),
        )
        for wall in model.walls
    ]
    openings = [
        SceneOpening(
            id=opening.id,
            kind=opening.kind,
            points=[_plan_point(p) for p in opening.points],
            host_ids=list(opening.host_ids),
            vertical_range=_opening_vertical(opening, max(
                (
                    wall.top_mm for wall in model.walls
                    if wall.id in opening.host_ids and wall.top_mm is not None
                ),
                default=float(ceiling.value),
            )),
        )
        for opening in model.openings
    ]
    elements = [
        SceneStructuralElement(
            id=el.id,
            kind=el.kind,
            polygon=[_plan_point(p) for p in el.polygon],
        )
        for el in model.structural_elements
    ]
    return StructureLayer(
        coordinate_system=CoordinateSystem(),
        rooms=rooms,
        walls=walls,
        openings=openings,
        structural_elements=elements,
        ceiling_height_mm=ceiling,
        wall_height_mm=wall_h,
    )


def _furniture_source(slot_id: str, user_override_slot_ids: frozenset[str]) -> ValueSource:
    if slot_id in user_override_slot_ids:
        return ValueSource.USER_OVERRIDE
    return ValueSource.LAYOUT_SOLVER


def _build_design(
    layout: FurnitureLayout,
    *,
    style_prompt_config: dict[str, Any] | None,
    style_template_id: str | None,
    style_kit_config: dict[str, Any] | None,
    user_override_slot_ids: frozenset[str],
    slot_bindings: dict[str, SlotAssetResolution] | None = None,
) -> DesignLayer:
    bindings = slot_bindings or {}
    instances = [
        FurnitureInstance(
            slot_id=item.slot_id,
            name=item.name,
            role=item.role,
            required_category=item.required_category,
            room_type_code=item.room_type_code,
            zone_id=item.zone_id,
            zone_type_code=item.zone_type_code,
            spatial_context_hash=item.spatial_context_hash,
            mounting_mode=item.mounting_mode,
            base_elevation_mm=item.base_elevation_mm,
            support_slot_id=item.support_slot_id,
            placement_profile=item.placement_profile,
            placement_rule_version=item.placement_rule_version,
            group_id=item.group_id,
            parent_slot_id=item.parent_slot_id,
            seat_index=item.seat_index,
            dining_rule_version=item.dining_rule_version,
            sofa_geometry=item.sofa_geometry,
            asset_id=(
                bindings[item.slot_id].asset_id if item.slot_id in bindings else item.asset_id
            ),
            resolution_status=(
                FurnitureResolutionStatus.RESOLVED
                if (item.slot_id in bindings and bindings[item.slot_id].resolved)
                or (item.slot_id not in bindings and item.asset_id is not None)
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
            default_orientation_deg=(
                bindings[item.slot_id].default_orientation_deg
                if item.slot_id in bindings
                else item.default_orientation_deg
            ),
            source=_furniture_source(item.slot_id, user_override_slot_ids),
        )
        for item in layout.items
    ]
    style_source = ValueSource.STYLE_TEMPLATE if style_template_id or style_prompt_config else None
    return DesignLayer(
        furniture_instances=instances,
        layout_schema_version=layout.schema_version,
        layout_catalog_version=layout.catalog_version,
        layout_ruleset_version=layout.ruleset_version,
        layout_revision=layout.layout_revision,
        layout_structure_hash=layout.structure_hash,
        layout_origin_world_x_mm=layout.origin_world_x,
        layout_origin_world_y_mm=layout.origin_world_y,
        style_keywords=_style_keywords(style_prompt_config),
        style_prompt_config=copy.deepcopy(style_prompt_config) if style_prompt_config else None,
        style_source=style_source,
        style_kit=copy.deepcopy(style_kit_config) if style_kit_config else None,
    )


# 用户机位合法性统一走 perspective.validate_user_camera_xy(有限+房间内+最小间距),
# 与建单冻结闸(scenes/freezing)、preflight.check_camera、camera_for_room 同一
# 事实源——本模块不再自备判定,避免多套阈值漂移。
def _camera_override_valid(
    room_polygon: list[Point2D],
    camera_xy: CameraXY,
    obstacles: list[CameraObstacle],
) -> bool:
    return validate_user_camera_xy(camera_xy, room_polygon, obstacles) is None


def _build_presentation(
    room_polygon: list[Point2D],
    room,
    *,
    camera_xy: CameraXY | None,
    viewport_contract: CameraViewportContractV2 | None,
    camera_obstacles: list[CameraObstacle],
    output_width: int,
    output_height: int,
    eye_height: AssumedValue,
    target_height: AssumedValue,
    fov: AssumedValue,
    near: AssumedValue,
    far: AssumedValue,
    relax_camera_validation: bool = False,
) -> PresentationLayer:
    if viewport_contract is not None:
        viewport_camera_xy = viewport_contract.camera_xy
        if not relax_camera_validation:
            reason = validate_user_camera(
                viewport_camera_xy,
                room_polygon,
                eye_height_mm=viewport_contract.eye_mm.y,
                target_height_mm=viewport_contract.target_mm.y,
                fov_horizontal_deg=viewport_contract.fov_horizontal_deg,
                obstacles=camera_obstacles,
            )
            if reason is not None:
                raise SceneSpecValidationError("input_camera_invalid", reason)

        def user_value(value: float) -> AssumedValue:
            return _assumed(
                value,
                ValueSource.USER_OVERRIDE,
                confidence=1.0,
                rule_version=viewport_contract.version,
                user_confirmed=True,
            )

        return PresentationLayer(
            camera=CameraSpec(
                eye_mm=Vec3Mm(
                    x=viewport_contract.eye_mm.x,
                    y=viewport_contract.eye_mm.y,
                    z=viewport_contract.eye_mm.z,
                ),
                target_mm=Vec3Mm(
                    x=viewport_contract.target_mm.x,
                    y=viewport_contract.target_mm.y,
                    z=viewport_contract.target_mm.z,
                ),
                eye_height_mm=user_value(viewport_contract.eye_mm.y),
                target_height_mm=user_value(viewport_contract.target_mm.y),
                fov_horizontal_deg=user_value(viewport_contract.fov_horizontal_deg),
                near_mm=near,
                far_mm=far,
                plan_eye=PlanPointMm(
                    x=viewport_contract.eye_mm.x,
                    y=viewport_contract.eye_mm.z,
                ),
                plan_target=PlanPointMm(
                    x=viewport_contract.target_mm.x,
                    y=viewport_contract.target_mm.z,
                ),
                source=ValueSource.USER_OVERRIDE,
            ),
            output_size=OutputSize(
                width=output_width,
                height=output_height,
                source=ValueSource.SYSTEM_DEFAULT,
            ),
        )
    used_override = camera_xy is not None
    if camera_xy is not None and not _camera_override_valid(
        room_polygon,
        camera_xy,
        camera_obstacles,
    ):
        reason = validate_user_camera_xy(camera_xy, room_polygon, camera_obstacles)
        raise SceneSpecValidationError(
            "input_camera_invalid",
            reason or "用户机位未通过家具与结构安全校验",
        )
    try:
        camera = camera_for_room(
            room,
            output_width,
            output_height,
            eye_height=float(eye_height.value) / 1000.0,
            fov_deg=float(fov.value),
            override_xy=camera_xy,
            obstacles=camera_obstacles,
        )
    except CameraPlacementError as exc:
        raise SceneSpecValidationError("no_safe_camera", str(exc)) from exc
    # perspective Camera 使用米；SceneSpec 统一毫米
    eye_mm = Vec3Mm(x=camera.eye[0] * 1000, y=camera.eye[1] * 1000, z=camera.eye[2] * 1000)
    target_mm = Vec3Mm(
        x=camera.target[0] * 1000,
        y=camera.target[1] * 1000,
        z=camera.target[2] * 1000,
    )
    # 用户覆盖只确认平面 eye/target；高度/FOV 仍为系统默认或几何派生，不得标 user_confirmed
    plan_source = ValueSource.USER_OVERRIDE if used_override else ValueSource.SYSTEM_DEFAULT
    actual_fov_deg = math.degrees(camera.fov_horizontal_rad)
    if abs(actual_fov_deg - float(fov.value)) < 1e-6:
        cam_fov = fov
    else:
        cam_fov = _assumed(
            actual_fov_deg,
            ValueSource.DERIVED_GEOMETRY,
            confidence=0.65,
            rule_version=DEFAULTS_RULE_VERSION,
            user_confirmed=False,
        )

    return PresentationLayer(
        camera=CameraSpec(
            eye_mm=eye_mm,
            target_mm=target_mm,
            eye_height_mm=eye_height,
            target_height_mm=target_height,
            fov_horizontal_deg=cam_fov,
            near_mm=near,
            far_mm=far,
            plan_eye=PlanPointMm(x=eye_mm.x, y=eye_mm.z),
            plan_target=PlanPointMm(x=target_mm.x, y=target_mm.z),
            source=plan_source,
        ),
        output_size=OutputSize(
            width=output_width,
            height=output_height,
            source=ValueSource.SYSTEM_DEFAULT,
        ),
    )


def build_scene_spec(inp: SceneSpecBuildInput) -> SceneSpecV1:
    """构建并校验仅供 V2 组装使用的内部规范化结果。"""
    if inp.furniture_layout.structure_hash != inp.structure_hash:
        raise SceneSpecValidationError(
            "layout_structure_hash_mismatch",
            (
                f"layout.structure_hash={inp.furniture_layout.structure_hash!r} "
                f"!= structure_hash={inp.structure_hash!r}"
            ),
        )
    if inp.furniture_layout.room_id != inp.target_room_id:
        raise SceneSpecValidationError(
            "layout_room_mismatch",
            (
                f"layout.room_id={inp.furniture_layout.room_id!r} "
                f"!= target_room_id={inp.target_room_id!r}"
            ),
        )
    known_slots = {item.slot_id for item in inp.furniture_layout.items}
    unknown_overrides = sorted(inp.user_override_slot_ids - known_slots)
    if unknown_overrides:
        raise SceneSpecValidationError(
            "unknown_override_slot_ids",
            f"user_override_slot_ids not in layout: {unknown_overrides}",
        )

    room = select_target_room(inp.spatial_model.rooms, inp.target_room_id, room_type="")
    if room is None:
        raise SceneSpecValidationError(
            "target_room_missing",
            f"target room {inp.target_room_id!r} not found in SpatialModel",
        )

    # 旧手工/冻结模型保留旧默认，新结构以本房顶面事实作为总体参考标高。
    ceiling = _assumed(
        room.ceiling.height_mm if room.ceiling else DEFAULT_CEILING_HEIGHT_MM,
        ValueSource(room.ceiling.source) if room.ceiling else ValueSource.SYSTEM_DEFAULT,
        confidence=0.9 if room.ceiling and room.ceiling.source == "source_snapshot" else 0.6,
        rule_version=room.ceiling.rule_version if room.ceiling else DEFAULTS_RULE_VERSION,
    )
    wall_h = ceiling.model_copy()
    eye_h = _assumed(
        DEFAULT_EYE_HEIGHT_MM,
        ValueSource.SYSTEM_DEFAULT,
        confidence=0.7,
        rule_version=DEFAULTS_RULE_VERSION,
    )
    target_h = _assumed(
        DEFAULT_EYE_HEIGHT_MM * DEFAULT_TARGET_HEIGHT_RATIO,
        ValueSource.SYSTEM_DEFAULT,
        confidence=0.7,
        rule_version=DEFAULTS_RULE_VERSION,
    )
    fov = _assumed(
        DEFAULT_FOV_HORIZONTAL_DEG,
        ValueSource.SYSTEM_DEFAULT,
        confidence=0.7,
        rule_version=DEFAULTS_RULE_VERSION,
    )
    near = _assumed(
        DEFAULT_NEAR_MM,
        ValueSource.SYSTEM_DEFAULT,
        confidence=0.8,
        rule_version=DEFAULTS_RULE_VERSION,
    )
    far = _assumed(
        DEFAULT_FAR_MM,
        ValueSource.SYSTEM_DEFAULT,
        confidence=0.8,
        rule_version=DEFAULTS_RULE_VERSION,
    )
    door_sill = _assumed(
        DOOR_SILL_MM,
        ValueSource.SYSTEM_DEFAULT,
        confidence=0.6,
        rule_version=OPENING_HEIGHTS_RULE_VERSION,
    )
    door_head = _assumed(
        DOOR_HEAD_MM,
        ValueSource.SYSTEM_DEFAULT,
        confidence=0.6,
        rule_version=OPENING_HEIGHTS_RULE_VERSION,
    )
    window_sill = _assumed(
        WINDOW_SILL_MM,
        ValueSource.SYSTEM_DEFAULT,
        confidence=0.55,
        rule_version=OPENING_HEIGHTS_RULE_VERSION,
    )
    window_head = _assumed(
        WINDOW_HEAD_MM,
        ValueSource.SYSTEM_DEFAULT,
        confidence=0.55,
        rule_version=OPENING_HEIGHTS_RULE_VERSION,
    )

    structure = _build_structure(inp.spatial_model, inp.target_room_id, ceiling, wall_h)
    design = _build_design(
        inp.furniture_layout,
        style_prompt_config=inp.style_prompt_config,
        style_template_id=inp.style_template_id,
        style_kit_config=inp.style_kit_config,
        user_override_slot_ids=inp.user_override_slot_ids,
        slot_bindings=inp.slot_bindings,
    )
    camera_obstacles = [
        *camera_obstacles_for_layout(inp.furniture_layout),
        *structural_camera_obstacles(inp.spatial_model, room),
    ]
    presentation = _build_presentation(
        room.polygon,
        room,
        camera_xy=inp.camera_xy,
        viewport_contract=inp.viewport_contract,
        camera_obstacles=camera_obstacles,
        output_width=inp.output_width,
        output_height=inp.output_height,
        eye_height=eye_h,
        target_height=target_h,
        fov=fov,
        near=near,
        far=far,
        relax_camera_validation=inp.relax_camera_validation,
    )
    assumptions = SceneAssumptions(
        ceiling_height_mm=ceiling,
        wall_height_mm=wall_h,
        door_sill_mm=door_sill,
        door_head_mm=door_head,
        window_sill_mm=window_sill,
        window_head_mm=window_head,
        eye_height_mm=eye_h,
        target_height_mm=target_h,
        fov_horizontal_deg=fov,
        near_mm=near,
        far_mm=far,
    )
    metadata = SceneSpecMetadata(
        structure_snapshot_id=inp.structure_snapshot_id,
        structure_hash=inp.structure_hash,
        layout_revision=inp.furniture_layout.layout_revision,
        style_template_id=inp.style_template_id,
        style_template_code=inp.style_template_code,
        style_config_version=_style_config_version(inp.style_prompt_config),
        style_kit_revision=inp.style_kit_revision,
        style_kit_content_hash=inp.style_kit_content_hash,
        rule_versions=dict(REQUIRED_RULE_VERSIONS),
    )
    spec = SceneSpecV1(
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


__all__ = ["SceneSpecBuildInput", "build_scene_spec"]
