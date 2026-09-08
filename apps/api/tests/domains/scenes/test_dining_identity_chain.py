"""005 公开 DTO、冻结设计层、manifest 与 worker 同源读回。"""

import json
from dataclasses import asdict, replace

import pytest
from pydantic import ValidationError

from app.domains.floorplans.schemas import (
    FurnitureItemView,
    RoomLayoutView,
    SaveLayoutOverrideRequest,
)
from app.domains.rendering.pipeline import _layout_from_spec
from app.domains.rendering.schemas import PrepareSlotBinding
from app.domains.scene_compiler.binding_context import BindingResolverContextV2
from app.domains.scene_compiler.compiler import compile_preview_scene
from app.domains.scene_compiler.schemas import PreviewManifestV1
from app.domains.scenes.builder import build_scene_spec
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from app.domains.scenes.canonical import canonical_json, content_hash
from app.domains.scenes.schemas import FurnitureInstance
from app.domains.scenes.schemas_v2 import SceneSpecV2
from tests.domains.scenes.conftest import current_v2_contract, current_v2_input

FIELDS = ("group_id", "parent_slot_id", "seat_index", "dining_rule_version")


def identity(item):
    return tuple(getattr(item, key) for key in FIELDS)


@pytest.fixture
def dining_input(rect_input):
    table = replace(
        rect_input.furniture_layout.items[0], slot_id="table", name="餐桌",
        required_category="dining_table", group_id="group", parent_slot_id=None,
        seat_index=None, dining_rule_version="dining-group-v1",
    )
    chair = replace(
        table, slot_id="chair-3", name="餐椅", required_category="dining_chair",
        parent_slot_id="table", seat_index=3, x_mm=1000,
        width_mm=450, depth_mm=450, height_mm=800,
    )
    return current_v2_input(replace(
        rect_input, furniture_layout=replace(rect_input.furniture_layout, items=[table, chair]),
    ))


def build_v2(inp):
    return build_scene_spec_v2(
        inp, input_contract=current_v2_contract(inp), style_name="测试", room_type="客厅",
    )


def test_dining_fields_survive_freeze_manifest_and_worker(dining_input):
    spec = build_v2(dining_input)
    frozen = SceneSpecV2.model_validate_json(canonical_json(spec))
    assert content_hash(frozen) == spec.metadata.content_hash
    frozen = frozen.model_copy(update={"metadata": spec.metadata})
    restored = _layout_from_spec(frozen)
    expected = {item.slot_id: identity(item) for item in dining_input.furniture_layout.items}
    assert {item.slot_id: identity(item) for item in restored.items} == expected
    v1 = build_scene_spec(dining_input)
    assert {item.slot_id: identity(item) for item in v1.design.furniture_instances} == expected
    context = BindingResolverContextV2(
        tenant_id="test", style_template_id=None, style_kit_config=None,
        style_kit_revision=None, style_kit_content_hash=None, category_map={},
        name_hints=(), resolver_context_hash="test",
    )
    compiled = compile_preview_scene(frozen, ready_assets=[], context=context)
    manifest = PreviewManifestV1.model_validate_json(compiled.manifest_canonical_json)
    assert {
        node.semantic_id: identity(node) for node in manifest.nodes
        if node.kind == "furniture_proxy"
    } == expected
    payload = manifest.model_dump()
    payload["nodes"] = [node for node in payload["nodes"] if node["semantic_id"] != "table"]
    with pytest.raises(ValidationError, match="唯一根"):
        PreviewManifestV1.model_validate(payload)
    legacy_payload = manifest.model_dump()
    for node in legacy_payload["nodes"]:
        for key in FIELDS:
            node.pop(key)
    legacy_manifest = PreviewManifestV1.model_validate(legacy_payload)
    assert all(identity(node) == (None,) * 4 for node in legacy_manifest.nodes)


def test_legacy_snapshots_keep_hash_and_default_none(rect_input):
    spec = build_v2(current_v2_input(rect_input))
    payload = json.loads(canonical_json(spec))
    assert all(not set(FIELDS) & item.keys() for item in payload["design"]["furniture_instances"])
    restored_spec = SceneSpecV2.model_validate(payload)
    assert content_hash(restored_spec) == spec.metadata.content_hash
    assert all(identity(item) == (None,) * 4 for item in _layout_from_spec(restored_spec).items)
    for item in payload["design"]["furniture_instances"]:
        item.update(dict.fromkeys(FIELDS))
    assert content_hash(SceneSpecV2.model_validate(payload)) == spec.metadata.content_hash


@pytest.mark.parametrize("change", [
    {"group_id": None}, {"dining_rule_version": None}, {"group_id": " "},
    {"parent_slot_id": None}, {"seat_index": None}, {"seat_index": -1},
    {"seat_index": True}, {"seat_index": "3"}, {"required_category": "dining_table"},
    {"parent_slot_id": "chair-3"},
])
def test_partial_or_inconsistent_member_rejected(dining_input, change):
    instance = build_v2(dining_input).design.furniture_instances[1]
    payload = instance.model_dump() | change
    with pytest.raises(ValidationError):
        FurnitureInstance.model_validate(payload)
    with pytest.raises(ValidationError):
        FurnitureItemView.model_validate(payload)


@pytest.mark.parametrize("change", [
    {"parent_slot_id": "other-table"}, {"group_id": "other-group"},
    {"dining_rule_version": "other-version"}, {"zone_id": "other-zone"},
    {"spatial_context_hash": "other-context"},
])
def test_group_relations_rejected_in_snapshot_and_public_layout(dining_input, change):
    payload = build_v2(dining_input).model_dump()
    payload["design"]["furniture_instances"][1].update(change)
    with pytest.raises(ValidationError):
        SceneSpecV2.model_validate(payload)
    with pytest.raises(ValidationError):
        RoomLayoutView(
            room_id="room", room_label="餐厅", origin_world_x=0, origin_world_y=0,
            items=payload["design"]["furniture_instances"], actual_coverage=0, target_coverage=0,
        )


def test_duplicate_seat_and_complete_set_with_chair_rejected(dining_input):
    payload = build_v2(dining_input).model_dump()
    chair = payload["design"]["furniture_instances"][1]
    payload["design"]["furniture_instances"].append(chair | {"slot_id": "duplicate-seat"})
    with pytest.raises(ValidationError, match="座位索引重复"):
        SceneSpecV2.model_validate(payload)
    payload["design"]["furniture_instances"].pop()
    payload["design"]["furniture_instances"][0]["required_category"] = "dining_set"
    with pytest.raises(ValidationError, match="完整套组"):
        SceneSpecV2.model_validate(payload)


@pytest.mark.parametrize("change", [
    {"seat_index": 0}, {"parent_slot_id": "other"},
    {"seat_index": 0, "parent_slot_id": "other"},
])
def test_root_has_no_parent_or_seat(dining_input, change):
    root = build_v2(dining_input).design.furniture_instances[0]
    with pytest.raises(ValidationError):
        FurnitureInstance.model_validate(root.model_dump() | change)


@pytest.mark.parametrize("field,value", [
    ("group_id", "new-group"), ("dining_rule_version", "dining-group-v2"),
    ("seat_index", 7),
])
def test_group_identity_participates_in_frozen_hash(dining_input, field, value):
    spec = build_v2(dining_input)
    payload = spec.model_dump()
    for item in payload["design"]["furniture_instances"]:
        if field != "seat_index" or item["parent_slot_id"] is not None:
            item[field] = value
    assert content_hash(SceneSpecV2.model_validate(payload)) != spec.metadata.content_hash


def test_public_dto_preserves_identity(dining_input):
    for item in dining_input.furniture_layout.items:
        assert identity(FurnitureItemView.model_validate(asdict(item))) == identity(item)


def test_override_expectations_and_legacy_prepare_defaults():
    legacy = SaveLayoutOverrideRequest()
    assert legacy.expected_ruleset_version is None
    assert legacy.expected_structure_hash is None
    current = SaveLayoutOverrideRequest(expected_ruleset_version=10, expected_structure_hash="hash")
    assert current.expected_ruleset_version == 10
    assert current.expected_structure_hash == "hash"
    assert identity(PrepareSlotBinding(slot_id="old", room_id="room", status="resolved")) == (
        None, None, None, None,
    )
