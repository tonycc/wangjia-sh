"""绑定真实设计资产后按模型比例求解家具布局。

资产选择与几何求解必须是同一个原子过程：先用目录尺寸得到稳定 slot，再为 slot
选择资产，把资产经默认朝向校正后的三轴尺寸交回求解器，最后把同一资产身份钉到
布局项。户型确认、免费预览和渲染 prepare 共用本模块，避免各链路重新选模。
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from app.domains.rendering.control_maps import RoomGeometry
from app.domains.rendering.cp_sat_layout import LAYOUT_REQUEST_DEADLINE_SECONDS, LayoutSolverError
from app.domains.rendering.device_generation import DeviceGenerationInput
from app.domains.rendering.dining_generation import DiningGenerationInput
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
from app.domains.rendering.placement_rules import PlacementEvidence, PlacementResolutionError
from app.domains.rendering.sofa_geometry import SofaGeometry
from app.domains.rendering.supplemental_generation import SupplementalFurnitureInput
from app.domains.scene_compiler.assets import ReadyDesignAsset, resolve_slot_binding
from app.domains.scene_compiler.binding_context import BindingResolverContextV2
from app.domains.scene_compiler.dining_runtime import prepare_dining_generation
from app.domains.scene_compiler.placement_runtime import (
    consume_installation_sources,
    installation_geometry_hash,
    prepare_device_generation,
)
from app.domains.scene_compiler.schemas import DesignAssetBinding
from app.domains.scene_compiler.spatial_context import normalize_spatial_context
from app.domains.scene_compiler.supplemental_runtime import prepare_supplemental_generation


@dataclass(frozen=True)
class ModelAwareLayoutResult:
    """模型感知布局及求解时已钉定的 slot 资产。"""

    layout: FurnitureLayout
    bindings_by_slot: dict[str, DesignAssetBinding]
    sofa_geometry_by_slot: dict[str, SofaGeometry] = field(default_factory=dict)
    placement_evidence_by_slot: dict[str, PlacementEvidence] = field(default_factory=dict)
    installation_sources_by_slot: dict[str, dict] = field(default_factory=dict)
    placement_geometry_hash: str | None = None
    device_generation_by_slot: dict[str, DeviceGenerationInput] = field(default_factory=dict)
    dining_generation_by_slot: dict[str, DiningGenerationInput] = field(default_factory=dict)
    dining_sources_by_slot: dict[str, dict] = field(default_factory=dict)
    dining_attempts: tuple[dict, ...] = ()
    supplemental_generation_by_slot: dict[str, SupplementalFurnitureInput] = field(
        default_factory=dict
    )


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
                asset_content_version=binding.content_version,
                default_orientation_deg=float(binding.default_orientation_deg or 0.0)
                + orientation_correction,
            )
        )
    return replace(layout, items=items)


def _validate_fixed_bindings(fixed_items, bindings, room_id):
    for item in fixed_items or []:
        binding = bindings.get(item.slot_id)
        if item.asset_id is None or binding is None:
            continue
        if (
            binding.status != "resolved"
            or binding.design_asset_id != item.asset_id
            or (
                item.asset_content_version is not None
                and binding.content_version != item.asset_content_version
            )
        ):
            raise LayoutSolverError(
                "LAYOUT_FIXED_ASSET_STALE",
                "已保存模型失效或版本变化，请重新确认布局",
                room_id=room_id,
            )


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
    """在共享请求截止内尝试至多 8 组模型对；冻结最终输入并保留失败尝试。"""
    deadline = deadline_monotonic or (time.monotonic() + LAYOUT_REQUEST_DEADLINE_SECONDS)
    excluded: dict[str, set[tuple[str, str]]] = {}
    attempts = []
    solve_inputs = dict(
        room_label=room_label,
        ready_assets=ready_assets,
        context=context,
        layout_revision=layout_revision,
        openings=openings,
        walls=walls,
        structural_elements=structural_elements,
        fixed_items=fixed_items,
        kitchen_hint=kitchen_hint,
        deadline_monotonic=deadline,
        placement_evidence_by_slot=placement_evidence_by_slot,
    )
    # 最多七轮备选，另保留一次末态验证预算；所有轮次共用同一截止。
    for index in range(7):
        try:
            result = _solve_model_aware_room_layout_once(
                room,
                structure_hash,
                **solve_inputs,
                _dining_excluded_pairs=excluded,
                _retry_dining=index < 6,
            )
        except _DiningPairUnavailable as exc:
            for slot, pair in exc.failed_pairs.items():
                excluded.setdefault(slot, set()).add(pair)
            attempts.append(exc.trace)
            continue
        if (
            attempts
            and result.dining_generation_by_slot
            and all(
                value.mode == "unavailable" for value in result.dining_generation_by_slot.values()
            )
        ):
            # 备选耗尽仍冻结曾参与求解的首选真实尺寸/全部座位，而不是把它们
            # 伪装成“从无模型”。最后照常执行来源复验，保证设备证据仍成立。
            result = _solve_model_aware_room_layout_once(
                room,
                structure_hash,
                **solve_inputs,
                _retry_dining=False,
            )
        selected_slots = {item.slot_id for item in result.layout.items}
        if any(
            value.mode == "independent" and slot not in selected_slots
            for slot, value in result.dining_generation_by_slot.items()
        ):
            attempts.append(
                {
                    "inputs": {
                        slot: value.model_dump(mode="json")
                        for slot, value in result.dining_generation_by_slot.items()
                    },
                    "sources": result.dining_sources_by_slot,
                    "selected_slot_ids": sorted(selected_slots),
                    "reason_code": "dining_pair_geometry_infeasible",
                }
            )
        return replace(result, dining_attempts=tuple(attempts))
    raise AssertionError("有界餐组求解必须返回或明确拒绝")


class _DiningPairUnavailable(Exception):
    def __init__(self, failed_pairs, trace):
        self.failed_pairs = failed_pairs
        self.trace = trace
        super().__init__("餐组模型对无可行布局")


def _solve_model_aware_room_layout_once(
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
    _dining_excluded_pairs=None,
    _retry_dining=False,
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
        # 固定本次使用的输入映射，避免调用方在两次求解间替换证据。
        placement_evidence_by_slot = dict(placement_evidence_by_slot)
        solve_kwargs["placement_evidence_by_slot"] = placement_evidence_by_slot
    room_context = normalize_spatial_context(
        room_id=room.id,
        room_type=room.room_type or room_label,
        condition_source="structure_snapshot",
        condition_version="unknown",
    )
    effective_context = context.with_spatial_context(room_context)
    supplemental, supplemental_bindings = prepare_supplemental_generation(
        room,
        ready_assets,
        effective_context,
        room_label=room_label,
        fixed_items=fixed_items,
    )
    try:
        devices, bindings_by_slot, device_evidence = prepare_device_generation(
            room,
            ready_assets,
            effective_context,
            room_label=room_label,
            additional_catalog=supplemental,
        )
    except PlacementResolutionError as exc:
        raise LayoutSolverError(
            "LAYOUT_PLACEMENT_UNRESOLVED",
            f"{exc.code}: {exc.message}",
            room_id=room.id,
        ) from exc
    if device_evidence:
        merged = dict(placement_evidence_by_slot or {})
        for slot_id, facts in device_evidence.items():
            if slot_id in merged and merged[slot_id] != facts:
                raise LayoutSolverError(
                    "LAYOUT_PLACEMENT_UNRESOLVED",
                    "设备显式输入与来源冲突",
                    room_id=room.id,
                )
            merged[slot_id] = facts
        solve_kwargs["device_generation_by_slot"] = devices
        solve_kwargs["placement_evidence_by_slot"] = merged
    for slot_id, binding in supplemental_bindings.items():
        if slot_id in bindings_by_slot and bindings_by_slot[slot_id] != binding:
            raise LayoutSolverError(
                "LAYOUT_SUPPLEMENTAL_UNRESOLVED",
                "可选物品与安装来源选择冲突",
                room_id=room.id,
            )
        bindings_by_slot[slot_id] = binding
    if supplemental:
        solve_kwargs["supplemental_generation_by_slot"] = supplemental
    dimensions_by_slot = {
        slot: dimensions
        for slot, binding in bindings_by_slot.items()
        if (dimensions := binding_model_dimensions(binding)) is not None
    }
    dining, dining_bindings, dining_sources = prepare_dining_generation(
        room,
        ready_assets,
        effective_context,
        room_label=room_label,
        fixed_items=fixed_items,
        excluded_pairs=_dining_excluded_pairs,
    )
    for slot_id, binding in dining_bindings.items():
        if slot_id in bindings_by_slot and bindings_by_slot[slot_id] != binding:
            raise LayoutSolverError(
                "LAYOUT_DINING_UNRESOLVED",
                "餐组与安装来源选择冲突",
                room_id=room.id,
            )
        bindings_by_slot[slot_id] = binding
    solve_kwargs["dining_generation_by_slot"] = dining
    def sofa_shapes():
        shapes = {}
        for slot, binding in bindings_by_slot.items():
            asset = next((a for a in ready_assets if a.id == binding.design_asset_id), None)
            if asset is None or asset.sofa_metadata is None:
                continue
            try:
                if binding.required_category != "sofa":
                    raise ValueError("非沙发资产不得使用沙发形状数据")
                shape = SofaGeometry.model_validate(asset.sofa_metadata)
                dimensions = binding_model_dimensions(binding)
                aligned = (
                    align_model_dimensions_to_category("沙发", dimensions)[0]
                    if dimensions else None
                )
                shape.validate_dimensions(aligned, binding.default_orientation_deg)
                shapes[slot] = shape
            except ValueError as exc:
                raise LayoutSolverError(
                    "LAYOUT_SOFA_GEOMETRY_INVALID", str(exc), room_id=room.id,
                ) from exc
        for fixed in fixed_items or []:
            binding = bindings_by_slot.get(fixed.slot_id)
            if binding and binding.required_category == "sofa" and fixed.asset_id is not None:
                if fixed.sofa_geometry != shapes.get(fixed.slot_id):
                    raise LayoutSolverError(
                        "LAYOUT_FIXED_ASSET_STALE",
                        "已保存沙发形状资料已变化，请重新确认布局", room_id=room.id,
                    )
        return shapes
    solve_kwargs["sofa_geometry_by_slot"] = sofa_shapes()
    _validate_fixed_bindings(fixed_items, bindings_by_slot, room.id)
    layout = solve_room_layout(
        room,
        structure_hash,
        **solve_kwargs,
        model_dimensions_by_slot=dimensions_by_slot,
    )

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
            _validate_fixed_bindings(fixed_items, bindings_by_slot, room.id)
            model_dimensions = binding_model_dimensions(binding)
            if model_dimensions is not None:
                dimensions_by_slot[item.slot_id] = model_dimensions
                dimensions_added = True

        # 未解析绑定没有任何几何输入变化，原布局已是终态。
        if not dimensions_added:
            break

        solve_kwargs["sofa_geometry_by_slot"] = sofa_shapes()
        layout = solve_room_layout(
            room,
            structure_hash,
            **solve_kwargs,
            model_dimensions_by_slot=dimensions_by_slot,
        )

    selected_slots = {item.slot_id for item in layout.items}
    failed_pairs = {
        slot: (dining_sources[slot]["table"]["asset_id"], dining_sources[slot]["chair"]["asset_id"])
        for slot, descriptor in dining.items()
        if descriptor.mode == "independent" and slot not in selected_slots
    }
    if _retry_dining and failed_pairs:
        raise _DiningPairUnavailable(
            failed_pairs,
            {
                "inputs": {slot: value.model_dump(mode="json") for slot, value in dining.items()},
                "sources": dining_sources,
                "selected_slot_ids": sorted(selected_slots),
                "reason_code": "dining_pair_geometry_infeasible",
            },
        )
    geometry = {
        "walls": walls,
        "openings": openings,
        "structural_elements": structural_elements,
    }
    try:
        sourced_evidence, sources, geometry_hash = consume_installation_sources(
            room,
            layout,
            bindings_by_slot,
            ready_assets,
            **geometry,
        )
        combined_evidence = dict(placement_evidence_by_slot or {})
        for slot_id, evidence in sourced_evidence.items():
            if slot_id in combined_evidence and combined_evidence[slot_id] != evidence:
                raise PlacementResolutionError(
                    "installation_source_conflict",
                    f"{slot_id}: 显式输入与版本化来源冲突",
                )
            combined_evidence[slot_id] = evidence
        if sourced_evidence:
            layout = solve_room_layout(
                room,
                structure_hash,
                **{**solve_kwargs, "placement_evidence_by_slot": combined_evidence},
                model_dimensions_by_slot=dimensions_by_slot,
            )
            if installation_geometry_hash(room, layout, sources, **geometry) != geometry_hash:
                raise PlacementResolutionError(
                    "installation_geometry_stale",
                    "安装求解改变了已确认几何，需重新审核",
                )
    except PlacementResolutionError as exc:
        raise LayoutSolverError(
            "LAYOUT_PLACEMENT_UNRESOLVED",
            f"{exc.code}: {exc.message}",
            room_id=room.id,
        ) from exc

    return ModelAwareLayoutResult(
        layout=_attach_bound_assets(layout, bindings_by_slot),
        bindings_by_slot=bindings_by_slot,
        sofa_geometry_by_slot=dict(solve_kwargs.get("sofa_geometry_by_slot") or {}),
        # 首轮未选入的候选也可能消费过安装输入；重放不能丢掉它们。
        placement_evidence_by_slot=combined_evidence,
        installation_sources_by_slot=sources,
        placement_geometry_hash=geometry_hash,
        device_generation_by_slot=devices,
        dining_generation_by_slot=dining,
        dining_sources_by_slot=dining_sources,
        supplemental_generation_by_slot=supplemental,
    )
