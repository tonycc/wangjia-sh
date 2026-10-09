"""SceneSpec V1/V2 领域校验（SCENE-001 / AI-RENDER-620 R2）。"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from pydantic import BaseModel

from app.domains.rendering.control_bundle import uses_geometry_control_maps
from app.domains.rendering.glb_rasterizer import GEOMETRY_CONTROL_RECIPE_VERSION
from app.domains.rendering.placement_contract import (
    PlacementResolutionError,
    allows_support_contact,
    validate_resolved_placement,
)
from app.domains.rendering.viewport_contract import (
    CAMERA_VIEWPORT_CONTRACT_VERSION,
    validate_camera_viewport_contract,
)
from app.domains.scenes.canonical import (
    CanonicalError,
    content_hash,
    round_half_away_from_zero,
)
from app.domains.scenes.schemas import (
    CANONICAL_RULES_VERSION,
    COORD_CONSISTENCY_EPS_MM,
    HASH_ALGORITHM,
    MAX_FOV_HORIZONTAL_DEG,
    MIN_CAMERA_UP_NORM,
    MIN_CAMERA_UP_VIEW_SIN,
    MIN_FOV_HORIZONTAL_DEG,
    REQUIRED_RULE_VERSIONS,
    SCHEMA_VERSION,
    AssumedValue,
    SceneSpecV1,
    ValueSource,
)
from app.domains.scenes.schemas_v2 import (
    CANONICAL_RULES_VERSION_V2,
    REQUIRED_RULE_VERSIONS_V2,
    SCHEMA_VERSION_V2,
    SceneSpecV2,
)
from app.domains.styles.style_kit import StyleKitError, validate_style_kit_integrity


class SceneSpecValidationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


def _finite(name: str, value: float) -> None:
    if not math.isfinite(value):
        raise SceneSpecValidationError("non_finite_coordinate", f"{name}={value!r}")


def _positive(name: str, value: float) -> None:
    if not math.isfinite(value) or value <= 0:
        raise SceneSpecValidationError("non_positive_dimension", f"{name}={value!r}")


def _non_negative(name: str, value: float) -> None:
    if not math.isfinite(value) or value < 0:
        raise SceneSpecValidationError("negative_dimension", f"{name}={value!r}")


def _unique_ids(kind: str, ids: list[str]) -> None:
    if len(ids) != len(set(ids)):
        raise SceneSpecValidationError(
            f"duplicate_{kind}_id",
            f"structure.{kind} ids not unique",
        )


def _validate_assumed(name: str, assumed: AssumedValue) -> None:
    try:
        source = ValueSource(assumed.source)
    except ValueError as exc:
        raise SceneSpecValidationError(
            "invalid_source", f"{name}.source={assumed.source!r}"
        ) from exc
    _ = source
    if not assumed.rule_version:
        raise SceneSpecValidationError("missing_rule_version", f"{name}.rule_version empty")
    if not (0.0 <= float(assumed.confidence) <= 1.0):
        raise SceneSpecValidationError(
            "invalid_confidence", f"{name}.confidence={assumed.confidence!r}"
        )


def _walk_assumed(obj: Any, path: str = "") -> None:
    if isinstance(obj, AssumedValue):
        _validate_assumed(path or "value", obj)
        return
    if isinstance(obj, list):
        for index, item in enumerate(obj):
            _walk_assumed(item, f"{path}[{index}]")
        return
    if isinstance(obj, dict):
        for key, item in obj.items():
            _walk_assumed(item, f"{path}.{key}" if path else str(key))
        return
    if isinstance(obj, BaseModel):
        for field_name in type(obj).model_fields:
            _walk_assumed(
                getattr(obj, field_name),
                f"{path}.{field_name}" if path else field_name,
            )


def _approx_eq(left: float, right: float, *, eps: float = COORD_CONSISTENCY_EPS_MM) -> bool:
    # 先按 canonical 精度量化，避免 binary float 加法噪声假阳性；
    # 再留极小 ulp 余量，避免恰好落在 eps 边界时（如 0.0010000000002）误杀。
    left_q = round_half_away_from_zero(float(left))
    right_q = round_half_away_from_zero(float(right))
    return abs(left_q - right_q) <= eps + 1e-9


SceneSpec = SceneSpecV1 | SceneSpecV2


def _validate_style_kit_fields(spec: SceneSpec) -> None:
    """StyleKit 三者全缺（历史兼容）或三者齐全且通过完整性校验。"""
    kit = spec.design.style_kit
    revision = spec.metadata.style_kit_revision
    digest = spec.metadata.style_kit_content_hash
    present = (kit is not None, revision is not None, digest is not None)
    if not any(present):
        return
    if not all(present):
        raise SceneSpecValidationError(
            "incomplete_style_kit",
            (
                "design.style_kit / metadata.style_kit_revision / "
                "metadata.style_kit_content_hash must all be set or all omitted"
            ),
        )
    try:
        validate_style_kit_integrity(
            config=kit,
            content_hash=digest,
            revision=revision,
        )
    except StyleKitError as exc:
        raise SceneSpecValidationError(exc.code, str(exc)) from exc


def _validate_v2_input_contract(spec: SceneSpecV2) -> None:
    contract = spec.metadata.input_contract
    required_text = {
        "structure_parser_version": contract.structure_parser_version,
        "camera_contract_version": contract.camera_contract_version,
        "control_bundle_schema_version": contract.control_bundle_schema_version,
        "control_renderer_version": contract.control_renderer_version,
        "semantic_palette_version": contract.semantic_palette_version,
        "control_map_style": contract.control_map_style,
        "furniture_control_style": contract.furniture_control_style,
        "render_mode": contract.render_mode,
        "prompt_template_version": contract.prompt_template_version,
        "prompt_template_hash": contract.prompt_template_hash,
        "size_contract_hash": contract.size_contract_hash,
    }
    for name, value in required_text.items():
        if not value:
            raise SceneSpecValidationError(
                "incomplete_input_contract",
                f"metadata.input_contract.{name} empty",
            )
    design = spec.design
    if (
        contract.layout_schema_version != design.layout_schema_version
        or contract.layout_catalog_version != design.layout_catalog_version
        or contract.layout_ruleset_version != design.layout_ruleset_version
    ):
        raise SceneSpecValidationError(
            "layout_contract_mismatch",
            "metadata.input_contract layout versions != design layout versions",
        )
    size_payload = contract.size_contract.model_dump(mode="json")
    expected_size_hash = hashlib.sha256(
        json.dumps(
            size_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    if contract.size_contract_hash != expected_size_hash:
        raise SceneSpecValidationError(
            "size_contract_hash_mismatch",
            (
                f"metadata.input_contract.size_contract_hash="
                f"{contract.size_contract_hash!r} expected={expected_size_hash!r}"
            ),
        )
    viewport_version = contract.viewport_contract_version
    viewport = spec.presentation.viewport_contract
    if viewport_version != CAMERA_VIEWPORT_CONTRACT_VERSION:
        raise SceneSpecValidationError(
            "viewport_contract_mismatch",
            "SceneSpec V2 requires the current viewport contract",
        )
    try:
        validate_camera_viewport_contract(viewport)
    except ValueError as exc:
        raise SceneSpecValidationError(
            "viewport_contract_invalid",
            str(exc),
        ) from exc
    if viewport.version != viewport_version:
        raise SceneSpecValidationError(
            "viewport_contract_mismatch",
            "viewport version != frozen input contract version",
        )
    viewport_sizes = (
        (viewport.logical_viewport.width, viewport.logical_viewport.height),
        (viewport.provider_input.width, viewport.provider_input.height),
        (viewport.requested_output.width, viewport.requested_output.height),
    )
    frozen_sizes = (
        tuple(contract.size_contract.logical_viewport),
        tuple(contract.size_contract.provider_input),
        tuple(contract.size_contract.requested_output),
    )
    if viewport_sizes != frozen_sizes:
        raise SceneSpecValidationError(
            "viewport_size_contract_mismatch",
            "viewport sizes != frozen size contract",
        )
    if uses_geometry_control_maps(contract.control_renderer_version):
        if contract.geometry_control_recipe_version != GEOMETRY_CONTROL_RECIPE_VERSION:
            raise SceneSpecValidationError(
                "incomplete_input_contract",
                (
                    "metadata.input_contract.geometry_control_recipe_version "
                    f"must be {GEOMETRY_CONTROL_RECIPE_VERSION!r} for "
                    f"{contract.control_renderer_version!r}"
                ),
            )
    elif contract.geometry_control_recipe_version is not None:
        raise SceneSpecValidationError(
            "incomplete_input_contract",
            "geometry_control_recipe_version must be omitted when control renderer "
            "does not emit geometry control maps",
        )


def validate_scene_spec(spec: SceneSpec) -> None:
    """校验结构 ID、有限坐标、正尺寸、布局 hash、家具稳定 ID、相机、来源与 content_hash。"""
    if isinstance(spec, SceneSpecV2):
        expected_schema_version = SCHEMA_VERSION_V2
        expected_canonical_version = CANONICAL_RULES_VERSION_V2
        expected_rule_versions = REQUIRED_RULE_VERSIONS_V2
        _validate_v2_input_contract(spec)
    else:
        expected_schema_version = SCHEMA_VERSION
        expected_canonical_version = CANONICAL_RULES_VERSION
        expected_rule_versions = REQUIRED_RULE_VERSIONS
    if spec.metadata.schema_version != expected_schema_version:
        raise SceneSpecValidationError(
            "unsupported_schema_version",
            f"schema_version={spec.metadata.schema_version!r}",
        )
    if spec.metadata.canonical_rules_version != expected_canonical_version:
        raise SceneSpecValidationError(
            "unsupported_canonical_rules_version",
            (
                f"canonical_rules_version={spec.metadata.canonical_rules_version!r} "
                f"!= {expected_canonical_version!r}"
            ),
        )
    if spec.metadata.hash_algorithm != HASH_ALGORITHM:
        raise SceneSpecValidationError(
            "unsupported_hash_algorithm",
            f"hash_algorithm={spec.metadata.hash_algorithm!r}",
        )
    if dict(spec.metadata.rule_versions) != expected_rule_versions:
        raise SceneSpecValidationError(
            "invalid_rule_versions",
            (
                f"rule_versions={dict(spec.metadata.rule_versions)!r} "
                f"!= required={expected_rule_versions!r}"
            ),
        )
    if not spec.metadata.structure_snapshot_id:
        raise SceneSpecValidationError("missing_structure_snapshot_id", "empty id")
    if not spec.metadata.structure_hash:
        raise SceneSpecValidationError("missing_structure_hash", "empty hash")

    if spec.design.layout_structure_hash != spec.metadata.structure_hash:
        raise SceneSpecValidationError(
            "layout_structure_hash_mismatch",
            (
                f"design.layout_structure_hash={spec.design.layout_structure_hash!r} "
                f"!= metadata.structure_hash={spec.metadata.structure_hash!r}"
            ),
        )
    if spec.metadata.layout_revision != spec.design.layout_revision:
        raise SceneSpecValidationError(
            "layout_revision_mismatch",
            (
                f"metadata.layout_revision={spec.metadata.layout_revision!r} "
                f"!= design.layout_revision={spec.design.layout_revision!r}"
            ),
        )

    _validate_style_kit_fields(spec)

    _unique_ids("room", [room.id for room in spec.structure.rooms])
    _unique_ids("wall", [wall.id for wall in spec.structure.walls])
    _unique_ids("opening", [opening.id for opening in spec.structure.openings])
    _unique_ids(
        "structural_element",
        [element.id for element in spec.structure.structural_elements],
    )

    targets = [room for room in spec.structure.rooms if room.is_target]
    if len(targets) != 1:
        raise SceneSpecValidationError(
            "invalid_target_room",
            f"expected exactly one target room, got {len(targets)}",
        )

    for room in spec.structure.rooms:
        if room.ceiling is not None:
            if room.ceiling.room_id != room.id:
                raise SceneSpecValidationError(
                    "room_ceiling_identity_mismatch", f"room {room.id!r} 顶面属于其他房间",
                )
            if room.ceiling.closed != (room.ceiling.reason in {"boundary_walls", "missing_height"}):
                raise SceneSpecValidationError(
                    "room_ceiling_state_mismatch", f"room {room.id!r} 顶面开闭状态与来源冲突",
                )
        if len(room.polygon) < 3:
            raise SceneSpecValidationError(
                "invalid_room_polygon", f"room {room.id!r} polygon needs >=3 points"
            )
        for index, point in enumerate(room.polygon):
            _finite(f"rooms[{room.id}].polygon[{index}].x", point.x)
            _finite(f"rooms[{room.id}].polygon[{index}].y", point.y)

    ceiling_mm = float(spec.structure.ceiling_height_mm.value)
    wall_height_mm = float(spec.structure.wall_height_mm.value)
    _positive("structure.ceiling_height_mm", ceiling_mm)
    _positive("structure.wall_height_mm", wall_height_mm)
    if wall_height_mm > ceiling_mm + COORD_CONSISTENCY_EPS_MM:
        raise SceneSpecValidationError(
            "wall_taller_than_ceiling",
            f"wall_height_mm={wall_height_mm} > ceiling_height_mm={ceiling_mm}",
        )
    # assumptions 与 structure 竖向权威值须一致
    if not _approx_eq(float(spec.assumptions.ceiling_height_mm.value), ceiling_mm):
        raise SceneSpecValidationError(
            "ceiling_height_mismatch",
            "assumptions.ceiling_height_mm != structure.ceiling_height_mm",
        )
    if not _approx_eq(float(spec.assumptions.wall_height_mm.value), wall_height_mm):
        raise SceneSpecValidationError(
            "wall_height_mismatch",
            "assumptions.wall_height_mm != structure.wall_height_mm",
        )

    for wall in spec.structure.walls:
        if len(wall.points) < 2:
            raise SceneSpecValidationError(
                "invalid_wall", f"wall {wall.id!r} needs >=2 points"
            )
        for index, point in enumerate(wall.points):
            _finite(f"walls[{wall.id}].points[{index}].x", point.x)
            _finite(f"walls[{wall.id}].points[{index}].y", point.y)
        if (wall.bottom_mm is None) != (wall.top_mm is None):
            raise SceneSpecValidationError(
                "invalid_wall_vertical_range", f"wall {wall.id!r} 标高必须成对提供",
            )
        if wall.top_mm is not None and wall.bottom_mm is not None:
            _non_negative(f"walls[{wall.id}].bottom_mm", float(wall.bottom_mm.value))
            _positive(f"walls[{wall.id}].top_mm", float(wall.top_mm.value))
            if float(wall.bottom_mm.value) >= float(wall.top_mm.value):
                raise SceneSpecValidationError(
                    "invalid_wall_vertical_range", f"wall {wall.id!r} 底标高必须小于顶标高",
                )
        if wall.thickness_mm is not None:
            _positive(f"walls[{wall.id}].thickness_mm", float(wall.thickness_mm.value))

    for opening in spec.structure.openings:
        if len(opening.points) < 2:
            raise SceneSpecValidationError(
                "invalid_opening", f"opening {opening.id!r} needs >=2 points"
            )
        for index, point in enumerate(opening.points):
            _finite(f"openings[{opening.id}].points[{index}].x", point.x)
            _finite(f"openings[{opening.id}].points[{index}].y", point.y)
        sill = float(opening.vertical_range.sill_mm.value)
        head = float(opening.vertical_range.head_mm.value)
        _non_negative(f"openings[{opening.id}].sill_mm", sill)
        _positive(f"openings[{opening.id}].head_mm", head)
        if sill >= head:
            raise SceneSpecValidationError(
                "invalid_opening_vertical_range",
                f"opening {opening.id!r} sill_mm={sill} >= head_mm={head}",
            )
        # 开口上沿不得超出墙高（墙高可低于吊顶，例如吊顶 2800、墙高 2000）
        host_ids = opening.host_wall_ids if isinstance(spec, SceneSpecV2) else opening.host_ids
        host_tops = [
            float(wall.top_mm.value) for wall in spec.structure.walls
            if wall.id in host_ids and wall.top_mm is not None
        ]
        opening_wall_top = max(host_tops, default=wall_height_mm)
        if head > opening_wall_top + COORD_CONSISTENCY_EPS_MM:
            raise SceneSpecValidationError(
                "opening_above_wall",
                (
                    f"opening {opening.id!r} head_mm={head} "
                    f"> wall_height_mm={wall_height_mm}"
                ),
            )
        if (
            not any(room.ceiling is not None for room in spec.structure.rooms)
            and head > ceiling_mm + COORD_CONSISTENCY_EPS_MM
        ):
            raise SceneSpecValidationError(
                "opening_above_ceiling",
                f"opening {opening.id!r} head_mm={head} > ceiling_height_mm={ceiling_mm}",
            )
        if isinstance(spec, SceneSpecV2):
            if opening.source_snapshot_hash != spec.metadata.structure_hash:
                raise SceneSpecValidationError(
                    "opening_snapshot_hash_mismatch",
                    f"opening {opening.id!r} source_snapshot_hash mismatch",
                )
            if (
                opening.parser_version
                != spec.metadata.input_contract.structure_parser_version
            ):
                raise SceneSpecValidationError(
                    "opening_parser_version_mismatch",
                    f"opening {opening.id!r} parser_version mismatch",
                )

    for element in spec.structure.structural_elements:
        if len(element.polygon) < 3:
            raise SceneSpecValidationError(
                "invalid_structural_element",
                f"structural_element {element.id!r} polygon needs >=3 points",
            )
        for index, point in enumerate(element.polygon):
            _finite(f"structural_elements[{element.id}].polygon[{index}].x", point.x)
            _finite(f"structural_elements[{element.id}].polygon[{index}].y", point.y)

    slot_ids = [item.slot_id for item in spec.design.furniture_instances]
    if len(slot_ids) != len(set(slot_ids)):
        raise SceneSpecValidationError(
            "duplicate_slot_id", "furniture_instances slot_id not unique"
        )
    origin_x = spec.design.layout_origin_world_x_mm
    origin_y = spec.design.layout_origin_world_y_mm
    for item in spec.design.furniture_instances:
        if not item.slot_id:
            raise SceneSpecValidationError("missing_slot_id", "empty slot_id")
        _finite(f"furniture[{item.slot_id}].x_mm", item.x_mm)
        _finite(f"furniture[{item.slot_id}].y_mm", item.y_mm)
        _finite(f"furniture[{item.slot_id}].world_x_mm", item.world_x_mm)
        _finite(f"furniture[{item.slot_id}].world_z_mm", item.world_z_mm)
        _finite(f"furniture[{item.slot_id}].orientation_deg", item.orientation_deg)
        _positive(f"furniture[{item.slot_id}].width_mm", item.width_mm)
        _positive(f"furniture[{item.slot_id}].depth_mm", item.depth_mm)
        _positive(f"furniture[{item.slot_id}].height_mm", item.height_mm)
        if any(
            value is not None
            for value in (
                item.mounting_mode,
                item.base_elevation_mm,
                item.support_slot_id,
                item.placement_profile,
                item.placement_rule_version,
            )
        ):
            try:
                validate_resolved_placement(
                    item.required_category,
                    mounting_mode=item.mounting_mode,
                    base_elevation_mm=item.base_elevation_mm,
                    height_mm=item.height_mm,
                    support_slot_id=item.support_slot_id,
                    placement_profile=item.placement_profile,
                    placement_rule_version=item.placement_rule_version,
                )
            except PlacementResolutionError as exc:
                raise SceneSpecValidationError(
                    "invalid_placement_contract",
                    f"furniture[{item.slot_id}]: {exc.message}",
                ) from exc
        expected_world_x = origin_x + item.x_mm
        expected_world_z = origin_y + item.y_mm
        if not _approx_eq(item.world_x_mm, expected_world_x) or not _approx_eq(
            item.world_z_mm, expected_world_z
        ):
            raise SceneSpecValidationError(
                "furniture_world_local_mismatch",
                (
                    f"furniture[{item.slot_id}] world=({item.world_x_mm}, {item.world_z_mm}) "
                    f"!= local+origin=({expected_world_x}, {expected_world_z})"
                ),
            )

    furniture_by_slot = {item.slot_id: item for item in spec.design.furniture_instances}
    for item in spec.design.furniture_instances:
        if item.mounting_mode != "tabletop":
            continue
        support = furniture_by_slot.get(item.support_slot_id or "")
        if support is None or support.slot_id == item.slot_id:
            raise SceneSpecValidationError(
                "invalid_placement_support",
                f"furniture[{item.slot_id}] 台面支撑 slot 不存在或指向自身",
            )
        if not allows_support_contact(item, support):
            raise SceneSpecValidationError(
                "invalid_placement_support",
                f"furniture[{item.slot_id}] 与支撑家具未形成有效水平/竖向接触",
            )

    camera = spec.presentation.camera
    for axis in ("x", "y", "z"):
        _finite(f"camera.eye_mm.{axis}", getattr(camera.eye_mm, axis))
        _finite(f"camera.target_mm.{axis}", getattr(camera.target_mm, axis))
    _finite("camera.plan_eye.x", camera.plan_eye.x)
    _finite("camera.plan_eye.y", camera.plan_eye.y)
    _finite("camera.plan_target.x", camera.plan_target.x)
    _finite("camera.plan_target.y", camera.plan_target.y)
    # plan (x,y) ↔ world (x,z)；高度不在平面字段中
    if (
        not _approx_eq(camera.plan_eye.x, camera.eye_mm.x)
        or not _approx_eq(camera.plan_eye.y, camera.eye_mm.z)
        or not _approx_eq(camera.plan_target.x, camera.target_mm.x)
        or not _approx_eq(camera.plan_target.y, camera.target_mm.z)
    ):
        raise SceneSpecValidationError(
            "camera_plan_world_mismatch",
            (
                f"plan_eye={camera.plan_eye!r} eye_mm={camera.eye_mm!r} "
                f"plan_target={camera.plan_target!r} target_mm={camera.target_mm!r}"
            ),
        )
    # 视线 = target - eye（与 look-at 一致）
    vx = camera.target_mm.x - camera.eye_mm.x
    vy = camera.target_mm.y - camera.eye_mm.y
    vz = camera.target_mm.z - camera.eye_mm.z
    view_norm = math.hypot(vx, vy, vz)
    if view_norm < 1e-3:
        raise SceneSpecValidationError("invalid_camera", "eye and target coincide")

    up_norm = math.hypot(camera.up.x, camera.up.y, camera.up.z)
    if up_norm < MIN_CAMERA_UP_NORM:
        raise SceneSpecValidationError(
            "invalid_camera_up",
            f"camera.up is zero/near-zero: {camera.up!r}",
        )
    # |v×u| = |v||u||sinθ|；sinθ≈0 时 right 轴退化
    cross_x = vy * camera.up.z - vz * camera.up.y
    cross_y = vz * camera.up.x - vx * camera.up.z
    cross_z = vx * camera.up.y - vy * camera.up.x
    sin_theta = math.hypot(cross_x, cross_y, cross_z) / (view_norm * up_norm)
    if sin_theta < MIN_CAMERA_UP_VIEW_SIN:
        raise SceneSpecValidationError(
            "camera_up_parallel_to_view",
            (
                f"camera.up parallel to view direction: up={camera.up!r} "
                f"view=({vx}, {vy}, {vz}) sinθ={sin_theta}"
            ),
        )

    if not _approx_eq(float(camera.eye_height_mm.value), camera.eye_mm.y):
        raise SceneSpecValidationError(
            "camera_eye_height_mismatch",
            (
                f"eye_height_mm={camera.eye_height_mm.value!r} "
                f"!= eye_mm.y={camera.eye_mm.y!r}"
            ),
        )
    if not _approx_eq(float(camera.target_height_mm.value), camera.target_mm.y):
        raise SceneSpecValidationError(
            "camera_target_height_mismatch",
            (
                f"target_height_mm={camera.target_height_mm.value!r} "
                f"!= target_mm.y={camera.target_mm.y!r}"
            ),
        )

    fov = float(camera.fov_horizontal_deg.value)
    if not (MIN_FOV_HORIZONTAL_DEG < fov < MAX_FOV_HORIZONTAL_DEG):
        raise SceneSpecValidationError(
            "invalid_fov",
            (
                f"fov_horizontal_deg={fov} not in "
                f"({MIN_FOV_HORIZONTAL_DEG}, {MAX_FOV_HORIZONTAL_DEG})"
            ),
        )
    _positive("near_mm", float(camera.near_mm.value))
    _positive("far_mm", float(camera.far_mm.value))
    if float(camera.near_mm.value) >= float(camera.far_mm.value):
        raise SceneSpecValidationError(
            "invalid_camera_clip",
            f"near={camera.near_mm.value} >= far={camera.far_mm.value}",
        )
    _positive("output.width", float(spec.presentation.output_size.width))
    _positive("output.height", float(spec.presentation.output_size.height))

    # 完整遍历所有 AssumedValue（含相机、墙厚、开口竖向范围等）
    _walk_assumed(spec)

    if spec.metadata.content_hash is not None:
        try:
            expected = content_hash(spec)
        except CanonicalError as exc:
            raise SceneSpecValidationError("canonical_failed", str(exc)) from exc
        if spec.metadata.content_hash != expected:
            raise SceneSpecValidationError(
                "content_hash_mismatch",
                (
                    f"metadata.content_hash={spec.metadata.content_hash!r} "
                    f"!= expected={expected!r}"
                ),
            )
