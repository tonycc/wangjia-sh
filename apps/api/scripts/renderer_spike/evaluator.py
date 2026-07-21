"""Independent frame-bundle evaluator for RENDER-001 (structure / G-buffer / PBR gates)."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any

from PIL import Image

from app.domains.rendering.perspective import Camera, to_camera_space
from scripts.renderer_spike.contracts import (
    FRAME_BUNDLE_FILES,
    SpikeError,
    SpikeErrorCode,
    SpikeExpectedV1,
    SpikeFrameBundleV1,
    SpikeOpeningProjectionV1,
    SpikeSamplePointV1,
    SpikeScenePackageV1,
    SpikeVec3V1,
)
from scripts.renderer_spike.furniture_authority import (
    CANONICAL_FRAME_VERSION,
    multiply_matrix,
    transform_point,
    transform_vector,
)

BORDER_EXCLUDE_PX = 2
OPENING_PROJ_TOL_PX = 2.0
OPENING_PROJ_EPS_PX = 0.5
OPENING_MIN_VISIBLE_FRAC = 0.5
OPENING_FULL_VISIBLE_FRAC = 0.95
DEPTH_TOL_M = 0.005
NORMAL_TOL_DEG = 1.0
PROTECT_MASK_RULE_VERSION = "protect-v1"
PROTECT_DILATE_PX = 1

# PBR auto quality bands (sRGB luma on non-near-black pixels)
PBR_MIN_MEAN_LUMA = 0.05
PBR_MAX_MEAN_LUMA = 0.95
PBR_MIN_DYNAMIC_RANGE = 0.02
PBR_MIN_NONEMPTY_FRAC = 0.02


@dataclass(frozen=True)
class EvalIssue:
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EvalReport:
    ok: bool
    hard_gate_passed: bool
    issues: list[EvalIssue]
    metrics: dict[str, Any]


def _camera_from_package(package: SpikeScenePackageV1) -> Camera:
    cam = package.camera
    return Camera(
        eye=(cam.eye.x, cam.eye.y, cam.eye.z),
        target=(cam.target.x, cam.target.y, cam.target.z),
        up=(cam.up.x, cam.up.y, cam.up.z),
        fov_horizontal_rad=math.radians(cam.horizontal_fov_deg),
        width=cam.width_px,
        height=cam.height_px,
    )


def _normalize(v: tuple[float, float, float]) -> tuple[float, float, float]:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length <= 1e-12:
        return (0.0, 0.0, 0.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def _cross(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def renderer_camera_basis(
    camera: Camera,
) -> tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]:
    """Right-handed basis matching glTF / Three.js lookAt / Blender Y-up spike cameras.

    AI control-map `perspective.camera_basis` is intentionally left-handed
    (up×forward). Spike evaluators must use forward×up so analytical goldens
    agree with both renderer candidates.
    """
    forward = _normalize(
        (
            camera.target[0] - camera.eye[0],
            camera.target[1] - camera.eye[1],
            camera.target[2] - camera.eye[2],
        )
    )
    right = _normalize(_cross(forward, camera.up))
    if right == (0.0, 0.0, 0.0):
        right = _normalize(_cross(forward, (0.0, 0.0, 1.0)))
    true_up = _normalize(_cross(right, forward))
    return forward, right, true_up


def project_world_point_px(
    package: SpikeScenePackageV1, point_m: tuple[float, float, float]
) -> tuple[float, float] | None:
    cam = _camera_from_package(package)
    basis = renderer_camera_basis(cam)
    xc, yc, zc = to_camera_space(point_m, cam, basis)
    if zc <= 1e-6:
        return None
    tan_half = math.tan(cam.fov_horizontal_rad / 2.0)
    aspect = cam.width / cam.height
    ndc_x = (xc / zc) / tan_half
    ndc_y = (yc / zc) * aspect / tan_half
    px = (ndc_x + 1.0) / 2.0 * cam.width
    py = (1.0 - ndc_y) / 2.0 * cam.height
    return float(px), float(py)


def camera_depth_m(
    package: SpikeScenePackageV1, point_m: tuple[float, float, float]
) -> float | None:
    cam = _camera_from_package(package)
    xc, yc, zc = to_camera_space(point_m, cam, renderer_camera_basis(cam))
    del xc, yc
    if zc <= 1e-6:
        return None
    return float(zc)


def build_opening_projection(
    package: SpikeScenePackageV1,
    *,
    opening_id: str,
    semantic_id: str,
    corners_m: list[tuple[float, float, float]],
) -> SpikeOpeningProjectionV1 | None:
    xs: list[float] = []
    ys: list[float] = []
    for corner in corners_m:
        pix = project_world_point_px(package, corner)
        if pix is None:
            continue
        xs.append(pix[0])
        ys.append(pix[1])
    # Require majority of corners in front of the camera so openings behind the
    # eye cannot form clipped phantom bboxes from two silhouette corners.
    if len(xs) < 3:
        return None
    w = package.camera.width_px
    h = package.camera.height_px
    raw_x0 = min(xs)
    raw_y0 = min(ys)
    raw_x1 = max(xs)
    raw_y1 = max(ys)
    if raw_x0 < 0.0 or raw_y0 < 0.0 or raw_x1 > float(w - 1) or raw_y1 > float(h - 1):
        return None
    x0 = raw_x0
    y0 = raw_y0
    x1 = raw_x1
    y1 = raw_y1
    if x1 < x0 or y1 < y0:
        return None
    # Drop thin edge strips that are unstable across engines.
    if (x1 - x0) < 8.0 or (y1 - y0) < 8.0:
        return None
    return SpikeOpeningProjectionV1(
        opening_id=opening_id,
        semantic_id=semantic_id,
        x0_px=x0,
        y0_px=y0,
        x1_px=x1,
        y1_px=y1,
    )


def build_sample_point(
    package: SpikeScenePackageV1,
    *,
    sample_id: str,
    point_m: tuple[float, float, float],
    expected_semantic_id: str,
    expected_instance_id: str,
    expected_normal: tuple[float, float, float] | None,
) -> SpikeSamplePointV1 | None:
    pix = project_world_point_px(package, point_m)
    depth = camera_depth_m(package, point_m)
    if pix is None or depth is None:
        return None
    normal = (
        SpikeVec3V1(x=expected_normal[0], y=expected_normal[1], z=expected_normal[2])
        if expected_normal is not None
        else None
    )
    return SpikeSamplePointV1(
        sample_id=sample_id,
        x_px=pix[0],
        y_px=pix[1],
        expected_semantic_id=expected_semantic_id,
        expected_instance_id=expected_instance_id,
        expected_depth_m=depth,
        expected_normal=normal,
    )


def _in_border(x: float, y: float, width: int, height: int, border: int) -> bool:
    return (
        x < border
        or y < border
        or x >= width - border
        or y >= height - border
    )


def build_protect_mask_png(
    *,
    semantic_u32le: bytes,
    width: int,
    height: int,
    code_to_semantic_id: dict[int, str],
    protect_semantic_ids: set[str],
    dilate_px: int = PROTECT_DILATE_PX,
) -> bytes:
    """Build 8-bit protect mask from semantic ID buffer (shared, candidate-agnostic)."""
    expected = width * height * 4
    if len(semantic_u32le) != expected:
        raise SpikeError(
            SpikeErrorCode.SPIKE_OUTPUT_INVALID,
            f"semantic buffer length {len(semantic_u32le)} != {expected}",
        )
    codes = struct.unpack(f"<{width * height}I", semantic_u32le)
    mask = [0] * (width * height)
    for idx, code in enumerate(codes):
        if code == 0:
            continue
        sid = code_to_semantic_id.get(int(code))
        if sid is not None and sid in protect_semantic_ids:
            mask[idx] = 255
    if dilate_px > 0:
        dilated = mask[:]
        for y in range(height):
            for x in range(width):
                if mask[y * width + x] == 0:
                    continue
                for dy in range(-dilate_px, dilate_px + 1):
                    for dx in range(-dilate_px, dilate_px + 1):
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < width and 0 <= ny < height:
                            dilated[ny * width + nx] = 255
        mask = dilated
    img = Image.new("L", (width, height))
    img.putdata(mask)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def validate_frame_buffers(
    bundle: SpikeFrameBundleV1,
) -> list[EvalIssue]:
    issues: list[EvalIssue] = []
    w = bundle.manifest.width_px
    h = bundle.manifest.height_px
    pixels = w * h

    for name in FRAME_BUNDLE_FILES:
        if name not in bundle.files:
            issues.append(EvalIssue("missing_file", f"missing {name}"))

    # binary buffers
    for name, dtype, channels in (
        ("depth-f32le.bin", "f32", 1),
        ("normal-world-f32le.bin", "f32", 3),
        ("semantic-u32le.bin", "u32", 1),
        ("instance-u32le.bin", "u32", 1),
    ):
        blob = bundle.files.get(name)
        if blob is None:
            continue
        item_size = 4 * channels
        expected_len = pixels * item_size
        if len(blob) != expected_len:
            issues.append(
                EvalIssue(
                    "buffer_length_mismatch",
                    f"{name} length {len(blob)} != {expected_len}",
                    {"dtype": dtype, "channels": channels},
                )
            )
            continue
        if dtype == "f32":
            count = pixels * channels
            values = struct.unpack(f"<{count}f", blob)
            if any(not math.isfinite(v) for v in values):
                issues.append(EvalIssue("non_finite_buffer", f"{name} has NaN/Inf"))
            # reject all-background depth/normal: depth all miss, normals all zero
            if name == "depth-f32le.bin":
                miss = bundle.manifest.depth_miss_value
                if all(abs(v - miss) < 1e-12 for v in values):
                    issues.append(EvalIssue("all_background", "depth is entirely miss value"))
            if name == "normal-world-f32le.bin":
                if all(abs(v) < 1e-12 for v in values):
                    issues.append(EvalIssue("all_background", "normals are entirely zero"))

    # PNG outputs
    for name in ("pbr_base.png", "protect-mask.png"):
        blob = bundle.files.get(name)
        if blob is None:
            continue
        try:
            img = Image.open(BytesIO(blob))
            img.load()
        except Exception as exc:  # noqa: BLE001 - surface decode failures
            issues.append(EvalIssue("png_decode_failed", f"{name}: {exc}"))
            continue
        if img.size != (w, h):
            issues.append(
                EvalIssue(
                    "png_size_mismatch",
                    f"{name} size {img.size} != {(w, h)}",
                )
            )
    return issues


def evaluate_id_coverage(
    bundle: SpikeFrameBundleV1,
    expected: SpikeExpectedV1,
) -> list[EvalIssue]:
    issues: list[EvalIssue] = []
    w = bundle.manifest.width_px
    h = bundle.manifest.height_px
    sem = bundle.files.get("semantic-u32le.bin")
    inst = bundle.files.get("instance-u32le.bin")
    if sem is None or inst is None:
        return issues
    if len(sem) != w * h * 4 or len(inst) != w * h * 4:
        return issues

    sem_codes = struct.unpack(f"<{w * h}I", sem)
    inst_codes = struct.unpack(f"<{w * h}I", inst)
    code_to_sem = {int(k): v for k, v in bundle.manifest.code_to_semantic_id.items()}
    # pydantic may coerce dict keys to str when loaded from JSON
    if code_to_sem and all(isinstance(k, str) for k in code_to_sem):
        code_to_sem = {int(k): v for k, v in code_to_sem.items()}
    code_to_inst = {int(k): v for k, v in bundle.manifest.code_to_instance_id.items()}
    if code_to_inst and all(isinstance(k, str) for k in code_to_inst):
        code_to_inst = {int(k): v for k, v in code_to_inst.items()}

    present_sem: set[str] = set()
    present_inst: set[str] = set()
    unknown_sem = 0
    unknown_inst = 0
    for idx, (sc, ic) in enumerate(zip(sem_codes, inst_codes, strict=True)):
        x = idx % w
        y = idx // w
        if _in_border(x, y, w, h, BORDER_EXCLUDE_PX):
            continue
        if sc != 0:
            sid = code_to_sem.get(sc)
            if sid is None:
                unknown_sem += 1
            else:
                present_sem.add(sid)
        if ic != 0:
            iid = code_to_inst.get(ic)
            if iid is None:
                unknown_inst += 1
            else:
                present_inst.add(iid)

    missing_sem = sorted(set(expected.visible_semantic_ids) - present_sem)
    missing_inst = sorted(set(expected.visible_instance_ids) - present_inst)
    if missing_sem:
        issues.append(
            EvalIssue("missing_semantic_ids", "expected semantic IDs absent", {"ids": missing_sem})
        )
    if missing_inst:
        issues.append(
            EvalIssue("missing_instance_ids", "expected instance IDs absent", {"ids": missing_inst})
        )
    if unknown_sem:
        issues.append(
            EvalIssue("unknown_semantic_codes", f"{unknown_sem} unknown semantic codes")
        )
    if unknown_inst:
        issues.append(
            EvalIssue("unknown_instance_codes", f"{unknown_inst} unknown instance codes")
        )
    return issues


def evaluate_furniture_authority(
    package: SpikeScenePackageV1,
    bundle: SpikeFrameBundleV1,
) -> tuple[list[EvalIssue], dict[str, Any]]:
    """Validate required real LODs, frozen matrices, relations, and visibility."""

    issues: list[EvalIssue] = []
    furniture = {inst.instance_id: inst for inst in package.instances if inst.kind == "furniture"}
    required = set(package.expected.required_furniture_instance_ids)
    rendered = set(bundle.manifest.rendered_furniture_instance_ids)
    missing_rendered = sorted(required - rendered)
    if missing_rendered:
        issues.append(
            EvalIssue(
                "required_furniture_lod_missing",
                "required real furniture LOD did not reach the frame bundle",
                {"ids": missing_rendered},
            )
        )

    for instance_id in sorted(required):
        inst = furniture.get(instance_id)
        if inst is None:
            issues.append(
                EvalIssue(
                    "furniture_authority_missing",
                    f"required furniture instance absent: {instance_id}",
                )
            )
            continue
        matrices = (
            inst.source_to_canonical_matrix,
            inst.world_matrix,
            inst.source_to_world_matrix,
        )
        if (
            inst.canonical_frame_version != CANONICAL_FRAME_VERSION
            or any(matrix is None or len(matrix) != 16 for matrix in matrices)
            or inst.forward_world is None
            or inst.canonical_bounds_min_m is None
            or inst.canonical_bounds_max_m is None
        ):
            issues.append(
                EvalIssue(
                    "furniture_authority_incomplete",
                    f"canonical authority incomplete: {instance_id}",
                )
            )
            continue
        assert inst.source_to_canonical_matrix is not None
        assert inst.world_matrix is not None
        assert inst.source_to_world_matrix is not None
        if any(
            not math.isfinite(value)
            for matrix in matrices
            if matrix is not None
            for value in matrix
        ):
            issues.append(
                EvalIssue(
                    "furniture_matrix_non_finite",
                    f"non-finite furniture matrix: {instance_id}",
                )
            )
            continue
        expected_source_world = multiply_matrix(
            inst.world_matrix, inst.source_to_canonical_matrix
        )
        matrix_error = max(
            abs(a - b)
            for a, b in zip(
                expected_source_world, inst.source_to_world_matrix, strict=True
            )
        )
        if matrix_error > 1e-9:
            issues.append(
                EvalIssue(
                    "furniture_matrix_mismatch",
                    f"source/world matrix mismatch: {instance_id}",
                    {"max_abs_error": matrix_error},
                )
            )
        actual_forward = _normalize(
            transform_vector(inst.world_matrix, (0.0, 0.0, 1.0))
        )
        declared_forward = _normalize(
            (inst.forward_world.x, inst.forward_world.y, inst.forward_world.z)
        )
        forward_dot = sum(
            a * b for a, b in zip(actual_forward, declared_forward, strict=True)
        )
        if forward_dot < 0.999:
            issues.append(
                EvalIssue(
                    "furniture_forward_mismatch",
                    f"canonical front does not match forward_world: {instance_id}",
                    {"dot": forward_dot},
                )
            )
        floor_y = transform_point(inst.world_matrix, (0.0, 0.0, 0.0))[1]
        if abs(floor_y) > 0.005:
            issues.append(
                EvalIssue(
                    "furniture_ground_error",
                    f"floor anchor is not grounded: {instance_id}",
                    {"y_m": floor_y, "tolerance_m": 0.005},
                )
            )

    inst_blob = bundle.files.get("instance-u32le.bin")
    pixel_counts: dict[str, int] = {}
    if inst_blob and len(inst_blob) == bundle.manifest.width_px * bundle.manifest.height_px * 4:
        codes = struct.unpack(
            f"<{bundle.manifest.width_px * bundle.manifest.height_px}I", inst_blob
        )
        code_to_id = {
            int(code): instance_id
            for code, instance_id in bundle.manifest.code_to_instance_id.items()
        }
        for code in codes:
            instance_id = code_to_id.get(int(code))
            if instance_id:
                pixel_counts[instance_id] = pixel_counts.get(instance_id, 0) + 1
    for instance_id, minimum in package.expected.visible_instance_min_pixels.items():
        count = pixel_counts.get(instance_id, 0)
        if count < minimum:
            issues.append(
                EvalIssue(
                    "furniture_visibility_too_low",
                    f"required furniture visibility below threshold: {instance_id}",
                    {"pixels": count, "minimum": minimum},
                )
            )

    def origin(inst_id: str) -> tuple[float, float, float] | None:
        inst = furniture.get(inst_id)
        if inst is None or inst.world_matrix is None:
            return None
        return transform_point(inst.world_matrix, (0.0, 0.0, 0.0))

    def axes(inst_id: str) -> tuple[tuple[float, float], tuple[float, float]] | None:
        inst = furniture.get(inst_id)
        if inst is None or inst.forward_world is None:
            return None
        fx, _, fz = _normalize(
            (inst.forward_world.x, inst.forward_world.y, inst.forward_world.z)
        )
        return (fx, fz), (fz, -fx)

    def dimensions(inst_id: str) -> tuple[float, float] | None:
        inst = furniture.get(inst_id)
        if (
            inst is None
            or inst.canonical_bounds_min_m is None
            or inst.canonical_bounds_max_m is None
        ):
            return None
        return (
            inst.canonical_bounds_max_m.x - inst.canonical_bounds_min_m.x,
            inst.canonical_bounds_max_m.z - inst.canonical_bounds_min_m.z,
        )

    for relation in package.expected.furniture_relations:
        subject_origin = origin(relation.subject_instance_id)
        subject_axes = axes(relation.subject_instance_id)
        subject_dims = dimensions(relation.subject_instance_id)
        if subject_origin is None or subject_axes is None or subject_dims is None:
            issues.append(
                EvalIssue(
                    "furniture_relation_subject_missing",
                    f"relation subject unavailable: {relation.relation_id}",
                )
            )
            continue
        sf, _sr = subject_axes
        params = relation.parameters
        tolerance = float(params.get("tolerance_m") or 0.02)
        if relation.kind == "back_to":
            normal = tuple(float(v) for v in params.get("inward_normal") or [])
            axis = str(params.get("wall_axis") or "")
            if len(normal) != 3 or axis not in {"x", "z"}:
                issues.append(
                    EvalIssue(
                        "furniture_relation_invalid",
                        f"back_to lacks wall authority: {relation.relation_id}",
                    )
                )
                continue
            facing_dot = sf[0] * normal[0] + sf[1] * normal[2]
            gap = float(params.get("gap_m") or 0.0)
            wall_coordinate = float(params["wall_coordinate_m"])
            back_anchor = (
                subject_origin[0] - sf[0] * subject_dims[1] * 0.5,
                subject_origin[2] - sf[1] * subject_dims[1] * 0.5,
            )
            axis_index = 0 if axis == "x" else 1
            normal_axis = normal[0] if axis == "x" else normal[2]
            expected_coordinate = wall_coordinate + normal_axis * gap
            if facing_dot < 0.999 or abs(back_anchor[axis_index] - expected_coordinate) > tolerance:
                issues.append(
                    EvalIssue(
                        "furniture_back_to_error",
                        f"back_to relation failed: {relation.relation_id}",
                        {
                            "facing_dot": facing_dot,
                            "back_coordinate_m": back_anchor[axis_index],
                            "expected_coordinate_m": expected_coordinate,
                        },
                    )
                )
        elif relation.kind in {"faces", "in_front_of", "beside"}:
            target_origin = origin(relation.target_id)
            target_axes = axes(relation.target_id)
            target_dims = dimensions(relation.target_id)
            if target_origin is None or target_axes is None or target_dims is None:
                issues.append(
                    EvalIssue(
                        "furniture_relation_target_missing",
                        f"relation target unavailable: {relation.relation_id}",
                    )
                )
                continue
            tf, tr = target_axes
            dx = subject_origin[0] - target_origin[0]
            dz = subject_origin[2] - target_origin[2]
            if relation.kind == "faces":
                length = max(math.hypot(dx, dz), 1e-9)
                dot = sf[0] * (-dx) / length + sf[1] * (-dz) / length
                if dot < float(params.get("min_dot") or 0.98):
                    issues.append(
                        EvalIssue(
                            "furniture_faces_error",
                            f"faces relation failed: {relation.relation_id}",
                            {"dot": dot},
                        )
                    )
            elif relation.kind == "in_front_of":
                along = dx * tf[0] + dz * tf[1]
                lateral = abs(dx * tr[0] + dz * tr[1])
                edge_gap = along - target_dims[1] * 0.5 - subject_dims[1] * 0.5
                if (
                    abs(edge_gap - float(params["edge_gap_m"])) > tolerance
                    or lateral > float(params["lateral_tolerance_m"])
                ):
                    issues.append(
                        EvalIssue(
                            "furniture_in_front_error",
                            f"in_front_of relation failed: {relation.relation_id}",
                            {"edge_gap_m": edge_gap, "lateral_m": lateral},
                        )
                    )
            else:
                lateral = dx * tr[0] + dz * tr[1]
                expected_sign = -1.0 if params.get("side") == "left" else 1.0
                edge_gap = abs(lateral) - target_dims[0] * 0.5 - subject_dims[0] * 0.5
                target_back = (
                    target_origin[0] - tf[0] * target_dims[1] * 0.5,
                    target_origin[2] - tf[1] * target_dims[1] * 0.5,
                )
                subject_back = (
                    subject_origin[0] - sf[0] * subject_dims[1] * 0.5,
                    subject_origin[2] - sf[1] * subject_dims[1] * 0.5,
                )
                back_error = abs(
                    (subject_back[0] - target_back[0]) * tf[0]
                    + (subject_back[1] - target_back[1]) * tf[1]
                )
                if (
                    lateral * expected_sign <= 0.0
                    or abs(edge_gap - float(params["edge_gap_m"])) > tolerance
                    or back_error > float(params["back_alignment_tolerance_m"])
                ):
                    issues.append(
                        EvalIssue(
                            "furniture_beside_error",
                            f"beside relation failed: {relation.relation_id}",
                            {
                                "edge_gap_m": edge_gap,
                                "back_alignment_error_m": back_error,
                            },
                        )
                    )

    return issues, {
        "required_furniture_count": len(required),
        "rendered_required_furniture_count": len(required & rendered),
        "furniture_visible_pixels": {
            instance_id: pixel_counts.get(instance_id, 0)
            for instance_id in sorted(required)
        },
        "furniture_relation_count": len(package.expected.furniture_relations),
    }


def evaluate_sample_points(
    bundle: SpikeFrameBundleV1,
    expected: SpikeExpectedV1,
) -> tuple[list[EvalIssue], dict[str, Any]]:
    issues: list[EvalIssue] = []
    w = bundle.manifest.width_px
    h = bundle.manifest.height_px
    sem = bundle.files.get("semantic-u32le.bin")
    inst = bundle.files.get("instance-u32le.bin")
    depth = bundle.files.get("depth-f32le.bin")
    normal = bundle.files.get("normal-world-f32le.bin")
    if not sem or not inst or not depth or not normal:
        return issues, {"sample_checked": 0}

    code_to_sem = {int(k): v for k, v in bundle.manifest.code_to_semantic_id.items()}
    if code_to_sem and all(isinstance(k, str) for k in code_to_sem):
        code_to_sem = {int(k): v for k, v in code_to_sem.items()}
    code_to_inst = {int(k): v for k, v in bundle.manifest.code_to_instance_id.items()}
    if code_to_inst and all(isinstance(k, str) for k in code_to_inst):
        code_to_inst = {int(k): v for k, v in code_to_inst.items()}

    checked = 0
    id_ok = 0
    for sample in expected.structure_sample_points:
        if _in_border(sample.x_px, sample.y_px, w, h, BORDER_EXCLUDE_PX):
            continue
        x = int(math.floor(sample.x_px))
        y = int(math.floor(sample.y_px))
        if x < 0 or y < 0 or x >= w or y >= h:
            issues.append(
                EvalIssue("sample_oob", f"{sample.sample_id} out of bounds", {"x": x, "y": y})
            )
            continue
        checked += 1
        idx = y * w + x
        sc = struct.unpack_from("<I", sem, idx * 4)[0]
        ic = struct.unpack_from("<I", inst, idx * 4)[0]
        got_sem = code_to_sem.get(sc)
        got_inst = code_to_inst.get(ic)
        if got_sem == sample.expected_semantic_id and got_inst == sample.expected_instance_id:
            id_ok += 1
        else:
            issues.append(
                EvalIssue(
                    "sample_id_mismatch",
                    f"{sample.sample_id} id mismatch",
                    {
                        "expected_sem": sample.expected_semantic_id,
                        "got_sem": got_sem,
                        "expected_inst": sample.expected_instance_id,
                        "got_inst": got_inst,
                    },
                )
            )
        if sample.expected_depth_m is not None:
            got_d = struct.unpack_from("<f", depth, idx * 4)[0]
            if abs(got_d - sample.expected_depth_m) > DEPTH_TOL_M:
                issues.append(
                    EvalIssue(
                        "sample_depth_error",
                        f"{sample.sample_id} depth error",
                        {
                            "expected": sample.expected_depth_m,
                            "got": got_d,
                            "tol_m": DEPTH_TOL_M,
                        },
                    )
                )
        if sample.expected_normal is not None:
            nx, ny, nz = struct.unpack_from("<3f", normal, idx * 12)
            exp = sample.expected_normal
            # Unsigned plane orientation: raycasters may return either winding.
            dot = max(-1.0, min(1.0, nx * exp.x + ny * exp.y + nz * exp.z))
            ang = math.degrees(math.acos(abs(dot)))
            if ang > NORMAL_TOL_DEG:
                issues.append(
                    EvalIssue(
                        "sample_normal_error",
                        f"{sample.sample_id} normal angle {ang:.3f}°",
                        {"tol_deg": NORMAL_TOL_DEG},
                    )
                )

    metrics = {
        "sample_checked": checked,
        "sample_id_accuracy": (id_ok / checked) if checked else 1.0,
    }
    if checked and id_ok != checked:
        # hard gate requires 100% after border exclusion
        pass
    return issues, metrics


def evaluate_opening_projections(
    bundle: SpikeFrameBundleV1,
    expected: SpikeExpectedV1,
) -> list[EvalIssue]:
    """Compare expected opening boxes to instance-id bbox in the frame (≤2px)."""
    issues: list[EvalIssue] = []
    w = bundle.manifest.width_px
    h = bundle.manifest.height_px
    inst = bundle.files.get("instance-u32le.bin")
    if inst is None or len(inst) != w * h * 4:
        return issues
    inst_codes = struct.unpack(f"<{w * h}I", inst)
    inst_to_code = {str(k): int(v) for k, v in bundle.manifest.instance_id_to_code.items()}
    # also accept code_to_instance reverse when forward map empty
    if not inst_to_code:
        for k, v in bundle.manifest.code_to_instance_id.items():
            inst_to_code[str(v)] = int(k)

    for proj in expected.opening_projections:
        code = inst_to_code.get(proj.semantic_id) or inst_to_code.get(
            f"opening:{proj.opening_id}"
        )
        # try glb node style
        if code is None:
            for iid, c in inst_to_code.items():
                if proj.opening_id in iid or proj.semantic_id == iid:
                    code = c
                    break
        if code is None:
            issues.append(
                EvalIssue(
                    "opening_code_missing",
                    f"no instance code for opening {proj.opening_id}",
                )
            )
            continue
        xs: list[int] = []
        ys: list[int] = []
        for idx, ic in enumerate(inst_codes):
            if ic != code:
                continue
            xs.append(idx % w)
            ys.append(idx // w)
        if not xs:
            issues.append(
                EvalIssue("opening_not_visible", f"opening {proj.opening_id} has no pixels")
            )
            continue
        got = (float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys)))
        exp = (proj.x0_px, proj.y0_px, proj.x1_px, proj.y1_px)
        tol = OPENING_PROJ_TOL_PX
        outside = max(
            exp[0] - tol - got[0],
            exp[1] - tol - got[1],
            got[2] - (exp[2] + tol),
            got[3] - (exp[3] + tol),
            0.0,
        )
        exp_area = max(1.0, (exp[2] - exp[0] + 1.0) * (exp[3] - exp[1] + 1.0))
        visible_frac = len(xs) / exp_area
        inset_error = max(
            got[0] - exp[0],
            got[1] - exp[1],
            exp[2] - got[2],
            exp[3] - got[3],
            0.0,
        )
        if (
            outside > OPENING_PROJ_EPS_PX
            or visible_frac < OPENING_MIN_VISIBLE_FRAC
            or (visible_frac >= OPENING_FULL_VISIBLE_FRAC and inset_error > tol)
        ):
            issues.append(
                EvalIssue(
                    "opening_projection_error",
                    f"opening {proj.opening_id} visible bbox/area outside tolerance",
                    {
                        "expected": exp,
                        "got": got,
                        "tol_px": tol,
                        "outside_px": outside,
                        "inset_px": inset_error,
                        "visible_frac": visible_frac,
                        "min_visible_frac": OPENING_MIN_VISIBLE_FRAC,
                    },
                )
            )
    return issues


def evaluate_pbr_quality(bundle: SpikeFrameBundleV1) -> list[EvalIssue]:
    issues: list[EvalIssue] = []
    blob = bundle.files.get("pbr_base.png")
    if blob is None:
        return [EvalIssue("missing_file", "missing pbr_base.png")]
    try:
        img = Image.open(BytesIO(blob)).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        return [EvalIssue("png_decode_failed", f"pbr_base.png: {exc}")]

    w, h = img.size
    if (w, h) != (bundle.manifest.width_px, bundle.manifest.height_px):
        issues.append(EvalIssue("png_size_mismatch", f"pbr size {img.size}"))
        return issues

    raw = img.tobytes()
    pixel_count = len(raw) // 3
    lumas = []
    nonempty = 0
    for i in range(0, len(raw), 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        luma = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
        if luma > 0.02:
            nonempty += 1
            lumas.append(luma)
    frac = nonempty / max(1, pixel_count)
    if frac < PBR_MIN_NONEMPTY_FRAC:
        issues.append(
            EvalIssue("pbr_blank", f"non-empty fraction {frac:.4f} < {PBR_MIN_NONEMPTY_FRAC}")
        )
        return issues
    mean_luma = sum(lumas) / len(lumas)
    dyn = max(lumas) - min(lumas)
    if mean_luma < PBR_MIN_MEAN_LUMA or mean_luma > PBR_MAX_MEAN_LUMA:
        issues.append(
            EvalIssue(
                "pbr_exposure",
                f"mean luma {mean_luma:.3f} outside [{PBR_MIN_MEAN_LUMA},{PBR_MAX_MEAN_LUMA}]",
            )
        )
    if dyn < PBR_MIN_DYNAMIC_RANGE:
        issues.append(
            EvalIssue("pbr_flat", f"dynamic range {dyn:.4f} < {PBR_MIN_DYNAMIC_RANGE}")
        )
    return issues


def evaluate_frame_bundle(
    package: SpikeScenePackageV1,
    bundle: SpikeFrameBundleV1,
) -> EvalReport:
    if bundle.manifest.package_content_hash != package.package_content_hash:
        raise SpikeError(
            SpikeErrorCode.SPIKE_OUTPUT_INVALID,
            "frame bundle package_content_hash mismatch",
        )

    issues: list[EvalIssue] = []
    metrics: dict[str, Any] = {
        "border_exclude_px": BORDER_EXCLUDE_PX,
        "opening_tol_px": OPENING_PROJ_TOL_PX,
        "opening_eps_px": OPENING_PROJ_EPS_PX,
        "opening_min_visible_frac": OPENING_MIN_VISIBLE_FRAC,
        "opening_full_visible_frac": OPENING_FULL_VISIBLE_FRAC,
        "depth_tol_m": DEPTH_TOL_M,
        "normal_tol_deg": NORMAL_TOL_DEG,
        "protect_mask_rule_version": PROTECT_MASK_RULE_VERSION,
    }

    issues.extend(validate_frame_buffers(bundle))
    issues.extend(evaluate_id_coverage(bundle, package.expected))
    furniture_issues, furniture_metrics = evaluate_furniture_authority(package, bundle)
    issues.extend(furniture_issues)
    metrics.update(furniture_metrics)
    sample_issues, sample_metrics = evaluate_sample_points(bundle, package.expected)
    issues.extend(sample_issues)
    metrics.update(sample_metrics)
    issues.extend(evaluate_opening_projections(bundle, package.expected))
    issues.extend(evaluate_pbr_quality(bundle))

    hard_codes = {
        "missing_file",
        "buffer_length_mismatch",
        "non_finite_buffer",
        "all_background",
        "png_decode_failed",
        "png_size_mismatch",
        "missing_semantic_ids",
        "missing_instance_ids",
        "unknown_semantic_codes",
        "unknown_instance_codes",
        "sample_id_mismatch",
        "sample_depth_error",
        "sample_normal_error",
        "opening_projection_error",
        "opening_not_visible",
        "pbr_blank",
        "pbr_exposure",
        "pbr_flat",
        "required_furniture_lod_missing",
        "furniture_authority_missing",
        "furniture_authority_incomplete",
        "furniture_matrix_non_finite",
        "furniture_matrix_mismatch",
        "furniture_forward_mismatch",
        "furniture_ground_error",
        "furniture_visibility_too_low",
        "furniture_relation_subject_missing",
        "furniture_relation_target_missing",
        "furniture_relation_invalid",
        "furniture_back_to_error",
        "furniture_faces_error",
        "furniture_in_front_error",
        "furniture_beside_error",
    }
    hard_gate_passed = not any(i.code in hard_codes for i in issues)
    # sample accuracy must be 100% when samples exist
    if metrics.get("sample_checked", 0) and metrics.get("sample_id_accuracy", 1.0) < 1.0:
        hard_gate_passed = False

    return EvalReport(
        ok=hard_gate_passed,
        hard_gate_passed=hard_gate_passed,
        issues=issues,
        metrics=metrics,
    )
