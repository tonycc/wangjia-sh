"""Q3 structure expectation contract (Stage B2 / Tasks B2.1-B2.2).

SemanticExpectationV1 contains frozen, current-view structural facts only. It does
not call a model. B2.2 builds it from the existing same-camera perspective and
instance-map outputs, rather than maintaining a second projection path.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Any

from app.domains.rendering.control_bundle import ControlBundle
from app.domains.rendering.control_maps import (
    RoomGeometry,
    SpatialModel,
    select_target_room,
)
from app.domains.rendering.furniture_layout import FurnitureLayout
from app.domains.rendering.instance_map import InstanceMapResult
from app.domains.rendering.perspective import (
    Camera,
    CameraXY,
    camera_for_room,
    project_point,
    visible_openings,
)
from app.domains.rendering.quality_report import canonical_json_sha256

SEMANTIC_EXPECTATION_SCHEMA_VERSION = "semantic-expectation-v1"
OPENING_KINDS = frozenset({"door", "window"})
SCREEN_ORIENTATIONS = frozenset({"left", "front", "right"})
ALLOWED_CHANGES_V1 = ("material", "soft_furnishing_detail", "decorative_accessory")
FORBIDDEN_CHANGES_V1 = (
    "room_type",
    "opening_count",
    "opening_orientation",
    "core_furniture_category",
    "core_furniture_position",
)
INPUT_HASH_FIELDS = (
    "scene_spec_hash",
    "camera_hash",
    "layout_hash",
    "control_bundle_hash",
    "instance_map_hash",
)
CORE_FURNITURE_RULESET_VERSION = "core-furniture-v3"
COMPOSITION_SAFE_AREAS_V1 = ((0.05, 0.05, 0.95, 0.95),)

# 类别取 FurnitureItem.name，与冻结布局和 prompt 使用同一受控词表。未知房型
# 不猜测核心对象，保留空集合给后续 Q3 做结构以外的判断。
ROOM_TYPE_CORE_FURNITURE_CATEGORIES_V1: dict[str, frozenset[str]] = {
    "living_room": frozenset({"沙发", "电视柜", "茶几", "餐桌"}),
    "bedroom": frozenset({"床", "衣柜"}),
    "children_room": frozenset({"儿童床", "书桌", "衣柜"}),
    "study": frozenset({"书桌", "书架"}),
    "dining_room": frozenset({"餐桌"}),
    "kitchen": frozenset({"橱柜", "灶台", "水槽"}),
    "bathroom": frozenset({"马桶", "洗手台", "淋浴"}),
    "balcony": frozenset({"洗衣机", "休闲椅"}),
    "entryway": frozenset({"鞋柜"}),
    "walk_in_closet": frozenset({"挂衣架", "储物柜"}),
}
_ROOM_TYPE_ALIASES_V1 = {
    "客厅": "living_room",
    "客餐厅": "living_room",
    "客餐一体": "living_room",
    "living_dining": "living_room",
    "living_dining_room": "living_room",
    "卧室": "bedroom",
    "主卧": "bedroom",
    "次卧": "bedroom",
    "客卧": "bedroom",
    "master_bedroom": "bedroom",
    "guest_bedroom": "bedroom",
    "儿童房": "children_room",
    "书房": "study",
    "餐厅": "dining_room",
    "厨房": "kitchen",
    "卫生间": "bathroom",
    "洗手间": "bathroom",
    "washroom": "bathroom",
    "toilet": "bathroom",
    "阳台": "balcony",
    "玄关": "entryway",
    "衣帽间": "walk_in_closet",
}


class SemanticExpectationValidationError(ValueError):
    """The frozen Q3 expectation does not satisfy the v1 contract."""


class SemanticExpectationBuildError(ValueError):
    """Frozen rendering artifacts cannot be assembled into a Q3 expectation."""


def _validate_identifier(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise SemanticExpectationValidationError(f"{field_name} must be a non-empty string")


def _validate_ratio(value: float, field_name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise SemanticExpectationValidationError(f"{field_name} must be within [0, 1]")


def _validate_bbox(bbox: tuple[float, float, float, float], field_name: str) -> None:
    if len(bbox) != 4:
        raise SemanticExpectationValidationError(f"{field_name} must be [x1, y1, x2, y2]")
    x1, y1, x2, y2 = bbox
    for value in bbox:
        _validate_ratio(value, field_name)
    if x1 >= x2 or y1 >= y2:
        raise SemanticExpectationValidationError(f"{field_name} must satisfy x1 < x2 and y1 < y2")


@dataclass(frozen=True)
class VisibleOpeningExpectationV1:
    """A currently visible opening with a normalized [x1, y1, x2, y2] bbox."""

    id: str
    kind: str
    orientation: str
    bbox: tuple[float, float, float, float]

    def __post_init__(self) -> None:
        _validate_identifier(self.id, "visible_opening.id")
        if self.kind not in OPENING_KINDS:
            raise SemanticExpectationValidationError(
                f"visible_opening.kind is invalid: {self.kind!r}"
            )
        if self.orientation not in SCREEN_ORIENTATIONS:
            raise SemanticExpectationValidationError(
                f"visible_opening.orientation is invalid: {self.orientation!r}"
            )
        _validate_bbox(self.bbox, "visible_opening.bbox")


@dataclass(frozen=True)
class VisibleFurnitureExpectationV1:
    """A currently visible core-furniture instance."""

    instance_id: str
    category: str
    bbox: tuple[float, float, float, float]
    visible_ratio: float
    occlusion_ratio: float

    def __post_init__(self) -> None:
        _validate_identifier(self.instance_id, "visible_core_furniture.instance_id")
        _validate_identifier(self.category, "visible_core_furniture.category")
        _validate_bbox(self.bbox, "visible_core_furniture.bbox")
        _validate_ratio(self.visible_ratio, "visible_core_furniture.visible_ratio")
        _validate_ratio(self.occlusion_ratio, "visible_core_furniture.occlusion_ratio")


@dataclass(frozen=True)
class CameraExpectationV1:
    """Current-view composition facts, including normalized safe-area bboxes."""

    horizon: float
    primary_vanishing_direction: str
    composition_safe_areas: tuple[tuple[float, float, float, float], ...]

    def __post_init__(self) -> None:
        _validate_ratio(self.horizon, "camera.horizon")
        if self.primary_vanishing_direction not in SCREEN_ORIENTATIONS:
            raise SemanticExpectationValidationError(
                "camera.primary_vanishing_direction is invalid: "
                f"{self.primary_vanishing_direction!r}"
            )
        if not self.composition_safe_areas:
            raise SemanticExpectationValidationError(
                "camera.composition_safe_areas cannot be empty"
            )
        for bbox in self.composition_safe_areas:
            _validate_bbox(bbox, "camera.composition_safe_areas")


@dataclass(frozen=True)
class SemanticExpectationV1:
    """Frozen Q3 input summary with a deterministic canonical representation."""

    room_type: str
    visible_openings: tuple[VisibleOpeningExpectationV1, ...]
    visible_core_furniture: tuple[VisibleFurnitureExpectationV1, ...]
    camera: CameraExpectationV1
    input_hashes: dict[str, str]
    allowed_changes: tuple[str, ...] = ALLOWED_CHANGES_V1
    forbidden_changes: tuple[str, ...] = FORBIDDEN_CHANGES_V1
    schema_version: str = SEMANTIC_EXPECTATION_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != SEMANTIC_EXPECTATION_SCHEMA_VERSION:
            raise SemanticExpectationValidationError(
                f"schema_version must be {SEMANTIC_EXPECTATION_SCHEMA_VERSION!r}"
            )
        _validate_identifier(self.room_type, "room_type")
        if self.allowed_changes != ALLOWED_CHANGES_V1:
            raise SemanticExpectationValidationError(
                "allowed_changes differs from frozen v1 vocabulary"
            )
        if self.forbidden_changes != FORBIDDEN_CHANGES_V1:
            raise SemanticExpectationValidationError(
                "forbidden_changes differs from frozen v1 vocabulary"
            )
        opening_ids = [opening.id for opening in self.visible_openings]
        furniture_ids = [item.instance_id for item in self.visible_core_furniture]
        if len(opening_ids) != len(set(opening_ids)):
            raise SemanticExpectationValidationError("visible_openings contains duplicate ids")
        if len(furniture_ids) != len(set(furniture_ids)):
            raise SemanticExpectationValidationError(
                "visible_core_furniture contains duplicate instance_ids"
            )
        if set(self.input_hashes) != set(INPUT_HASH_FIELDS):
            raise SemanticExpectationValidationError(
                f"input_hashes must contain exactly {list(INPUT_HASH_FIELDS)!r}"
            )
        for field_name, value in self.input_hashes.items():
            if (
                not isinstance(value, str)
                or len(value) != 64
                or any(char not in "0123456789abcdef" for char in value)
            ):
                raise SemanticExpectationValidationError(
                    f"input_hashes.{field_name} must be lowercase SHA-256 hex"
                )


def canonical_semantic_expectation_document(expectation: SemanticExpectationV1) -> dict[str, Any]:
    """Return the frozen v1 document used for provenance and its input hash."""

    return {
        "schema_version": expectation.schema_version,
        "room_type": expectation.room_type,
        "visible_openings": [
            {
                "id": opening.id,
                "kind": opening.kind,
                "orientation": opening.orientation,
                "bbox": list(opening.bbox),
            }
            for opening in sorted(expectation.visible_openings, key=lambda item: item.id)
        ],
        "visible_core_furniture": [
            {
                "instance_id": item.instance_id,
                "category": item.category,
                "bbox": list(item.bbox),
                "visible_ratio": item.visible_ratio,
                "occlusion_ratio": item.occlusion_ratio,
            }
            for item in sorted(
                expectation.visible_core_furniture, key=lambda item: item.instance_id
            )
        ],
        "camera": {
            "horizon": expectation.camera.horizon,
            "primary_vanishing_direction": expectation.camera.primary_vanishing_direction,
            "composition_safe_areas": [
                list(bbox) for bbox in sorted(expectation.camera.composition_safe_areas)
            ],
        },
        "allowed_changes": list(expectation.allowed_changes),
        "forbidden_changes": list(expectation.forbidden_changes),
        "input_hashes": dict(sorted(expectation.input_hashes.items())),
    }


def compute_semantic_expectation_hash(expectation: SemanticExpectationV1) -> str:
    """Return the stable SHA-256 of the frozen input summary."""

    return canonical_json_sha256(canonical_semantic_expectation_document(expectation))


def core_furniture_categories_for_room(room_type: str) -> frozenset[str]:
    """Return the versioned core-furniture category set for a room type."""

    normalized = room_type.strip().casefold().replace("-", "_").replace(" ", "_")
    canonical = _ROOM_TYPE_ALIASES_V1.get(room_type.strip(), normalized)
    return ROOM_TYPE_CORE_FURNITURE_CATEGORIES_V1.get(canonical, frozenset())


def build_semantic_expectation(
    *,
    spatial_model: SpatialModel,
    room_type: str,
    room_id: str | None,
    furniture_layout: FurnitureLayout,
    control_bundle: ControlBundle,
    instance_map: InstanceMapResult,
    camera_xy: CameraXY | None,
    camera: Camera | None = None,
) -> SemanticExpectationV1:
    """Build a current-view Q3 expectation from frozen same-origin artifacts.

    The builder accepts only the bundle and instance map produced for this scene.
    It verifies room, canvas, and layout identity before projecting objects; a
    mismatch is a replay-data fault, never a reason to re-resolve runtime state.
    """

    room = select_target_room(spatial_model.rooms, room_id, room_type)
    if room is None:
        raise SemanticExpectationBuildError(
            f"target room is unavailable: room_id={room_id!r}, room_type={room_type!r}"
        )
    if furniture_layout.room_id != room.id:
        raise SemanticExpectationBuildError(
            "furniture layout room_id does not match the frozen target room"
        )
    width, height = control_bundle.output_size
    if width <= 0 or height <= 0:
        raise SemanticExpectationBuildError("control bundle output_size must be positive")
    if (instance_map.width, instance_map.height) != (width, height):
        raise SemanticExpectationBuildError(
            "instance map dimensions do not match the frozen control bundle"
        )
    has_explicit_camera = camera is not None
    if camera is None:
        # 非冻结工具保留既有调用；生产 Q3 必须传入完整冻结相机。
        camera = camera_for_room(room, width, height, override_xy=camera_xy)
    if (camera.width, camera.height) != (width, height):
        raise SemanticExpectationBuildError(
            "camera dimensions do not match the frozen control bundle"
        )

    openings = _visible_opening_expectations(
        spatial_model=spatial_model,
        room=room,
        width=width,
        height=height,
        camera_xy=camera_xy,
        camera=camera,
    )
    furniture = _visible_core_furniture_expectations(
        room_type=room_type,
        furniture_layout=furniture_layout,
        instance_map=instance_map,
    )
    camera_expectation = _camera_expectation(camera)
    # B1 的派生相机没有写入显式 camera_hash，Q3 的冻结输入却要求每项
    # 都可审计。此处把同源派生参数规范化哈希，避免以空串伪装成一个输入。
    scene_spec_hash = _frozen_hash_or(
        control_bundle.scene_spec_hash,
        {"room_id": room.id, "control_bundle_hash": control_bundle.bundle_hash},
    )
    camera_document = {
        "camera_xy": camera_xy,
        "room_id": room.id,
        "output_size": [width, height],
        "projection": "perspective-v1",
    }
    if has_explicit_camera:
        camera_document.update({
            "eye_m": camera.eye,
            "target_m": camera.target,
            "up": camera.up,
            "fov_horizontal_rad": camera.fov_horizontal_rad,
        })
    camera_hash = _frozen_hash_or(control_bundle.camera_hash, camera_document)
    layout_hash = _frozen_hash_or(
        control_bundle.layout_hash, furniture_layout.to_dict()
    )
    return SemanticExpectationV1(
        room_type=room_type,
        visible_openings=openings,
        visible_core_furniture=furniture,
        camera=camera_expectation,
        input_hashes={
            "scene_spec_hash": scene_spec_hash,
            "camera_hash": camera_hash,
            "layout_hash": layout_hash,
            "control_bundle_hash": control_bundle.bundle_hash,
            "instance_map_hash": hashlib.sha256(instance_map.png_bytes).hexdigest(),
        },
    )


def _frozen_hash_or(value: str, fallback: object) -> str:
    if (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    ):
        return value
    return canonical_json_sha256(fallback)


def _visible_opening_expectations(
    *,
    spatial_model: SpatialModel,
    room: RoomGeometry,
    width: int,
    height: int,
    camera_xy: CameraXY | None,
    camera: Camera,
) -> tuple[VisibleOpeningExpectationV1, ...]:
    projected = visible_openings(
        spatial_model,
        room,
        width,
        height,
        camera_xy=camera_xy,
        camera=camera,
    )
    expectations: list[VisibleOpeningExpectationV1] = []
    for opening in projected:
        if opening.kind not in OPENING_KINDS:
            continue
        if opening.bbox is None:
            raise SemanticExpectationBuildError(
                f"visible opening {opening.id!r} has no projected bbox"
            )
        expectations.append(
            VisibleOpeningExpectationV1(
                id=opening.id,
                kind=opening.kind,
                orientation=opening.orientation,
                bbox=opening.bbox,
            )
        )
    return tuple(sorted(expectations, key=lambda item: item.id))


def _visible_core_furniture_expectations(
    *,
    room_type: str,
    furniture_layout: FurnitureLayout,
    instance_map: InstanceMapResult,
) -> tuple[VisibleFurnitureExpectationV1, ...]:
    categories = core_furniture_categories_for_room(room_type)
    by_slot_id = {item.slot_id: item for item in furniture_layout.items}
    expectations: list[VisibleFurnitureExpectationV1] = []
    for record in instance_map.instances:
        item = by_slot_id.get(record.slot_id)
        if item is None:
            raise SemanticExpectationBuildError(
                f"instance map references unknown furniture slot {record.slot_id!r}"
            )
        grouped_dining = bool(item.group_id) and item.required_category in {
            "dining_table", "dining_chair", "dining_set",
        }
        if (
            (item.name not in categories and not grouped_dining)
            or record.bbox is None or record.visible_pixels == 0
        ):
            continue
        if record.ideal_visible_pixels <= 0:
            raise SemanticExpectationBuildError(
                f"visible furniture {record.slot_id!r} has no ideal visible-pixel baseline"
            )
        x1, y1, x2, y2 = record.bbox
        expectations.append(
            VisibleFurnitureExpectationV1(
                instance_id=record.slot_id,
                category=(
                    {"dining_table": "餐桌", "dining_chair": "餐椅",
                     "dining_set": "餐桌椅组合"}[item.required_category]
                    if grouped_dining else item.name
                ),
                bbox=(
                    x1 / instance_map.width,
                    y1 / instance_map.height,
                    (x2 + 1) / instance_map.width,
                    (y2 + 1) / instance_map.height,
                ),
                visible_ratio=record.visible_pixels / record.ideal_visible_pixels,
                occlusion_ratio=record.occlusion_ratio,
            )
        )
    return tuple(sorted(expectations, key=lambda item: item.instance_id))


def _camera_expectation(camera: Camera) -> CameraExpectationV1:
    eye_x, eye_y, eye_z = camera.eye
    target_x, _target_y, target_z = camera.target
    horizontal_distance = math.hypot(target_x - eye_x, target_z - eye_z)
    if horizontal_distance <= 1e-9:
        raise SemanticExpectationBuildError("camera forward vector has no horizontal component")
    horizon_point = (
        eye_x + (target_x - eye_x) / horizontal_distance * 1000.0,
        eye_y,
        eye_z + (target_z - eye_z) / horizontal_distance * 1000.0,
    )
    projected = project_point(horizon_point, camera)
    if projected is None:
        raise SemanticExpectationBuildError("camera horizon cannot be projected")
    horizon = min(1.0, max(0.0, projected[1] / camera.height))
    direction = _orientation_from_norm_x(projected[0] / camera.width)
    return CameraExpectationV1(
        horizon=horizon,
        primary_vanishing_direction=direction,
        composition_safe_areas=COMPOSITION_SAFE_AREAS_V1,
    )


def _orientation_from_norm_x(norm_x: float) -> str:
    if norm_x < 1 / 3:
        return "left"
    if norm_x > 2 / 3:
        return "right"
    return "front"
