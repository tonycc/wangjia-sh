"""prepare 安装输入的版本化内部快照；不从类别或安装结果反推证据。"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domains.design_assets.category_registry import MountingMode
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.placement_rules import PlacementEvidence

if TYPE_CHECKING:
    from app.domains.rendering.furniture_layout import FurnitureItem


class _EvidenceSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    mounting_mode: MountingMode | None
    installation_confirmed: bool
    floor_support_available: bool
    wall_support_available: bool
    ceiling_support_available: bool
    support_slot_id: str | None
    support_top_elevation_mm: float | None = Field(ge=0, allow_inf_nan=False)
    wall_mount_elevation_mm: float | None = Field(ge=0, allow_inf_nan=False)
    ceiling_height_mm: float | None = Field(gt=0, allow_inf_nan=False)
    ceiling_drop_mm: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    minimum_bottom_clearance_mm: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    confirmed_conditions: list[str]


def placement_evidence_document(evidence: PlacementEvidence | None) -> dict | None:
    if evidence is None:
        return None
    document = asdict(evidence)
    document["schema_version"] = 1
    document["confirmed_conditions"] = sorted(evidence.confirmed_conditions)
    return _EvidenceSnapshot.model_validate(document).model_dump(mode="json")


def placement_contract_document(item: FurnitureItem) -> dict:
    """比较最终结果而不是把结果当作输入；未知字段显式保留 None。"""
    return {
        "required_category": item.required_category,
        "mounting_mode": item.mounting_mode,
        "base_elevation_mm": item.base_elevation_mm,
        "support_slot_id": item.support_slot_id,
        "placement_profile": item.placement_profile,
        "placement_rule_version": item.placement_rule_version,
    }


def snapshot_placement_evidence_by_slot(
    records: list[dict],
    *,
    room_id: str,
) -> dict[str, PlacementEvidence]:
    """恢复全部曾参与求解的槽位输入（包括 selected_in_layout=False）。"""
    evidence_by_slot: dict[str, PlacementEvidence] = {}
    seen: set[str] = set()
    for record in records:
        if record.get("room_id") != room_id:
            continue
        slot_id = record.get("slot_id")
        if not isinstance(slot_id, str) or not slot_id.strip() or slot_id in seen:
            raise LayoutSolverError(
                "LAYOUT_PLACEMENT_UNRESOLVED",
                "安装快照存在无效或重复槽位，请重新 prepare",
                room_id=room_id,
            )
        seen.add(slot_id)
        document = record.get("placement_evidence")
        # 历史无字段记录和当前明确缺证据记录都不补造安装结论。
        if document is None:
            continue
        try:
            validated = _EvidenceSnapshot.model_validate(document)
        except ValidationError as exc:
            raise LayoutSolverError(
                "LAYOUT_PLACEMENT_UNRESOLVED",
                "安装证据快照无效，请重新 prepare",
                room_id=room_id,
            ) from exc
        values = validated.model_dump(exclude={"schema_version", "confirmed_conditions"})
        values["confirmed_conditions"] = frozenset(validated.confirmed_conditions)
        evidence_by_slot[slot_id] = PlacementEvidence(**values)
    return evidence_by_slot
