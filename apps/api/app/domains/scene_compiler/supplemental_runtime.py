"""按已登记空间策略生成有真实候选的可选物品，不替代核心家具。"""

from app.domains.design_assets.category_registry import registry_category
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.supplemental_generation import (
    SUPPLEMENTAL_ROLES,
    SupplementalFurnitureInput,
    supplemental_dimensions,
)
from app.domains.scene_compiler.assets import resolve_slot_binding
from app.domains.scene_compiler.spatial_context import normalize_room_type


def prepare_supplemental_generation(room, assets, context, *, room_label=None, fixed_items=None):
    room_type = normalize_room_type(room.room_type or room_label or room.name)
    families = {room_type}
    if room_type in {"master_bedroom", "guest_bedroom"}:
        families.add("bedroom")
    if room_type == "living_dining":
        families.update({"living", "dining"})
    fixed = {i.slot_id: i for i in fixed_items or []}
    scene = room.installation_source
    sites = {s.slot_id: s for s in scene.facts.slots} if scene and scene.facts else {}
    generated, bindings = {}, {}
    for code, role in sorted(SUPPLEMENTAL_ROLES.items()):
        category = registry_category(code)
        slot = f"{room.id}:optional:{code}:0"
        existing = fixed.get(slot)
        if (
            existing is None
            and slot not in sites
            and not any(c.room_type_code in families for c in category.recommended_contexts)
        ):
            continue
        pinned_id = existing.asset_id if existing else None
        if slot in sites:
            source_asset = next(
                (
                    a
                    for a in assets
                    if a.installation_source
                    and a.installation_source.origin_id == sites[slot].design_asset_version_id
                ),
                None,
            )
            if source_asset is None or (pinned_id and pinned_id != source_asset.id):
                raise LayoutSolverError(
                    "LAYOUT_SUPPLEMENTAL_UNRESOLVED",
                    "可选物品安装版本不可用或与固定资产冲突",
                    room_id=room.id,
                )
            pinned_id = source_asset.id
        binding = resolve_slot_binding(
            slot_id=slot,
            name=category.label,
            role=role,
            asset_id=pinned_id,
            required_category=code,
            width_mm=existing.width_mm if existing else 0,
            depth_mm=existing.depth_mm if existing else 0,
            height_mm=existing.height_mm if existing else 0,
            room_type=room_type or "other",
            ready_assets=assets,
            context=context,
        )
        if binding.status != "resolved":
            if existing:
                raise LayoutSolverError(
                    "LAYOUT_SUPPLEMENTAL_UNRESOLVED", "固定可选物品缺少可用模型", room_id=room.id
                )
            continue
        try:
            dimensions = supplemental_dimensions(
                code,
                binding.width_mm,
                binding.depth_mm,
                binding.height_mm,
                binding.default_orientation_deg,
            )
        except ValueError as exc:
            raise LayoutSolverError(
                "LAYOUT_SUPPLEMENTAL_INVALID", "可选模型尺寸无效", room_id=room.id
            ) from exc
        generated[slot] = SupplementalFurnitureInput(
            category_code=code,
            asset_id=binding.design_asset_id,
            width_mm=dimensions[0],
            depth_mm=dimensions[1],
            height_mm=dimensions[2],
        )
        bindings[slot] = binding
    return generated, bindings
