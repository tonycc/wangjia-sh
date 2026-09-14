"""从内部规范化结构层构建当前 SceneSpec V2。"""

from __future__ import annotations

from app.domains.rendering.furniture_layout import layout_to_prompt_text
from app.domains.rendering.perspective import (
    furniture_screen_spots,
    visible_openings,
)
from app.domains.rendering.prompt import RenderPromptBuilder
from app.domains.rendering.semantic_map import control_camera_for_room
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.canonical import CanonicalError, with_content_hash
from app.domains.scenes.schemas import ValueSource
from app.domains.scenes.schemas_v2 import (
    REQUIRED_RULE_VERSIONS_V2,
    AppearanceDeliveryItemV1,
    ArtifactRefSnapshotV1,
    CanonicalOpeningV2,
    DesignLayerV2,
    FrozenInputContractV2,
    PresentationLayerV2,
    SceneSpecMetadataV2,
    SceneSpecV2,
    StructureLayerV2,
    StyleReferenceSnapshotV1,
)
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec


def build_scene_spec_v2(
    inp: SceneSpecBuildInput,
    *,
    input_contract: FrozenInputContractV2,
    style_name: str,
    room_type: str,
    style_reference: StyleReferenceSnapshotV1 | None = None,
) -> SceneSpecV2:
    """生成当前唯一可持久化的 SceneSpec V2。"""

    viewport = inp.viewport_contract
    if viewport is None:
        raise SceneSpecValidationError(
            "missing_viewport_contract",
            "SceneSpec V2 requires frozen CameraViewportContractV2",
        )

    # 复用稳定的结构规范化中间层，不持久化其中间结果。
    v1 = build_scene_spec(inp)
    source_openings = {opening.id: opening for opening in inp.spatial_model.openings}
    openings: list[CanonicalOpeningV2] = []
    for opening in v1.structure.openings:
        source = source_openings[opening.id]
        vertical = opening.vertical_range
        vertical_source = ValueSource(vertical.sill_mm.source)
        openings.append(
            CanonicalOpeningV2(
                id=opening.id,
                kind=opening.kind,
                subtype=source.subtype or source.kind,
                raw_type=source.raw_type,
                host_wall_ids=list(opening.host_ids),
                segment_xy=list(opening.points),
                bottom_z_m=float(vertical.sill_mm.value) / 1000,
                top_z_m=float(vertical.head_mm.value) / 1000,
                vertical_source=vertical_source,
                vertical_confidence=min(
                    float(vertical.sill_mm.confidence),
                    float(vertical.head_mm.confidence),
                ),
                vertical_rule_version=str(vertical.sill_mm.rule_version),
                source_snapshot_hash=inp.structure_hash,
                parser_version=input_contract.structure_parser_version,
            )
        )

    structure = StructureLayerV2(
        coordinate_system=v1.structure.coordinate_system,
        rooms=v1.structure.rooms,
        walls=v1.structure.walls,
        openings=openings,
        structural_elements=v1.structure.structural_elements,
        ceiling_height_mm=v1.structure.ceiling_height_mm,
        wall_height_mm=v1.structure.wall_height_mm,
    )
    width, height = input_contract.size_contract.provider_input
    target_room = next(
        room for room in inp.spatial_model.rooms if room.id == inp.target_room_id
    )
    camera_xy = viewport.camera_xy
    render_camera = control_camera_for_room(
        target_room,
        width,
        height,
        camera_xy=camera_xy,
        eye_height_m=viewport.eye_mm.y / 1000,
        target_height_m=viewport.target_mm.y / 1000,
        fov_horizontal_deg=viewport.fov_horizontal_deg,
    )
    openings_in_view = visible_openings(
        inp.spatial_model,
        target_room,
        width,
        height,
        camera_xy=camera_xy,
        camera=render_camera,
    )
    furniture_spots = furniture_screen_spots(
        target_room,
        inp.furniture_layout.items,
        width,
        height,
        camera_xy=camera_xy,
        camera_eye_height_m=viewport.eye_mm.y / 1000,
        camera_target_height_m=viewport.target_mm.y / 1000,
        camera_fov_horizontal_deg=viewport.fov_horizontal_deg,
    )
    # M4-4/D3 + M4-5/P1-6：冻结时一次 top-K 落定显式投递计划（appearance_delivery_plan），
    # prompt 图号与运行时实发都从同一份 plan 派生——禁止运行时重排序/跳图导致图序错位。
    # M4-5 在线闸：v5 不声明 appearance_ref / 真几何，prompt 与 footprint 运行时一致。
    from app.domains.rendering.control_bundle import (
        appearance_primary_map_id,
        appearance_ref_top_k,
        appearance_sheet_map_id,
        uses_ai_control_renderer,
        uses_geometry_control_maps,
    )

    online = uses_ai_control_renderer(input_contract.control_renderer_version)
    appearance_delivery_plan: list[AppearanceDeliveryItemV1] = []
    appearance_primary_names: list[str] = []
    appearance_sheet_count = 0
    real_geometry_names: list[str] = []
    footprint_names: list[str] = [item.name for item in inp.furniture_layout.items]
    if online:
        appearance_slots = [
            item
            for item in inp.furniture_layout.items
            if any(
                a.purpose == "appearance_ref"
                for a in (
                    inp.slot_bindings.get(item.slot_id).artifacts
                    if inp.slot_bindings.get(item.slot_id) is not None
                    else ()
                )
            )
        ]
        appearance_slots.sort(
            key=lambda it: (-(float(it.width_mm) * float(it.depth_mm)), it.slot_id)
        )
        top_k = appearance_ref_top_k(input_contract.control_renderer_version)
        primary_items = appearance_slots[:top_k]
        sheet_items = appearance_slots[top_k:]
        appearance_delivery_plan = [
            AppearanceDeliveryItemV1(
                map_id=appearance_primary_map_id(it.slot_id),
                delivery_kind="primary",
                slot_ids=[it.slot_id],
                furniture_names=[it.name],
            )
            for it in primary_items
        ]
        if sheet_items:
            sheet_slot_ids = sorted(it.slot_id for it in sheet_items)
            name_by_slot = {it.slot_id: it.name for it in sheet_items}
            appearance_delivery_plan.append(
                AppearanceDeliveryItemV1(
                    map_id=appearance_sheet_map_id(sheet_slot_ids),
                    delivery_kind="contact_sheet",
                    slot_ids=sheet_slot_ids,
                    furniture_names=[name_by_slot[s] for s in sheet_slot_ids],
                )
            )
        appearance_primary_names = [
            name
            for it in appearance_delivery_plan
            if it.delivery_kind == "primary"
            for name in it.furniture_names
        ]
        appearance_sheet_count = sum(
            len(it.slot_ids)
            for it in appearance_delivery_plan
            if it.delivery_kind == "contact_sheet"
        )
        real_geometry_names = []
        footprint_names = []
        for item in inp.furniture_layout.items:
            resolution = inp.slot_bindings.get(item.slot_id)
            has_real_geometry = bool(
                resolution is not None
                and resolution.resolved
                and any(
                    artifact.purpose == "ai_control"
                    for artifact in resolution.artifacts
                )
            )
            if has_real_geometry:
                real_geometry_names.append(item.name)
            else:
                footprint_names.append(item.name)

    frozen_prompt = RenderPromptBuilder().build(
        model=inp.spatial_model,
        room_type=room_type,
        style_name=style_name,
        style_prompt_config=inp.style_prompt_config,
        style_kit_config=inp.style_kit_config,
        has_control_image=True,
        room_id=target_room.id,
        furniture_plan_text=layout_to_prompt_text(
            inp.furniture_layout,
            room_type,
        ),
        visible_openings=openings_in_view,
        furniture_spots=furniture_spots,
        furniture_names=[item.name for item in inp.furniture_layout.items],
        furniture_items=inp.furniture_layout.items,
        has_style_reference=style_reference is not None,
        semantic_palette_version=input_contract.semantic_palette_version,
        appearance_primary_names=appearance_primary_names,
        appearance_sheet_count=appearance_sheet_count,
        include_geometry_maps=uses_geometry_control_maps(
            input_contract.control_renderer_version
        ),
        real_geometry_names=real_geometry_names,
        footprint_names=footprint_names,
    )
    furniture_artifacts: dict[str, list[ArtifactRefSnapshotV1]] = {}
    for slot_id, resolution in inp.slot_bindings.items():
        artifacts = resolution.artifacts
        if not resolution.resolved:
            artifacts = tuple(
                artifact for artifact in artifacts if artifact.purpose != "ai_control"
            )
        if not artifacts:
            continue
        furniture_artifacts[slot_id] = [
            ArtifactRefSnapshotV1(
                asset_id=resolution.asset_id,
                design_asset_version_id=resolution.design_asset_version_id,
                purpose=artifact.purpose,
                content_hash=artifact.content_hash,
                object_path=artifact.object_path,
                mime_type=artifact.mime_type,
                byte_size=artifact.byte_size,
                derivation_job_id=artifact.derivation_job_id,
                derivation_profile_hash=artifact.derivation_profile_hash,
            )
            for artifact in sorted(
                artifacts,
                key=lambda a: (a.purpose, a.object_path),
            )
        ]
    design = DesignLayerV2(
        **v1.design.model_dump(mode="python"),
        style_name=style_name,
        frozen_prompt=frozen_prompt.prompt,
        frozen_negative_prompt=frozen_prompt.negative_prompt,
        style_reference=style_reference,
        furniture_artifacts=furniture_artifacts,
        appearance_delivery_plan=appearance_delivery_plan,
    )
    v1_metadata = v1.metadata.model_dump(
        mode="python",
        exclude={
            "schema_version",
            "canonical_rules_version",
            "content_hash",
            "rule_versions",
        },
    )
    metadata = SceneSpecMetadataV2(
        **v1_metadata,
        input_contract=input_contract,
        rule_versions=dict(REQUIRED_RULE_VERSIONS_V2),
    )
    presentation = PresentationLayerV2(
        **v1.presentation.model_dump(mode="python"),
        viewport_contract=viewport,
    )
    spec = SceneSpecV2(
        metadata=metadata,
        structure=structure,
        design=design,
        presentation=presentation,
        assumptions=v1.assumptions,
    )
    validate_scene_spec(spec)
    try:
        hashed = with_content_hash(spec)
    except CanonicalError as exc:
        raise SceneSpecValidationError("canonical_failed", str(exc)) from exc
    validate_scene_spec(hashed)
    return hashed


__all__ = ["build_scene_spec_v2"]
