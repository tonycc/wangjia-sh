"""历史 V2 的读取、冻结身份与风格预览回归。"""

import pytest

from app.domains.rendering.prompt_preview import build_frozen_scene_prompt_preview
from app.domains.scenes.canonical import content_hash
from app.domains.scenes.validation import validate_scene_spec
from tests.helpers.frozen_scene import frozen_scene


@pytest.mark.parametrize("name", ["rect_room_v2", "l_room_v2"])
def test_frozen_v2_recipe_and_roundtrip(name):
    spec = frozen_scene(name)
    validate_scene_spec(spec)
    assert spec.metadata.schema_version == 4
    assert spec.design.frozen_prompt and spec.design.frozen_negative_prompt
    assert (
        content_hash(type(spec).model_validate_json(spec.model_dump_json()))
        == spec.metadata.content_hash
    )
    assert spec.metadata.input_contract.layout_ruleset_version == spec.design.layout_ruleset_version


def test_preview_changes_style_without_changing_frozen_input():
    spec = frozen_scene()
    before = spec.model_dump_json()
    preview = build_frozen_scene_prompt_preview(
        spec,
        style_name="暖色方案",
        style_prompt_config={"style_keywords": ["柔和奶油色"]},
        style_kit_config=None,
    )
    assert "风格：暖色方案，关键词：柔和奶油色" in preview.prompt
    assert "机位与构图硬约束" in preview.prompt
    assert spec.design.furniture_instances[0].name in preview.prompt
    assert spec.model_dump_json() == before


def test_recipe_version_participates_in_frozen_identity():
    spec = frozen_scene()
    before = content_hash(spec)
    spec.metadata.input_contract.prompt_template_hash = "f" * 64
    assert content_hash(spec) != before
