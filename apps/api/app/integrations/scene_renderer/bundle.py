"""PBR frame bundle validation and content-addressed object paths."""

from __future__ import annotations

import struct
from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.integrations.scene_renderer.base import (
    FRAME_BUNDLE_FILES,
    FRAME_BUNDLE_SCHEMA_VERSION,
    _validate_object_path,
)
from app.integrations.scene_renderer.canonical import canonical_json_bytes, sha256_hex

# Minimum visible pixel ratio for required furniture to be considered rendered.
# A 4x4 = 16 pixel minimum ensures the furniture is not just noise.
MIN_FURNITURE_VISIBLE_PIXELS = 16


class BundleOutputFileV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    object_path: str = Field(min_length=1)
    sha256: str = Field(min_length=64, max_length=64)
    byte_size: int = Field(ge=0)
    content_type: str = Field(min_length=1)
    dtype: Literal["png", "f32le", "u32le"]
    coordinate_space: Literal["image", "camera", "world", "semantic", "instance", "mask"]

    @model_validator(mode="after")
    def _stable_object_path(self) -> BundleOutputFileV1:
        _validate_object_path(self.object_path)
        return self


class PbrFrameBundleManifestV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = FRAME_BUNDLE_SCHEMA_VERSION
    package_content_hash: str = Field(min_length=64, max_length=64)
    renderer_config_hash: str = Field(min_length=64, max_length=64)
    adapter_id: str = Field(min_length=1)
    adapter_version: str = Field(min_length=1)
    engine: Literal["blender"]
    engine_version: str = Field(min_length=1)
    width_px: int = Field(ge=1)
    height_px: int = Field(ge=1)
    color_space: str = Field(min_length=1)
    tone_mapping: str = Field(min_length=1)
    exposure: float
    depth_miss_value: float
    normal_background: tuple[float, float, float]
    semantic_id_to_code: dict[str, int]
    code_to_semantic_id: dict[int, str]
    instance_id_to_code: dict[str, int]
    code_to_instance_id: dict[int, str]
    protect_mask_rule_version: str = Field(min_length=1)
    protect_dilate_px: int = Field(ge=0)
    output_files: dict[str, BundleOutputFileV1]
    started_at_unix_ms: int = Field(ge=0)
    ended_at_unix_ms: int = Field(ge=0)
    stage_timings_ms: dict[str, float]
    peak_rss_bytes: int | None = Field(default=None, ge=0)
    warnings: list[str] = Field(default_factory=list)
    rendered_furniture_instance_ids: list[str] = Field(default_factory=list)
    exit_status: Literal["ok", "failed", "cancelled", "timeout"]
    device_info: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _require_exact_output_files(self) -> PbrFrameBundleManifestV1:
        missing = [name for name in FRAME_BUNDLE_FILES if name not in self.output_files]
        extra = sorted(set(self.output_files) - set(FRAME_BUNDLE_FILES))
        if missing or extra:
            raise ValueError(
                f"manifest output files mismatch: missing={missing}, extra={extra}"
            )
        if self.ended_at_unix_ms < self.started_at_unix_ms:
            raise ValueError("ended_at_unix_ms must be >= started_at_unix_ms")
        if self.exit_status != "ok":
            raise ValueError("manifest exit_status must be ok")
        return self


class PbrFrameBundleV1(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    manifest: PbrFrameBundleManifestV1
    files: dict[str, bytes]
    expected_required_furniture_instance_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_files(self) -> PbrFrameBundleV1:
        missing = [name for name in FRAME_BUNDLE_FILES if name not in self.files]
        extra = sorted(set(self.files) - set(FRAME_BUNDLE_FILES))
        if missing or extra:
            raise ValueError(f"bundle files mismatch: missing={missing}, extra={extra}")

        for name in FRAME_BUNDLE_FILES:
            blob = self.files[name]
            output = self.manifest.output_files[name]
            if len(blob) != output.byte_size:
                raise ValueError(f"{name} byte_size mismatch")
            if sha256_hex(blob) != output.sha256:
                raise ValueError(f"{name} sha256 mismatch")
            if output.dtype == "png" and not blob.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError(f"{name} png signature mismatch")
            _validate_gbuffer_length(
                name=name,
                byte_size=len(blob),
                width_px=self.manifest.width_px,
                height_px=self.manifest.height_px,
            )
        return self

    @model_validator(mode="after")
    def _validate_required_furniture_rendered(self) -> PbrFrameBundleV1:
        """Ensure required furniture instances are actually visible in the render.

        Only validates furniture instances declared in the manifest, not all instances
        in the buffer (which includes walls, floors, etc.).
        """
        # Parse instance buffer to get pixel counts per instance code
        instance_buffer = self.files.get("instance-u32le.bin", b"")
        rendered_counts = _count_instance_pixels(instance_buffer)
        code_to_instance = self.manifest.code_to_instance_id
        instance_to_code = self.manifest.instance_id_to_code

        # Validate all non-zero codes in instance buffer exist in mapping table
        for code in rendered_counts:
            if code not in code_to_instance:
                raise ValueError(
                    f"instance buffer contains unknown code {code} not in mapping table"
                )

        # Validate all non-zero codes in semantic buffer exist in mapping table
        semantic_buffer = self.files.get("semantic-u32le.bin", b"")
        semantic_counts = _count_semantic_pixels(semantic_buffer)
        code_to_semantic = self.manifest.code_to_semantic_id
        for code in semantic_counts:
            if code not in code_to_semantic:
                raise ValueError(
                    f"semantic buffer contains unknown code {code} not in mapping table"
                )

        # Verify each furniture instance declared in manifest has sufficient pixels
        manifest_rendered = set(self.manifest.rendered_furniture_instance_ids)
        for instance_id in manifest_rendered:
            code = instance_to_code.get(instance_id)
            if code is None:
                raise ValueError(
                    f"manifest furniture instance {instance_id} not in instance_id_to_code mapping"
                )
            pixel_count = rendered_counts.get(code, 0)
            if pixel_count < MIN_FURNITURE_VISIBLE_PIXELS:
                raise ValueError(
                    f"furniture instance {instance_id} declared in manifest but only has "
                    f"{pixel_count} pixels (minimum {MIN_FURNITURE_VISIBLE_PIXELS})"
                )

        # Verify all required furniture is in manifest's rendered list
        if self.expected_required_furniture_instance_ids:
            required_set = set(self.expected_required_furniture_instance_ids)
            missing_required = required_set - manifest_rendered
            if missing_required:
                raise ValueError(
                    f"required furniture not in manifest rendered list: "
                    f"{sorted(missing_required)}"
                )
        return self


def bundle_manifest_canonical_json(manifest: PbrFrameBundleManifestV1) -> str:
    return canonical_json_bytes(manifest.model_dump(mode="python")).decode("utf-8")


def bundle_manifest_content_hash(manifest: PbrFrameBundleManifestV1) -> str:
    return sha256_hex(bundle_manifest_canonical_json(manifest).encode("utf-8"))


def pbr_bundle_object_paths(
    *,
    tenant_id: str,
    scene_spec_snapshot_id: str,
    renderer_config_hash: str,
    package_content_hash: str,
    bundle_manifest_hash: str,
) -> dict[str, str]:
    for value in (
        renderer_config_hash,
        package_content_hash,
        bundle_manifest_hash,
    ):
        if len(value) != 64:
            raise ValueError("content hashes must be 64-character sha256 hex strings")
    base = (
        f"pbr-render/{_safe_segment(tenant_id)}/{_safe_segment(scene_spec_snapshot_id)}/"
        f"{renderer_config_hash}/{package_content_hash}/{bundle_manifest_hash}"
    )
    return {name: f"{base}/{name}" for name in FRAME_BUNDLE_FILES}


def _validate_gbuffer_length(
    *,
    name: str,
    byte_size: int,
    width_px: int,
    height_px: int,
) -> None:
    pixel_count = width_px * height_px
    expected = {
        "depth-f32le.bin": pixel_count * 4,
        "normal-world-f32le.bin": pixel_count * 3 * 4,
        "semantic-u32le.bin": pixel_count * 4,
        "instance-u32le.bin": pixel_count * 4,
    }.get(name)
    if expected is not None and byte_size != expected:
        raise ValueError(f"{name} length mismatch: expected {expected}, got {byte_size}")
    if name in {"pbr_base.png", "protect-mask.png"} and byte_size <= 0:
        raise ValueError(f"{name} must be non-empty")


def _count_instance_pixels(instance_buffer: bytes) -> dict[int, int]:
    """Parse instance-u32le.bin and count pixels per instance code.

    Returns a dict mapping instance_code -> pixel_count.
    Instance code 0 represents background/miss pixels and is excluded.
    """
    if not instance_buffer or len(instance_buffer) % 4 != 0:
        return {}

    counts: Counter[int] = Counter()
    pixel_count = len(instance_buffer) // 4
    for i in range(pixel_count):
        code = struct.unpack_from("<I", instance_buffer, i * 4)[0]
        if code != 0:  # Exclude background/miss pixels
            counts[code] += 1
    return dict(counts)


def _count_semantic_pixels(semantic_buffer: bytes) -> dict[int, int]:
    """Parse semantic-u32le.bin and count pixels per semantic code.

    Returns a dict mapping semantic_code -> pixel_count.
    Semantic code 0 represents background/miss pixels and is excluded.
    """
    if not semantic_buffer or len(semantic_buffer) % 4 != 0:
        return {}

    counts: Counter[int] = Counter()
    pixel_count = len(semantic_buffer) // 4
    for i in range(pixel_count):
        code = struct.unpack_from("<I", semantic_buffer, i * 4)[0]
        if code != 0:  # Exclude background/miss pixels
            counts[code] += 1
    return dict(counts)


def _safe_segment(value: str) -> str:
    if not value:
        raise ValueError("object path segment must be non-empty")
    if "/" in value or "\\" in value or value in {".", ".."}:
        raise ValueError("object path segment contains unsafe characters")
    return value
