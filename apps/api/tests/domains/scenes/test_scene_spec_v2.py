from dataclasses import replace

from app.domains.rendering.control_bundle import (
    CONTROL_RENDERER_VERSION_V6,
    CONTROL_RENDERER_VERSION_V7,
)
from app.domains.rendering.glb_rasterizer import GEOMETRY_CONTROL_RECIPE_VERSION
from app.domains.rendering.prompt import (
    planned_control_figures_from_spec,
    planned_model_input_map_ids_from_spec,
)
from app.domains.rendering.prompt_preview import build_frozen_scene_prompt_preview
from app.domains.scenes.builder import SceneSpecBuildInput
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from app.domains.scenes.schemas import ValueSource
from app.domains.scenes.schemas_v2 import FrozenInputContractV2, SceneSpecV2
from app.domains.styles.style_kit import (
    default_style_kit_for_code,
    style_kit_content_hash,
)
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
    assert spec.metadata.schema_version == 4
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


def test_v2_compiles_frozen_style_kit_into_prompt(
    rect_input: SceneSpecBuildInput,
) -> None:
    base = current_v2_input(rect_input)
    style_kit = default_style_kit_for_code("modern_minimal")
    inp = replace(
        base,
        style_kit_config=style_kit.model_dump(mode="python"),
        style_kit_revision=1,
        style_kit_content_hash=style_kit_content_hash(style_kit),
    )

    spec = build_scene_spec_v2(
        inp,
        input_contract=_contract(inp),
        style_name="现代简约",
        room_type="客厅",
    )

    assert spec.design.style_kit == style_kit.model_dump(mode="python")
    assert "地面偏好为微水泥、浅色" in spec.design.frozen_prompt
    assert "天花偏好为白色、简洁" in spec.design.frozen_prompt
    assert "色温约5000K" in spec.design.frozen_prompt


def test_frozen_scene_prompt_preview_reuses_complete_scene_context(
    rect_input: SceneSpecBuildInput,
) -> None:
    base = current_v2_input(rect_input)
    style_kit = default_style_kit_for_code("modern_minimal")
    inp = replace(
        base,
        style_kit_config=style_kit.model_dump(mode="python"),
        style_kit_revision=1,
        style_kit_content_hash=style_kit_content_hash(style_kit),
    )
    spec = build_scene_spec_v2(
        inp,
        input_contract=_contract(inp),
        style_name="现代简约",
        room_type="客厅",
    )

    preview = build_frozen_scene_prompt_preview(
        spec,
        style_name="现代简约",
        style_prompt_config=spec.design.style_prompt_config,
        style_kit_config=spec.design.style_kit,
    )

    assert preview.prompt == spec.design.frozen_prompt
    assert preview.negative_prompt == spec.design.frozen_negative_prompt
    assert "机位与构图硬约束" in preview.prompt


def test_frozen_scene_prompt_preview_changes_only_candidate_style_content(
    rect_input: SceneSpecBuildInput,
) -> None:
    inp = current_v2_input(rect_input)
    spec = build_scene_spec_v2(
        inp,
        input_contract=_contract(inp),
        style_name="现代简约",
        room_type="客厅",
    )

    preview = build_frozen_scene_prompt_preview(
        spec,
        style_name="暖色方案",
        style_prompt_config={"style_keywords": ["柔和奶油色"]},
        style_kit_config=None,
    )

    assert "风格：暖色方案，关键词：柔和奶油色" in preview.prompt
    assert "机位与构图硬约束" in preview.prompt
    assert spec.design.furniture_instances[0].name in preview.prompt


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


def test_v2_freezes_explicit_appearance_delivery_plan(
    rect_input: SceneSpecBuildInput,
) -> None:
    """M4-5/P1-6：冻结时一次 top-K 落定显式 plan，写入 spec，prompt 图号同源。"""
    from app.domains.rendering.control_bundle import appearance_primary_map_id
    from app.domains.scenes.builder import SlotArtifactRef, SlotAssetResolution

    rect_input = current_v2_input(rect_input)
    contract = _contract(rect_input).model_copy(
        update={"control_renderer_version": CONTROL_RENDERER_VERSION_V6}
    )

    def _appearance_ref(slot_id: str) -> SlotArtifactRef:
        return SlotArtifactRef(
            purpose="appearance_ref",
            content_hash="b" * 64,
            object_path=f"assets/{slot_id}.webp",
            mime_type="image/webp",
            byte_size=100,
        )

    slot_bindings = {
        item.slot_id: SlotAssetResolution(
            asset_id=f"asset-{item.slot_id}",
            design_asset_version_id=f"version-{item.slot_id}",
            resolved=True,
            artifacts=(_appearance_ref(item.slot_id),),
        )
        for item in rect_input.furniture_layout.items
    }
    inp = replace(rect_input, slot_bindings=slot_bindings)

    spec = build_scene_spec_v2(
        inp,
        input_contract=contract,
        style_name="现代简约",
        room_type="客厅",
    )

    plan = spec.design.appearance_delivery_plan
    # 两件家具都有 appearance_ref → 全部进 primary（< TOP_K）
    assert len(plan) == 2
    # 底面积大的沙发（2200×900）排前
    assert plan[0].furniture_names == ["沙发"]
    assert plan[0].delivery_kind == "primary"
    assert plan[0].map_id == appearance_primary_map_id(plan[0].slot_ids[0])
    assert plan[1].furniture_names == ["茶几"]
    # 每个 map_id 唯一且与 slot 对应
    assert plan[0].map_id != plan[1].map_id
    # prompt 图号与 plan 同源（点名顺序一致）
    assert "沙发" in spec.design.frozen_prompt
    assert spec.design.frozen_prompt.index("沙发") < spec.design.frozen_prompt.index("茶几")


def test_v2_empty_plan_when_no_appearance_ref(
    rect_input: SceneSpecBuildInput,
) -> None:
    """M4-5/P1-6：冻结时无 appearance_ref → plan 为空（合法），仍可渲染。"""
    rect_input = current_v2_input(rect_input)
    contract = _contract(rect_input)
    spec = build_scene_spec_v2(
        rect_input,
        input_contract=contract,
        style_name="现代简约",
        room_type="客厅",
    )
    assert spec.design.appearance_delivery_plan == []


def test_v5_freeze_omits_appearance_plan_despite_artifacts(
    rect_input: SceneSpecBuildInput,
) -> None:
    """M4-5 在线闸：v5 冻结即使有 appearance_ref 也不写入投递计划。"""
    from app.domains.scenes.builder import SlotArtifactRef, SlotAssetResolution

    rect_input = current_v2_input(rect_input)
    contract = _contract(rect_input)
    assert contract.control_renderer_version == "control-renderer-v5"
    slot_bindings = {
        item.slot_id: SlotAssetResolution(
            asset_id=f"asset-{item.slot_id}",
            design_asset_version_id=f"version-{item.slot_id}",
            resolved=True,
            artifacts=(
                SlotArtifactRef(
                    purpose="appearance_ref",
                    content_hash="b" * 64,
                    object_path=f"assets/{item.slot_id}.webp",
                    mime_type="image/webp",
                    byte_size=100,
                ),
            ),
        )
        for item in rect_input.furniture_layout.items
    }
    spec = build_scene_spec_v2(
        replace(rect_input, slot_bindings=slot_bindings),
        input_contract=contract,
        style_name="现代简约",
        room_type="客厅",
    )
    assert spec.design.appearance_delivery_plan == []


def test_frozen_input_contract_accepts_control_renderer_v7(
    rect_input: SceneSpecBuildInput,
) -> None:
    from app.domains.rendering.glb_rasterizer import GEOMETRY_CONTROL_RECIPE_VERSION

    contract = _contract(current_v2_input(rect_input)).model_copy(
        update={
            "control_renderer_version": CONTROL_RENDERER_VERSION_V7,
            "geometry_control_recipe_version": GEOMETRY_CONTROL_RECIPE_VERSION,
        }
    )
    assert contract.control_renderer_version == "control-renderer-v7"
    assert contract.geometry_control_recipe_version == GEOMETRY_CONTROL_RECIPE_VERSION


def test_appearance_delivery_top_k_follows_frozen_renderer_version(
    rect_input: SceneSpecBuildInput,
) -> None:
    """冻结时一次按版本取 K：v6=3 主推，v7=2 主推 + 余下进 sheet。"""
    from app.domains.rendering.furniture_layout import FurnitureItem
    from app.domains.scenes.builder import SlotArtifactRef, SlotAssetResolution

    rect_input = current_v2_input(rect_input)
    room = next(
        room
        for room in rect_input.spatial_model.rooms
        if room.id == rect_input.target_room_id
    )
    items = [
        FurnitureItem(
            slot_id=f"{room.id}:primary:{i}",
            name=f"家具{i}",
            role="primary",
            x_mm=1000.0 + 400 * i,
            y_mm=800.0,
            width_mm=2200 - 200 * i,
            depth_mm=900,
            height_mm=800,
            orientation_deg=90.0,
        )
        for i in range(3)
    ]
    layout = replace(rect_input.furniture_layout, items=items)

    def _appearance_ref(slot_id: str) -> SlotArtifactRef:
        return SlotArtifactRef(
            purpose="appearance_ref",
            content_hash="b" * 64,
            object_path=f"assets/{slot_id}.webp",
            mime_type="image/webp",
            byte_size=100,
        )

    slot_bindings = {
        item.slot_id: SlotAssetResolution(
            asset_id=f"asset-{item.slot_id}",
            design_asset_version_id=f"version-{item.slot_id}",
            resolved=True,
            artifacts=(_appearance_ref(item.slot_id),),
        )
        for item in items
    }
    inp = replace(rect_input, furniture_layout=layout, slot_bindings=slot_bindings)

    v6 = build_scene_spec_v2(
        inp,
        input_contract=_contract(inp).model_copy(
            update={"control_renderer_version": CONTROL_RENDERER_VERSION_V6}
        ),
        style_name="现代简约",
        room_type="客厅",
    )

    v6_plan = v6.design.appearance_delivery_plan
    assert [item.delivery_kind for item in v6_plan] == ["primary", "primary", "primary"]
    v6_map_ids = planned_model_input_map_ids_from_spec(v6)
    assert "depth" not in v6_map_ids
    assert "normal" not in v6_map_ids
    assert "silhouette" not in v6_map_ids
    assert [item.role for item in planned_control_figures_from_spec(v6)] == [
        "whitebox",
        "semantic",
        "appearance_ref",
        "appearance_ref",
        "appearance_ref",
    ]
    assert "深度控制图" not in v6.design.frozen_prompt

    v7 = build_scene_spec_v2(
        inp,
        input_contract=_contract(inp).model_copy(
            update={
                "control_renderer_version": CONTROL_RENDERER_VERSION_V7,
                "geometry_control_recipe_version": GEOMETRY_CONTROL_RECIPE_VERSION,
            }
        ),
        style_name="现代简约",
        room_type="客厅",
    )
    v7_plan = v7.design.appearance_delivery_plan
    primaries = [item for item in v7_plan if item.delivery_kind == "primary"]
    assert len(primaries) <= 2
    assert [item.delivery_kind for item in v7_plan] == [
        "primary",
        "primary",
        "contact_sheet",
    ]
    assert v7_plan[2].slot_ids == [items[2].slot_id]
    v7_map_ids = planned_model_input_map_ids_from_spec(v7)
    semantic_at = v7_map_ids.index("semantic")
    assert v7_map_ids[semantic_at + 1 : semantic_at + 4] == [
        "depth",
        "normal",
        "silhouette",
    ]
    assert [item.role for item in planned_control_figures_from_spec(v7)] == [
        "whitebox",
        "semantic",
        "depth",
        "normal",
        "silhouette",
        "appearance_ref",
        "appearance_ref",
        "appearance_ref",
    ]
    assert "深度控制图" in v7.design.frozen_prompt
    assert "法线控制图" in v7.design.frozen_prompt
    assert "轮廓控制图" in v7.design.frozen_prompt
