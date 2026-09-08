"""版本化安装事实的只读边界：模型形态与现场条件不得互相代替。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.domains.design_assets.category_registry import MountingMode
from app.domains.rendering.placement_rules import (
    PlacementEvidence,
    PlacementResolutionError,
    validate_resolved_placement,
    vertical_interval_mm,
)

if TYPE_CHECKING:
    from app.domains.rendering.furniture_layout import FurnitureItem


class _Facts(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class _SourceFacts(_Facts):
    schema_version: Literal[1]
    source_ref: str = Field(min_length=1, pattern=r"\S")
    revision: str = Field(min_length=1, pattern=r"\S")
    confirmed: bool

    @field_validator("schema_version", mode="before")
    @classmethod
    def _strict_schema_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("schema_version 必须是整数")
        return value


class ModelInstallationFacts(_SourceFacts):
    mounting_mode: MountingMode | None


class SceneSlotInstallationFacts(_Facts):
    slot_id: str = Field(min_length=1, pattern=r"\S")
    design_asset_version_id: str = Field(min_length=1, pattern=r"\S")
    floor_support_available: bool | None = None
    wall_support_available: bool | None = None
    ceiling_support_available: bool | None = None
    wall_mount_elevation_mm: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    ceiling_height_mm: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    ceiling_drop_mm: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    minimum_bottom_clearance_mm: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    support_slot_id: str | None = Field(default=None, min_length=1, pattern=r"\S")
    confirmed_conditions: frozenset[str] = frozenset()


class SceneInstallationFacts(_SourceFacts):
    room_id: str = Field(min_length=1, pattern=r"\S")
    layout_geometry_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    slots: tuple[SceneSlotInstallationFacts, ...]


@dataclass(frozen=True, slots=True)
class InstallationSource[FactsT: _SourceFacts]:
    status: Literal["missing", "invalid", "unconfirmed", "confirmed"]
    facts: FactsT | None
    content_hash: str | None
    origin_id: str
    reason_code: str | None = None


def _read_source[FactsT: _SourceFacts](
    raw: object,
    *,
    origin_id: str,
    facts_type: type[FactsT],
) -> InstallationSource[FactsT]:
    try:
        document = json.dumps(raw, ensure_ascii=False, sort_keys=True, allow_nan=False)
        fingerprint = hashlib.sha256(f"{origin_id}\n{document}".encode()).hexdigest()
    except (TypeError, ValueError):
        return InstallationSource("invalid", None, None, origin_id, "installation_source_invalid")
    if raw is None:
        return InstallationSource("missing", None, fingerprint, origin_id)
    try:
        # JSON 的数组读取成不可变 tuple/frozenset；严格模式拒绝字符串布尔值等强转。
        facts = facts_type.model_validate_json(document)
    except ValidationError:
        return InstallationSource(
            "invalid",
            None,
            fingerprint,
            origin_id,
            "installation_source_invalid",
        )
    confirmed = facts.confirmed
    if isinstance(facts, ModelInstallationFacts) and facts.mounting_mode is None:
        confirmed = False
    return InstallationSource(
        "confirmed" if confirmed else "unconfirmed",
        facts,
        fingerprint,
        origin_id,
    )


def read_model_installation_source(
    anchor_json: object,
    *,
    version_id: str,
) -> InstallationSource[ModelInstallationFacts]:
    if anchor_json is None or isinstance(anchor_json, dict):
        raw = (anchor_json or {}).get("installation_v1")
    else:
        # 非对象锚点不是“没有元数据”，必须保留无效诊断。
        raw = {"invalid_anchor": True}
    return _read_source(raw, origin_id=version_id, facts_type=ModelInstallationFacts)


def read_scene_installation_source(
    raw: object,
    *,
    room_id: str,
) -> InstallationSource[SceneInstallationFacts]:
    source = _read_source(raw, origin_id=room_id, facts_type=SceneInstallationFacts)
    if source.facts is not None:
        facts = source.facts
        slots = [slot.slot_id for slot in facts.slots]
        if facts.room_id != room_id or len(slots) != len(set(slots)):
            return InstallationSource(
                "invalid",
                None,
                source.content_hash,
                room_id,
                "installation_scene_scope_invalid",
            )
    return source


def placement_evidence_from_sources(
    *,
    model: InstallationSource[ModelInstallationFacts],
    scene: InstallationSource[SceneInstallationFacts],
    room_id: str,
    slot_id: str,
    design_asset_version_id: str,
    layout_geometry_hash: str,
    support: FurnitureItem | None = None,
) -> PlacementEvidence:
    """只为相同版本、房间和已确认几何组合输入；最终几何仍须走摆放规则校验。"""
    if model.status != "confirmed" or model.facts is None:
        raise PlacementResolutionError("installation_evidence_unknown", "模型安装形态尚未确认")
    if scene.status != "confirmed" or scene.facts is None:
        raise PlacementResolutionError("installation_scene_unknown", "现场安装条件尚未确认")
    if model.origin_id != design_asset_version_id:
        raise PlacementResolutionError("installation_version_mismatch", "模型安装证据版本不匹配")
    if scene.origin_id != room_id or scene.facts.room_id != room_id:
        raise PlacementResolutionError("installation_room_mismatch", "现场证据不属于当前房间")
    if scene.facts.layout_geometry_hash != layout_geometry_hash:
        raise PlacementResolutionError("installation_geometry_stale", "布局几何已变化，需重新确认")
    slot = next((slot for slot in scene.facts.slots if slot.slot_id == slot_id), None)
    if slot is None or slot.design_asset_version_id != design_asset_version_id:
        raise PlacementResolutionError("installation_slot_mismatch", "槽位或资产版本与现场证据不符")
    support_top = None
    if slot.support_slot_id is not None:
        if support is None or support.slot_id != slot.support_slot_id or support.slot_id == slot_id:
            raise PlacementResolutionError("support_slot_required", "缺少实际支撑家具")
        validate_resolved_placement(
            support.required_category,
            mounting_mode=support.mounting_mode,
            base_elevation_mm=support.base_elevation_mm,
            height_mm=support.height_mm,
            support_slot_id=support.support_slot_id,
            placement_profile=support.placement_profile,
            placement_rule_version=support.placement_rule_version,
        )
        _, support_top = vertical_interval_mm(support)
    return PlacementEvidence(
        mounting_mode=model.facts.mounting_mode,
        installation_confirmed=True,
        floor_support_available=slot.floor_support_available is True,
        wall_support_available=slot.wall_support_available is True,
        ceiling_support_available=slot.ceiling_support_available is True,
        wall_mount_elevation_mm=slot.wall_mount_elevation_mm,
        ceiling_height_mm=slot.ceiling_height_mm,
        ceiling_drop_mm=slot.ceiling_drop_mm,
        minimum_bottom_clearance_mm=slot.minimum_bottom_clearance_mm,
        support_slot_id=slot.support_slot_id,
        support_top_elevation_mm=support_top,
        confirmed_conditions=slot.confirmed_conditions,
    )
