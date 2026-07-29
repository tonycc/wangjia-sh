import hashlib
import json
from dataclasses import replace

from app.domains.rendering.control_bundle import (
    CONTROL_BUNDLE_SCHEMA_VERSION,
    CONTROL_RENDERER_VERSION,
)
from app.domains.rendering.perspective import CAMERA_CONTRACT_VERSION
from app.domains.rendering.prompt import (
    RENDER_PROMPT_TEMPLATE_HASH,
    RENDER_PROMPT_TEMPLATE_VERSION,
)
from app.domains.rendering.semantic_map import SEMANTIC_PALETTE_VERSION
from app.domains.rendering.size_contract import build_size_contract
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from app.domains.scenes.schemas import ValueSource
from app.domains.scenes.schemas_v2 import FrozenInputContractV2, SceneSpecV2


def _contract(inp: SceneSpecBuildInput) -> FrozenInputContractV2:
    size = build_size_contract("1536x1024", long_edge=960)
    payload = size.to_dict()
    digest = hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    layout = inp.furniture_layout
    return FrozenInputContractV2(
        structure_parser_version="kujiale-opening-parser-v2",
        layout_schema_version=layout.schema_version,
        layout_catalog_version=layout.catalog_version,
        layout_ruleset_version=layout.ruleset_version,
        camera_contract_version=CAMERA_CONTRACT_VERSION,
        control_bundle_schema_version=CONTROL_BUNDLE_SCHEMA_VERSION,
        control_renderer_version=CONTROL_RENDERER_VERSION,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION,
        control_map_style="solid",
        furniture_control_style="filled_v3",
        render_mode="reference",
        prompt_template_version=RENDER_PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=RENDER_PROMPT_TEMPLATE_HASH,
        size_contract=payload,
        size_contract_hash=digest,
    )


def test_v2_freezes_canonical_opening_and_complete_input_recipe(
    rect_input: SceneSpecBuildInput,
) -> None:
    source_window = next(
        opening
        for opening in rect_input.spatial_model.openings
        if opening.kind == "window"
    )
    floor_window = replace(
        source_window,
        raw_type="FloorWindow",
        subtype="FloorWindow",
        sill_mm=0.0,
        head_mm=2300.0,
    )
    model = replace(
        rect_input.spatial_model,
        openings=[
            floor_window
            if opening.id == source_window.id
            else opening
            for opening in rect_input.spatial_model.openings
        ],
    )
    inp = replace(rect_input, spatial_model=model)
    contract = _contract(inp)

    spec = build_scene_spec_v2(
        inp,
        input_contract=contract,
        style_name="现代简约",
        room_type="客厅",
    )

    assert isinstance(spec, SceneSpecV2)
    assert spec.metadata.schema_version == 2
    assert spec.metadata.content_hash
    assert spec.metadata.input_contract == contract
    opening = next(
        item for item in spec.structure.openings if item.id == floor_window.id
    )
    assert opening.kind == "window"
    assert opening.subtype == "FloorWindow"
    assert opening.raw_type == "FloorWindow"
    assert opening.host_wall_ids == floor_window.host_ids
    assert [point.model_dump() for point in opening.segment_xy] == [
        {"x": point.x, "y": point.y} for point in floor_window.points
    ]
    assert (opening.bottom_z_m, opening.top_z_m) == (0.0, 2.3)
    assert opening.vertical_source == ValueSource.SOURCE_SNAPSHOT
    assert opening.source_snapshot_hash == inp.structure_hash
    assert opening.parser_version == contract.structure_parser_version
    assert spec.design.style_name == "现代简约"
    assert spec.design.frozen_prompt
    assert spec.design.frozen_negative_prompt


def test_v2_recipe_version_changes_content_hash(
    rect_input: SceneSpecBuildInput,
) -> None:
    contract = _contract(rect_input)
    first = build_scene_spec_v2(
        rect_input,
        input_contract=contract,
        style_name="现代简约",
        room_type="客厅",
    )
    changed = build_scene_spec_v2(
        rect_input,
        input_contract=contract.model_copy(
            update={"prompt_template_hash": "f" * 64}
        ),
        style_name="现代简约",
        room_type="客厅",
    )

    assert first.metadata.content_hash != changed.metadata.content_hash


def test_v1_builder_remains_schema_v1(
    rect_input: SceneSpecBuildInput,
) -> None:
    spec = build_scene_spec(rect_input)

    assert spec.metadata.schema_version == 1
    assert not hasattr(spec.metadata, "input_contract")
