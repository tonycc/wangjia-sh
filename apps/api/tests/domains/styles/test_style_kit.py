"""StyleKitConfigV1 契约、canonical/hash 与默认 manifest。"""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from app.domains.styles.style_kit import (
    DEFAULT_STYLE_KIT_MANIFESTS,
    STYLE_KIT_SCHEMA_VERSION,
    StyleKitConfigV1,
    StyleKitError,
    canonical_style_kit_json,
    default_style_kit_for_code,
    parse_style_kit_config,
    style_kit_content_hash,
    validate_style_kit_integrity,
    with_prompt_compat,
)


def _valid_kit_dict() -> dict:
    return default_style_kit_for_code("modern_minimal").model_dump(mode="python")


def test_default_manifests_cover_three_codes() -> None:
    assert set(DEFAULT_STYLE_KIT_MANIFESTS) == {
        "modern_minimal",
        "warm_wood",
        "light_luxury",
    }
    for code, kit in DEFAULT_STYLE_KIT_MANIFESTS.items():
        assert kit.schema_version == STYLE_KIT_SCHEMA_VERSION
        assert kit.material_slots.floor.semantic_category
        assert "living_room" in kit.furniture_sets_by_room.model_dump()
        assert "bedroom" in kit.furniture_sets_by_room.model_dump()
        digest = style_kit_content_hash(kit)
        assert len(digest) == 64
        assert digest == digest.lower()
        assert int(digest, 16) >= 0
        # 逻辑 selector，无租户资产 ID
        blob = canonical_style_kit_json(kit)
        assert "design_asset" not in blob
        assert "pbr_material" not in blob
        assert code  # silence unused in loop clarity


def test_parse_rejects_unknown_fields() -> None:
    raw = _valid_kit_dict()
    raw["unexpected"] = True
    with pytest.raises(StyleKitError) as exc:
        parse_style_kit_config(raw)
    assert exc.value.code == "invalid_style_kit_config"


def test_parse_rejects_non_finite_lighting() -> None:
    raw = _valid_kit_dict()
    raw["lighting_rig"]["intensity"] = math.nan
    with pytest.raises(StyleKitError):
        parse_style_kit_config(raw)

    raw = _valid_kit_dict()
    raw["lighting_rig"]["color_temperature_k"] = math.inf
    with pytest.raises(StyleKitError):
        parse_style_kit_config(raw)


def test_parse_rejects_boolean_lighting_numbers() -> None:
    raw = _valid_kit_dict()
    raw["lighting_rig"]["intensity"] = True
    with pytest.raises(StyleKitError):
        parse_style_kit_config(raw)

    raw = _valid_kit_dict()
    raw["lighting_rig"]["color_temperature_k"] = False
    with pytest.raises(StyleKitError):
        parse_style_kit_config(raw)


def test_parse_rejects_structure_modifying_decoration() -> None:
    raw = _valid_kit_dict()
    raw["decoration_rules"][0]["modifies_structure"] = True
    with pytest.raises(StyleKitError):
        parse_style_kit_config(raw)


def test_canonical_and_hash_are_deterministic() -> None:
    a = default_style_kit_for_code("warm_wood")
    b = parse_style_kit_config(a.model_dump(mode="python"))
    assert canonical_style_kit_json(a) == canonical_style_kit_json(b)
    assert style_kit_content_hash(a) == style_kit_content_hash(b)


def test_integrity_rejects_hash_drift() -> None:
    kit = default_style_kit_for_code("light_luxury")
    digest = style_kit_content_hash(kit)
    drifted = kit.model_copy(
        update={
            "lighting_rig": kit.lighting_rig.model_copy(update={"intensity": 0.5}),
        }
    )
    with pytest.raises(StyleKitError) as exc:
        validate_style_kit_integrity(
            config=drifted,
            content_hash=digest,
            revision=1,
        )
    assert exc.value.code == "style_kit_hash_mismatch"


def test_with_prompt_compat_embeds_prompt_snapshot() -> None:
    base = DEFAULT_STYLE_KIT_MANIFESTS["modern_minimal"]
    prompt = {"style_keywords": ["自定义"], "lighting": "测试"}
    kit = with_prompt_compat(base, prompt)
    assert kit.ai_enhancement is not None
    assert kit.ai_enhancement.enabled is False
    assert kit.ai_enhancement.prompt_compat == prompt
    assert StyleKitConfigV1.model_validate(kit.model_dump())


def test_with_prompt_compat_preserves_enabled_and_empty_dict() -> None:
    base = with_prompt_compat(
        DEFAULT_STYLE_KIT_MANIFESTS["modern_minimal"],
        {"style_keywords": ["a"]},
        enabled=True,
    )
    assert base.ai_enhancement is not None
    assert base.ai_enhancement.enabled is True

    synced = with_prompt_compat(base, {})
    assert synced.ai_enhancement is not None
    assert synced.ai_enhancement.enabled is True
    assert synced.ai_enhancement.prompt_compat == {}

    cleared = with_prompt_compat(synced, None)
    assert cleared.ai_enhancement is not None
    assert cleared.ai_enhancement.enabled is True
    assert cleared.ai_enhancement.prompt_compat is None


def test_material_slot_requires_known_fallback() -> None:
    raw = _valid_kit_dict()
    raw["material_slots"]["floor"]["fallback"] = "invented"
    with pytest.raises((StyleKitError, ValidationError)):
        parse_style_kit_config(raw)
