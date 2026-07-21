"""SceneCompiler preview manifest 与绑定契约（COMPILER-001）。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

COMPILER_VERSION = "scene-compiler-v6"
GEOMETRY_RULES_VERSION = "scene-geometry-v3"
ASSET_MATCH_RULES_VERSION = "scene-asset-match-v6"
GLB_WRITER_VERSION = "scene-glb-writer-v2"
MANIFEST_SCHEMA_VERSION: Literal[1] = 1
ARTIFACT_KIND_PREVIEW = "preview"
ARTIFACT_KIND_RENDER = "render"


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
    ASSET_CROSS_TENANT = "asset_cross_tenant"
    PBR_UNRESOLVED = "pbr_unresolved"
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
    semantic_category: str | None = None
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    default_orientation_deg: float | None = None
    preview_lod: LodBinding | None = None
    render_lod: LodBinding | None = None
    match_rule_version: str = ASSET_MATCH_RULES_VERSION


class PbrMaterialBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["resolved", "unresolved"]
    slot: Literal["floor", "wall", "ceiling"]
    reason_code: str | None = None
    pbr_material_asset_id: str | None = None
    code: str | None = None
    content_version: str | None = None
    texture_set_hash: str | None = None
    base_color_uri: str | None = None
    normal_uri: str | None = None
    roughness_uri: str | None = None
    metallic_uri: str | None = None
    ao_uri: str | None = None
    physical_width_mm: float | None = None
    physical_height_mm: float | None = None
    render_params: dict[str, Any] | None = None


class ManifestNodeRef(BaseModel):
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
    compiler_version: str = COMPILER_VERSION
    geometry_rules_version: str = GEOMETRY_RULES_VERSION
    asset_match_rules_version: str = ASSET_MATCH_RULES_VERSION
    glb_writer_version: str = GLB_WRITER_VERSION
    scene_spec_content_hash: str
    compile_input_hash: str
    glb_content_hash: str
    glb_byte_size: int
    asset_bindings_hash: str
    furniture_bindings: list[DesignAssetBinding]
    material_bindings: list[PbrMaterialBinding]
    nodes: list[ManifestNodeRef]
    issues: list[CompileIssue] = Field(default_factory=list)
    camera: dict[str, Any]
    target_room_id: str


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
