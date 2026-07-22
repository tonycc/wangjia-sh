"""QUALITY-001 deterministic PBR quality gate.

Two-phase production gate: pre-render (structure/asset/camera) and post-render
(bundle integrity, image delivery, structure reconciliation). Outputs a versioned
canonical ``PbrQualityReportV1`` with stable issue codes. No VLM, no network,
no non-deterministic judges.
"""

from __future__ import annotations

import math
import struct
from enum import StrEnum
from io import BytesIO
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.integrations.scene_renderer.canonical import canonical_json_bytes, sha256_hex

# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------

QUALITY_GATE_CONFIG_VERSION = "quality-gate-config-v1"
QUALITY_REPORT_SCHEMA_VERSION: Literal[1] = 1

# ---------------------------------------------------------------------------
# Stable issue codes (hard fail vs warning classification is frozen)
# ---------------------------------------------------------------------------


class QualityIssueCode(StrEnum):
    # -- pre-render --
    SNAPSHOT_HASH_MISMATCH = "snapshot_hash_mismatch"
    PACKAGE_HASH_MISMATCH = "package_hash_mismatch"
    PACKAGE_VERSION_MISMATCH = "package_version_mismatch"
    ASSET_OBJECT_MISSING = "asset_object_missing"
    ASSET_HASH_MISMATCH = "asset_hash_mismatch"
    ASSET_SIZE_MISMATCH = "asset_size_mismatch"
    ASSET_NOT_READY = "asset_not_ready"
    SEMANTIC_ID_DUPLICATE = "semantic_id_duplicate"
    INSTANCE_ID_DUPLICATE = "instance_id_duplicate"
    CAMERA_NON_FINITE = "camera_non_finite"
    CAMERA_CLIP_INVALID = "camera_clip_invalid"
    CAMERA_BASIS_DEGENERATE = "camera_basis_degenerate"
    FURNITURE_MATRIX_NON_FINITE = "furniture_matrix_non_finite"
    FURNITURE_MATRIX_MISMATCH = "furniture_matrix_mismatch"
    FURNITURE_FORWARD_MISMATCH = "furniture_forward_mismatch"
    FURNITURE_GROUND_ERROR = "furniture_ground_error"
    FURNITURE_RELATION_ERROR = "furniture_relation_error"
    SAMPLE_POINT_INVALID = "sample_point_invalid"
    OPENING_PROJECTION_INVALID = "opening_projection_invalid"

    # -- post-render: bundle integrity --
    BUNDLE_FILE_MISSING = "bundle_file_missing"
    BUNDLE_FILE_SIZE_MISMATCH = "bundle_file_size_mismatch"
    BUNDLE_FILE_HASH_MISMATCH = "bundle_file_hash_mismatch"
    BUNDLE_MANIFEST_MISMATCH = "bundle_manifest_mismatch"
    PNG_DECODE_FAILED = "png_decode_failed"
    PNG_SIZE_MISMATCH = "png_size_mismatch"
    GBUFFER_LENGTH_MISMATCH = "gbuffer_length_mismatch"
    GBUFFER_NON_FINITE = "gbuffer_non_finite"
    DEPTH_ALL_BACKGROUND = "depth_all_background"
    DEPTH_OUT_OF_RANGE = "depth_out_of_range"
    NORMAL_ALL_ZERO = "normal_all_zero"
    NORMAL_LENGTH_INVALID = "normal_length_invalid"
    SEMANTIC_UNKNOWN_CODE = "semantic_unknown_code"
    INSTANCE_UNKNOWN_CODE = "instance_unknown_code"
    PROTECT_MASK_DECODE_FAILED = "protect_mask_decode_failed"
    PROTECT_MASK_SIZE_MISMATCH = "protect_mask_size_mismatch"
    PROTECT_MASK_NON_BINARY = "protect_mask_non_binary"

    # -- post-render: image delivery --
    IMAGE_EMPTY = "image_empty"
    IMAGE_DECODE_FAILED = "image_decode_failed"
    IMAGE_SIZE_MISMATCH = "image_size_mismatch"
    IMAGE_BLANK = "image_blank"
    IMAGE_EXPOSURE_DARK = "image_exposure_dark"
    IMAGE_EXPOSURE_BRIGHT = "image_exposure_bright"
    IMAGE_DYNAMIC_RANGE_LOW = "image_dynamic_range_low"

    # -- post-render: structure reconciliation --
    SAMPLE_ID_MISMATCH = "sample_id_mismatch"
    SAMPLE_DEPTH_ERROR = "sample_depth_error"
    SAMPLE_NORMAL_ERROR = "sample_normal_error"
    SAMPLE_OOB = "sample_oob"
    OPENING_NOT_VISIBLE = "opening_not_visible"
    OPENING_PROJECTION_ERROR = "opening_projection_error"
    FURNITURE_VISIBILITY_TOO_LOW = "furniture_visibility_too_low"
    FURNITURE_MANIFEST_MISMATCH = "furniture_manifest_mismatch"
    SEMANTIC_COVERAGE_MISSING = "semantic_coverage_missing"
    INSTANCE_COVERAGE_MISSING = "instance_coverage_missing"


# Hard-fail codes: any of these → FAIL, no candidate asset.
HARD_FAIL_CODES: frozenset[str] = frozenset(code.value for code in QualityIssueCode)

# Warning codes: observable but do not block independent delivery.
# Currently empty — all defined codes are hard fails per §2.2.
WARNING_CODES: frozenset[str] = frozenset()


# ---------------------------------------------------------------------------
# QualityGateConfigV1
# ---------------------------------------------------------------------------


class QualityGateConfigV1(BaseModel):
    """Versioned deterministic quality gate configuration.

    Thresholds are frozen after measurement on human-accepted RENDER-002
    fixed samples. Do not relax thresholds to make failing samples pass.
    """

    model_config = ConfigDict(extra="forbid")

    config_version: str = QUALITY_GATE_CONFIG_VERSION

    # PNG delivery
    png_min_width: int = Field(default=256, ge=1)
    png_min_height: int = Field(default=256, ge=1)
    png_exact_width: int | None = Field(default=None, ge=1)
    png_exact_height: int | None = Field(default=None, ge=1)
    png_allowed_modes: list[str] = Field(default_factory=lambda: ["RGB", "RGBA"])

    # Blank / solid image (reused from BasicQualityChecker baseline)
    blank_min_variance: float = Field(default=16.0, ge=0)
    blank_max_single_color_ratio: float = Field(default=0.92, ge=0, le=1)

    # Exposure / dynamic range (sRGB luma on non-near-black pixels)
    exposure_min_mean_luma: float = Field(default=0.05, ge=0, le=1)
    exposure_max_mean_luma: float = Field(default=0.95, ge=0, le=1)
    exposure_min_dynamic_range: float = Field(default=0.02, ge=0, le=1)
    exposure_min_nonempty_frac: float = Field(default=0.02, ge=0, le=1)
    exposure_dark_clip_ratio: float = Field(default=0.40, ge=0, le=1)
    exposure_bright_clip_ratio: float = Field(default=0.10, ge=0, le=1)

    # Depth / normal
    depth_near_m: float = Field(default=0.01, gt=0)
    depth_far_m: float = Field(default=100.0, gt=0)
    normal_length_min: float = Field(default=0.99, ge=0)
    normal_length_max: float = Field(default=1.01, ge=0)

    # Semantic / instance coverage
    semantic_coverage_min_frac: float = Field(default=0.0, ge=0, le=1)
    instance_coverage_min_frac: float = Field(default=0.0, ge=0, le=1)
    unknown_code_max_count: int = Field(default=0, ge=0)

    # Sample point reconciliation
    sample_depth_tolerance_m: float = Field(default=0.005, gt=0)
    sample_normal_tolerance_deg: float = Field(default=1.0, gt=0)
    sample_border_exclude_px: int = Field(default=2, ge=0)

    # Opening projection
    opening_tolerance_px: float = Field(default=2.0, ge=0)
    opening_eps_px: float = Field(default=0.5, ge=0)
    opening_min_visible_frac: float = Field(default=0.5, ge=0, le=1)
    opening_full_visible_frac: float = Field(default=0.95, ge=0, le=1)

    # Protect mask
    protect_mask_rule_version: str = Field(default="protect-v1")
    protect_mask_allowed_values: list[int] = Field(default_factory=lambda: [0, 255])

    # Protect mask unexpected-pixel tolerance
    protect_mask_unexpected_ratio: float = Field(default=0.0, ge=0, le=1)
    protect_mask_unexpected_abs: int = Field(default=0, ge=0)

    # Furniture visibility (absolute noise floor; compiler computes per-instance)
    furniture_absolute_min_pixels: int = Field(default=16, ge=1)


def default_quality_config() -> QualityGateConfigV1:
    return QualityGateConfigV1()


def quality_config_hash(config: QualityGateConfigV1) -> str:
    return sha256_hex(
        canonical_json_bytes(config.model_dump(mode="python"))
    )


# ---------------------------------------------------------------------------
# Quality check result items
# ---------------------------------------------------------------------------


class QualityCheckItemV1(BaseModel):
    """Single check result within a quality report."""

    model_config = ConfigDict(extra="forbid")

    check_id: str = Field(min_length=1)
    status: Literal["pass", "fail", "warning", "skip"]
    issue_code: str | None = None
    message: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    subject_ids: list[str] = Field(default_factory=list)
    threshold: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# PbrQualityReportV1
# ---------------------------------------------------------------------------


class PbrQualityReportV1(BaseModel):
    """Canonical quality report. Deterministic: same input + same config version
    → same report hash. Duration/timestamps go to attempt/log, NOT here.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = QUALITY_REPORT_SCHEMA_VERSION
    quality_config_version: str = QUALITY_GATE_CONFIG_VERSION
    quality_config_hash: str = Field(min_length=64, max_length=64)

    # Input identity hashes
    scene_spec_snapshot_id: str = Field(min_length=1)
    scene_spec_content_hash: str = Field(min_length=64, max_length=64)
    package_content_hash: str = Field(min_length=64, max_length=64)
    renderer_config_hash: str = Field(min_length=64, max_length=64)
    bundle_manifest_hash: str = Field(min_length=64, max_length=64)

    # Compiler / rule versions
    compiler_version: str = Field(min_length=1)
    quality_expectation_version: str = ""

    # Check results (sorted by check_id for canonical stability)
    checks: list[QualityCheckItemV1] = Field(default_factory=list)

    # Summary
    result: Literal["PASS", "FAIL"]
    hard_fail_count: int = Field(ge=0)
    warning_count: int = Field(ge=0)

    def canonical_json(self) -> str:
        return canonical_json_bytes(self.model_dump(mode="python")).decode("utf-8")

    def content_hash(self) -> str:
        return sha256_hex(self.canonical_json().encode("utf-8"))


# ---------------------------------------------------------------------------
# Quality gate orchestrator
# ---------------------------------------------------------------------------


class QualityGateResult:
    """Mutable accumulator for quality gate checks."""

    def __init__(self) -> None:
        self.checks: list[QualityCheckItemV1] = []

    def add_pass(self, check_id: str, **metrics: Any) -> None:
        self.checks.append(
            QualityCheckItemV1(check_id=check_id, status="pass", metrics=metrics)
        )

    def add_fail(
        self,
        check_id: str,
        code: QualityIssueCode,
        message: str,
        *,
        subject_ids: list[str] | None = None,
        **metrics: Any,
    ) -> None:
        self.checks.append(
            QualityCheckItemV1(
                check_id=check_id,
                status="fail",
                issue_code=code.value,
                message=message,
                subject_ids=subject_ids or [],
                metrics=metrics,
            )
        )

    def add_warning(
        self,
        check_id: str,
        code: QualityIssueCode,
        message: str,
        *,
        subject_ids: list[str] | None = None,
        **metrics: Any,
    ) -> None:
        self.checks.append(
            QualityCheckItemV1(
                check_id=check_id,
                status="warning",
                issue_code=code.value,
                message=message,
                subject_ids=subject_ids or [],
                metrics=metrics,
            )
        )

    def add_skip(self, check_id: str, message: str = "") -> None:
        self.checks.append(
            QualityCheckItemV1(check_id=check_id, status="skip", message=message)
        )

    @property
    def hard_fail_count(self) -> int:
        return sum(
            1
            for c in self.checks
            if c.status == "fail" and (c.issue_code or "") in HARD_FAIL_CODES
        )

    @property
    def warning_count(self) -> int:
        return sum(1 for c in self.checks if c.status == "warning")

    @property
    def passed(self) -> bool:
        return self.hard_fail_count == 0

    def build_report(
        self,
        *,
        config: QualityGateConfigV1,
        scene_spec_snapshot_id: str,
        scene_spec_content_hash: str,
        package_content_hash: str,
        renderer_config_hash: str,
        bundle_manifest_hash: str,
        compiler_version: str,
        quality_expectation_version: str = "",
    ) -> PbrQualityReportV1:
        sorted_checks = sorted(self.checks, key=lambda c: (c.check_id, c.issue_code or ""))
        return PbrQualityReportV1(
            quality_config_hash=quality_config_hash(config),
            scene_spec_snapshot_id=scene_spec_snapshot_id,
            scene_spec_content_hash=scene_spec_content_hash,
            package_content_hash=package_content_hash,
            renderer_config_hash=renderer_config_hash,
            bundle_manifest_hash=bundle_manifest_hash,
            compiler_version=compiler_version,
            quality_expectation_version=quality_expectation_version,
            checks=sorted_checks,
            result="PASS" if self.passed else "FAIL",
            hard_fail_count=self.hard_fail_count,
            warning_count=self.warning_count,
        )


# ---------------------------------------------------------------------------
# Pure helper functions (shared with spike tests, no spike imports)
# ---------------------------------------------------------------------------


def normalize_vec3(v: tuple[float, float, float]) -> tuple[float, float, float]:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length <= 1e-12:
        return (0.0, 0.0, 0.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def cross_vec3(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def renderer_camera_basis(
    eye: tuple[float, float, float],
    target: tuple[float, float, float],
    up: tuple[float, float, float],
) -> tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]:
    """Right-handed basis matching glTF / Three.js lookAt / Blender Y-up.

    Returns (forward, right, true_up).
    """
    forward = normalize_vec3(
        (
            target[0] - eye[0],
            target[1] - eye[1],
            target[2] - eye[2],
        )
    )
    right = normalize_vec3(cross_vec3(forward, up))
    if right == (0.0, 0.0, 0.0):
        right = normalize_vec3(cross_vec3(forward, (0.0, 0.0, 1.0)))
    true_up = normalize_vec3(cross_vec3(right, forward))
    return forward, right, true_up


def project_world_point_px(
    *,
    eye: tuple[float, float, float],
    target: tuple[float, float, float],
    up: tuple[float, float, float],
    fov_horizontal_deg: float,
    width_px: int,
    height_px: int,
    point_m: tuple[float, float, float],
) -> tuple[float, float] | None:
    """Project a world-space point (meters) to pixel coordinates.

    Returns None if the point is behind the camera.
    """
    forward, right, true_up = renderer_camera_basis(eye, target, up)
    d = (
        point_m[0] - eye[0],
        point_m[1] - eye[1],
        point_m[2] - eye[2],
    )
    xc = d[0] * right[0] + d[1] * right[1] + d[2] * right[2]
    yc = d[0] * true_up[0] + d[1] * true_up[1] + d[2] * true_up[2]
    zc = d[0] * forward[0] + d[1] * forward[1] + d[2] * forward[2]
    if zc <= 1e-6:
        return None
    fov_rad = math.radians(fov_horizontal_deg)
    tan_half = math.tan(fov_rad / 2.0)
    aspect = width_px / height_px
    ndc_x = (xc / zc) / tan_half
    ndc_y = (yc / zc) * aspect / tan_half
    px = (ndc_x + 1.0) / 2.0 * width_px
    py = (1.0 - ndc_y) / 2.0 * height_px
    return float(px), float(py)


def camera_depth_m(
    *,
    eye: tuple[float, float, float],
    target: tuple[float, float, float],
    up: tuple[float, float, float],
    point_m: tuple[float, float, float],
) -> float | None:
    """Camera-space depth (z-forward) of a world point. None if behind camera."""
    forward, _, _ = renderer_camera_basis(eye, target, up)
    d = (
        point_m[0] - eye[0],
        point_m[1] - eye[1],
        point_m[2] - eye[2],
    )
    zc = d[0] * forward[0] + d[1] * forward[1] + d[2] * forward[2]
    if zc <= 1e-6:
        return None
    return float(zc)


# ---------------------------------------------------------------------------
# Pre-render gate
# ---------------------------------------------------------------------------


def run_pre_render_gate(
    *,
    package: Any,
    config: QualityGateConfigV1,
    result: QualityGateResult,
) -> None:
    """Deterministic pre-render validation of a compiled render package.

    Validates camera, ID mappings, furniture authority matrices, and quality
    expectation references. Does NOT duplicate compiler domain checks — only
    adds cross-stage verification the compiler cannot perform.
    """
    _check_camera(package, config, result)
    _check_id_mappings(package, result)
    _check_furniture_authority(package, result)
    _check_furniture_collision(package, result)
    _check_quality_expectations(package, result)


def _check_camera(package: Any, config: QualityGateConfigV1, result: QualityGateResult) -> None:
    cam = package.camera
    check_id = "pre.camera"
    issues: list[tuple[QualityIssueCode, str]] = []

    for name, value in [
        ("eye.x", cam.eye.x), ("eye.y", cam.eye.y), ("eye.z", cam.eye.z),
        ("target.x", cam.target.x), ("target.y", cam.target.y), ("target.z", cam.target.z),
        ("up.x", cam.up.x), ("up.y", cam.up.y), ("up.z", cam.up.z),
    ]:
        if not math.isfinite(value):
            issues.append(
                (
                    QualityIssueCode.CAMERA_NON_FINITE,
                    f"camera {name} is non-finite: {value}",
                )
            )

    if cam.near_m <= 0 or cam.far_m <= cam.near_m:
        issues.append(
            (
                QualityIssueCode.CAMERA_CLIP_INVALID,
                f"camera clip invalid: near={cam.near_m}, far={cam.far_m}",
            )
        )

    # Check basis degeneracy
    eye = (cam.eye.x, cam.eye.y, cam.eye.z)
    target = (cam.target.x, cam.target.y, cam.target.z)
    up = (cam.up.x, cam.up.y, cam.up.z)
    forward, right, true_up = renderer_camera_basis(eye, target, up)
    if right == (0.0, 0.0, 0.0) or true_up == (0.0, 0.0, 0.0):
        issues.append(
            (
                QualityIssueCode.CAMERA_BASIS_DEGENERATE,
                "camera basis degenerate: forward parallel to up",
            )
        )

    if issues:
        for code, issue in issues:
            result.add_fail(check_id, code, issue)
    else:
        result.add_pass(check_id, near_m=cam.near_m, far_m=cam.far_m)


def _check_id_mappings(package: Any, result: QualityGateResult) -> None:
    check_id = "pre.id_mappings"
    sem_codes = set(package.semantic_id_to_code.values())
    inst_codes = set(package.instance_id_to_code.values())

    if len(sem_codes) != len(package.semantic_id_to_code):
        result.add_fail(
            check_id, QualityIssueCode.SEMANTIC_ID_DUPLICATE, "duplicate semantic codes"
        )
        return
    if len(inst_codes) != len(package.instance_id_to_code):
        result.add_fail(
            check_id, QualityIssueCode.INSTANCE_ID_DUPLICATE, "duplicate instance codes"
        )
        return
    if any(c <= 0 for c in sem_codes | inst_codes):
        result.add_fail(check_id, QualityIssueCode.SEMANTIC_ID_DUPLICATE, "non-positive code")
        return

    result.add_pass(check_id, semantic_count=len(sem_codes), instance_count=len(inst_codes))


def _check_furniture_authority(package: Any, result: QualityGateResult) -> None:
    check_id = "pre.furniture_authority"
    issues: list[str] = []

    for inst in package.instances:
        if inst.kind != "furniture" or not inst.required:
            continue
        iid = inst.instance_id

        # Check matrices are finite
        for matrix_name in (
            "source_to_canonical_matrix",
            "canonical_to_world_matrix",
            "source_to_world_matrix",
        ):
            matrix = getattr(inst, matrix_name, None)
            if matrix is None or len(matrix) != 16:
                issues.append(f"{iid}: {matrix_name} missing or wrong length")
                continue
            if not all(math.isfinite(v) for v in matrix):
                issues.append(f"{iid}: {matrix_name} contains non-finite")

        # Check forward vector
        if inst.forward_world is None:
            issues.append(f"{iid}: forward_world missing")

        # Check bounds
        if inst.canonical_bounds_min_m is None or inst.canonical_bounds_max_m is None:
            issues.append(f"{iid}: canonical bounds missing")

        # Verify source_to_world = canonical_to_world × source_to_canonical
        if (
            inst.source_to_canonical_matrix is not None
            and inst.canonical_to_world_matrix is not None
            and inst.source_to_world_matrix is not None
            and len(inst.source_to_canonical_matrix) == 16
            and len(inst.canonical_to_world_matrix) == 16
            and len(inst.source_to_world_matrix) == 16
        ):
            expected = _mat4_mul(
                inst.canonical_to_world_matrix,
                inst.source_to_canonical_matrix,
            )
            max_err = max(
                abs(a - b)
                for a, b in zip(
                    expected, inst.source_to_world_matrix, strict=True
                )
            )
            if max_err > 1e-9:
                issues.append(
                    f"{iid}: source_to_world mismatch "
                    f"(max_err={max_err:.2e})"
                )

        # Verify forward_world matches canonical_to_world × (0,0,1)
        if (
            inst.canonical_to_world_matrix is not None
            and len(inst.canonical_to_world_matrix) == 16
            and inst.forward_world is not None
        ):
            c2w = inst.canonical_to_world_matrix
            actual_fwd = normalize_vec3((c2w[2], c2w[6], c2w[10]))
            declared_fwd = normalize_vec3((
                inst.forward_world.x,
                inst.forward_world.y,
                inst.forward_world.z,
            ))
            dot = sum(
                a * b
                for a, b in zip(actual_fwd, declared_fwd, strict=True)
            )
            if dot < 0.999:
                issues.append(
                    f"{iid}: forward mismatch (dot={dot:.6f})"
                )

        # Verify grounding: floor anchor y ≈ 0
        if (
            inst.canonical_to_world_matrix is not None
            and len(inst.canonical_to_world_matrix) == 16
        ):
            c2w = inst.canonical_to_world_matrix
            floor_y = c2w[7]  # translation y component
            if abs(floor_y) > 0.005:
                issues.append(
                    f"{iid}: not grounded (y={floor_y:.4f}m)"
                )

    if issues:
        for issue in issues:
            code = (
                QualityIssueCode.FURNITURE_FORWARD_MISMATCH
                if "forward" in issue
                else QualityIssueCode.FURNITURE_GROUND_ERROR
                if "grounded" in issue
                else QualityIssueCode.FURNITURE_MATRIX_MISMATCH
                if "mismatch" in issue
                else QualityIssueCode.FURNITURE_MATRIX_NON_FINITE
            )
            result.add_fail(check_id, code, issue)
    else:
        result.add_pass(check_id)


def _check_furniture_collision(
    package: Any, result: QualityGateResult
) -> None:
    """Detect overlapping furniture using OBB/SAT in the XZ plane."""
    check_id = "pre.furniture_collision"
    furniture = [
        inst
        for inst in package.instances
        if inst.kind == "furniture"
        and inst.required
        and inst.canonical_bounds_min_m is not None
        and inst.canonical_bounds_max_m is not None
        and inst.canonical_to_world_matrix is not None
        and len(inst.canonical_to_world_matrix or []) == 16
    ]
    if len(furniture) < 2:
        result.add_skip(check_id, "fewer than 2 furniture")
        return

    def _xz_obb(inst: Any) -> list[tuple[float, float]] | None:
        """Extract XZ footprint as 4 corners (OBB)."""
        c2w = inst.canonical_to_world_matrix
        bmin = inst.canonical_bounds_min_m
        bmax = inst.canonical_bounds_max_m
        # 4 corners at floor level (y = bmin.y)
        corners_3d = [
            (bmin.x, bmin.y, bmin.z),
            (bmax.x, bmin.y, bmin.z),
            (bmax.x, bmin.y, bmax.z),
            (bmin.x, bmin.y, bmax.z),
        ]
        xz = []
        for cx, cy, cz in corners_3d:
            wx = (
                c2w[0] * cx + c2w[1] * cy
                + c2w[2] * cz + c2w[3]
            )
            wz = (
                c2w[8] * cx + c2w[9] * cy
                + c2w[10] * cz + c2w[11]
            )
            xz.append((wx, wz))
        return xz

    def _sat_overlap(
        poly_a: list[tuple[float, float]],
        poly_b: list[tuple[float, float]],
    ) -> bool:
        """SAT test for two convex polygons in 2D."""
        for poly in (poly_a, poly_b):
            n = len(poly)
            for i in range(n):
                x0, z0 = poly[i]
                x1, z1 = poly[(i + 1) % n]
                # Edge normal (perpendicular)
                axis = (-(z1 - z0), x1 - x0)
                length = math.hypot(axis[0], axis[1])
                if length < 1e-12:
                    continue
                axis = (axis[0] / length, axis[1] / length)
                proj_a = [
                    p[0] * axis[0] + p[1] * axis[1]
                    for p in poly_a
                ]
                proj_b = [
                    p[0] * axis[0] + p[1] * axis[1]
                    for p in poly_b
                ]
                if max(proj_a) < min(proj_b) or max(proj_b) < min(proj_a):
                    return False  # separating axis found
        return True  # no separating axis → overlap

    obbs = []
    for inst in furniture:
        obb = _xz_obb(inst)
        if obb is not None:
            obbs.append((inst.instance_id, obb))

    collisions: list[str] = []
    for i in range(len(obbs)):
        for j in range(i + 1, len(obbs)):
            id_a, poly_a = obbs[i]
            id_b, poly_b = obbs[j]
            if _sat_overlap(poly_a, poly_b):
                collisions.append(f"{id_a} ↔ {id_b}")

    if collisions:
        for c in collisions:
            result.add_fail(
                check_id,
                QualityIssueCode.FURNITURE_RELATION_ERROR,
                f"collision: {c}",
            )
    else:
        n_pairs = len(obbs) * (len(obbs) - 1) // 2
        result.add_pass(check_id, pairs=n_pairs)


def _check_quality_expectations(package: Any, result: QualityGateResult) -> None:
    check_id = "pre.quality_expectations"
    expected = package.expected
    issues: list[str] = []

    has_expectations = (
        expected.sample_points
        or expected.opening_projections
        or expected.visible_instance_min_pixels
    )
    if has_expectations and not expected.quality_expectation_version:
        issues.append("missing quality_expectation_version")

    # Verify sample point references exist in ID mappings
    for sp in expected.sample_points:
        if sp.expected_semantic_id not in package.semantic_id_to_code:
            issues.append(f"sample {sp.sample_id}: semantic_id not in mapping")
        if sp.expected_instance_id not in package.instance_id_to_code:
            issues.append(f"sample {sp.sample_id}: instance_id not in mapping")

    # Verify opening projection references
    for op in expected.opening_projections:
        if op.semantic_id not in package.semantic_id_to_code:
            issues.append(f"opening {op.opening_id}: semantic_id not in mapping")

    # Verify instance min pixels references
    for iid in expected.visible_instance_min_pixels:
        if iid not in package.instance_id_to_code:
            issues.append(f"min_pixels {iid}: instance_id not in mapping")

    if issues:
        for issue in issues:
            code = (
                QualityIssueCode.SAMPLE_POINT_INVALID
                if "sample" in issue
                else QualityIssueCode.OPENING_PROJECTION_INVALID
                if "opening" in issue
                else QualityIssueCode.SAMPLE_POINT_INVALID
            )
            result.add_fail(check_id, code, issue)
    else:
        result.add_pass(
            check_id,
            sample_points=len(expected.sample_points),
            opening_projections=len(expected.opening_projections),
            min_pixels_entries=len(expected.visible_instance_min_pixels),
        )


# ---------------------------------------------------------------------------
# Post-render gate
# ---------------------------------------------------------------------------


def run_post_render_gate(
    *,
    package: Any,
    bundle: Any,
    config: QualityGateConfigV1,
    result: QualityGateResult,
) -> None:
    """Deterministic post-render validation of a PBR frame bundle.

    Validates bundle integrity, image delivery quality, G-buffer correctness,
    structure reconciliation (sample points, openings, furniture visibility),
    and protect mask. All checks are mechanical — no VLM, no network.
    """
    _check_bundle_integrity(bundle, config, result)
    _check_image_delivery(bundle, config, result)
    _check_gbuffer(bundle, config, result)
    _check_sample_points(package, bundle, config, result)
    _check_opening_projections(package, bundle, config, result)
    _check_furniture_visibility(package, bundle, config, result)
    _check_id_coverage(package, bundle, config, result)
    _check_protect_mask(package, bundle, config, result)


def _check_bundle_integrity(
    bundle: Any, config: QualityGateConfigV1, result: QualityGateResult
) -> None:
    """Verify all six output files are present, correctly sized, and hash-verified."""
    from app.integrations.scene_renderer.base import FRAME_BUNDLE_FILES

    check_id = "post.bundle_integrity"
    manifest = bundle.manifest
    issues: list[str] = []

    for name in FRAME_BUNDLE_FILES:
        if name not in bundle.files:
            issues.append(f"missing file: {name}")
            continue
        blob = bundle.files[name]
        output = manifest.output_files.get(name)
        if output is None:
            issues.append(f"missing manifest entry: {name}")
            continue
        if len(blob) != output.byte_size:
            issues.append(f"{name}: byte_size {len(blob)} != {output.byte_size}")
        if sha256_hex(blob) != output.sha256:
            issues.append(f"{name}: sha256 mismatch")

    if issues:
        for issue in issues:
            code = (
                QualityIssueCode.BUNDLE_FILE_MISSING
                if "missing" in issue
                else QualityIssueCode.BUNDLE_FILE_SIZE_MISMATCH
                if "byte_size" in issue
                else QualityIssueCode.BUNDLE_FILE_HASH_MISMATCH
            )
            result.add_fail(check_id, code, issue)
    else:
        result.add_pass(check_id)


def _check_image_delivery(
    bundle: Any, config: QualityGateConfigV1, result: QualityGateResult
) -> None:
    """Verify pbr_base.png decodes, has correct size, and passes delivery thresholds."""
    check_id = "post.image_delivery"
    blob = bundle.files.get("pbr_base.png")
    if blob is None:
        result.add_fail(check_id, QualityIssueCode.IMAGE_EMPTY, "pbr_base.png missing")
        return
    if len(blob) == 0:
        result.add_fail(check_id, QualityIssueCode.IMAGE_EMPTY, "pbr_base.png empty")
        return

    # Decode
    try:
        from PIL import Image

        with Image.open(BytesIO(blob)) as img:
            img.load()
            actual_size = img.size
    except Exception as exc:
        result.add_fail(check_id, QualityIssueCode.IMAGE_DECODE_FAILED, f"decode failed: {exc}")
        return

    # Size check
    expected_w = bundle.manifest.width_px
    expected_h = bundle.manifest.height_px
    if actual_size != (expected_w, expected_h):
        result.add_fail(
            check_id,
            QualityIssueCode.IMAGE_SIZE_MISMATCH,
            f"size {actual_size} != ({expected_w}, {expected_h})",
        )
        return

    # Luma stats
    stats = compute_image_luma_stats(blob)
    if stats is None:
        result.add_fail(check_id, QualityIssueCode.IMAGE_DECODE_FAILED, "luma stats failed")
        return

    issues: list[str] = []

    # Blank detection (reusing BasicQualityChecker baseline)
    if (
        stats["gray_variance"] < config.blank_min_variance
        or stats["single_color_ratio"] > config.blank_max_single_color_ratio
    ):
        issues.append(
            f"blank/solid: variance={stats['gray_variance']:.1f} < {config.blank_min_variance}, "
            f"single_color={stats['single_color_ratio']:.3f} "
            f"> {config.blank_max_single_color_ratio}"
        )

    # Non-empty fraction
    if stats["nonempty_frac"] < config.exposure_min_nonempty_frac:
        issues.append(
            f"nonempty_frac={stats['nonempty_frac']:.4f} < {config.exposure_min_nonempty_frac}"
        )

    # Exposure
    if stats["mean_luma"] < config.exposure_min_mean_luma:
        issues.append(
            f"too dark: mean_luma={stats['mean_luma']:.3f} < {config.exposure_min_mean_luma}"
        )
    if stats["mean_luma"] > config.exposure_max_mean_luma:
        issues.append(
            f"too bright: mean_luma={stats['mean_luma']:.3f} > {config.exposure_max_mean_luma}"
        )

    # Dynamic range
    if stats["dynamic_range"] < config.exposure_min_dynamic_range:
        issues.append(
            f"flat: dynamic_range={stats['dynamic_range']:.4f} "
            f"< {config.exposure_min_dynamic_range}"
        )

    # Dark/bright clip
    if stats["dark_clip_ratio"] > config.exposure_dark_clip_ratio:
        issues.append(
            f"dark_clip={stats['dark_clip_ratio']:.3f} > {config.exposure_dark_clip_ratio}"
        )
    if stats["bright_clip_ratio"] > config.exposure_bright_clip_ratio:
        issues.append(
            f"bright_clip={stats['bright_clip_ratio']:.3f} > {config.exposure_bright_clip_ratio}"
        )

    if issues:
        for issue in issues:
            code = (
                QualityIssueCode.IMAGE_BLANK
                if "blank" in issue
                else QualityIssueCode.IMAGE_EXPOSURE_DARK
                if "dark" in issue
                else QualityIssueCode.IMAGE_EXPOSURE_BRIGHT
                if "bright" in issue
                else QualityIssueCode.IMAGE_DYNAMIC_RANGE_LOW
            )
            result.add_fail(check_id, code, issue, **stats)
    else:
        result.add_pass(check_id, **stats)


def _check_gbuffer(bundle: Any, config: QualityGateConfigV1, result: QualityGateResult) -> None:
    """Verify G-buffer integrity: length, NaN/Inf, depth range, normal length, unknown codes."""
    check_id = "post.gbuffer"
    manifest = bundle.manifest
    w, h = manifest.width_px, manifest.height_px
    pixels = w * h
    issues: list[str] = []

    # Buffer length checks
    for name, expected_len in [
        ("depth-f32le.bin", pixels * 4),
        ("normal-world-f32le.bin", pixels * 3 * 4),
        ("semantic-u32le.bin", pixels * 4),
        ("instance-u32le.bin", pixels * 4),
    ]:
        blob = bundle.files.get(name)
        if blob is None:
            issues.append(f"{name}: missing")
            continue
        if len(blob) != expected_len:
            issues.append(f"{name}: length {len(blob)} != {expected_len}")

    # Depth checks
    depth_blob = bundle.files.get("depth-f32le.bin")
    if depth_blob and len(depth_blob) == pixels * 4:
        values = struct.unpack(f"<{pixels}f", depth_blob)
        miss = manifest.depth_miss_value
        non_miss = [v for v in values if abs(v - miss) > 1e-12]
        if not non_miss:
            issues.append("depth: entirely miss value (all background)")
        else:
            out_of_range = [
                v for v in non_miss if v < config.depth_near_m or v > config.depth_far_m
            ]
            if out_of_range:
                issues.append(
                    f"depth: {len(out_of_range)} values outside "
                    f"[{config.depth_near_m}, {config.depth_far_m}]"
                )
        if any(not math.isfinite(v) for v in values):
            issues.append("depth: contains NaN/Inf")

    # Normal checks
    normal_blob = bundle.files.get("normal-world-f32le.bin")
    if normal_blob and len(normal_blob) == pixels * 3 * 4:
        values = struct.unpack(f"<{pixels * 3}f", normal_blob)
        if any(not math.isfinite(v) for v in values):
            issues.append("normal: contains NaN/Inf")
        if all(abs(v) < 1e-12 for v in values):
            issues.append("normal: entirely zero (all background)")
        else:
            # Check normal lengths for non-background pixels
            bg = manifest.normal_background
            bad_length = 0
            for i in range(0, len(values), 3):
                nx, ny, nz = values[i], values[i + 1], values[i + 2]
                if abs(nx - bg[0]) < 1e-6 and abs(ny - bg[1]) < 1e-6 and abs(nz - bg[2]) < 1e-6:
                    continue
                length = math.sqrt(nx * nx + ny * ny + nz * nz)
                if length < config.normal_length_min or length > config.normal_length_max:
                    bad_length += 1
            if bad_length > 0:
                issues.append(f"normal: {bad_length} pixels with invalid length")

    # Unknown code checks
    for name, code_map in [
        ("semantic-u32le.bin", manifest.code_to_semantic_id),
        ("instance-u32le.bin", manifest.code_to_instance_id),
    ]:
        blob = bundle.files.get(name)
        if blob and len(blob) == pixels * 4:
            counts = count_buffer_pixels(blob)
            unknown = [code for code in counts if code not in code_map]
            if unknown:
                issues.append(f"{name}: {len(unknown)} unknown codes: {unknown[:5]}")

    if issues:
        for issue in issues:
            code = (
                QualityIssueCode.GBUFFER_NON_FINITE
                if "NaN" in issue
                else QualityIssueCode.DEPTH_ALL_BACKGROUND
                if "entirely miss" in issue
                else QualityIssueCode.DEPTH_OUT_OF_RANGE
                if "outside" in issue
                else QualityIssueCode.NORMAL_ALL_ZERO
                if "entirely zero" in issue
                else QualityIssueCode.NORMAL_LENGTH_INVALID
                if "invalid length" in issue
                else QualityIssueCode.SEMANTIC_UNKNOWN_CODE
                if "semantic" in issue
                else QualityIssueCode.INSTANCE_UNKNOWN_CODE
                if "instance" in issue
                else QualityIssueCode.GBUFFER_LENGTH_MISMATCH
            )
            result.add_fail(check_id, code, issue)
    else:
        result.add_pass(check_id)


def _check_sample_points(
    package: Any, bundle: Any, config: QualityGateConfigV1, result: QualityGateResult
) -> None:
    """Reconcile sample points against G-buffer."""
    check_id = "post.sample_points"
    expected = package.expected
    if not expected.sample_points:
        result.add_fail(
            check_id,
            QualityIssueCode.SAMPLE_POINT_INVALID,
            "no sample points; structure reconciliation impossible",
        )
        return

    manifest = bundle.manifest
    w, h = manifest.width_px, manifest.height_px
    sem = bundle.files.get("semantic-u32le.bin")
    inst = bundle.files.get("instance-u32le.bin")
    depth = bundle.files.get("depth-f32le.bin")
    normal = bundle.files.get("normal-world-f32le.bin")

    if not all([sem, inst, depth, normal]):
        result.add_fail(
            check_id, QualityIssueCode.GBUFFER_LENGTH_MISMATCH, "missing G-buffer files"
        )
        return

    code_to_sem = {int(k): v for k, v in manifest.code_to_semantic_id.items()}
    code_to_inst = {int(k): v for k, v in manifest.code_to_instance_id.items()}
    border = config.sample_border_exclude_px

    checked = 0
    id_ok = 0
    issues: list[str] = []

    for sp in expected.sample_points:
        if _in_border_px(sp.x_px, sp.y_px, w, h, border):
            continue
        x, y = int(math.floor(sp.x_px)), int(math.floor(sp.y_px))
        if x < 0 or y < 0 or x >= w or y >= h:
            issues.append(f"{sp.sample_id}: out of bounds ({x}, {y})")
            continue
        checked += 1
        idx = y * w + x

        sc = struct.unpack_from("<I", sem, idx * 4)[0]
        ic = struct.unpack_from("<I", inst, idx * 4)[0]
        got_sem = code_to_sem.get(sc)
        got_inst = code_to_inst.get(ic)

        if got_sem == sp.expected_semantic_id and got_inst == sp.expected_instance_id:
            id_ok += 1
        else:
            issues.append(
                f"{sp.sample_id}: id mismatch (sem: {got_sem} != {sp.expected_semantic_id}, "
                f"inst: {got_inst} != {sp.expected_instance_id})"
            )

        # Depth check
        if sp.expected_depth_m is not None:
            got_d = struct.unpack_from("<f", depth, idx * 4)[0]
            tol = sp.depth_tolerance_m
            if abs(got_d - sp.expected_depth_m) > tol:
                issues.append(
                    f"{sp.sample_id}: depth {got_d:.4f} != {sp.expected_depth_m:.4f} (tol={tol})"
                )

        # Normal check
        if sp.expected_normal is not None:
            nx, ny, nz = struct.unpack_from("<3f", normal, idx * 12)
            exp = sp.expected_normal
            dot = max(-1.0, min(1.0, nx * exp.x + ny * exp.y + nz * exp.z))
            ang = math.degrees(math.acos(abs(dot)))
            if ang > sp.normal_tolerance_deg:
                issues.append(
                    f"{sp.sample_id}: normal angle {ang:.3f}° > {sp.normal_tolerance_deg}°"
                )

    if issues:
        for issue in issues:
            code = (
                QualityIssueCode.SAMPLE_OOB
                if "out of bounds" in issue
                else QualityIssueCode.SAMPLE_ID_MISMATCH
                if "id mismatch" in issue
                else QualityIssueCode.SAMPLE_DEPTH_ERROR
                if "depth" in issue
                else QualityIssueCode.SAMPLE_NORMAL_ERROR
            )
            result.add_fail(check_id, code, issue)
    else:
        result.add_pass(
            check_id, checked=checked, id_accuracy=(id_ok / checked) if checked else 1.0
        )


def _check_opening_projections(
    package: Any, bundle: Any, config: QualityGateConfigV1, result: QualityGateResult
) -> None:
    """Reconcile opening projections against instance buffer."""
    check_id = "post.opening_projections"
    expected = package.expected
    if not expected.opening_projections:
        # Compiler determined no openings are visible from this
        # camera angle (behind camera, too small, or clipped).
        result.add_skip(check_id, "no visible opening projections")
        return

    manifest = bundle.manifest
    w, h = manifest.width_px, manifest.height_px
    inst = bundle.files.get("instance-u32le.bin")
    if inst is None or len(inst) != w * h * 4:
        result.add_fail(
            check_id, QualityIssueCode.GBUFFER_LENGTH_MISMATCH, "missing instance buffer"
        )
        return

    inst_codes = struct.unpack(f"<{w * h}I", inst)
    inst_to_code = {str(k): int(v) for k, v in manifest.instance_id_to_code.items()}

    issues: list[str] = []
    for proj in expected.opening_projections:
        code = inst_to_code.get(proj.semantic_id)
        if code is None:
            issues.append(f"opening {proj.opening_id}: no instance code for {proj.semantic_id}")
            continue

        xs: list[int] = []
        ys: list[int] = []
        for idx, ic in enumerate(inst_codes):
            if ic == code:
                xs.append(idx % w)
                ys.append(idx // w)

        if not xs:
            issues.append(f"opening {proj.opening_id}: no visible pixels")
            continue

        got = (float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys)))
        exp = (proj.x0_px, proj.y0_px, proj.x1_px, proj.y1_px)
        tol = proj.tolerance_px

        outside = max(
            exp[0] - tol - got[0],
            exp[1] - tol - got[1],
            got[2] - (exp[2] + tol),
            got[3] - (exp[3] + tol),
            0.0,
        )
        exp_area = max(1.0, (exp[2] - exp[0] + 1.0) * (exp[3] - exp[1] + 1.0))
        visible_frac = len(xs) / exp_area

        if outside > config.opening_eps_px or visible_frac < config.opening_min_visible_frac:
            issues.append(
                f"opening {proj.opening_id}: outside={outside:.1f}px, "
                f"visible_frac={visible_frac:.3f}"
            )

    if issues:
        for issue in issues:
            code = (
                QualityIssueCode.OPENING_NOT_VISIBLE
                if "no visible" in issue or "no instance" in issue
                else QualityIssueCode.OPENING_PROJECTION_ERROR
            )
            result.add_fail(check_id, code, issue)
    else:
        result.add_pass(check_id, openings=len(expected.opening_projections))


def _check_furniture_visibility(
    package: Any, bundle: Any, config: QualityGateConfigV1, result: QualityGateResult
) -> None:
    """Verify required furniture meets per-instance minimum visible pixels."""
    check_id = "post.furniture_visibility"
    expected = package.expected
    manifest = bundle.manifest
    w, h = manifest.width_px, manifest.height_px
    inst = bundle.files.get("instance-u32le.bin")

    if inst is None or len(inst) != w * h * 4:
        result.add_fail(
            check_id, QualityIssueCode.GBUFFER_LENGTH_MISMATCH, "missing instance buffer"
        )
        return

    counts = count_buffer_pixels(inst)
    inst_to_code = {v: int(k) for k, v in manifest.code_to_instance_id.items()}

    issues: list[str] = []
    metrics: dict[str, Any] = {}

    # Check manifest rendered list
    rendered_set = set(manifest.rendered_furniture_instance_ids)
    required_set = set(expected.required_furniture_instance_ids)
    missing_rendered = sorted(required_set - rendered_set)
    if missing_rendered:
        issues.append(f"required furniture not in manifest rendered list: {missing_rendered}")

    # Check per-instance visibility
    for iid in sorted(required_set):
        code = inst_to_code.get(iid)
        pixel_count = counts.get(code, 0) if code is not None else 0
        min_pixels = expected.visible_instance_min_pixels.get(
            iid, config.furniture_absolute_min_pixels
        )
        metrics[iid] = pixel_count
        if pixel_count < min_pixels:
            issues.append(f"{iid}: {pixel_count} pixels < {min_pixels} minimum")

    if issues:
        for issue in issues:
            code = (
                QualityIssueCode.FURNITURE_MANIFEST_MISMATCH
                if "manifest" in issue
                else QualityIssueCode.FURNITURE_VISIBILITY_TOO_LOW
            )
            result.add_fail(check_id, code, issue)
    else:
        result.add_pass(check_id, **metrics)


def _check_id_coverage(
    package: Any, bundle: Any, config: QualityGateConfigV1, result: QualityGateResult
) -> None:
    """Verify required furniture IDs are present in buffers.

    Only required furniture instances cause hard failures when absent.
    Structure IDs (walls, floor, ceiling) depend on camera viewpoint —
    walls behind the camera legitimately produce no pixels in real
    Blender rendering, so their absence is recorded as metrics only.
    """
    check_id = "post.id_coverage"
    expected = package.expected
    manifest = bundle.manifest
    w, h = manifest.width_px, manifest.height_px
    sem = bundle.files.get("semantic-u32le.bin")
    inst = bundle.files.get("instance-u32le.bin")

    if sem is None or inst is None:
        result.add_fail(
            check_id, QualityIssueCode.GBUFFER_LENGTH_MISMATCH, "missing buffers"
        )
        return
    if len(sem) != w * h * 4 or len(inst) != w * h * 4:
        result.add_fail(
            check_id,
            QualityIssueCode.GBUFFER_LENGTH_MISMATCH,
            "buffer length mismatch",
        )
        return

    sem_counts = count_buffer_pixels(sem)
    inst_counts = count_buffer_pixels(inst)
    code_to_sem = {int(k): v for k, v in manifest.code_to_semantic_id.items()}
    code_to_inst = {int(k): v for k, v in manifest.code_to_instance_id.items()}

    present_sem = {code_to_sem[c] for c in sem_counts if c in code_to_sem}
    present_inst = {code_to_inst[c] for c in inst_counts if c in code_to_inst}

    # Hard fail only on required furniture IDs
    required_furniture = set(expected.required_furniture_instance_ids)
    missing_furniture = sorted(required_furniture - present_inst)

    # Structure IDs: record absence as metrics, not hard fail
    required_sem = set(expected.visible_semantic_ids)
    required_inst = set(expected.visible_instance_ids)
    furniture_sem_ids = required_furniture
    missing_structure_sem = sorted(
        (required_sem - present_sem) - furniture_sem_ids
    )
    missing_structure_inst = sorted(
        (required_inst - present_inst) - required_furniture
    )

    if missing_furniture:
        result.add_fail(
            check_id,
            QualityIssueCode.INSTANCE_COVERAGE_MISSING,
            f"required furniture missing: {missing_furniture}",
        )
    else:
        result.add_pass(
            check_id,
            semantic=len(present_sem),
            instance=len(present_inst),
            missing_structure_sem=len(missing_structure_sem),
            missing_structure_inst=len(missing_structure_inst),
        )


def _check_protect_mask(
    package: Any,
    bundle: Any,
    config: QualityGateConfigV1,
    result: QualityGateResult,
) -> None:
    """Verify protect mask decodes, is binary, and reconciles with semantic buffer.

    Reconstructs the expected protect region from the semantic buffer using
    the protected semantic ID set and dilation rules, then compares.
    """
    check_id = "post.protect_mask"
    blob = bundle.files.get("protect-mask.png")
    if blob is None:
        result.add_fail(
            check_id,
            QualityIssueCode.BUNDLE_FILE_MISSING,
            "protect-mask.png missing",
        )
        return

    try:
        from PIL import Image

        with Image.open(BytesIO(blob)) as img:
            img.load()
            actual_size = img.size
            gray = img.convert("L")
            data = list(gray.getdata())
    except Exception as exc:
        result.add_fail(
            check_id,
            QualityIssueCode.PROTECT_MASK_DECODE_FAILED,
            f"decode failed: {exc}",
        )
        return

    w = bundle.manifest.width_px
    h = bundle.manifest.height_px
    if actual_size != (w, h):
        result.add_fail(
            check_id,
            QualityIssueCode.PROTECT_MASK_SIZE_MISMATCH,
            f"size {actual_size} != {(w, h)}",
        )
        return

    allowed = set(config.protect_mask_allowed_values)
    unique_values = set(data)
    non_binary = unique_values - allowed
    if non_binary:
        result.add_fail(
            check_id,
            QualityIssueCode.PROTECT_MASK_NON_BINARY,
            f"non-allowed values: {sorted(non_binary)[:10]}",
        )
        return

    # Reconcile with semantic buffer: reconstruct expected protect region
    sem = bundle.files.get("semantic-u32le.bin")
    if sem is not None and len(sem) == w * h * 4:
        # Determine protected semantic IDs from package instances
        protect_sem_ids: set[str] = set()
        for inst in package.instances:
            extras = getattr(inst, "extras", {}) or {}
            if extras.get("protect", False):
                protect_sem_ids.add(inst.semantic_id)

        code_to_sem = {
            int(k): v
            for k, v in bundle.manifest.code_to_semantic_id.items()
        }
        sem_codes = struct.unpack(f"<{w * h}I", sem)

        # Build expected mask from semantic buffer
        expected_mask = [0] * (w * h)
        for idx, code in enumerate(sem_codes):
            if code == 0:
                continue
            sid = code_to_sem.get(code)
            if sid is not None and sid in protect_sem_ids:
                expected_mask[idx] = 255

        # Apply dilation per manifest rules
        dilate_px = bundle.manifest.protect_dilate_px
        if dilate_px > 0 and any(v == 255 for v in expected_mask):
            dilated = expected_mask[:]
            for y in range(h):
                for x in range(w):
                    if expected_mask[y * w + x] != 255:
                        continue
                    for dy in range(-dilate_px, dilate_px + 1):
                        for dx in range(-dilate_px, dilate_px + 1):
                            nx, ny = x + dx, y + dy
                            if 0 <= nx < w and 0 <= ny < h:
                                dilated[ny * w + nx] = 255
            expected_mask = dilated

        # Rule version check
        manifest_rule = bundle.manifest.protect_mask_rule_version
        config_rule = config.protect_mask_rule_version
        package_rule = getattr(
            package, "protect_mask_rule_version", ""
        )
        if manifest_rule != config_rule or manifest_rule != package_rule:
            result.add_fail(
                check_id,
                QualityIssueCode.PROTECT_MASK_NON_BINARY,
                f"rule version mismatch: manifest={manifest_rule} "
                f"config={config_rule} package={package_rule}",
            )
            return

        # Bidirectional compare
        expected_protected = sum(
            1 for v in expected_mask if v == 255
        )
        actual_protected = sum(1 for v in data if v == 255)
        missing_protect = sum(
            1
            for exp, act in zip(expected_mask, data, strict=True)
            if exp == 255 and act == 0
        )
        unexpected_protect = sum(
            1
            for exp, act in zip(expected_mask, data, strict=True)
            if exp == 0 and act == 255
        )
        # Allow 0.1% tolerance for dilation edge rounding
        missing_tolerance = max(
            1, int(expected_protected * 0.001)
        )
        if expected_protected > 0 and missing_protect > missing_tolerance:
            result.add_fail(
                check_id,
                QualityIssueCode.PROTECT_MASK_NON_BINARY,
                f"protect mask missing {missing_protect}/"
                f"{expected_protected} expected protected pixels",
                expected_protected=expected_protected,
                actual_protected=actual_protected,
                missing=missing_protect,
            )
            return
        max_unexpected = (
            expected_protected * config.protect_mask_unexpected_ratio
            + config.protect_mask_unexpected_abs
        )
        if unexpected_protect > max_unexpected:
            result.add_fail(
                check_id,
                QualityIssueCode.PROTECT_MASK_NON_BINARY,
                f"protect mask has {unexpected_protect} "
                f"unexpected protected pixels",
                expected_protected=expected_protected,
                actual_protected=actual_protected,
                unexpected=unexpected_protect,
            )
            return

        result.add_pass(
            check_id,
            protected_pixels=actual_protected,
            expected_protected=expected_protected,
            protect_semantic_ids=sorted(protect_sem_ids),
            protect_mask_rule_version=manifest_rule,
            protect_dilate_px=dilate_px,
        )
    else:
        result.add_pass(
            check_id,
            protected_pixels=sum(1 for v in data if v == 255),
        )


def _in_border_px(x: float, y: float, w: int, h: int, border: int) -> bool:
    return x < border or y < border or x >= w - border or y >= h - border


def _mat4_mul(
    a: list[float] | tuple[float, ...], b: list[float] | tuple[float, ...]
) -> tuple[float, ...]:
    return tuple(
        sum(a[row * 4 + k] * b[k * 4 + col] for k in range(4))
        for row in range(4)
        for col in range(4)
    )


def count_buffer_pixels(buffer: bytes, *, channels: int = 1) -> dict[int, int]:
    """Count non-zero code occurrences in a u32le buffer."""
    from collections import Counter

    if not buffer or len(buffer) % (4 * channels) != 0:
        return {}
    pixel_count = len(buffer) // (4 * channels)
    counts: Counter[int] = Counter()
    for i in range(pixel_count):
        code = struct.unpack_from("<I", buffer, i * 4 * channels)[0]
        if code != 0:
            counts[code] += 1
    return dict(counts)


def compute_image_luma_stats(
    image_bytes: bytes,
) -> dict[str, float] | None:
    """Compute sRGB luma statistics for PBR quality checks.

    Returns None if the image cannot be decoded.
    Fixed color space (sRGB) and scaling to avoid Pillow/platform defaults.
    """
    try:
        from PIL import Image

        with Image.open(BytesIO(image_bytes)) as img:
            rgb = img.convert("RGB")
            raw = rgb.tobytes()
    except Exception:  # noqa: BLE001
        return None

    pixel_count = len(raw) // 3
    if pixel_count == 0:
        return None

    lumas: list[float] = []
    nonempty = 0
    dark_clip = 0
    bright_clip = 0
    for i in range(0, len(raw), 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        luma = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
        if luma <= 0.02:
            dark_clip += 1
        elif luma >= 0.98:
            bright_clip += 1
            lumas.append(luma)
            nonempty += 1
        else:
            lumas.append(luma)
            nonempty += 1

    nonempty_frac = nonempty / pixel_count

    mean_luma = sum(lumas) / len(lumas) if lumas else 0.0
    dynamic_range = (max(lumas) - min(lumas)) if lumas else 0.0

    # Gray-scale variance for blank detection (histogram-based, matching BasicQualityChecker)
    try:
        from PIL import Image as PILImage

        with PILImage.open(BytesIO(image_bytes)) as img:
            histogram = img.convert("L").histogram()
        total = sum(histogram)
        mean_gray = sum(v * c for v, c in enumerate(histogram)) / total if total else 0
        variance = (
            sum(c * (v - mean_gray) ** 2 for v, c in enumerate(histogram)) / total
            if total
            else 0
        )
        single_color_ratio = max(histogram) / total if total else 1.0
    except Exception:  # noqa: BLE001
        variance = 0.0
        single_color_ratio = 1.0

    return {
        "mean_luma": mean_luma,
        "dynamic_range": dynamic_range,
        "nonempty_frac": nonempty_frac,
        "dark_clip_ratio": dark_clip / pixel_count,
        "bright_clip_ratio": bright_clip / pixel_count,
        "gray_variance": variance,
        "single_color_ratio": single_color_ratio,
    }
