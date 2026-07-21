"""Neutral spike contracts for RENDER-001 (input package, frame bundle, errors)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SPIKE_SCHEMA_VERSION: Literal[1] = 1

FRAME_BUNDLE_FILES: tuple[str, ...] = (
    "pbr_base.png",
    "depth-f32le.bin",
    "normal-world-f32le.bin",
    "semantic-u32le.bin",
    "instance-u32le.bin",
    "protect-mask.png",
)


class SpikeErrorCode(StrEnum):
    SPIKE_PACKAGE_INVALID = "SPIKE_PACKAGE_INVALID"
    SPIKE_ASSET_HASH_MISMATCH = "SPIKE_ASSET_HASH_MISMATCH"
    SPIKE_ASSET_NOT_PRODUCTION_READY = "SPIKE_ASSET_NOT_PRODUCTION_READY"
    SPIKE_PREFLIGHT_FAILED = "SPIKE_PREFLIGHT_FAILED"
    SPIKE_TIMEOUT = "SPIKE_TIMEOUT"
    SPIKE_CANCELLED = "SPIKE_CANCELLED"
    SPIKE_ENGINE_CRASH = "SPIKE_ENGINE_CRASH"
    SPIKE_OUTPUT_INVALID = "SPIKE_OUTPUT_INVALID"
    SPIKE_NETWORK_FORBIDDEN = "SPIKE_NETWORK_FORBIDDEN"
    SPIKE_RESIDUAL_PROCESS = "SPIKE_RESIDUAL_PROCESS"
    SPIKE_LICENSE_BLOCKED = "SPIKE_LICENSE_BLOCKED"
    SPIKE_UNSUPPORTED = "SPIKE_UNSUPPORTED"


class SpikeError(Exception):
    def __init__(
        self,
        code: SpikeErrorCode,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


class SpikeVec3V1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float
    z: float


class CoordinateSystemV1(BaseModel):
    """Renderer-boundary axes: X=east, Y=up, Z=north; lengths in meters."""

    model_config = ConfigDict(extra="forbid")

    axis_x: Literal["east"] = "east"
    axis_y: Literal["up"] = "up"
    axis_z: Literal["north"] = "north"
    length_unit: Literal["meter"] = "meter"


class SpikeCameraV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eye: SpikeVec3V1
    target: SpikeVec3V1
    up: SpikeVec3V1
    horizontal_fov_deg: float
    near_m: float
    far_m: float
    width_px: int = Field(ge=1)
    height_px: int = Field(ge=1)
    crop: dict[str, Any] = Field(default_factory=dict)


class SpikeLightingV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rig_id: str
    exposure: float
    color_space: str
    tone_mapping: str
    environment: dict[str, Any] = Field(default_factory=dict)
    lights: list[dict[str, Any]] = Field(default_factory=list)


class SpikeFileRefV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    sha256: str = Field(min_length=64, max_length=64)
    kind: Literal["render_lod", "pbr_texture", "preview_glb", "other"]
    byte_size: int = Field(ge=0)


class SpikeInstanceV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    semantic_id: str
    instance_id: str
    kind: Literal["structure", "opening", "furniture", "material_slot"]
    translation_m: SpikeVec3V1
    rotation_deg: SpikeVec3V1
    scale: SpikeVec3V1
    binding_version: str
    asset_path: str | None = None
    required: bool = False
    canonical_frame_version: int | None = None
    source_to_canonical_matrix: list[float] | None = Field(
        default=None, min_length=16, max_length=16
    )
    world_matrix: list[float] | None = Field(default=None, min_length=16, max_length=16)
    source_to_world_matrix: list[float] | None = Field(
        default=None, min_length=16, max_length=16
    )
    forward_world: SpikeVec3V1 | None = None
    canonical_bounds_min_m: SpikeVec3V1 | None = None
    canonical_bounds_max_m: SpikeVec3V1 | None = None
    relation_ids: list[str] = Field(default_factory=list)
    extras: dict[str, Any] = Field(default_factory=dict)


class SpikeFurnitureRelationV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_id: str
    kind: Literal["back_to", "beside", "faces", "in_front_of", "clearance"]
    subject_instance_id: str
    target_id: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class SpikeOpeningProjectionV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    opening_id: str
    semantic_id: str
    x0_px: float
    y0_px: float
    x1_px: float
    y1_px: float


class SpikeSamplePointV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_id: str
    x_px: float
    y_px: float
    expected_semantic_id: str
    expected_instance_id: str
    expected_depth_m: float | None = None
    expected_normal: SpikeVec3V1 | None = None


class SpikeExpectedV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visible_semantic_ids: list[str]
    visible_instance_ids: list[str]
    opening_projections: list[SpikeOpeningProjectionV1] = Field(default_factory=list)
    structure_sample_points: list[SpikeSamplePointV1] = Field(default_factory=list)
    required_furniture_instance_ids: list[str] = Field(default_factory=list)
    visible_instance_min_pixels: dict[str, int] = Field(default_factory=dict)
    furniture_relations: list[SpikeFurnitureRelationV1] = Field(default_factory=list)


class SpikeScenePackageV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = SPIKE_SCHEMA_VERSION
    fixture_id: str
    target_room_id: str
    scene_spec_snapshot_id: str
    scene_spec_content_hash: str = Field(min_length=64, max_length=64)
    compiler_version: str
    geometry_rules_version: str
    asset_match_rules_version: str
    compiler_manifest_hash: str = Field(min_length=64, max_length=64)
    compiler_manifest_canonical_json: str
    preview_glb_hash: str = Field(min_length=64, max_length=64)
    coordinate_system: CoordinateSystemV1
    camera: SpikeCameraV1
    lighting: SpikeLightingV1
    assets: list[SpikeFileRefV1]
    instances: list[SpikeInstanceV1]
    expected: SpikeExpectedV1
    package_tool_version: str
    git_commit: str
    package_content_hash: str | None = None


class SpikeFrameBundleManifestV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = SPIKE_SCHEMA_VERSION
    package_content_hash: str = Field(min_length=64, max_length=64)
    candidate_id: str
    adapter_version: str
    engine_version: str
    width_px: int = Field(ge=1)
    height_px: int = Field(ge=1)
    color_space: str
    tone_mapping: str
    exposure: float
    depth_miss_value: float
    normal_background: tuple[float, float, float]
    semantic_id_to_code: dict[str, int]
    code_to_semantic_id: dict[int, str]
    instance_id_to_code: dict[str, int]
    code_to_instance_id: dict[int, str]
    protect_mask_rule_version: str
    protect_dilate_px: int = Field(ge=0)
    output_files: dict[str, str]
    started_at_unix_ms: int
    ended_at_unix_ms: int
    stage_timings_ms: dict[str, float]
    peak_rss_bytes: int | None
    warnings: list[str] = Field(default_factory=list)
    rendered_furniture_instance_ids: list[str] = Field(default_factory=list)
    exit_status: Literal["ok", "failed", "cancelled", "timeout"]
    device_info: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _require_output_file_hashes(self) -> SpikeFrameBundleManifestV1:
        missing = [name for name in FRAME_BUNDLE_FILES if name not in self.output_files]
        if missing:
            raise ValueError(f"manifest.output_files missing: {missing}")
        return self


class SpikeFrameBundleV1(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    manifest: SpikeFrameBundleManifestV1
    files: dict[str, bytes]

    @model_validator(mode="after")
    def _require_six_files(self) -> SpikeFrameBundleV1:
        missing = [name for name in FRAME_BUNDLE_FILES if name not in self.files]
        if missing:
            raise ValueError(f"frame bundle files missing: {missing}")
        extra = sorted(set(self.files) - set(FRAME_BUNDLE_FILES))
        if extra:
            raise ValueError(f"frame bundle unexpected files: {extra}")
        return self


class AdapterCapabilityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    adapter_version: str
    engine_version: str
    supports_gbuffer: bool
    supports_offline: bool
    details: dict[str, Any] = Field(default_factory=dict)


class AdapterHealthReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    candidate_id: str
    residual_processes: int = 0
    message: str = ""


class CancelResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    cleaned_up: bool
    residual_processes: int = 0
    message: str = ""
