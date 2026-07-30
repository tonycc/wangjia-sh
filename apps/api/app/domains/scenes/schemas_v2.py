"""SceneSpec V2：真实开口与完整输入配方冻结契约。

V1 保持原文件和原字段不变；V2 只用于新建任务。历史快照由快照服务按
``schema_version`` 分派回原模型，避免解析器或默认值升级静默改写旧证据。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.rendering.viewport_contract import CameraViewportContractV2
from app.domains.scenes.schemas import (
    HASH_ALGORITHM,
    AssumedValue,
    CoordinateSystem,
    DesignLayer,
    OpeningVerticalRange,
    PlanPointMm,
    PresentationLayer,
    SceneAssumptions,
    SceneRoom,
    SceneSpecMetadata,
    SceneStructuralElement,
    SceneWall,
    ValueSource,
)

SCHEMA_VERSION_V2: Literal[2] = 2
CANONICAL_RULES_VERSION_V2 = "scene-canonical-v2"
BUILDER_RULE_VERSION_V2 = "scene-builder-v2"
REQUIRED_RULE_VERSIONS_V2: dict[str, str] = {
    "builder": BUILDER_RULE_VERSION_V2,
    "defaults": "scene-defaults-v1",
    "opening_heights": "scene-opening-heights-v1",
    "canonical": CANONICAL_RULES_VERSION_V2,
}


class FrozenSizeContractV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    logical_viewport: tuple[int, int]
    provider_input: tuple[int, int]
    requested_output: tuple[int, int]
    resize_policy_version: str


class FrozenInputContractV2(BaseModel):
    """会影响控制输入的版本和尺寸；整个对象参与 SceneSpec content hash。"""

    model_config = ConfigDict(extra="forbid")

    structure_parser_version: str
    layout_schema_version: int
    layout_catalog_version: int
    layout_ruleset_version: int
    camera_contract_version: str
    viewport_contract_version: str | None = None
    control_bundle_schema_version: str
    control_renderer_version: str
    semantic_palette_version: str
    control_map_style: str
    furniture_control_style: str
    render_mode: str
    prompt_template_version: str
    prompt_template_hash: str
    size_contract: FrozenSizeContractV2
    size_contract_hash: str
    style_reference_mode: Literal["dual_fallback", "required"] = "dual_fallback"
    style_reference_recipe_version: str | None = None


class CanonicalOpeningV2(BaseModel):
    """供应商开口压缩前的可追溯结构事实。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["door", "window", "opening"]
    subtype: str
    raw_type: str | None = None
    host_wall_ids: list[str]
    segment_xy: list[PlanPointMm]
    bottom_z_m: float
    top_z_m: float
    vertical_source: ValueSource
    vertical_confidence: float = Field(ge=0.0, le=1.0)
    vertical_rule_version: str
    source_snapshot_hash: str
    parser_version: str

    # 兼容现有 compiler/pipeline 的只读消费接口；这些属性不重复进入 canonical JSON。
    @property
    def points(self) -> list[PlanPointMm]:
        return self.segment_xy

    @property
    def host_ids(self) -> list[str]:
        return self.host_wall_ids

    @property
    def vertical_range(self) -> OpeningVerticalRange:
        return OpeningVerticalRange(
            sill_mm=AssumedValue(
                value=self.bottom_z_m * 1000,
                source=self.vertical_source,
                confidence=self.vertical_confidence,
                rule_version=self.vertical_rule_version,
            ),
            head_mm=AssumedValue(
                value=self.top_z_m * 1000,
                source=self.vertical_source,
                confidence=self.vertical_confidence,
                rule_version=self.vertical_rule_version,
            ),
        )


class StructureLayerV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    coordinate_system: CoordinateSystem
    rooms: list[SceneRoom]
    walls: list[SceneWall]
    openings: list[CanonicalOpeningV2]
    structural_elements: list[SceneStructuralElement]
    ceiling_height_mm: AssumedValue
    wall_height_mm: AssumedValue


class StyleReferenceSnapshotV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal["style-reference-snapshot-v1"] = "style-reference-snapshot-v1"
    asset_id: str
    revision: int
    content_hash: str
    object_path: str
    mime_type: str
    width: int
    height: int
    byte_size: int
    room_family: str
    status: Literal["active"]
    quality_status: Literal["approved"]
    license_status: Literal["approved"]
    license_name: str | None = None


class DesignLayerV2(DesignLayer):
    model_config = ConfigDict(extra="forbid")

    style_name: str
    frozen_prompt: str
    frozen_negative_prompt: str
    style_reference: StyleReferenceSnapshotV1 | None = None


class SceneSpecMetadataV2(SceneSpecMetadata):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[2] = SCHEMA_VERSION_V2
    canonical_rules_version: str = CANONICAL_RULES_VERSION_V2
    hash_algorithm: Literal["sha256"] = HASH_ALGORITHM
    input_contract: FrozenInputContractV2


class PresentationLayerV2(PresentationLayer):
    model_config = ConfigDict(extra="forbid")

    # R2 已落库的 V2 快照没有该字段；仅 R3 及之后的新任务必填。
    viewport_contract: CameraViewportContractV2 | None = None


class SceneSpecV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metadata: SceneSpecMetadataV2
    structure: StructureLayerV2
    design: DesignLayerV2
    presentation: PresentationLayerV2
    assumptions: SceneAssumptions
