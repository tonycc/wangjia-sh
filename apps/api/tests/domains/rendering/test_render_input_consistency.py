"""渲染输入一致性：MaterializedRenderInput 同源、冻结约束、Prompt 图序。"""

from __future__ import annotations

import pytest

from app.domains.rendering.control_bundle import (
    build_control_bundle,
    bundle_for_delivery,
)
from app.domains.rendering.materialized_input import (
    CONTROL_MAPS_SENT_SCHEMA_V3,
    CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY,
    MaterializedRenderInput,
)
from app.domains.rendering.pipeline import _inherited_generation_quality_context
from app.domains.rendering.prompt import (
    RenderPromptBuilder,
    control_figures_from_maps,
    planned_control_figures,
    planned_model_input_map_ids_from_spec,
)
from app.domains.scenes.builder import SlotArtifactRef, SlotAssetResolution
from tests.domains.rendering.test_appearance_ref import (
    _CAM,
    _bundle_model,
    _ref,
    _size_contract,
)


def test_unresolved_cannot_carry_ai_control() -> None:
    ai_control = SlotArtifactRef(
        purpose="ai_control",
        content_hash="a" * 64,
        object_path="assets/ai_control.glb",
        mime_type="model/gltf-binary",
        byte_size=10,
    )
    with pytest.raises(ValueError, match="ai_control"):
        SlotAssetResolution(
            asset_id="asset-1",
            design_asset_version_id="version-1",
            resolved=False,
            artifacts=(ai_control,),
        )


def test_contact_sheet_provenance_keeps_plural_source_fields() -> None:
    bundle = build_control_bundle(
        _bundle_model(),
        "living_room",
        _size_contract(),
        room_id="A",
        appearance_primary=(_ref("s1", "沙发", 1),),
        appearance_sheet_refs=(
            _ref("x1", "次要1", (9, 9, 9)),
            _ref("x2", "次要2", (8, 8, 8)),
        ),
        **_CAM,
    )
    delivery = bundle_for_delivery(bundle)
    materialized = MaterializedRenderInput.from_sent_assets(
        delivery.control_maps,
        object_path_by_map_id={
            asset.map_id: f"maps/{asset.map_id}.png" for asset in delivery.control_maps
        },
    )
    payload = materialized.to_provenance()
    assert payload["control_maps_sent_schema_version"] == CONTROL_MAPS_SENT_SCHEMA_V3
    sheet = next(
        entry
        for entry in payload["control_maps_sent"]
        if (entry.get("source") or {}).get("delivery_kind") == "contact_sheet"
    )
    source = sheet["source"]
    assert source["slot_ids"] == ["x1", "x2"]
    assert len(source["source_content_hashes"]) == 2
    assert all(len(item) == 64 for item in source["source_content_hashes"])


def test_prompt_figure_roles_match_materialized_model_input() -> None:
    import hashlib

    from app.domains.rendering.control_bundle import StyleReferenceInput
    from tests.domains.rendering.test_appearance_ref import _webp_bytes

    style_data = _webp_bytes((1, 2, 3))
    style = StyleReferenceInput(
        png_bytes=style_data,
        content_hash=hashlib.sha256(style_data).hexdigest(),
        width=64,
        height=64,
        object_path="assets/style.webp",
    )
    bundle = build_control_bundle(
        _bundle_model(),
        "living_room",
        _size_contract(),
        room_id="A",
        style_reference=style,
        appearance_primary=(_ref("s1", "沙发", 1), _ref("s2", "茶几", 2)),
        appearance_sheet_refs=(_ref("x1", "次要1", (9, 9, 9)),),
        **_CAM,
    )
    delivery = bundle_for_delivery(bundle)
    materialized = MaterializedRenderInput.from_sent_assets(
        delivery.control_maps,
        object_path_by_map_id={
            asset.map_id: f"maps/{asset.map_id}.png" for asset in delivery.control_maps
        },
    )
    planned = planned_control_figures(
        has_style_reference=True,
        appearance_primary_names=["沙发", "茶几"],
        appearance_sheet_count=1,
    )
    actual = control_figures_from_maps(materialized.model_input_maps)
    assert [item.role for item in planned] == [item.role for item in actual]
    spec = type(
        "Spec",
        (),
        {
            "design": type(
                "Design",
                (),
                {
                    "style_reference": object(),
                    "appearance_delivery_plan": [
                        type(
                            "Item",
                            (),
                            {
                                "map_id": asset.map_id,
                                "delivery_kind": dict(asset.parameters).get(
                                    "delivery_kind"
                                ),
                            },
                        )()
                        for asset in delivery.control_maps
                        if asset.role == "appearance_ref"
                    ],
                },
            )()
        },
    )()
    planned_ids = planned_model_input_map_ids_from_spec(spec)
    actual_ids = [item.map_id for item in materialized.model_input_maps]
    assert planned_ids == actual_ids
    swapped = list(actual_ids)
    appearance_indexes = [
        index
        for index, map_id in enumerate(swapped)
        if map_id.startswith("appearance_ref:primary:")
    ]
    assert len(appearance_indexes) >= 2
    swapped[appearance_indexes[0]], swapped[appearance_indexes[1]] = (
        swapped[appearance_indexes[1]],
        swapped[appearance_indexes[0]],
    )
    assert swapped != planned_ids
    prompt = RenderPromptBuilder().build(
        model=None,
        room_type="living_room",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        has_style_reference=True,
        appearance_primary_names=["沙发", "茶几"],
        appearance_sheet_count=1,
    )
    assert f"共{len(planned)}张图" in prompt.prompt
    for figure in planned:
        assert f"图{figure.index}是{figure.caption}" in prompt.prompt
    assert "输入包含两张" not in prompt.prompt
    assert "输入包含三张" not in prompt.prompt


def test_inherited_generation_quality_keeps_schema_version() -> None:
    """repair B 必须连同 control_maps_sent_schema_version 一起继承。"""

    class _Source:
        render_input_hash = "ab" * 32
        provenance_manifest_json = {
            "generation_attempt_id": "att-1",
            CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY: CONTROL_MAPS_SENT_SCHEMA_V3,
            "control_maps_sent": [
                {
                    "order": 0,
                    "map_id": "whitebox",
                    "role": "whitebox",
                    "delivery": "model_input",
                    "content_hash": "cd" * 32,
                    "object_path": "maps/whitebox.png",
                }
            ],
        }

    context = _inherited_generation_quality_context(
        _Source(),  # type: ignore[arg-type]
        renderer_config_hash="ef" * 32,
    )
    assert context[CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY] == CONTROL_MAPS_SENT_SCHEMA_V3
    assert context["control_maps_sent"] == _Source.provenance_manifest_json["control_maps_sent"]
    assert context["generation_attempt_id"] == "att-1"


def test_v3_provenance_requires_object_path() -> None:
    bundle = build_control_bundle(
        _bundle_model(),
        "living_room",
        _size_contract(),
        room_id="A",
        **_CAM,
    )
    delivery = bundle_for_delivery(bundle)
    materialized = MaterializedRenderInput.from_sent_assets(delivery.control_maps)
    with pytest.raises(ValueError, match="object_path"):
        materialized.to_provenance()


def test_v3_provenance_round_trip_has_required_fields() -> None:
    from app.domains.rendering.materialized_input import V3_REQUIRED_FIELDS

    bundle = build_control_bundle(
        _bundle_model(),
        "living_room",
        _size_contract(),
        room_id="A",
        **_CAM,
    )
    delivery = bundle_for_delivery(bundle)
    paths = {asset.map_id: f"maps/{asset.map_id}.png" for asset in delivery.control_maps}
    payload = MaterializedRenderInput.from_sent_assets(
        delivery.control_maps, object_path_by_map_id=paths
    ).to_provenance()
    assert payload["control_maps_sent_schema_version"] == CONTROL_MAPS_SENT_SCHEMA_V3
    for entry in payload["control_maps_sent"]:
        assert set(V3_REQUIRED_FIELDS) <= set(entry)
        assert isinstance(entry["order"], int)
        for field in ("map_id", "role", "delivery", "content_hash", "object_path"):
            assert isinstance(entry[field], str) and entry[field]
