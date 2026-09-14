"""从冻结 SceneSpec V2 重建只读的渲染输入对象。"""

from __future__ import annotations

from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
    StructuralElementGeometry,
    WallGeometry,
)
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.scenes.schemas_v2 import SceneSpecV2


def furniture_layout_from_scene_spec_v2(
    spec: SceneSpecV2,
) -> FurnitureLayout | None:
    """按冻结字段重建设计布局，不重新求解或改变摆位。"""

    target = next((room for room in spec.structure.rooms if room.is_target), None)
    if target is None:
        return None
    design = spec.design
    items = [
        FurnitureItem(
            slot_id=instance.slot_id,
            name=instance.name,
            role=instance.role,
            x_mm=instance.x_mm,
            y_mm=instance.y_mm,
            width_mm=round(instance.width_mm),
            depth_mm=round(instance.depth_mm),
            height_mm=round(instance.height_mm),
            orientation_deg=instance.orientation_deg,
            asset_id=instance.asset_id,
            default_orientation_deg=float(
                getattr(instance, "default_orientation_deg", 0.0) or 0.0
            ),
            required_category=getattr(instance, "required_category", None),
            room_type_code=getattr(instance, "room_type_code", None),
            zone_id=getattr(instance, "zone_id", None),
            zone_type_code=getattr(instance, "zone_type_code", None),
            spatial_context_hash=getattr(instance, "spatial_context_hash", None),
            mounting_mode=getattr(instance, "mounting_mode", None),
            base_elevation_mm=getattr(instance, "base_elevation_mm", None),
            support_slot_id=getattr(instance, "support_slot_id", None),
            placement_profile=getattr(instance, "placement_profile", None),
            placement_rule_version=getattr(instance, "placement_rule_version", None),
            group_id=getattr(instance, "group_id", None),
            parent_slot_id=getattr(instance, "parent_slot_id", None),
            seat_index=getattr(instance, "seat_index", None),
            dining_rule_version=getattr(instance, "dining_rule_version", None),
            sofa_geometry=getattr(instance, "sofa_geometry", None),
        )
        for instance in design.furniture_instances
    ]
    return FurnitureLayout(
        room_id=target.id,
        items=items,
        structure_hash=design.layout_structure_hash,
        origin_world_x=design.layout_origin_world_x_mm,
        origin_world_y=design.layout_origin_world_y_mm,
        schema_version=design.layout_schema_version,
        catalog_version=design.layout_catalog_version,
        ruleset_version=design.layout_ruleset_version,
        layout_revision=design.layout_revision,
        skipped=[],
    )


def spatial_model_from_scene_spec_v2(spec: SceneSpecV2) -> SpatialModel:
    """从冻结结构事实重建空间模型，不重新解释源户型快照。"""

    return SpatialModel(
        rooms=[
            RoomGeometry(
                id=room.id,
                name=room.name,
                room_type=room.room_type,
                area=room.area_m2,
                polygon=[Point2D(point.x, point.y) for point in room.polygon],
                ceiling=room.ceiling,
            )
            for room in spec.structure.rooms
        ],
        walls=[
            WallGeometry(
                id=wall.id,
                curve_type=wall.curve_type,
                points=[Point2D(point.x, point.y) for point in wall.points],
                bottom_mm=float(wall.bottom_mm.value) if wall.bottom_mm else None,
                top_mm=float(wall.top_mm.value) if wall.top_mm else None,
                vertical_source=wall.top_mm.source.value if wall.top_mm else None,
                thickness=(
                    float(wall.thickness_mm.value)
                    if wall.thickness_mm is not None
                    else None
                ),
            )
            for wall in spec.structure.walls
        ],
        openings=[
            OpeningGeometry(
                id=opening.id,
                kind=opening.kind,
                points=[Point2D(point.x, point.y) for point in opening.segment_xy],
                host_ids=list(opening.host_wall_ids),
                raw_type=opening.raw_type,
                subtype=opening.subtype,
                sill_mm=opening.bottom_z_m * 1000,
                head_mm=opening.top_z_m * 1000,
            )
            for opening in spec.structure.openings
        ],
        structural_elements=[
            StructuralElementGeometry(
                id=element.id,
                kind=element.kind,
                polygon=[Point2D(point.x, point.y) for point in element.polygon],
            )
            for element in spec.structure.structural_elements
        ],
    )


__all__ = [
    "furniture_layout_from_scene_spec_v2",
    "spatial_model_from_scene_spec_v2",
]
