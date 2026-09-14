"""SceneCompiler preview manifest 与绑定契约（COMPILER-001）。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.floorplans.schemas import DiningIdentityFields, validate_dining_members

COMPILER_VERSION = "scene-compiler-v14"
GEOMETRY_RULES_VERSION = "scene-geometry-v3"
ASSET_MATCH_RULES_VERSION = "scene-asset-match-v9"
GLB_WRITER_VERSION = "scene-glb-writer-v2"
MANIFEST_SCHEMA_VERSION: Literal[1] = 1
ARTIFACT_KIND_PREVIEW = "preview"


class CompileIssueSeverity(StrEnum):
    WARNING = "warning"
    ERROR = "error"


class CompileIssueCode(StrEnum):
    UNSUPPORTED_CURVED_WALL = "unsupported_curved_wall"
    OPENING_HOST_AMBIGUOUS = "opening_host_ambiguous"
    OPENING_OUT_OF_BOUNDS = "opening_out_of_bounds"
    OPENING_OVERLAP = "opening_overlap"
    ROOM_POLYGON_INVALID = "room_polygon_invalid"
    ASSET_NOT_FOUND = "asset_not_found"
    ASSET_NOT_READY = "asset_not_ready"
    ASSET_NO_CANDIDATE = "asset_no_candidate"
    ASSET_CATEGORY_MISMATCH = "asset_category_mismatch"
    ASSET_ROOM_MISMATCH = "asset_room_mismatch"
    ASSET_STYLE_MISMATCH = "asset_style_mismatch"
    REQUIRED_CATEGORY_MISSING = "required_category_missing"
    REQUIRED_CATEGORY_UNKNOWN = "required_category_unknown"
    ASSET_CROSS_TENANT = "asset_cross_tenant"
    FURNITURE_UNRESOLVED = "furniture_unresolved"
    REQUIRED_ASSET_UNRESOLVED = "required_asset_unresolved"
    REQUIRED_ASSET_CANONICAL_INCOMPLETE = "required_asset_canonical_incomplete"
    REQUIRED_ASSET_OBJECT_PATH_INVALID = "required_asset_object_path_invalid"


class CompileIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    severity: CompileIssueSeverity
    message: str
    subject_id: str | None = None


class LodBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lod_id: str
    purpose: str
    uri: str
    content_hash: str
    content_version: str
    format: str
    byte_size: int
    license_id: str
    quality_version: str


class DesignAssetBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["resolved", "unresolved"]
    slot_id: str
    reason_code: str | None = None
    design_asset_id: str | None = None
    design_asset_code: str | None = None
    content_version: str | None = None
    required_category: str | None = None
    semantic_category: str | None = None
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    default_orientation_deg: float | None = None
    preview_lod: LodBinding | None = None
    render_lod: LodBinding | None = None  # 兼容别名，出参与 preview_lod1 同源，不是 canonical
    # 显式三产物（方案 A）；preview_lod1 ≡ preview_lod，初期可选下发
    plan_2d: LodBinding | None = None
    preview_lod1: LodBinding | None = None
    preview_lod2: LodBinding | None = None
    match_rule_version: str = ASSET_MATCH_RULES_VERSION
    # 编译/布局解析时钉定的派生任务；token 签发必须用此 job，禁止按展示 hash 反查。
    derivation_job_id: str | None = None


def binding_fingerprint_payload(binding: DesignAssetBinding) -> dict:
    """绑定内容指纹投影（BINDING-CONTEXT-001-C：已无 binding_token，全量内容身份）。

    asset_bindings_hash / compile_bindings_hash / manifest_content_hash 统一用此投影。
    新增字段若属内容身份会自然纳入。
    """
    return binding.model_dump(mode="python")


class ManifestNodeRef(DiningIdentityFields):
    model_config = ConfigDict(extra="forbid")

    semantic_id: str
    kind: str
    glb_node_name: str
    world_x_mm: float
    world_y_mm: float
    world_z_mm: float
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    orientation_deg: float | None = None
    extras: dict[str, Any] = Field(default_factory=dict)


class PreviewManifestV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = MANIFEST_SCHEMA_VERSION
    artifact_kind: Literal["preview"] = ARTIFACT_KIND_PREVIEW
    # 必填（无默认值）：compiler_version 是内部缓存版本，由 compiler 显式注入。
    # 若保留随 COMPILER_VERSION 的默认值，内部版本递增会改变公开 OpenAPI 默认值
    # 造成契约漂移；改为必填使公开契约不含会漂移的内部版本默认值（#5 阶段 A P1）。
    compiler_version: str
    geometry_rules_version: str = GEOMETRY_RULES_VERSION
    asset_match_rules_version: str = ASSET_MATCH_RULES_VERSION
    glb_writer_version: str = GLB_WRITER_VERSION
    scene_spec_content_hash: str
    compile_input_hash: str
    glb_content_hash: str
    glb_byte_size: int
    asset_bindings_hash: str
    furniture_bindings: list[DesignAssetBinding]
    nodes: list[ManifestNodeRef]
    issues: list[CompileIssue] = Field(default_factory=list)
    camera: dict[str, Any]
    target_room_id: str

    @model_validator(mode="after")
    def validate_groups(self):
        if any(node.group_id is not None and node.kind != "furniture_proxy" for node in self.nodes):
            raise ValueError("组合身份只能属于家具节点")
        validate_dining_members(self.nodes)
        return self


class CompiledPreviewArtifactResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_id: str
    artifact_kind: str
    compiler_version: str
    scene_spec_snapshot_id: str
    scene_spec_content_hash: str
    compile_input_hash: str
    glb_content_hash: str
    glb_byte_size: int
    glb_url: str
    manifest: PreviewManifestV1
    reused: bool
    dependency_hash: str | None = None


class RoomPreviewArtifactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_id: str
    expected_dependency_hash: str | None = None
