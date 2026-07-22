"""Production SceneRenderer adapter contracts.

This module is intentionally independent from the RENDER-001 spike runtime.
RENDER-002 may reuse proven concepts, but production code owns its DTOs and errors.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.integrations.scene_renderer.canonical import canonical_json_bytes, sha256_hex

RENDER_PACKAGE_SCHEMA_VERSION: Literal[2] = 2
FRAME_BUNDLE_SCHEMA_VERSION: Literal[1] = 1
QUALITY_EXPECTATION_VERSION = "quality-expectation-v1"
PRODUCTION_COORDINATE_FRAME_VERSION: Literal[1] = 1
FRAME_BUNDLE_FILES: tuple[str, ...] = (
    "pbr_base.png",
    "depth-f32le.bin",
    "normal-world-f32le.bin",
    "semantic-u32le.bin",
    "instance-u32le.bin",
    "protect-mask.png",
)


class SceneRendererErrorCode(StrEnum):
    PACKAGE_INVALID = "package_invalid"
    INPUT_HASH_MISMATCH = "input_hash_mismatch"
    PREFLIGHT_FAILED = "preflight_failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    ENGINE_CRASH = "engine_crash"
    OUTPUT_INVALID = "output_invalid"
    RESIDUAL_PROCESS = "residual_process"
    LICENSE_BLOCKED = "license_blocked"
    UNSUPPORTED = "unsupported"


class SceneRendererError(Exception):
    def __init__(
        self,
        code: SceneRendererErrorCode,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


class Vec3V1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float
    z: float


class CoordinateSystemV1(BaseModel):
    """Renderer boundary frame: X east, Y up, Z north; lengths in meters."""

    model_config = ConfigDict(extra="forbid")

    axis_x: Literal["east"] = "east"
    axis_y: Literal["up"] = "up"
    axis_z: Literal["north"] = "north"
    length_unit: Literal["meter"] = "meter"


class RenderCameraV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eye: Vec3V1
    target: Vec3V1
    up: Vec3V1
    horizontal_fov_deg: float = Field(gt=0, lt=180)
    near_m: float = Field(gt=0)
    far_m: float = Field(gt=0)
    width_px: int = Field(ge=1)
    height_px: int = Field(ge=1)

    @model_validator(mode="after")
    def _far_after_near(self) -> RenderCameraV1:
        if self.far_m <= self.near_m:
            raise ValueError("camera far_m must be greater than near_m")
        return self


class RenderLightingV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rig_id: str = Field(min_length=1)
    exposure: float
    color_space: str = Field(min_length=1)
    tone_mapping: str = Field(min_length=1)
    environment: dict[str, Any] = Field(default_factory=dict)
    lights: list[dict[str, Any]] = Field(default_factory=list)


class RenderFileRefV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    object_path: str = Field(min_length=1)
    sha256: str = Field(min_length=64, max_length=64)
    byte_size: int = Field(ge=0)
    content_type: str = Field(min_length=1)
    kind: Literal["render_glb", "render_lod", "pbr_texture", "manifest", "other"]
    license_id: str | None = None
    quality_version: str | None = None

    @model_validator(mode="after")
    def _path_is_stable_object_path(self) -> RenderFileRefV1:
        _validate_object_path(self.object_path)
        return self


class RenderMaterialSlotV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slot: Literal["floor", "wall", "ceiling"]
    texture_set_hash: str = Field(min_length=64, max_length=64)
    content_version: str = Field(min_length=1)
    base_color: RenderFileRefV1 | None = None
    normal: RenderFileRefV1 | None = None
    roughness: RenderFileRefV1 | None = None
    metallic: RenderFileRefV1 | None = None
    ao: RenderFileRefV1 | None = None
    physical_width_m: float | None = Field(default=None, gt=0)
    physical_height_m: float | None = Field(default=None, gt=0)
    render_params: dict[str, Any] = Field(default_factory=dict)


class RenderInstanceV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    semantic_id: str = Field(min_length=1)
    instance_id: str = Field(min_length=1)
    kind: Literal["structure", "opening", "furniture", "material_slot"]
    required: bool = False
    asset_file: RenderFileRefV1 | None = None
    canonical_frame_version: int | None = None
    source_to_canonical_matrix: list[float] | None = Field(
        default=None, min_length=16, max_length=16
    )
    canonical_to_world_matrix: list[float] | None = Field(
        default=None, min_length=16, max_length=16
    )
    source_to_world_matrix: list[float] | None = Field(
        default=None, min_length=16, max_length=16
    )
    forward_world: Vec3V1 | None = None
    canonical_bounds_min_m: Vec3V1 | None = None
    canonical_bounds_max_m: Vec3V1 | None = None
    relation_ids: list[str] = Field(default_factory=list)
    extras: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _required_furniture_has_authoritative_transform(self) -> RenderInstanceV1:
        if not (self.required and self.kind == "furniture"):
            return self
        missing = []
        for field_name in (
            "asset_file",
            "canonical_frame_version",
            "source_to_canonical_matrix",
            "canonical_to_world_matrix",
            "source_to_world_matrix",
            "forward_world",
            "canonical_bounds_min_m",
            "canonical_bounds_max_m",
        ):
            if getattr(self, field_name) is None:
                missing.append(field_name)
        if missing:
            raise ValueError(
                f"required furniture missing authoritative fields: {missing}"
            )
        return self


class RenderFurnitureRelationV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_id: str = Field(min_length=1)
    kind: Literal["back_to", "beside", "faces", "in_front_of", "clearance"]
    subject_instance_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)


class RenderSamplePointV1(BaseModel):
    """Deterministic structure sample point for post-render reconciliation."""

    model_config = ConfigDict(extra="forbid")

    sample_id: str = Field(min_length=1)
    x_px: float = Field(ge=0)
    y_px: float = Field(ge=0)
    expected_depth_m: float | None = None
    expected_normal: Vec3V1 | None = None
    expected_semantic_id: str = Field(min_length=1)
    expected_instance_id: str = Field(min_length=1)
    depth_tolerance_m: float = Field(default=0.005, gt=0)
    normal_tolerance_deg: float = Field(default=1.0, gt=0)


class RenderOpeningProjectionV1(BaseModel):
    """Projected opening bounding box for post-render reconciliation."""

    model_config = ConfigDict(extra="forbid")

    opening_id: str = Field(min_length=1)
    host_wall_id: str = Field(min_length=1)
    semantic_id: str = Field(min_length=1)
    x0_px: float = Field(ge=0)
    y0_px: float = Field(ge=0)
    x1_px: float = Field(ge=0)
    y1_px: float = Field(ge=0)
    expected_visible_frac: float = Field(default=0.5, ge=0, le=1)
    tolerance_px: float = Field(default=2.0, ge=0)


class RenderExpectedV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visible_semantic_ids: list[str]
    visible_instance_ids: list[str]
    required_furniture_instance_ids: list[str] = Field(default_factory=list)
    furniture_relations: list[RenderFurnitureRelationV1] = Field(default_factory=list)
    sample_points: list[RenderSamplePointV1] = Field(default_factory=list)
    opening_projections: list[RenderOpeningProjectionV1] = Field(default_factory=list)
    visible_instance_min_pixels: dict[str, int] = Field(default_factory=dict)
    quality_expectation_version: str = Field(default="")


class RenderScenePackageV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[2] = RENDER_PACKAGE_SCHEMA_VERSION
    tenant_id: str = Field(min_length=1)
    render_job_id: str = Field(min_length=1)
    render_scene_id: str = Field(min_length=1)
    target_room_id: str = Field(min_length=1)
    scene_spec_snapshot_id: str = Field(min_length=1)
    scene_spec_content_hash: str = Field(min_length=64, max_length=64)
    compiler_version: str = Field(min_length=1)
    geometry_rules_version: str = Field(min_length=1)
    asset_match_rules_version: str = Field(min_length=1)
    compile_input_hash: str = Field(min_length=64, max_length=64)
    render_artifact_id: str = Field(min_length=1)
    render_glb: RenderFileRefV1
    manifest_object: RenderFileRefV1
    coordinate_system: CoordinateSystemV1 = Field(default_factory=CoordinateSystemV1)
    camera: RenderCameraV1
    lighting: RenderLightingV1
    material_slots: dict[str, RenderMaterialSlotV1] = Field(default_factory=dict)
    assets: list[RenderFileRefV1] = Field(default_factory=list)
    instances: list[RenderInstanceV1]
    expected: RenderExpectedV1
    semantic_id_to_code: dict[str, int]
    instance_id_to_code: dict[str, int]
    protect_mask_rule_version: str = Field(min_length=1)
    package_tool_version: str = Field(min_length=1)
    package_content_hash: str | None = Field(default=None, min_length=64, max_length=64)

    @model_validator(mode="after")
    def _validate_hash_and_id_maps(self) -> RenderScenePackageV1:
        semantic_codes = set(self.semantic_id_to_code.values())
        instance_codes = set(self.instance_id_to_code.values())
        if len(semantic_codes) != len(self.semantic_id_to_code):
            raise ValueError("semantic_id_to_code contains duplicate codes")
        if len(instance_codes) != len(self.instance_id_to_code):
            raise ValueError("instance_id_to_code contains duplicate codes")
        if any(code <= 0 for code in semantic_codes | instance_codes):
            raise ValueError("semantic and instance codes must be positive")
        if self.package_content_hash is not None:
            computed = package_content_hash(self)
            if computed != self.package_content_hash:
                raise ValueError("package_content_hash mismatch")
        return self


class AdapterCapabilityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_id: str
    adapter_version: str
    engine: Literal["blender"]
    engine_version: str
    supports_gbuffer: bool
    supports_offline: bool
    details: dict[str, Any] = Field(default_factory=dict)


class CancelResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    cleaned_up: bool
    residual_processes: int = Field(ge=0)


class AdapterHealthReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    adapter_id: str
    residual_processes: int = Field(ge=0)
    message: str


@runtime_checkable
class SceneRendererAdapter(Protocol):
    def preflight(self) -> AdapterCapabilityReport: ...

    def render(
        self,
        scene_package: RenderScenePackageV1,
        output_dir: Path,
        timeout_s: float,
        *,
        run_id: str,
    ) -> Any: ...

    def cancel(self, run_id: str) -> CancelResult: ...

    def healthcheck(self) -> AdapterHealthReport: ...


def package_canonical_json(package: RenderScenePackageV1) -> str:
    payload = package.model_copy(update={"package_content_hash": None}).model_dump(mode="python")
    # manifest_object points at this package object. Exclude the self-declared
    # hash and size from the package digest so the reference can be stamped after
    # canonicalization while keeping the object_path/content_type/kind covered.
    manifest_object = payload.get("manifest_object")
    if isinstance(manifest_object, dict):
        manifest_object["sha256"] = None
        manifest_object["byte_size"] = None
    return canonical_json_bytes(payload).decode("utf-8")


def package_content_hash(package: RenderScenePackageV1) -> str:
    return sha256_hex(package_canonical_json(package).encode("utf-8"))


def _validate_object_path(path: str) -> None:
    if "://" in path or "?" in path or "\\" in path:
        raise ValueError("object path must not be a URL, signed URL, or backslash path")
    if path.startswith("/") or path.endswith("/"):
        raise ValueError("object path must be relative and point to an object")
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("object path contains unsafe path segments")
