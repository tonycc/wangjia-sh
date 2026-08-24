"""SceneCompiler preview manifest 与绑定契约（COMPILER-001）。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

COMPILER_VERSION = "scene-compiler-v11"
GEOMETRY_RULES_VERSION = "scene-geometry-v3"
ASSET_MATCH_RULES_VERSION = "scene-asset-match-v6"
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
    """绑定内容指纹投影：排除 binding_token（上下文签名凭证，非内容身份）。

    asset_bindings_hash / compile_bindings_hash / manifest_content_hash 统一用此投影，
    保证 token（含 room/snapshot/layout_revision/HMAC 密钥）不影响资产漂移检测与
    编译缓存键。新增字段若属内容身份会自然纳入；token 恒排除。
    """
    return binding.model_dump(mode="python", exclude={"binding_token"})


class DesignAssetBindingResponse(DesignAssetBinding):
    """API 下发的绑定：在 canonical 绑定基础上附 binding_token（M4-6）。

    token 由响应边界动态签发，不写入持久化 canonical manifest、不参与任何
    内容指纹 hash。客户端在预览/布局页所见后原样回传，提交渲染时服务端
    fail-closed 校验（重派生/换版/上下文变化 → 拒绝）。
    """

    binding_token: str = Field(min_length=1, max_length=128)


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


class PreviewManifestResponse(PreviewManifestV1):
    """API 下发的 preview manifest：绑定声明为 DesignAssetBindingResponse。

    持久化 canonical 仍用 PreviewManifestV1（无 token）。若响应模型继续声明
    list[DesignAssetBinding]，Pydantic 按父类型序列化会裁掉子类 binding_token，
    OpenAPI / api-client 也看不到该字段，客户端无法回传必填 token。
    """

    furniture_bindings: list[DesignAssetBindingResponse]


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
    manifest: PreviewManifestResponse
    reused: bool


class RoomPreviewArtifactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_id: str
