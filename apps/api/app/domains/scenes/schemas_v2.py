"""当前 SceneSpec V2：真实开口、完整用户相机与输入配方冻结契约。"""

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

SCHEMA_VERSION_V2: Literal[4] = 4
CANONICAL_RULES_VERSION_V2 = "scene-canonical-v4"
BUILDER_RULE_VERSION_V2 = "scene-builder-v4"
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
    viewport_contract_version: Literal["camera-viewport-v2"]
    control_bundle_schema_version: Literal["control-bundle-v3"]
    control_renderer_version: Literal[
        "control-renderer-v5", "control-renderer-v6", "control-renderer-v7"
    ]
    # v7 几何控制图配方；与 geometry-control-recipe-v2 摆放/栅格语义绑定。
    geometry_control_recipe_version: Literal["geometry-control-recipe-v2"] | None = None
    semantic_palette_version: Literal["semantic-palette-v2"]
    control_map_style: Literal["solid"]
    furniture_control_style: Literal["semantic_footprint_v1"]
    render_mode: Literal["edit"]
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


class ArtifactRefSnapshotV1(BaseModel):
    """冻结时按 content_hash 钉定的派生产物引用（D2，参考 StyleReferenceSnapshotV1 模式）。

    钉定 ai_control / appearance_ref 等派生产物，保证同一冻结场景重复渲染取到的
    artifact 字节完全一致（可复现）。content_hash 由服务端冻结时从
    resolve_active_artifacts 取值落定，不经客户端。
    """

    model_config = ConfigDict(extra="forbid")

    version: Literal["artifact-ref-snapshot-v1"] = "artifact-ref-snapshot-v1"
    asset_id: str
    design_asset_version_id: str
    purpose: str
    content_hash: str
    object_path: str
    mime_type: str
    # 冻结字节大小（M4-5 读取器校验用）：消费前同时核对 byte_size + content_hash，
    # 避免异常对象造成无界内存读取，也快速发现对象被覆盖。
    byte_size: int | None = None
    # M4-6 溯源：产物来源派生任务 / 派生 profile（resolved token 路径填充）。
    derivation_job_id: str | None = None
    derivation_profile_hash: str | None = None


class AppearanceDeliveryItemV1(BaseModel):
    """冻结时落定的 appearance_ref 投递计划项（M4-5 / P1-6）。

    冻结一次图序，运行时只能完整执行，禁止跳过后压缩序号。列表顺序即
    appearance_ref 的供应商投递顺序（接在 whitebox/semantic/style_ref 之后）。
    prompt 图号、bundle map_id、存储路径、provenance、Q0 全部引用同一 plan。
    """

    model_config = ConfigDict(extra="forbid")

    version: Literal["appearance-delivery-item-v1"] = "appearance-delivery-item-v1"
    map_id: str  # 与 ControlMapAsset.map_id 同源：appearance_ref:primary:<slot> / :sheet:<hash>
    delivery_kind: Literal["primary", "contact_sheet"]
    slot_ids: list[str]  # primary 单元素；contact_sheet 多元素（排序确定）
    furniture_names: list[str]  # 与 slot_ids 对齐，供 prompt 点名


class DesignLayerV2(DesignLayer):
    model_config = ConfigDict(extra="forbid")

    style_name: str
    frozen_prompt: str
    frozen_negative_prompt: str
    style_reference: StyleReferenceSnapshotV1 | None = None
    # 逐 slot 的派生产物钉定快照（D2/M4-1）：key=slot_id，value=该家具的
    # ai_control/appearance_ref 等 artifact 快照列表。冻结时落定，渲染域据此读取。
    furniture_artifacts: dict[str, list[ArtifactRefSnapshotV1]] = Field(default_factory=dict)
    # appearance_ref 显式投递计划（M4-5/P1-6）：冻结时一次 top-K 落定，运行时严格
    # 按计划物化（fail-closed，不重排序/不跳图）。空列表=本场景无外观参考。
    appearance_delivery_plan: list[AppearanceDeliveryItemV1] = Field(default_factory=list)


class SceneSpecMetadataV2(SceneSpecMetadata):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[4] = SCHEMA_VERSION_V2
    canonical_rules_version: str = CANONICAL_RULES_VERSION_V2
    hash_algorithm: Literal["sha256"] = HASH_ALGORITHM
    input_contract: FrozenInputContractV2


class PresentationLayerV2(PresentationLayer):
    model_config = ConfigDict(extra="forbid")

    viewport_contract: CameraViewportContractV2


class SceneSpecV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metadata: SceneSpecMetadataV2
    structure: StructureLayerV2
    design: DesignLayerV2
    presentation: PresentationLayerV2
    assumptions: SceneAssumptions
