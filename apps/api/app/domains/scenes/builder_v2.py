"""从 V1 稳定结构层构建新任务专用 SceneSpec V2。"""

from __future__ import annotations

from app.domains.rendering.furniture_layout import layout_to_prompt_text
from app.domains.rendering.perspective import (
    furniture_screen_spots,
    visible_openings,
)
from app.domains.rendering.prompt import RenderPromptBuilder
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.canonical import CanonicalError, with_content_hash
from app.domains.scenes.schemas import ValueSource
from app.domains.scenes.schemas_v2 import (
    REQUIRED_RULE_VERSIONS_V2,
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
    """生成 V2；V1 builder 继续作为历史契约的唯一实现，不原地改写。"""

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
    camera_xy = (
        inp.viewport_contract.camera_xy
        if inp.viewport_contract is not None
        else inp.camera_xy
    )
    openings_in_view = visible_openings(
        inp.spatial_model,
        target_room,
        width,
        height,
        camera_xy=camera_xy,
    )
    furniture_control_active = input_contract.furniture_control_style != "none"
    furniture_spots = (
        furniture_screen_spots(
            target_room,
            inp.furniture_layout.items,
            width,
            height,
            camera_xy=camera_xy,
            camera_eye_height_m=(
                inp.viewport_contract.eye_mm.y / 1000
                if inp.viewport_contract is not None
                else None
            ),
            camera_target_height_m=(
                inp.viewport_contract.target_mm.y / 1000
                if inp.viewport_contract is not None
                else None
            ),
            camera_fov_horizontal_deg=(
                inp.viewport_contract.fov_horizontal_deg
                if inp.viewport_contract is not None
                else None
            ),
        )
        if furniture_control_active
        else None
    )
    frozen_prompt = RenderPromptBuilder().build(
        model=inp.spatial_model,
        room_type=room_type,
        style_name=style_name,
        style_prompt_config=inp.style_prompt_config,
        has_control_image=True,
        room_id=target_room.id,
        furniture_plan_text=layout_to_prompt_text(
            inp.furniture_layout,
            room_type,
        ),
        visible_openings=openings_in_view,
        render_mode=input_contract.render_mode,
        control_map_style=input_contract.control_map_style,
        furniture_wireframe=(
            input_contract.furniture_control_style == "wireframe"
        ),
        furniture_filled=(
            input_contract.furniture_control_style
            in {"filled", "filled_v2", "filled_v3"}
        ),
        furniture_footprint=(
            input_contract.furniture_control_style == "semantic_footprint_v1"
        ),
        furniture_directional=(
            input_contract.furniture_control_style == "filled_v3"
        ),
        furniture_spots=furniture_spots,
        furniture_names=[item.name for item in inp.furniture_layout.items],
        has_style_reference=style_reference is not None,
        semantic_palette_version=input_contract.semantic_palette_version,
    )
    design = DesignLayerV2(
        **v1.design.model_dump(mode="python"),
        style_name=style_name,
        frozen_prompt=frozen_prompt.prompt,
        frozen_negative_prompt=frozen_prompt.negative_prompt,
        style_reference=style_reference,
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
    if (
        input_contract.viewport_contract_version is not None
        and inp.viewport_contract is None
    ):
        raise SceneSpecValidationError(
            "missing_viewport_contract",
            "SceneSpec V2 requires frozen CameraViewportContractV2",
        )
    presentation = PresentationLayerV2(
        **v1.presentation.model_dump(mode="python"),
        viewport_contract=inp.viewport_contract,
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
