"""基于冻结 SceneSpec 的只读完整提示词候选预览。"""

from __future__ import annotations

from typing import Any

from app.domains.rendering.control_bundle import (
    uses_ai_control_renderer,
    uses_geometry_control_maps,
)
from app.domains.rendering.furniture_layout import layout_to_prompt_text
from app.domains.rendering.perspective import furniture_screen_spots, visible_openings
from app.domains.rendering.prompt import RenderPrompt, RenderPromptBuilder
from app.domains.rendering.semantic_map import control_camera_for_room
from app.domains.scenes.rehydration import (
    furniture_layout_from_scene_spec_v2,
    spatial_model_from_scene_spec_v2,
)
from app.domains.scenes.schemas_v2 import SceneSpecV2


def build_frozen_scene_prompt_preview(
    spec: SceneSpecV2,
    *,
    style_name: str,
    style_prompt_config: dict[str, Any] | None,
    style_kit_config: dict[str, Any] | None,
) -> RenderPrompt:
    """替换风格候选配置，其余结构、相机和输入配方均取冻结快照。"""

    target = next((room for room in spec.structure.rooms if room.is_target), None)
    layout = furniture_layout_from_scene_spec_v2(spec)
    if target is None or layout is None:
        raise ValueError("冻结 SceneSpec 缺少目标房间或家具布局")

    model = spatial_model_from_scene_spec_v2(spec)
    model_room = next(room for room in model.rooms if room.id == target.id)
    contract = spec.metadata.input_contract
    viewport = spec.presentation.viewport_contract
    width, height = contract.size_contract.provider_input
    camera_xy = viewport.camera_xy
    render_camera = control_camera_for_room(
        model_room,
        width,
        height,
        camera_xy=camera_xy,
        eye_height_m=viewport.eye_mm.y / 1000,
        target_height_m=viewport.target_mm.y / 1000,
        fov_horizontal_deg=viewport.fov_horizontal_deg,
    )
    openings_in_view = visible_openings(
        model,
        model_room,
        width,
        height,
        camera_xy=camera_xy,
        camera=render_camera,
    )
    furniture_spots = furniture_screen_spots(
        model_room,
        layout.items,
        width,
        height,
        camera_xy=camera_xy,
        camera_eye_height_m=viewport.eye_mm.y / 1000,
        camera_target_height_m=viewport.target_mm.y / 1000,
        camera_fov_horizontal_deg=viewport.fov_horizontal_deg,
    )

    plan = spec.design.appearance_delivery_plan
    appearance_primary_names = [
        name
        for item in plan
        if item.delivery_kind == "primary"
        for name in item.furniture_names
    ]
    appearance_sheet_count = sum(
        len(item.slot_ids) for item in plan if item.delivery_kind == "contact_sheet"
    )
    online = uses_ai_control_renderer(contract.control_renderer_version)
    real_geometry_names: list[str] = []
    footprint_names: list[str] = []
    for item in layout.items:
        artifacts = spec.design.furniture_artifacts.get(item.slot_id, [])
        if online and any(artifact.purpose == "ai_control" for artifact in artifacts):
            real_geometry_names.append(item.name)
        else:
            footprint_names.append(item.name)

    room_type = target.name or target.room_type
    return RenderPromptBuilder().build(
        model=model,
        room_type=room_type,
        style_name=style_name,
        style_prompt_config=style_prompt_config,
        style_kit_config=style_kit_config,
        has_control_image=True,
        room_id=target.id,
        furniture_plan_text=layout_to_prompt_text(layout, room_type),
        visible_openings=openings_in_view,
        furniture_spots=furniture_spots,
        furniture_names=[item.name for item in layout.items],
        furniture_items=layout.items,
        has_style_reference=spec.design.style_reference is not None,
        semantic_palette_version=contract.semantic_palette_version,
        appearance_primary_names=appearance_primary_names,
        appearance_sheet_count=appearance_sheet_count,
        include_geometry_maps=uses_geometry_control_maps(
            contract.control_renderer_version
        ),
        real_geometry_names=real_geometry_names,
        footprint_names=footprint_names,
    )


__all__ = ["build_frozen_scene_prompt_preview"]
