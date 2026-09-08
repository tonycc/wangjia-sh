"""安装来源在生产布局中的消费；来源身份与安装结果分开冻结。"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict
from typing import TYPE_CHECKING

from app.domains.design_assets.category_registry import registry_category
from app.domains.rendering.control_maps import RoomGeometry
from app.domains.rendering.device_generation import (
    GENERATED_DEVICE_CATEGORIES,
    DeviceGenerationInput,
)
from app.domains.rendering.furniture_layout import (
    FurnitureLayout,
    align_model_dimensions_to_category,
    layout_generation_catalog,
)
from app.domains.rendering.furniture_model_dimensions import oriented_model_dimensions
from app.domains.rendering.placement_rules import (
    PlacementEvidence,
    PlacementResolutionError,
    resolve_item_placement,
    resolve_placement_contract,
    support_contact_is_valid,
)
from app.domains.rendering.placement_sources import (
    placement_evidence_from_sources,
    read_scene_installation_source,
)

if TYPE_CHECKING:
    from app.domains.scene_compiler.assets import ReadyDesignAsset


def prepare_device_generation(
    room,
    ready_assets,
    context,
    *,
    base_layout=None,
    room_label=None,
    additional_catalog=None,
):
    """从显式现场版本引用生成候选输入；不在此确认候选几何。

    返回值只能用于内部求解。调用方必须经 consume_installation_sources 比对
    最终整屋摘要，才允许输出或持久化。未提供设备记录时不扩大默认生成目录。
    """
    from app.domains.scene_compiler.assets import resolve_slot_binding

    scene = room.installation_source
    if scene is None or scene.status == "missing":
        return {}, {}, {}
    if scene.status != "confirmed" or scene.facts is None:
        raise PlacementResolutionError("installation_scene_unknown", "现场安装资料未确认")
    generated, bindings, evidence = {}, {}, {}
    base_items = layout_generation_catalog(room, room_label)
    base_items.update(additional_catalog or {})
    if base_layout is not None:
        base_items.update({item.slot_id: item for item in base_layout.items})
    for site in scene.facts.slots:
        reserved = site.slot_id.startswith(f"{room.id}:device:")
        if reserved:
            category_code = site.slot_id.removeprefix(f"{room.id}:device:").removesuffix(":0")
            if (
                category_code not in GENERATED_DEVICE_CATEGORIES
                or site.slot_id != f"{room.id}:device:{category_code}:0"
            ):
                raise PlacementResolutionError(
                    "device_generation_unsupported",
                    "设备生成类型或索引尚未支持",
                )
            if any(item.required_category == category_code for item in base_items.values()):
                raise PlacementResolutionError(
                    "device_duplicate_request",
                    "当前目录已有同类别槽位，请引用原槽位",
                )
        else:
            if site.slot_id not in base_items:
                raise PlacementResolutionError("installation_slot_mismatch", "现场引用了未知槽位")
            category_code = base_items[site.slot_id].required_category
        category = registry_category(category_code or "")
        if category is None:
            raise PlacementResolutionError("placement_category_unknown", "槽位类别未知")
        matches = [
            asset
            for asset in ready_assets
            if asset.installation_source is not None
            and asset.installation_source.origin_id == site.design_asset_version_id
        ]
        if len(matches) != 1:
            raise PlacementResolutionError(
                "installation_version_mismatch",
                "设备引用不是唯一的可用版本",
            )
        asset = matches[0]
        model = asset.installation_source
        if model.status != "confirmed" or model.facts is None or model.facts.mounting_mode is None:
            raise PlacementResolutionError("installation_evidence_unknown", "设备模型形态未确认")
        mode = model.facts.mounting_mode
        if mode not in category.mounting_modes:
            raise PlacementResolutionError("mounting_mode_not_allowed", "模型形态与类别不匹配")
        if mode != "tabletop" and site.support_slot_id is not None:
            raise PlacementResolutionError(
                "device_generation_unsupported",
                "非台面设备不应引用台面支撑",
            )
        if mode == "tabletop" and not site.support_slot_id:
            raise PlacementResolutionError("support_slot_required", "台面设备缺少实际支撑槽位")
        facts = PlacementEvidence(
            mounting_mode=mode,
            installation_confirmed=True,
            floor_support_available=site.floor_support_available is True,
            wall_support_available=site.wall_support_available is True,
            ceiling_support_available=site.ceiling_support_available is True,
            wall_mount_elevation_mm=site.wall_mount_elevation_mm,
            ceiling_height_mm=site.ceiling_height_mm,
            ceiling_drop_mm=site.ceiling_drop_mm,
            minimum_bottom_clearance_mm=site.minimum_bottom_clearance_mm,
            support_slot_id=site.support_slot_id,
            confirmed_conditions=site.confirmed_conditions,
        )
        dimensions = oriented_model_dimensions(
            width_mm=asset.width_mm,
            depth_mm=asset.depth_mm,
            height_mm=asset.height_mm,
            default_orientation_deg=asset.default_orientation_deg,
        )
        if dimensions is None or any(not math.isfinite(v) or v <= 0 for v in dimensions):
            raise PlacementResolutionError("model_dimensions_invalid", "设备缺少有效真实尺寸")
        if category_code in GENERATED_DEVICE_CATEGORIES:
            # 与绑定附加旋转、冻结和 worker 使用同一个长宽轴校正；只换轴，不缩放。
            dimensions, _ = align_model_dimensions_to_category(category.label, dimensions)
        width, depth, height = (max(1, math.ceil(round(value, 6))) for value in dimensions)
        if category_code in GENERATED_DEVICE_CATEGORIES and site.ceiling_height_mm is None:
            raise PlacementResolutionError("ceiling_height_unknown", "设备生成缺少明确的房间高度")
        if mode != "tabletop":
            resolve_placement_contract(category_code, height_mm=height, evidence=facts)
        role = (
            "fixture"
            if mode == "wall"
            else "central"
            if mode in {"tabletop", "ceiling"}
            else base_items[site.slot_id].role
            if not reserved
            else "central"
            if category_code == "floor_lamp"
            else "fixture"
        )
        binding = resolve_slot_binding(
            slot_id=site.slot_id,
            name=category.label,
            role=role,
            asset_id=asset.id,
            required_category=category_code,
            width_mm=width,
            depth_mm=depth,
            height_mm=height,
            room_type=room.room_type or room.name or "",
            ready_assets=ready_assets,
            context=context,
        )
        if binding.status != "resolved" or binding.design_asset_id != asset.id:
            raise PlacementResolutionError("device_binding_unresolved", "设备版本未通过绑定门禁")
        if category_code in GENERATED_DEVICE_CATEGORIES:
            generated[site.slot_id] = DeviceGenerationInput(
                category_code=category_code,
                width_mm=width,
                depth_mm=depth,
                height_mm=height,
                source_slot_id=None if reserved else site.slot_id,
            )
        bindings[site.slot_id] = binding
        evidence[site.slot_id] = facts
    for slot, facts in evidence.items():
        if facts.mounting_mode == "tabletop" and facts.support_slot_id not in evidence:
            raise PlacementResolutionError("support_slot_required", f"{slot}: 支撑缺少独立审核来源")
    return generated, bindings, evidence


def installation_source_document(asset: ReadyDesignAsset, room: RoomGeometry) -> dict | None:
    source = asset.installation_source
    if source is None:
        return None
    scene = room.installation_source or read_scene_installation_source(None, room_id=room.id)
    return {
        "schema_version": 1,
        "asset_id": asset.id,
        "version_id": source.origin_id,
        "model_hash": source.content_hash,
        "scene_hash": scene.content_hash,
        "default_orientation_deg": float(asset.default_orientation_deg),
        "model_dimensions": [float(asset.width_mm), float(asset.depth_mm), float(asset.height_mm)],
    }


def installation_geometry_hash(
    room: RoomGeometry,
    layout: FurnitureLayout,
    sources: dict[str, dict],
    *,
    walls=None,
    openings=None,
    structural_elements=None,
) -> str:
    """冻结审核所针对的摆位；证据和其派生高度不参与自身的摘要。

    保存修订是并发/prepare 门禁，不是安装几何。原样保存不应使现场审核过期；
    实际移动、尺寸、空间和版本变化仍由下方几何/来源字段拒绝。
    """
    items = []
    for item in sorted(layout.items, key=lambda item: item.slot_id):
        source = sources.get(item.slot_id) or {}
        items.append(
            {
                "slot_id": item.slot_id,
                "geometry": [
                    float(getattr(item, key))
                    for key in (
                        "x_mm",
                        "y_mm",
                        "width_mm",
                        "depth_mm",
                        "height_mm",
                        "orientation_deg",
                    )
                ],
                "context": [
                    getattr(item, key)
                    for key in (
                        "required_category",
                        "room_type_code",
                        "zone_id",
                        "zone_type_code",
                        "spatial_context_hash",
                    )
                ],
                "binding": {
                    key: source.get(key)
                    for key in (
                        "asset_id",
                        "version_id",
                        "default_orientation_deg",
                    )
                },
            }
        )
    document = {
        "schema_version": 1,
        "room_id": room.id,
        "room_polygon": [[float(p.x), float(p.y)] for p in room.polygon],
        "origin": [float(layout.origin_world_x), float(layout.origin_world_y)],
        "ruleset_version": layout.ruleset_version,
        "items": items,
        "walls": [asdict(value) for value in sorted(walls or [], key=lambda value: value.id)],
        "openings": [asdict(value) for value in sorted(openings or [], key=lambda value: value.id)],
        "structural_elements": [
            asdict(value) for value in sorted(structural_elements or [], key=lambda value: value.id)
        ],
    }
    return hashlib.sha256(
        json.dumps(
            document,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()


def consume_installation_sources(room, layout, bindings, ready_assets, **geometry):
    """只解析显式来源涉及的槽位；旧槽位不补造安装结论。"""
    assets = {asset.id: asset for asset in ready_assets}
    bound = {
        slot: assets[binding.design_asset_id]
        for slot, binding in bindings.items()
        if binding.status == "resolved" and binding.design_asset_id in assets
    }
    sources = {
        slot: document
        for slot, asset in bound.items()
        if (document := installation_source_document(asset, room)) is not None
    }
    scene = room.installation_source or read_scene_installation_source(None, room_id=room.id)
    if scene.status in {"invalid", "unconfirmed"}:
        raise PlacementResolutionError("installation_scene_unknown", "现场安装资料无效或未确认")
    items = {item.slot_id: item for item in layout.items}
    pending = {slot.slot_id for slot in scene.facts.slots} if scene.facts else set()
    pending.update(
        slot
        for slot, asset in bound.items()
        # 未选入的模型仍保留输入/来源快照，但没有实际安装需要验证。
        # 显式现场槽位不受此过滤，缺失仍在下方拒绝。
        if slot in items
        and asset.installation_source
        and asset.installation_source.status != "missing"
    )
    if not pending:
        return {}, sources, None
    if pending - items.keys():
        raise PlacementResolutionError("installation_slot_mismatch", "安装资料引用了未选入的槽位")
    digest = installation_geometry_hash(room, layout, sources, **geometry)
    resolved = {}
    evidence = {}
    scene_slots = {slot.slot_id: slot for slot in scene.facts.slots} if scene.facts else {}
    while pending:
        progress = False
        for slot_id in sorted(pending):
            asset = bound.get(slot_id)
            if asset is None or asset.installation_source is None:
                raise PlacementResolutionError(
                    "installation_evidence_unknown",
                    f"{slot_id}: 缺少已绑定模型的安装来源",
                )
            site = scene_slots.get(slot_id)
            support_id = site.support_slot_id if site else None
            if support_id in pending:
                continue
            try:
                facts = placement_evidence_from_sources(
                    model=asset.installation_source,
                    scene=scene,
                    room_id=room.id,
                    slot_id=slot_id,
                    design_asset_version_id=asset.installation_source.origin_id,
                    layout_geometry_hash=digest,
                    support=resolved.get(support_id),
                )
                item = resolve_item_placement(items[slot_id], facts)
                if item.support_slot_id and not support_contact_is_valid(item, resolved):
                    raise PlacementResolutionError("support_contact_invalid", "支撑家具未实际接触")
            except PlacementResolutionError as exc:
                raise PlacementResolutionError(exc.code, f"{slot_id}: {exc.message}") from exc
            evidence[slot_id] = facts
            resolved[slot_id] = item
            pending.remove(slot_id)
            progress = True
        if not progress:
            raise PlacementResolutionError("support_dependency_cycle", "安装支撑关系存在循环依附")
    return evidence, sources, digest


def validate_installation_source_records(db_session, *, tenant_id, records, rooms) -> None:
    """仅重读来源，不重选模型；缺失 → 新增来源也使旧 prepare 失效。"""
    guarded = [record for record in records if record.get("installation_sources") is not None]
    if not guarded:
        return
    from app.domains.design_assets.models import DesignAsset, DesignAssetVersion
    from app.domains.scene_compiler.catalog import load_ready_design_assets

    # 仅刷新来源行，不能 expire_all 丢弃正在建单的 job/scene 待写字段。
    asset_ids = {record["design_asset_id"] for record in guarded}
    for asset_id in sorted(asset_ids):
        db_session.get(DesignAsset, asset_id, populate_existing=True)
    for version_id in sorted({record["design_asset_version_id"] for record in guarded}):
        db_session.get(
            DesignAssetVersion,
            version_id,
            populate_existing=True,
        )
    ready = load_ready_design_assets(db_session, tenant_id=tenant_id, asset_ids=asset_ids)
    assets = {asset.id: asset for asset in ready}
    room_by_id = {room.id: room for room in rooms}
    for record in guarded:
        asset = assets.get(record.get("design_asset_id"))
        room = room_by_id.get(record.get("room_id"))
        if (
            asset is None
            or room is None
            or installation_source_document(asset, room) != record["installation_sources"]
            or asset.installation_source is None
            or asset.installation_source.origin_id != record.get("design_asset_version_id")
        ):
            raise PlacementResolutionError(
                "installation_source_stale",
                f"{record.get('slot_id')}: 安装来源或模型版本已变化",
            )
