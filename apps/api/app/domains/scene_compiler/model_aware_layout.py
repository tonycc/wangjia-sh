"""绑定真实设计资产后按模型比例求解家具布局。

资产选择与几何求解必须是同一个原子过程：先用目录尺寸得到稳定 slot，再为 slot
选择资产，把资产经默认朝向校正后的三轴尺寸交回求解器，最后把同一资产身份钉到
布局项。户型确认、免费预览和渲染 prepare 共用本模块，避免各链路重新选模。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from app.domains.rendering.control_maps import RoomGeometry
from app.domains.rendering.furniture_layout import (
    FurnitureItem,
    FurnitureLayout,
    FurnitureModelDimensions,
    align_model_dimensions_to_category,
    solve_room_layout,
)
from app.domains.rendering.furniture_model_dimensions import (
    oriented_model_dimensions,
)
from app.domains.rendering.placement_rules import PlacementEvidence
from app.domains.scene_compiler.assets import ReadyDesignAsset, resolve_slot_binding
from app.domains.scene_compiler.binding_context import BindingResolverContextV2
from app.domains.scene_compiler.schemas import DesignAssetBinding
from app.domains.scene_compiler.spatial_context import normalize_spatial_context


@dataclass(frozen=True)
class ModelAwareLayoutResult:
    """模型感知布局及求解时已钉定的 slot 资产。"""

    layout: FurnitureLayout
    bindings_by_slot: dict[str, DesignAssetBinding]


def binding_model_dimensions(
    binding: DesignAssetBinding,
) -> FurnitureModelDimensions | None:
    """从已解析绑定得到与客户端量测顺序一致的模型尺寸。"""

    if binding.status != "resolved":
        return None
    return oriented_model_dimensions(
        width_mm=binding.width_mm,
        depth_mm=binding.depth_mm,
        height_mm=binding.height_mm,
        default_orientation_deg=binding.default_orientation_deg,
    )


def _attach_bound_assets(
    layout: FurnitureLayout,
    bindings_by_slot: dict[str, DesignAssetBinding],
) -> FurnitureLayout:
    items: list[FurnitureItem] = []
    for item in layout.items:
        binding = bindings_by_slot.get(item.slot_id)
        if binding is None or binding.status != "resolved":
            items.append(item)
            continue
        model_dimensions = binding_model_dimensions(binding)
        orientation_correction = (
            align_model_dimensions_to_category(item.name, model_dimensions)[1]
            if model_dimensions is not None
            else 0.0
        )
        items.append(
            replace(
                item,
                asset_id=binding.design_asset_id,
                default_orientation_deg=float(binding.default_orientation_deg or 0.0)
                + orientation_correction,
            )
        )
    return replace(layout, items=items)


def solve_model_aware_room_layout(
    room: RoomGeometry,
    structure_hash: str,
    *,
    room_label: str | None,
    ready_assets: list[ReadyDesignAsset],
    context: BindingResolverContextV2,
    layout_revision: int = 0,
    openings: list | None = None,
    walls: list | None = None,
    structural_elements: list | None = None,
    fixed_items: list[FurnitureItem] | None = None,
    kitchen_hint: tuple[float, float] | None = None,
    deadline_monotonic: float | None = None,
    placement_evidence_by_slot: Mapping[str, PlacementEvidence] | None = None,
) -> ModelAwareLayoutResult:
    """解析一次资产身份，并用同一资产的真实比例迭代至 slot 集稳定。"""

    solve_kwargs = {
        "room_label": room_label,
        "layout_revision": layout_revision,
        "openings": openings,
        "walls": walls,
        "structural_elements": structural_elements,
        "fixed_items": fixed_items,
        "kitchen_hint": kitchen_hint,
        "deadline_monotonic": deadline_monotonic,
    }
    if placement_evidence_by_slot is not None:
        solve_kwargs["placement_evidence_by_slot"] = placement_evidence_by_slot
    layout = solve_room_layout(room, structure_hash, **solve_kwargs)
    room_context = normalize_spatial_context(
        room_id=room.id,
        room_type=room.room_type or room_label,
        condition_source="structure_snapshot",
        condition_version="unknown",
    )
    effective_context = context.with_spatial_context(room_context)
    bindings_by_slot: dict[str, DesignAssetBinding] = {}
    dimensions_by_slot: dict[str, FurnitureModelDimensions] = {}

    # slot 目录有限且固定；映射只增不减，因此循环必然在所有出现过的 slot 解析后结束。
    while True:
        new_items = [item for item in layout.items if item.slot_id not in bindings_by_slot]
        if not new_items:
            break
        dimensions_added = False
        for item in new_items:
            binding = resolve_slot_binding(
                slot_id=item.slot_id,
                name=item.name,
                role=item.role,
                asset_id=item.asset_id,
                required_category=item.required_category,
                width_mm=float(item.width_mm),
                depth_mm=float(item.depth_mm),
                height_mm=float(item.height_mm),
                room_type=room_label or room.room_type or "",
                ready_assets=ready_assets,
                context=effective_context,
            )
            bindings_by_slot[item.slot_id] = binding
            model_dimensions = binding_model_dimensions(binding)
            if model_dimensions is not None:
                dimensions_by_slot[item.slot_id] = model_dimensions
                dimensions_added = True

        # 未解析绑定没有任何几何输入变化，原布局已是终态。
        if not dimensions_added:
            break

        layout = solve_room_layout(
            room,
            structure_hash,
            **solve_kwargs,
            model_dimensions_by_slot=dimensions_by_slot,
        )

    return ModelAwareLayoutResult(
        layout=_attach_bound_assets(layout, bindings_by_slot),
        bindings_by_slot=bindings_by_slot,
    )
