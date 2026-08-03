from dataclasses import replace

from app.domains.scenes.builder import SceneSpecBuildInput
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from app.domains.scenes.schemas import ValueSource
from app.domains.scenes.schemas_v2 import FrozenInputContractV2, SceneSpecV2
from tests.domains.scenes.conftest import current_v2_contract, current_v2_input


def _contract(inp: SceneSpecBuildInput) -> FrozenInputContractV2:
    return current_v2_contract(inp)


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
    inp = current_v2_input(replace(rect_input, spatial_model=model))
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
    rect_input = current_v2_input(rect_input)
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
