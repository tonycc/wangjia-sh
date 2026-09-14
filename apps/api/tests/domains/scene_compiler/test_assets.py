"""家具名称匹配：长词优先，避免「床」命中「床头柜」。"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.domains.scene_compiler.assets import (
    NAME_HINTS_V1,
    SEMANTIC_CATEGORY_ALIASES_V1,
    ReadyDesignAsset,
    ReadyLod,
    resolve_furniture_bindings,
    resolve_slot_binding,
)
from app.domains.scene_compiler.binding_context import (
    BindingResolverContextV2,
    compute_resolver_context_hash,
)
from app.domains.scenes.schemas import FurnitureResolutionStatus


def _no_style_context() -> BindingResolverContextV2:
    # 纯无风格单元口径：以静态跨类别回退映射/名称为基底（无租户自定义时等同 loader 输出）
    ctx_hash = compute_resolver_context_hash(
        tenant_id="t",
        style_template_id=None,
        style_kit_revision=None,
        style_kit_content_hash=None,
        category_map=SEMANTIC_CATEGORY_ALIASES_V1,
        name_hints=NAME_HINTS_V1,
    )
    return BindingResolverContextV2(
        tenant_id="t",
        style_template_id=None,
        style_kit_config=None,
        style_kit_revision=None,
        style_kit_content_hash=None,
        category_map=SEMANTIC_CATEGORY_ALIASES_V1,
        name_hints=NAME_HINTS_V1,
        resolver_context_hash=ctx_hash,
    )


def _lod() -> ReadyLod:
    return ReadyLod(
        id="lod-1",
        purpose="preview_lod1",
        uri="storage://asset.glb",
        content_hash="hash",
        content_version="1",
        format="glb",
    )


def _asset(
    asset_id: str,
    code: str,
    category: str,
    width: float,
    depth: float,
    *,
    height: float = 500,
    default_orientation_deg: float = 0,
    applicable_room_type_codes: tuple[str, ...] = (),
) -> ReadyDesignAsset:
    lod = _lod()
    return ReadyDesignAsset(
        id=asset_id,
        code=code,
        content_version="1",
        semantic_category=category,
        width_mm=width,
        depth_mm=depth,
        height_mm=height,
        default_orientation_deg=default_orientation_deg,
        preview_lod=lod,
        render_lod=lod,
        applicable_room_type_codes=applicable_room_type_codes,
    )


def test_nightstand_does_not_bind_bed_asset() -> None:
    bed = _asset("asset-bed", "bed-a", "bed", 1800, 2000)
    nightstand = _asset("asset-ns", "ns-a", "nightstand", 500, 400)
    binding = resolve_slot_binding(
        slot_id="bedroom:storage:0",
        name="床头柜",
        role="storage",
        asset_id=None,
        width_mm=500,
        depth_mm=400,
        height_mm=500,
        room_type="卧室",
        ready_assets=[bed, nightstand],
        context=_no_style_context(),
    )
    assert binding.status == "resolved"
    assert binding.semantic_category == "nightstand"
    assert binding.design_asset_id == "asset-ns"


def test_nightstand_unresolved_when_only_bed_asset_exists() -> None:
    bed = _asset("asset-bed", "bed-a", "bed", 1800, 2000)
    binding = resolve_slot_binding(
        slot_id="bedroom:storage:0",
        name="床头柜",
        role="storage",
        asset_id=None,
        width_mm=500,
        depth_mm=400,
        height_mm=500,
        room_type="卧室",
        ready_assets=[bed],
        context=_no_style_context(),
    )
    assert binding.status == "unresolved"


def test_bed_still_matches_bed_asset() -> None:
    bed = _asset("asset-bed", "bed-a", "bed", 1800, 2000)
    binding = resolve_slot_binding(
        slot_id="bedroom:primary:0",
        name="床",
        role="primary",
        asset_id=None,
        width_mm=1800,
        depth_mm=2000,
        height_mm=500,
        room_type="卧室",
        ready_assets=[bed],
        context=_no_style_context(),
    )
    assert binding.status == "resolved"
    assert binding.semantic_category == "bed"


def test_required_category_does_not_use_cross_category_fallback() -> None:
    coffee_table = _asset("asset-coffee", "coffee-a", "coffee_table", 1200, 600)
    generic_table = _asset("asset-table", "table-a", "table", 1200, 600)
    binding = resolve_slot_binding(
        slot_id="living:central:0",
        name="茶几",
        role="central",
        asset_id=None,
        required_category="coffee_table",
        width_mm=1200,
        depth_mm=600,
        height_mm=450,
        room_type="living",
        ready_assets=[generic_table, coffee_table],
        context=_no_style_context(),
    )
    assert binding.status == "resolved"
    assert binding.design_asset_id == coffee_table.id
    assert binding.required_category == "coffee_table"


def test_explicit_asset_id_is_rejected_when_category_is_incompatible() -> None:
    generic_table = _asset("asset-table", "table-a", "table", 1200, 600)
    binding = resolve_slot_binding(
        slot_id="living:central:0",
        name="茶几",
        role="central",
        asset_id=generic_table.id,
        required_category="coffee_table",
        width_mm=1200,
        depth_mm=600,
        height_mm=450,
        room_type="living",
        ready_assets=[generic_table],
        context=_no_style_context(),
    )
    assert binding.status == "unresolved"
    assert binding.reason_code == "asset_category_mismatch"


def test_room_applicability_filters_candidates_and_keeps_generic_fallback() -> None:
    bedroom_only = _asset(
        "asset-bedroom",
        "sofa-bedroom",
        "sofa",
        2200,
        900,
        applicable_room_type_codes=("bedroom",),
    )
    generic = _asset("asset-generic", "sofa-generic", "sofa", 2200, 900)

    binding = resolve_slot_binding(
        slot_id="living:primary:0",
        name="沙发",
        role="primary",
        asset_id=None,
        required_category="sofa",
        width_mm=2200,
        depth_mm=900,
        height_mm=800,
        room_type="客厅",
        ready_assets=[bedroom_only, generic],
        context=_no_style_context(),
    )

    assert binding.status == "resolved"
    assert binding.design_asset_id == generic.id


def test_explicit_asset_id_rejects_room_mismatch() -> None:
    bedroom_only = _asset(
        "asset-bedroom",
        "sofa-bedroom",
        "sofa",
        2200,
        900,
        applicable_room_type_codes=("bedroom",),
    )

    binding = resolve_slot_binding(
        slot_id="living:primary:0",
        name="沙发",
        role="primary",
        asset_id=bedroom_only.id,
        required_category="sofa",
        width_mm=2200,
        depth_mm=900,
        height_mm=800,
        room_type="living_room",
        ready_assets=[bedroom_only],
        context=_no_style_context(),
    )

    assert binding.status == "unresolved"
    assert binding.reason_code == "asset_room_mismatch"


def test_selected_style_excludes_assets_bound_only_to_another_style() -> None:
    style_b = replace(
        _asset("asset-style-b", "sofa-style-b", "sofa", 2200, 900),
        style_template_ids=("style-b",),
    )
    generic = _asset("asset-generic", "sofa-generic", "sofa", 2200, 900)
    context = replace(_no_style_context(), style_template_id="style-a")

    binding = resolve_slot_binding(
        slot_id="living:primary:0",
        name="沙发",
        role="primary",
        asset_id=None,
        required_category="sofa",
        width_mm=2200,
        depth_mm=900,
        height_mm=800,
        room_type="living",
        ready_assets=[style_b, generic],
        context=context,
    )

    assert binding.status == "resolved"
    assert binding.design_asset_id == generic.id


def test_selected_style_without_exact_or_generic_candidate_is_unresolved() -> None:
    style_b = replace(
        _asset("asset-style-b", "sofa-style-b", "sofa", 2200, 900),
        style_template_ids=("style-b",),
    )
    context = replace(_no_style_context(), style_template_id="style-a")

    binding = resolve_slot_binding(
        slot_id="living:primary:0",
        name="沙发",
        role="primary",
        asset_id=None,
        required_category="sofa",
        width_mm=2200,
        depth_mm=900,
        height_mm=800,
        room_type="living",
        ready_assets=[style_b],
        context=context,
    )

    assert binding.status == "unresolved"
    assert binding.reason_code == "asset_no_candidate"


def test_explicit_asset_id_rejects_style_mismatch() -> None:
    style_b = replace(
        _asset("asset-style-b", "sofa-style-b", "sofa", 2200, 900),
        style_template_ids=("style-b",),
    )
    context = replace(_no_style_context(), style_template_id="style-a")

    binding = resolve_slot_binding(
        slot_id="living:primary:0",
        name="沙发",
        role="primary",
        asset_id=style_b.id,
        required_category="sofa",
        width_mm=2200,
        depth_mm=900,
        height_mm=800,
        room_type="living",
        ready_assets=[style_b],
        context=context,
    )

    assert binding.status == "unresolved"
    assert binding.reason_code == "asset_style_mismatch"


@pytest.mark.parametrize("required", ["dining_table", "dining_chair", "dining_set"])
@pytest.mark.parametrize(
    "candidate",
    [
        "dining", "dining_table", "dining_chair", "dining_set",
        "table", "chair", "coffee_table", "餐桌椅",
    ],
)
@pytest.mark.parametrize("explicit", [False, True])
def test_dining_typed_matching_requires_exact_member_category(required, candidate, explicit):
    asset = _asset("dining-candidate", "candidate", candidate, 1200, 600)
    context = replace(
        _no_style_context(),
        category_map={required: (required, candidate)},
    )
    binding = resolve_slot_binding(
        slot_id="dining:primary:0",
        name="餐桌",
        role="primary",
        asset_id=asset.id if explicit else None,
        required_category=required,
        width_mm=1200,
        depth_mm=600,
        height_mm=500,
        room_type="dining",
        ready_assets=[asset],
        context=context,
    )
    assert binding.status == ("resolved" if candidate == required else "unresolved")
    if explicit and candidate != required:
        assert binding.reason_code == "asset_category_mismatch"


def test_size_ranking_uses_oriented_uniform_model_proportions() -> None:
    """候选排序应选择旋转后比例匹配者，而不是原始尺寸看似接近者。"""

    raw_size_match_but_wrong_after_rotation = _asset(
        "asset-wrong",
        "sofa-a",
        "sofa",
        2200,
        900,
        height=800,
        default_orientation_deg=90,
    )
    double_size_but_correct_after_rotation = _asset(
        "asset-correct",
        "sofa-b",
        "sofa",
        1800,
        4400,
        height=1600,
        default_orientation_deg=90,
    )

    binding = resolve_slot_binding(
        slot_id="living:primary:0",
        name="沙发",
        role="primary",
        asset_id=None,
        width_mm=2200,
        depth_mm=900,
        height_mm=800,
        room_type="客厅",
        ready_assets=[
            raw_size_match_but_wrong_after_rotation,
            double_size_but_correct_after_rotation,
        ],
        context=_no_style_context(),
    )

    assert binding.status == "resolved"
    assert binding.design_asset_id == "asset-correct"


def test_preview_binding_uses_effective_scene_orientation() -> None:
    """manifest 须保留 SceneSpec 已计算的宽深轴校正，不能退回资产原始角度。"""

    bed = _asset(
        "asset-bed",
        "bed-a",
        "bed",
        3229.49,
        2530.52,
        height=1006.07,
        default_orientation_deg=0,
    )
    item = SimpleNamespace(
        slot_id="bedroom:primary:0",
        name="床",
        role="primary",
        asset_id=bed.id,
        resolution_status=FurnitureResolutionStatus.RESOLVED,
        width_mm=1881,
        depth_mm=2400,
        height_mm=748,
        default_orientation_deg=90,
    )
    spec = SimpleNamespace(
        structure=SimpleNamespace(
            rooms=[SimpleNamespace(is_target=True, room_type="bedroom", name="主卧")]
        ),
        design=SimpleNamespace(furniture_instances=[item]),
    )

    bindings, issues = resolve_furniture_bindings(
        spec,
        ready_assets=[bed],
        context=_no_style_context(),
    )

    assert issues == []
    assert len(bindings) == 1
    assert bindings[0].status == "resolved"
    assert bindings[0].design_asset_id == bed.id
    assert bed.default_orientation_deg == 0
    assert bindings[0].default_orientation_deg == 90


def test_preview_binding_keeps_asset_orientation_for_newly_resolved_item() -> None:
    """未冻结资产的 SceneSpec 后续命中候选时，应使用新资产原始朝向。"""

    sofa = _asset(
        "asset-sofa",
        "sofa-a",
        "sofa",
        2200,
        900,
        height=800,
        default_orientation_deg=90,
    )
    item = SimpleNamespace(
        slot_id="living:primary:0",
        name="沙发",
        role="primary",
        asset_id=None,
        resolution_status=FurnitureResolutionStatus.UNRESOLVED,
        width_mm=2200,
        depth_mm=900,
        height_mm=800,
        default_orientation_deg=0,
    )
    spec = SimpleNamespace(
        structure=SimpleNamespace(
            rooms=[SimpleNamespace(is_target=True, room_type="living_room", name="客厅")]
        ),
        design=SimpleNamespace(furniture_instances=[item]),
    )

    bindings, issues = resolve_furniture_bindings(
        spec,
        ready_assets=[sofa],
        context=_no_style_context(),
    )

    assert issues == []
    assert len(bindings) == 1
    assert bindings[0].status == "resolved"
    assert bindings[0].design_asset_id == sofa.id
    assert bindings[0].default_orientation_deg == 90


def test_usable_proportions_beat_style_match_without_rebinding_pinned_asset():
    bad = replace(_asset("bad", "a", "sofa", 2200, 2400, height=800),
                  style_template_ids=("style",))
    good = _asset("good", "b", "sofa", 2200, 900, height=800)
    context = replace(_no_style_context(), style_template_id="style")
    inputs = dict(slot_id="s", name="沙发", role="primary", width_mm=2200,
                  depth_mm=900, height_mm=800, room_type="客厅",
                  ready_assets=[bad, good], context=context)
    assert resolve_slot_binding(asset_id=None, **inputs).design_asset_id == "good"
    assert resolve_slot_binding(asset_id="bad", **inputs).design_asset_id == "bad"
