"""RENDER-001 spike-only canonical furniture and relation authority helpers."""

from __future__ import annotations

import json
import math
import struct
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MATRIX_SIZE = 16
CANONICAL_FRAME_VERSION = 1
MATRIX_RULE_VERSION = "furniture-authority-v1"


def identity_matrix() -> list[float]:
    return [
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
    ]


def multiply_matrix(a: list[float], b: list[float]) -> list[float]:
    """Column-major 4x4 multiplication, matching glTF and Three.Matrix4."""

    if len(a) != MATRIX_SIZE or len(b) != MATRIX_SIZE:
        raise ValueError("matrix must contain 16 values")
    out = [0.0] * MATRIX_SIZE
    for col in range(4):
        for row in range(4):
            out[col * 4 + row] = sum(
                a[k * 4 + row] * b[col * 4 + k] for k in range(4)
            )
    return out


def translation_matrix(x: float, y: float, z: float) -> list[float]:
    out = identity_matrix()
    out[12:15] = [float(x), float(y), float(z)]
    return out


def scale_matrix(value: float) -> list[float]:
    value = float(value)
    out = identity_matrix()
    out[0] = value
    out[5] = value
    out[10] = value
    return out


def yaw_matrix(yaw_deg: float) -> list[float]:
    """Positive yaw maps canonical +Z toward world +X."""

    theta = math.radians(float(yaw_deg))
    c = math.cos(theta)
    s = math.sin(theta)
    return [
        c,
        0.0,
        -s,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        s,
        0.0,
        c,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
    ]


def transform_point(
    matrix: list[float], point: tuple[float, float, float]
) -> tuple[float, float, float]:
    x, y, z = point
    return (
        matrix[0] * x + matrix[4] * y + matrix[8] * z + matrix[12],
        matrix[1] * x + matrix[5] * y + matrix[9] * z + matrix[13],
        matrix[2] * x + matrix[6] * y + matrix[10] * z + matrix[14],
    )


def transform_vector(
    matrix: list[float], vector: tuple[float, float, float]
) -> tuple[float, float, float]:
    x, y, z = vector
    return (
        matrix[0] * x + matrix[4] * y + matrix[8] * z,
        matrix[1] * x + matrix[5] * y + matrix[9] * z,
        matrix[2] * x + matrix[6] * y + matrix[10] * z,
    )


def quaternion_matrix(value: list[float]) -> list[float]:
    x, y, z, w = (float(v) for v in value)
    length = math.sqrt(x * x + y * y + z * z + w * w)
    if length <= 1e-12:
        return identity_matrix()
    x, y, z, w = x / length, y / length, z / length, w / length
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return [
        1.0 - 2.0 * (yy + zz),
        2.0 * (xy + wz),
        2.0 * (xz - wy),
        0.0,
        2.0 * (xy - wz),
        1.0 - 2.0 * (xx + zz),
        2.0 * (yz + wx),
        0.0,
        2.0 * (xz + wy),
        2.0 * (yz - wx),
        1.0 - 2.0 * (xx + yy),
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
    ]


def node_matrix(node: dict[str, Any]) -> list[float]:
    if "matrix" in node:
        matrix = [float(v) for v in node["matrix"]]
        if len(matrix) != MATRIX_SIZE:
            raise ValueError("glTF node matrix must contain 16 values")
        return matrix
    translation = node.get("translation") or [0.0, 0.0, 0.0]
    rotation = node.get("rotation") or [0.0, 0.0, 0.0, 1.0]
    scale = node.get("scale") or [1.0, 1.0, 1.0]
    scale_xyz = identity_matrix()
    scale_xyz[0], scale_xyz[5], scale_xyz[10] = (float(v) for v in scale)
    return multiply_matrix(
        translation_matrix(*translation),
        multiply_matrix(quaternion_matrix(rotation), scale_xyz),
    )


def _glb_json(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        raise ValueError(f"not a GLB 2.0 file: {path}")
    version = struct.unpack_from("<I", data, 4)[0]
    json_length = struct.unpack_from("<I", data, 12)[0]
    json_kind = struct.unpack_from("<I", data, 16)[0]
    if version != 2 or json_kind != 0x4E4F534A:
        raise ValueError(f"unsupported GLB header: {path}")
    return json.loads(data[20 : 20 + json_length].decode("utf-8"))


def _bounds_corners(
    minimum: Iterable[float], maximum: Iterable[float]
) -> list[tuple[float, float, float]]:
    lo = tuple(float(v) for v in minimum)
    hi = tuple(float(v) for v in maximum)
    return [
        (x, y, z)
        for x in (lo[0], hi[0])
        for y in (lo[1], hi[1])
        for z in (lo[2], hi[2])
    ]


def glb_scene_bounds(path: Path) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Read conservative scene bounds from accessor min/max and node transforms."""

    gltf = _glb_json(path)
    nodes = gltf.get("nodes") or []
    meshes = gltf.get("meshes") or []
    accessors = gltf.get("accessors") or []
    scene_index = int(gltf.get("scene") or 0)
    scenes = gltf.get("scenes") or []
    if not scenes or scene_index >= len(scenes):
        raise ValueError(f"GLB has no active scene: {path}")

    points: list[tuple[float, float, float]] = []

    def visit(index: int, parent: list[float]) -> None:
        node = nodes[index]
        world = multiply_matrix(parent, node_matrix(node))
        mesh_index = node.get("mesh")
        if mesh_index is not None:
            for primitive in meshes[int(mesh_index)].get("primitives") or []:
                position_index = (primitive.get("attributes") or {}).get("POSITION")
                if position_index is None:
                    continue
                accessor = accessors[int(position_index)]
                if "min" not in accessor or "max" not in accessor:
                    raise ValueError(f"POSITION accessor lacks min/max: {path}")
                points.extend(
                    transform_point(world, corner)
                    for corner in _bounds_corners(accessor["min"], accessor["max"])
                )
        for child in node.get("children") or []:
            visit(int(child), world)

    for root in scenes[scene_index].get("nodes") or []:
        visit(int(root), identity_matrix())
    if not points:
        raise ValueError(f"GLB scene has no bounded mesh positions: {path}")
    return (
        tuple(min(p[axis] for p in points) for axis in range(3)),
        tuple(max(p[axis] for p in points) for axis in range(3)),
    )


def transformed_bounds(
    minimum: tuple[float, float, float],
    maximum: tuple[float, float, float],
    matrix: list[float],
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    points = [transform_point(matrix, point) for point in _bounds_corners(minimum, maximum)]
    return (
        tuple(min(p[axis] for p in points) for axis in range(3)),
        tuple(max(p[axis] for p in points) for axis in range(3)),
    )


@dataclass(frozen=True)
class CanonicalFurnitureAsset:
    code: str
    source_bounds_min: tuple[float, float, float]
    source_bounds_max: tuple[float, float, float]
    source_to_canonical_matrix: tuple[float, ...]
    canonical_bounds_min: tuple[float, float, float]
    canonical_bounds_max: tuple[float, float, float]

    @property
    def width_m(self) -> float:
        return self.canonical_bounds_max[0] - self.canonical_bounds_min[0]

    @property
    def height_m(self) -> float:
        return self.canonical_bounds_max[1] - self.canonical_bounds_min[1]

    @property
    def depth_m(self) -> float:
        return self.canonical_bounds_max[2] - self.canonical_bounds_min[2]


def calibrate_asset(
    *,
    code: str,
    glb_path: Path,
    declared_width_mm: float,
    declared_depth_mm: float,
    native_yaw_deg: float,
    max_height_mm: float | None = None,
) -> CanonicalFurnitureAsset:
    source_min, source_max = glb_scene_bounds(glb_path)
    raw_horizontal = sorted(
        (
            max(source_max[0] - source_min[0], 1e-6),
            max(source_max[2] - source_min[2], 1e-6),
        ),
        reverse=True,
    )
    declared_horizontal = sorted(
        (float(declared_width_mm) / 1000.0, float(declared_depth_mm) / 1000.0),
        reverse=True,
    )
    if min(declared_horizontal) <= 1e-6:
        raise ValueError(f"asset {code} lacks positive declared footprint")
    uniform_scale = min(
        declared_horizontal[0] / raw_horizontal[0],
        declared_horizontal[1] / raw_horizontal[1],
    )
    if max_height_mm is not None:
        source_height = max(source_max[1] - source_min[1], 1e-6)
        uniform_scale = min(uniform_scale, float(max_height_mm) / 1000.0 / source_height)
    center_x = (source_min[0] + source_max[0]) * 0.5
    center_z = (source_min[2] + source_max[2]) * 0.5
    center_ground = translation_matrix(-center_x, -source_min[1], -center_z)
    source_to_canonical = multiply_matrix(
        yaw_matrix(native_yaw_deg),
        multiply_matrix(scale_matrix(uniform_scale), center_ground),
    )
    canonical_min, canonical_max = transformed_bounds(
        source_min, source_max, source_to_canonical
    )
    # Numerical normalisation: authored GLBs often leave ±1e-16 floor residue.
    canonical_min = (canonical_min[0], 0.0, canonical_min[2])
    return CanonicalFurnitureAsset(
        code=code,
        source_bounds_min=source_min,
        source_bounds_max=source_max,
        source_to_canonical_matrix=tuple(source_to_canonical),
        canonical_bounds_min=canonical_min,
        canonical_bounds_max=canonical_max,
    )


def canonical_world_matrix(
    *, origin_m: tuple[float, float, float], forward_world: tuple[float, float, float]
) -> list[float]:
    fx, fy, fz = forward_world
    if abs(fy) > 1e-6:
        raise ValueError("furniture forward vector must be horizontal")
    length = math.hypot(fx, fz)
    if length <= 1e-9:
        raise ValueError("furniture forward vector cannot be zero")
    fx, fz = fx / length, fz / length
    yaw_deg = math.degrees(math.atan2(fx, fz))
    return multiply_matrix(
        translation_matrix(*origin_m),
        yaw_matrix(yaw_deg),
    )


def source_world_matrix(
    canonical_to_world: list[float], source_to_canonical: list[float]
) -> list[float]:
    return multiply_matrix(canonical_to_world, source_to_canonical)


def normalized_xz(vector: tuple[float, float, float]) -> tuple[float, float]:
    length = math.hypot(vector[0], vector[2])
    if length <= 1e-12:
        raise ValueError("zero horizontal vector")
    return vector[0] / length, vector[2] / length


def right_from_forward(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    fx, fz = normalized_xz(vector)
    return (fz, 0.0, -fx)
