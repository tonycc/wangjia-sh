"""免费 3D 预览的 SceneSpec 输入契约（COMPILER 预览路径专用）。

与渲染链 config_freeze 的 input_contract 共用同一组确定性版本常量，但不读取
AI 模型/质量/恢复等渲染专属配置——预览只做确定性几何编译，不触发 AI、不扣额度。
契约对象整体参与 SceneSpec content hash，保证预览 spec 幂等可复用。
"""

from __future__ import annotations

from app.domains.floorplans.openings import KUJIALE_OPENING_PARSER_VERSION
from app.domains.rendering.config_freeze import (
    CONTROL_MAP_STYLE_V1,
    FURNITURE_CONTROL_STYLE_VERSION,
)
from app.domains.rendering.control_bundle import (
    CONTROL_BUNDLE_SCHEMA_VERSION,
    STYLE_REFERENCE_RECIPE_VERSION,
    freeze_control_renderer_version,
    uses_geometry_control_maps,
)
from app.domains.rendering.furniture_layout import (
    CATALOG_VERSION as LAYOUT_CATALOG_VERSION,
)
from app.domains.rendering.furniture_layout import (
    RULESET_VERSION as LAYOUT_RULESET_VERSION,
)
from app.domains.rendering.furniture_layout import (
    SCHEMA_VERSION as LAYOUT_SCHEMA_VERSION,
)
from app.domains.rendering.glb_rasterizer import GEOMETRY_CONTROL_RECIPE_VERSION
from app.domains.rendering.perspective import CAMERA_CONTRACT_VERSION
from app.domains.rendering.prompt import (
    RENDER_PROMPT_TEMPLATE_HASH,
    RENDER_PROMPT_TEMPLATE_VERSION,
)
from app.domains.rendering.recovery_contracts import canonical_recovery_sha256
from app.domains.rendering.semantic_map import SEMANTIC_PALETTE_VERSION
from app.domains.rendering.viewport_contract import (
    CAMERA_VIEWPORT_CONTRACT_VERSION,
    render_size_contract,
)
from app.domains.scenes.schemas_v2 import FrozenInputContractV2, FrozenSizeContractV2


def build_preview_input_contract() -> FrozenInputContractV2:
    """构造免费预览路径的冻结输入契约（确定性、无 AI 渲染配置依赖）。"""
    size_payload = render_size_contract().to_dict()
    control_renderer_version = freeze_control_renderer_version()
    return FrozenInputContractV2(
        structure_parser_version=KUJIALE_OPENING_PARSER_VERSION,
        layout_schema_version=LAYOUT_SCHEMA_VERSION,
        layout_catalog_version=LAYOUT_CATALOG_VERSION,
        layout_ruleset_version=LAYOUT_RULESET_VERSION,
        camera_contract_version=CAMERA_CONTRACT_VERSION,
        viewport_contract_version=CAMERA_VIEWPORT_CONTRACT_VERSION,
        control_bundle_schema_version=CONTROL_BUNDLE_SCHEMA_VERSION,
        control_renderer_version=control_renderer_version,
        geometry_control_recipe_version=(
            GEOMETRY_CONTROL_RECIPE_VERSION
            if uses_geometry_control_maps(control_renderer_version)
            else None
        ),
        semantic_palette_version=SEMANTIC_PALETTE_VERSION,
        control_map_style=CONTROL_MAP_STYLE_V1,
        furniture_control_style=FURNITURE_CONTROL_STYLE_VERSION,
        render_mode="edit",
        prompt_template_version=RENDER_PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=RENDER_PROMPT_TEMPLATE_HASH,
        size_contract=FrozenSizeContractV2.model_validate(size_payload),
        size_contract_hash=canonical_recovery_sha256(size_payload),
        style_reference_mode="dual_fallback",
        style_reference_recipe_version=STYLE_REFERENCE_RECIPE_VERSION,
    )
