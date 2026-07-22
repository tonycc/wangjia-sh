"""Deterministic quality expectation generation for production render packages.

Called by the compiler to produce sample points, opening projections, and
per-instance minimum visible pixels. All computations are pure and deterministic:
same SceneSpec + same camera + same rule version → same expectations.
"""

from __future__ import annotations

import math
from typing import Any

from app.domains.rendering.pbr_quality import (
    camera_depth_m,
    project_world_point_px,
    renderer_camera_basis,
)
from app.integrations.scene_renderer.base import (
    RenderCameraV1,
    RenderOpeningProjectionV1,
    RenderSamplePointV1,
)

# Conservative fill factor: furniture typically fills ≥10% of its projected
# bounding box. Below this the instance is likely occluded or degenerate.
_FURNITURE_FILL_FACTOR = 0.10

# Absolute noise floor regardless of projection.
_ABSOLUTE_MIN_PIXELS = 16

# Minimum projected bbox dimension to generate a sample point.
_MIN_SAMPLE_BBOX_PX = 4.0

# Border margin: skip sample points too close to image edges.
_BORDER_MARGIN_PX = 4.0


def _camera_eye_target_up(camera: RenderCameraV1) -> dict[str, Any]:
    return {
        "eye": (camera.eye.x, camera.eye.y, camera.eye.z),
        "target": (camera.target.x, camera.target.y, camera.target.z),
        "up": (camera.up.x, camera.up.y, camera.up.z),
    }


def _camera_full_kwargs(camera: RenderCameraV1) -> dict[str, Any]:
    return {
        **_camera_eye_target_up(camera),
        "fov_horizontal_deg": camera.horizontal_fov_deg,
        "width_px": camera.width_px,
        "height_px": camera.height_px,
    }


def _in_border(x: float, y: float, w: int, h: int, margin: float) -> bool:
    return x < margin or y < margin or x >= w - margin or y >= h - margin


# ---------------------------------------------------------------------------
# Sample points
# ---------------------------------------------------------------------------


def generate_sample_points(
    *,
    camera: RenderCameraV1,
    nodes: list[dict[str, Any]],
    semantic_id_to_code: dict[str, int],
    instance_id_to_code: dict[str, int],
    furniture_instances: list[dict[str, Any]] | None = None,
) -> list[RenderSamplePointV1]:
    """Generate deterministic structure sample points from manifest nodes.

    For each structural node (floor, wall_solid, ceiling), project its center
    to pixel space and record expected depth, normal, and IDs.

    Sample points are skipped when:
    - The surface faces away from the camera (backface culling)
    - A furniture instance's projected bbox would occlude the point
    """
    cam_full = _camera_full_kwargs(camera)
    cam_etu = _camera_eye_target_up(camera)
    w, h = camera.width_px, camera.height_px

    # Pre-compute furniture projected bounding boxes for occlusion checks
    furniture_bboxes: list[tuple[float, float, float, float, float]] = []
    for inst in (furniture_instances or []):
        c2w = inst.get("canonical_to_world_matrix")
        bmin = inst.get("canonical_bounds_min_m")
        bmax = inst.get("canonical_bounds_max_m")
        if c2w is None or bmin is None or bmax is None or len(c2w) != 16:
            continue
        corners = [
            (bmin.get("x", 0), bmin.get("y", 0), bmin.get("z", 0)),
            (bmax.get("x", 0), bmin.get("y", 0), bmin.get("z", 0)),
            (bmin.get("x", 0), bmax.get("y", 0), bmin.get("z", 0)),
            (bmax.get("x", 0), bmax.get("y", 0), bmin.get("z", 0)),
            (bmin.get("x", 0), bmin.get("y", 0), bmax.get("z", 0)),
            (bmax.get("x", 0), bmin.get("y", 0), bmax.get("z", 0)),
            (bmin.get("x", 0), bmax.get("y", 0), bmax.get("z", 0)),
            (bmax.get("x", 0), bmax.get("y", 0), bmax.get("z", 0)),
        ]
        xs, ys, depths = [], [], []
        for corner in corners:
            world = _transform_point(c2w, corner)
            pix = project_world_point_px(point_m=world, **cam_full)
            dep = camera_depth_m(
                point_m=world, **cam_etu
            )
            if pix is not None and dep is not None:
                xs.append(pix[0])
                ys.append(pix[1])
                depths.append(dep)
        if len(xs) >= 4:
            furniture_bboxes.append((
                min(xs), min(ys), max(xs), max(ys),
                min(depths),
            ))
    points: list[RenderSamplePointV1] = []

    for node in sorted(nodes, key=lambda n: (n.get("kind", ""), n.get("semantic_id", ""))):
        kind = node.get("kind", "")
        if kind not in {"floor", "wall_solid", "ceiling"}:
            continue

        semantic_id = node.get("semantic_id", "")
        instance_id = node.get("glb_node_name", semantic_id)

        # Verify IDs exist in mapping tables
        if semantic_id not in semantic_id_to_code:
            continue
        if instance_id not in instance_id_to_code:
            continue

        # World position (mm → m)
        wx = float(node.get("world_x_mm", 0)) * 0.001
        wy = float(node.get("world_y_mm", 0)) * 0.001
        wz = float(node.get("world_z_mm", 0)) * 0.001
        width_m = float(node.get("width_mm") or 0) * 0.001
        depth_m = float(node.get("depth_mm") or 0) * 0.001

        # Expected normal based on kind.
        # Wall yaw = length direction; normal is perpendicular.
        if kind == "floor":
            normal = (0.0, 1.0, 0.0)
            wall_len_dir = (1.0, 0.0, 0.0)
        elif kind == "ceiling":
            normal = (0.0, -1.0, 0.0)
            wall_len_dir = (1.0, 0.0, 0.0)
        else:
            wall_yaw = math.radians(
                float(node.get("orientation_deg") or 0)
            )
            # Wall length: (cos(yaw), 0, sin(yaw))
            # Normal (perpendicular): (-sin(yaw), 0, cos(yaw))
            wall_len_dir = (
                math.cos(wall_yaw), 0.0, math.sin(wall_yaw),
            )
            n1 = (-math.sin(wall_yaw), 0.0, math.cos(wall_yaw))
            n2 = (math.sin(wall_yaw), 0.0, -math.cos(wall_yaw))
            # Pick the normal facing the camera
            eye = cam_etu["eye"]
            to_eye = (eye[0] - wx, eye[1] - wy, eye[2] - wz)
            dot1 = n1[0] * to_eye[0] + n1[2] * to_eye[2]
            normal = n1 if dot1 > 0 else n2
            # Offset to camera-facing wall surface
            half_thick = depth_m * 0.5
            wx = wx + normal[0] * half_thick
            wz = wz + normal[2] * half_thick

        # Generate multiple candidate positions to handle occlusion. Floor and
        # ceiling nodes are rooted at the room origin, which may lie on a wall;
        # the compiler therefore supplies centroids of the actual floor
        # triangles for those surfaces.
        supplied_candidates = node.get("sample_candidates_m")
        if isinstance(supplied_candidates, list) and supplied_candidates:
            candidates = [
                tuple(float(value) for value in point)
                for point in supplied_candidates
                if isinstance(point, (list, tuple)) and len(point) == 3
            ]
        else:
            candidates = [(wx, wy, wz)]
        if (
            not supplied_candidates
            and kind == "floor"
            and width_m > 0.5
            and depth_m > 0.5
        ):
            for fx in (-0.45, -0.3, 0.3, 0.45):
                for fz in (-0.45, -0.3, 0.3, 0.45):
                    candidates.append((
                        wx + fx * width_m, wy,
                        wz + fz * depth_m,
                    ))
            for fx in (-0.45, 0.45):
                candidates.append(
                    (wx + fx * width_m, wy, wz)
                )
            for fz in (-0.45, 0.45):
                candidates.append(
                    (wx, wy, wz + fz * depth_m)
                )
        elif kind == "wall_solid" and width_m > 0.5:
            # Offset along wall LENGTH direction, not world X
            for frac in (-0.35, -0.2, 0.2, 0.35):
                candidates.append((
                    wx + wall_len_dir[0] * frac * width_m,
                    wy,
                    wz + wall_len_dir[2] * frac * width_m,
                ))

        eye = cam_etu["eye"]
        for ci, point_m in enumerate(candidates):
            px, py, pz = point_m
            view_dir = (
                eye[0] - px, eye[1] - py, eye[2] - pz,
            )
            facing = (
                normal[0] * view_dir[0]
                + normal[1] * view_dir[1]
                + normal[2] * view_dir[2]
            )
            if facing <= 0:
                continue

            pix = project_world_point_px(
                point_m=point_m, **cam_full
            )
            depth = camera_depth_m(point_m=point_m, **cam_etu)
            if pix is None or depth is None:
                continue
            if _in_border(pix[0], pix[1], w, h, _BORDER_MARGIN_PX):
                continue

            # Occlusion: skip if furniture bbox covers this pixel
            occluded = False
            for fx0, fy0, fx1, fy1, fdep in furniture_bboxes:
                if (
                    fx0 <= pix[0] <= fx1
                    and fy0 <= pix[1] <= fy1
                    and fdep < depth
                ):
                    occluded = True
                    break
            if occluded:
                continue

            # The post gate reads floor(x, y), while the renderer casts through
            # that pixel's center. Freeze the same center and intersect its ray
            # with this surface plane; using the original continuous point depth
            # creates false millimetre-scale failures on oblique surfaces.
            sample_x = math.floor(pix[0]) + 0.5
            sample_y = math.floor(pix[1]) + 0.5
            pixel_depth = _pixel_center_plane_depth_m(
                camera=camera,
                x_px=sample_x,
                y_px=sample_y,
                plane_point=point_m,
                plane_normal=normal,
            )
            if pixel_depth is None:
                continue

            suffix = f":{ci}" if ci > 0 else ""
            sample_id = (
                f"struct:{semantic_id}:{instance_id}{suffix}"
            )
            points.append(
                RenderSamplePointV1(
                    sample_id=sample_id,
                    x_px=sample_x,
                    y_px=sample_y,
                    expected_depth_m=round(pixel_depth, 6),
                    expected_normal=_vec3(normal),
                    expected_semantic_id=semantic_id,
                    expected_instance_id=instance_id,
                )
            )
            break  # one sample per node is enough

    return points


# ---------------------------------------------------------------------------
# Opening projections
# ---------------------------------------------------------------------------


def generate_opening_projections(
    *,
    camera: RenderCameraV1,
    openings: list[dict[str, Any]],
    semantic_id_to_code: dict[str, int],
) -> list[RenderOpeningProjectionV1]:
    """Generate deterministic opening projections from opening proxy data.

    Each opening's 3D bounding box corners are projected to pixel space.
    Openings behind the camera or too small are skipped.
    """
    cam_full = _camera_full_kwargs(camera)
    w, h = camera.width_px, camera.height_px
    projections: list[RenderOpeningProjectionV1] = []

    for opening in sorted(openings, key=lambda o: o.get("opening_id", "")):
        opening_id = opening.get("opening_id", "")
        host_wall_id = opening.get("host_wall_id", "")
        semantic_id = f"opening:{opening_id}"

        if semantic_id not in semantic_id_to_code:
            continue

        # Opening center and dimensions (mm → m)
        cx = float(opening.get("center_x_mm", 0)) * 0.001
        cz = float(opening.get("center_z_mm", 0)) * 0.001
        half_w = float(opening.get("width_mm", 0)) * 0.001 * 0.5
        half_h = float(opening.get("height_mm", 0)) * 0.001 * 0.5
        bottom = float(opening.get("bottom_mm", 0)) * 0.001
        yaw = math.radians(float(opening.get("yaw_deg", 0)))

        # Opening lies in the wall plane. Compute 4 corners in world space.
        # Wall length direction: (cos(yaw), 0, sin(yaw))
        # Opening width expands along the wall length.
        dx = math.cos(yaw)
        dz = math.sin(yaw)

        y_low = bottom
        y_high = bottom + half_h * 2

        corners = [
            (cx - dx * half_w, y_low, cz - dz * half_w),
            (cx + dx * half_w, y_low, cz + dz * half_w),
            (cx + dx * half_w, y_high, cz + dz * half_w),
            (cx - dx * half_w, y_high, cz - dz * half_w),
        ]

        xs: list[float] = []
        ys: list[float] = []
        for corner in corners:
            pix = project_world_point_px(point_m=corner, **cam_full)
            if pix is None:
                continue
            xs.append(pix[0])
            ys.append(pix[1])

        # Require majority of corners visible
        if len(xs) < 3:
            continue

        raw_x0, raw_x1 = min(xs), max(xs)
        raw_y0, raw_y1 = min(ys), max(ys)

        # Clip to image bounds (partially visible openings still count)
        x0 = max(0.0, raw_x0)
        y0 = max(0.0, raw_y0)
        x1 = min(float(w - 1), raw_x1)
        y1 = min(float(h - 1), raw_y1)

        # Skip if clipped region too small
        if (x1 - x0) < 8.0 or (y1 - y0) < 8.0:
            continue

        # Visible fraction: clipped area / full projected area
        full_area = max(
            1.0,
            (raw_x1 - raw_x0 + 1.0) * (raw_y1 - raw_y0 + 1.0),
        )
        clip_area = (x1 - x0 + 1.0) * (y1 - y0 + 1.0)
        visible_frac = min(1.0, clip_area / full_area)

        projections.append(
            RenderOpeningProjectionV1(
                opening_id=opening_id,
                host_wall_id=host_wall_id,
                semantic_id=semantic_id,
                x0_px=round(x0, 4),
                y0_px=round(y0, 4),
                x1_px=round(x1, 4),
                y1_px=round(y1, 4),
                expected_visible_frac=round(visible_frac, 4),
            )
        )

    return projections


# ---------------------------------------------------------------------------
# Instance minimum visible pixels
# ---------------------------------------------------------------------------


def compute_visible_instance_min_pixels(
    *,
    camera: RenderCameraV1,
    instances: list[dict[str, Any]],
    absolute_min_pixels: int = _ABSOLUTE_MIN_PIXELS,
) -> dict[str, int]:
    """Compute per-instance minimum visible pixels from camera projection.

    Projects the canonical bounds through canonical_to_world to screen space,
    computes the bounding box area, applies a conservative fill factor,
    and enforces an absolute noise floor.

    Important: canonical bounds are in canonical space, so we must use
    canonical_to_world_matrix (NOT source_to_world_matrix, which would
    double-apply the source_to_canonical calibration).
    """
    cam_full = _camera_full_kwargs(camera)
    result: dict[str, int] = {}

    for inst in instances:
        if inst.get("kind") != "furniture" or not inst.get("required", False):
            continue

        instance_id = inst.get("instance_id", "")
        bounds_min = inst.get("canonical_bounds_min_m")
        bounds_max = inst.get("canonical_bounds_max_m")
        c2w = inst.get("canonical_to_world_matrix")

        if bounds_min is None or bounds_max is None or c2w is None:
            result[instance_id] = absolute_min_pixels
            continue

        if len(c2w) != 16:
            result[instance_id] = absolute_min_pixels
            continue

        # 8 corners of canonical bounds
        bmin = (
            float(bounds_min.get("x", 0)),
            float(bounds_min.get("y", 0)),
            float(bounds_min.get("z", 0)),
        )
        bmax = (
            float(bounds_max.get("x", 0)),
            float(bounds_max.get("y", 0)),
            float(bounds_max.get("z", 0)),
        )
        corners = [
            (bmin[0], bmin[1], bmin[2]),
            (bmax[0], bmin[1], bmin[2]),
            (bmin[0], bmax[1], bmin[2]),
            (bmax[0], bmax[1], bmin[2]),
            (bmin[0], bmin[1], bmax[2]),
            (bmax[0], bmin[1], bmax[2]),
            (bmin[0], bmax[1], bmax[2]),
            (bmax[0], bmax[1], bmax[2]),
        ]

        # Transform corners to world space and project
        xs: list[float] = []
        ys: list[float] = []
        for corner in corners:
            world = _transform_point(c2w, corner)
            pix = project_world_point_px(point_m=world, **cam_full)
            if pix is not None:
                xs.append(pix[0])
                ys.append(pix[1])

        if len(xs) < 4:
            # Not enough corners visible; use absolute minimum
            result[instance_id] = absolute_min_pixels
            continue

        bbox_area = (max(xs) - min(xs)) * (max(ys) - min(ys))
        projected_min = int(math.ceil(bbox_area * _FURNITURE_FILL_FACTOR))
        result[instance_id] = max(absolute_min_pixels, projected_min)

    return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _transform_point(
    matrix: list[float], point: tuple[float, float, float]
) -> tuple[float, float, float]:
    """Transform a point by a 4x4 row-major matrix."""
    x, y, z = point
    return (
        matrix[0] * x + matrix[1] * y + matrix[2] * z + matrix[3],
        matrix[4] * x + matrix[5] * y + matrix[6] * z + matrix[7],
        matrix[8] * x + matrix[9] * y + matrix[10] * z + matrix[11],
    )


def _pixel_center_plane_depth_m(
    *,
    camera: RenderCameraV1,
    x_px: float,
    y_px: float,
    plane_point: tuple[float, float, float],
    plane_normal: tuple[float, float, float],
) -> float | None:
    """Return camera-space depth where a pixel-center ray meets a plane."""
    eye = (camera.eye.x, camera.eye.y, camera.eye.z)
    target = (camera.target.x, camera.target.y, camera.target.z)
    up = (camera.up.x, camera.up.y, camera.up.z)
    forward, right, true_up = renderer_camera_basis(eye, target, up)
    tan_half = math.tan(math.radians(camera.horizontal_fov_deg) / 2.0)
    aspect = camera.width_px / camera.height_px
    ndc_x = 2.0 * x_px / camera.width_px - 1.0
    ndc_y = 1.0 - 2.0 * y_px / camera.height_px
    ray = tuple(
        forward[axis]
        + right[axis] * ndc_x * tan_half
        + true_up[axis] * ndc_y * tan_half / aspect
        for axis in range(3)
    )
    denominator = sum(plane_normal[axis] * ray[axis] for axis in range(3))
    if abs(denominator) <= 1e-12:
        return None
    numerator = sum(
        plane_normal[axis] * (plane_point[axis] - eye[axis])
        for axis in range(3)
    )
    depth = numerator / denominator
    return depth if depth > 1e-6 else None


def _vec3(v: tuple[float, float, float]) -> Any:
    from app.integrations.scene_renderer.base import Vec3V1

    return Vec3V1(x=v[0], y=v[1], z=v[2])
