"""标准库 GLB 2.0 writer（COMPILER-001）。毫米→米仅在此边界换算。"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field
from typing import Any

from app.domains.scene_compiler.canonical import sha256_hex
from app.domains.scene_compiler.geometry import (
    FloorMesh,
    OpeningProxy,
    StructuralProxy,
    WallSolid,
)
from app.domains.scene_compiler.schemas import (
    COMPILER_VERSION,
    GLB_WRITER_VERSION,
    DesignAssetBinding,
    ManifestNodeRef,
)
from app.domains.scenes.schemas_v2 import SceneSpecV2

MM_TO_M = 0.001
_GLB_MAGIC = 0x46546C67
_JSON_CHUNK = 0x4E4F534A
_BIN_CHUNK = 0x004E4942


@dataclass
class _BufferBuilder:
    data: bytearray = field(default_factory=bytearray)

    def align4(self) -> None:
        while len(self.data) % 4:
            self.data.append(0)

    def add_f32(self, values: list[float]) -> tuple[int, int]:
        self.align4()
        offset = len(self.data)
        self.data.extend(struct.pack("<" + "f" * len(values), *values))
        return offset, len(values) * 4

    def add_u16(self, values: list[int]) -> tuple[int, int]:
        self.align4()
        offset = len(self.data)
        self.data.extend(struct.pack("<" + "H" * len(values), *values))
        # pad to 4
        while len(self.data) % 4:
            self.data.append(0)
        return offset, len(values) * 2


def _box_mesh() -> tuple[list[float], list[float], list[int]]:
    """Unit box centered at origin with 24 vertices (4 per face) and proper UVs.

    Each face has its own 4 vertices with UV coordinates in [0,1] range.
    This ensures POSITION and TEXCOORD_0 accessors have matching counts.
    """
    hx = hy = hz = 0.5
    # 6 faces × 4 vertices = 24 vertices
    # Each face: 4 positions (x,y,z) + 4 UVs (u,v)
    positions: list[float] = []
    uvs: list[float] = []
    indices: list[int] = []

    def add_face(
        v0: tuple[float, float, float],
        v1: tuple[float, float, float],
        v2: tuple[float, float, float],
        v3: tuple[float, float, float],
    ) -> None:
        base = len(positions) // 3
        for v in (v0, v1, v2, v3):
            positions.extend(v)
        # UV: (0,0), (1,0), (1,1), (0,1)
        uvs.extend([0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0])
        indices.extend([base, base + 1, base + 2, base, base + 2, base + 3])

    # Front face (+Z)
    add_face((-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz))
    # Back face (-Z)
    add_face((hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz))
    # Right face (+X)
    add_face((hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz))
    # Left face (-X)
    add_face((-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz))
    # Top face (+Y)
    add_face((-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), (-hx, hy, -hz))
    # Bottom face (-Y)
    add_face((-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz))

    return positions, uvs, indices


def _wall_box_mesh(
    width_m: float,
    height_m: float,
    depth_m: float,
    *,
    tile_width_m: float | None = None,
    tile_height_m: float | None = None,
) -> tuple[list[float], list[float], list[int]]:
    """Box mesh for walls with UVs computed for proper texture tiling.

    The front and back faces (wall surfaces) have UVs scaled by wall dimensions
    divided by tile size for proper tiling. Other faces use 0..1 UVs.
    """
    hx = width_m / 2
    hy = height_m / 2
    hz = depth_m / 2

    # Compute UV scale for wall faces (front/back)
    # UV = wall_dimension / tile_size
    u_scale = width_m / tile_width_m if tile_width_m and tile_width_m > 0 else 1.0
    v_scale = height_m / tile_height_m if tile_height_m and tile_height_m > 0 else 1.0

    positions: list[float] = []
    uvs: list[float] = []
    indices: list[int] = []

    def add_face(
        v0: tuple[float, float, float],
        v1: tuple[float, float, float],
        v2: tuple[float, float, float],
        v3: tuple[float, float, float],
        uv_scale: tuple[float, float] = (1.0, 1.0),
    ) -> None:
        base = len(positions) // 3
        for v in (v0, v1, v2, v3):
            positions.extend(v)
        # UV scaled for tiling
        su, sv = uv_scale
        uvs.extend([0.0, 0.0, su, 0.0, su, sv, 0.0, sv])
        indices.extend([base, base + 1, base + 2, base, base + 2, base + 3])

    # Front face (+Z) - main wall surface with tiling UVs
    add_face(
        (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz),
        uv_scale=(u_scale, v_scale),
    )
    # Back face (-Z) - main wall surface with tiling UVs
    add_face(
        (hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz),
        uv_scale=(u_scale, v_scale),
    )
    # Right face (+X) - side face
    add_face((hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz))
    # Left face (-X) - side face
    add_face((-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz))
    # Top face (+Y)
    add_face((-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), (-hx, hy, -hz))
    # Bottom face (-Y)
    add_face((-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz))

    return positions, uvs, indices


def _quat_yaw_deg(yaw_deg: float) -> list[float]:
    # rotate around +Y
    half = math.radians(yaw_deg) * 0.5
    return [0.0, math.sin(half), 0.0, math.cos(half)]


def _vec_length(v: tuple[float, float, float]) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _vec_normalize(v: tuple[float, float, float]) -> tuple[float, float, float]:
    length = _vec_length(v)
    if length < 1e-12:
        return (0.0, 0.0, 0.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def _vec_cross(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _look_at_rotation(
    eye: tuple[float, float, float],
    target: tuple[float, float, float],
    up: tuple[float, float, float],
) -> list[float]:
    """glTF 相机沿局部 -Z 观察；返回世界旋转四元数 [x,y,z,w]。"""
    z_axis = _vec_normalize((eye[0] - target[0], eye[1] - target[1], eye[2] - target[2]))
    if _vec_length(z_axis) < 1e-9:
        return [0.0, 0.0, 0.0, 1.0]
    up_n = _vec_normalize(up)
    if _vec_length(up_n) < 1e-9:
        up_n = (0.0, 1.0, 0.0)
    x_axis = _vec_cross(up_n, z_axis)
    if _vec_length(x_axis) < 1e-9:
        # up 与视线平行时换备用 up
        fallback = (0.0, 1.0, 0.0) if abs(z_axis[1]) < 0.9 else (1.0, 0.0, 0.0)
        x_axis = _vec_cross(fallback, z_axis)
    x_axis = _vec_normalize(x_axis)
    y_axis = _vec_cross(z_axis, x_axis)
    # 列向量为基的旋转矩阵 → 四元数
    m00, m01, m02 = x_axis[0], y_axis[0], z_axis[0]
    m10, m11, m12 = x_axis[1], y_axis[1], z_axis[1]
    m20, m21, m22 = x_axis[2], y_axis[2], z_axis[2]
    trace = m00 + m11 + m22
    if trace > 0.0:
        s = math.sqrt(trace + 1.0) * 2.0
        w = 0.25 * s
        x = (m21 - m12) / s
        y = (m02 - m20) / s
        z = (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        w = (m21 - m12) / s
        x = 0.25 * s
        y = (m01 + m10) / s
        z = (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        w = (m02 - m20) / s
        x = (m01 + m10) / s
        y = 0.25 * s
        z = (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        w = (m10 - m01) / s
        x = (m02 + m20) / s
        y = (m12 + m21) / s
        z = 0.25 * s
    return [x, y, z, w]


def _horizontal_fov_to_vertical(hfov_deg: float, width: int, height: int) -> float:
    aspect = width / max(height, 1)
    hfov = math.radians(hfov_deg)
    vfov = 2.0 * math.atan(math.tan(hfov * 0.5) / aspect)
    return math.degrees(vfov)


@dataclass
class GlbBuildResult:
    glb_bytes: bytes
    content_hash: str
    nodes: list[ManifestNodeRef]


def _compute_uv_for_planar_mesh(
    positions: list[float],
    *,
    tile_width_m: float | None = None,
    tile_height_m: float | None = None,
) -> list[float]:
    """Compute UV coordinates for planar meshes with real-world texture tiling.

    UVs are computed by dividing world distance by tile size, so a 3m floor with
    0.6m tiles gets UV range [0, 5]. This achieves proper texture tiling density.

    If tile dimensions are not provided, UVs are normalized to [0, 1] range.
    """
    vertex_count = len(positions) // 3
    if vertex_count == 0:
        return []

    # Find bounding box to determine dominant plane
    xs = positions[0::3]
    ys = positions[1::3]
    zs = positions[2::3]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)

    range_x = max_x - min_x
    range_y = max_y - min_y
    range_z = max_z - min_z

    uvs = []
    if range_y < range_x and range_y < range_z:
        # XZ plane (floor/ceiling)
        for i in range(vertex_count):
            x, z = positions[i * 3], positions[i * 3 + 2]
            # World distance from origin
            u = x - min_x
            v = z - min_z
            # Divide by tile size for tiling (UV = world_distance / tile_size)
            if tile_width_m and tile_width_m > 0:
                u = u / tile_width_m
            else:
                u = u / max(range_x, 1e-6)
            if tile_height_m and tile_height_m > 0:
                v = v / tile_height_m
            else:
                v = v / max(range_z, 1e-6)
            uvs.extend([u, v])
    elif range_z < range_x and range_z < range_y:
        # XY plane (wall facing Z)
        for i in range(vertex_count):
            x, y = positions[i * 3], positions[i * 3 + 1]
            u = x - min_x
            v = y - min_y
            if tile_width_m and tile_width_m > 0:
                u = u / tile_width_m
            else:
                u = u / max(range_x, 1e-6)
            if tile_height_m and tile_height_m > 0:
                v = v / tile_height_m
            else:
                v = v / max(range_y, 1e-6)
            uvs.extend([u, v])
    else:
        # YZ plane (wall facing X)
        for i in range(vertex_count):
            y, z = positions[i * 3 + 1], positions[i * 3 + 2]
            u = z - min_z
            v = y - min_y
            if tile_height_m and tile_height_m > 0:
                u = u / tile_height_m
            else:
                u = u / max(range_z, 1e-6)
            if tile_width_m and tile_width_m > 0:
                v = v / tile_width_m
            else:
                v = v / max(range_y, 1e-6)
            uvs.extend([u, v])

    return uvs


def build_preview_glb(
    spec: SceneSpecV2,
    *,
    floor: FloorMesh,
    ceiling: FloorMesh | None = None,
    wall_solids: list[WallSolid],
    openings: list[OpeningProxy],
    structural_proxies: list[StructuralProxy],
    furniture_bindings: list[DesignAssetBinding],
    ceiling_height_mm: float | None = None,
    material_slot_dimensions: dict[str, tuple[float | None, float | None]] | None = None,
) -> GlbBuildResult:
    buf = _BufferBuilder()
    accessors: list[dict[str, Any]] = []
    buffer_views: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = [
        {
            "name": "mat_structure_neutral",
            "pbrMetallicRoughness": {
                "baseColorFactor": [0.82, 0.82, 0.84, 1.0],
                "metallicFactor": 0.0,
                "roughnessFactor": 0.9,
            },
            "extras": {"role": "procedural_neutral", "slot": "structure"},
        },
        {
            "name": "mat_opening_glass",
            "pbrMetallicRoughness": {
                "baseColorFactor": [0.55, 0.75, 0.95, 0.35],
                "metallicFactor": 0.0,
                "roughnessFactor": 0.2,
            },
            "alphaMode": "BLEND",
            "extras": {"role": "opening_proxy", "non_structural": True},
        },
        {
            "name": "mat_furniture_proxy",
            "pbrMetallicRoughness": {
                "baseColorFactor": [0.72, 0.68, 0.62, 1.0],
                "metallicFactor": 0.0,
                "roughnessFactor": 0.8,
            },
            "extras": {"role": "furniture_proxy"},
        },
    ]
    manifest_nodes: list[ManifestNodeRef] = []

    def add_mesh(
        positions: list[float],
        indices: list[int],
        material: int,
        *,
        uvs: list[float] | None = None,
    ) -> int:
        # positions already in meters
        min_v = [min(positions[i::3]) for i in range(3)]
        max_v = [max(positions[i::3]) for i in range(3)]
        poff, plen = buf.add_f32(positions)
        ioff, ilen = buf.add_u16(indices)
        bv_pos = len(buffer_views)
        buffer_views.append(
            {"buffer": 0, "byteOffset": poff, "byteLength": plen, "target": 34962}
        )
        bv_idx = len(buffer_views)
        buffer_views.append(
            {"buffer": 0, "byteOffset": ioff, "byteLength": ilen, "target": 34963}
        )
        acc_pos = len(accessors)
        accessors.append(
            {
                "bufferView": bv_pos,
                "componentType": 5126,
                "count": len(positions) // 3,
                "type": "VEC3",
                "max": max_v,
                "min": min_v,
            }
        )
        acc_idx = len(accessors)
        accessors.append(
            {
                "bufferView": bv_idx,
                "componentType": 5123,
                "count": len(indices),
                "type": "SCALAR",
            }
        )

        attributes: dict[str, int] = {"POSITION": acc_pos}

        # Add UV coordinates if provided
        if uvs is not None and len(uvs) > 0:
            uv_off, uv_len = buf.add_f32(uvs)
            bv_uv = len(buffer_views)
            buffer_views.append(
                {"buffer": 0, "byteOffset": uv_off, "byteLength": uv_len, "target": 34962}
            )
            acc_uv = len(accessors)
            accessors.append(
                {
                    "bufferView": bv_uv,
                    "componentType": 5126,
                    "count": len(uvs) // 2,
                    "type": "VEC2",
                }
            )
            attributes["TEXCOORD_0"] = acc_uv

        mesh_index = len(meshes)
        meshes.append(
            {
                "primitives": [
                    {
                        "attributes": attributes,
                        "indices": acc_idx,
                        "material": material,
                        "mode": 4,
                    }
                ]
            }
        )
        return mesh_index

    # unit box mesh (meters); nodes scale it
    box_pos, box_uvs, box_idx = _box_mesh()
    box_mesh_index = add_mesh(box_pos, box_idx, 0, uvs=box_uvs)
    glass_mesh_index = add_mesh(box_pos, box_idx, 1, uvs=box_uvs)
    furniture_mesh_index = add_mesh(box_pos, box_idx, 2, uvs=box_uvs)

    # floor mesh with UV coordinates
    floor_pos: list[float] = []
    for x, y, z in floor.vertices_mm:
        floor_pos.extend([x * MM_TO_M, y * MM_TO_M, z * MM_TO_M])
    floor_dims = (material_slot_dimensions or {}).get("floor", (None, None))
    floor_uvs = _compute_uv_for_planar_mesh(
        floor_pos, tile_width_m=floor_dims[0], tile_height_m=floor_dims[1]
    )
    floor_mesh_index = add_mesh(floor_pos, floor.indices, 0, uvs=floor_uvs)
    floor_node = len(nodes)
    nodes.append(
        {
            "name": f"floor:{floor.room_id}",
            "mesh": floor_mesh_index,
            "extras": {
                "semantic_id": floor.room_id,
                "kind": "floor",
                "compiler": GLB_WRITER_VERSION,
            },
        }
    )
    manifest_nodes.append(
        ManifestNodeRef(
            semantic_id=floor.room_id,
            kind="floor",
            glb_node_name=f"floor:{floor.room_id}",
            world_x_mm=0.0,
            world_y_mm=0.0,
            world_z_mm=0.0,
        )
    )

    # ceiling mesh (if provided)
    if ceiling is not None and ceiling_height_mm is not None:
        ceiling_pos: list[float] = []
        for x, y, z in ceiling.vertices_mm:
            ceiling_pos.extend([x * MM_TO_M, y * MM_TO_M, z * MM_TO_M])
        ceiling_dims = (material_slot_dimensions or {}).get("ceiling", (None, None))
        ceiling_uvs = _compute_uv_for_planar_mesh(
            ceiling_pos, tile_width_m=ceiling_dims[0], tile_height_m=ceiling_dims[1]
        )
        ceiling_mesh_index = add_mesh(ceiling_pos, ceiling.indices, 0, uvs=ceiling_uvs)
        nodes.append(
            {
                "name": f"ceiling:{ceiling.room_id}",
                "mesh": ceiling_mesh_index,
                "extras": {
                    "semantic_id": ceiling.room_id,
                    "kind": "ceiling",
                    "compiler": GLB_WRITER_VERSION,
                    "ceiling_height_mm": ceiling_height_mm,
                },
            }
        )
        manifest_nodes.append(
            ManifestNodeRef(
                semantic_id=ceiling.room_id,
                kind="ceiling",
                glb_node_name=f"ceiling:{ceiling.room_id}",
                world_x_mm=0.0,
                world_y_mm=ceiling_height_mm,
                world_z_mm=0.0,
            )
        )

    def add_box_node(
        *,
        name: str,
        mesh_index: int,
        cx: float,
        cy: float,
        cz: float,
        sx: float,
        sy: float,
        sz: float,
        yaw_deg: float,
        extras: dict[str, Any],
        manifest_kind: str,
        width_mm: float,
        depth_mm: float,
        height_mm: float,
        orientation_deg: float,
    ) -> None:
        nodes.append(
            {
                "name": name,
                "mesh": mesh_index,
                "translation": [cx * MM_TO_M, cy * MM_TO_M, cz * MM_TO_M],
                "rotation": _quat_yaw_deg(yaw_deg),
                "scale": [sx * MM_TO_M, sy * MM_TO_M, sz * MM_TO_M],
                "extras": extras,
            }
        )
        manifest_nodes.append(
            ManifestNodeRef(
                semantic_id=str(extras.get("semantic_id") or name),
                kind=manifest_kind,
                glb_node_name=name,
                world_x_mm=cx,
                world_y_mm=cy,
                world_z_mm=cz,
                width_mm=width_mm,
                depth_mm=depth_mm,
                height_mm=height_mm,
                orientation_deg=orientation_deg,
                extras={k: v for k, v in extras.items() if k != "semantic_id"},
            )
        )

    # Get wall material dimensions for UV tiling
    wall_dims = (material_slot_dimensions or {}).get("wall", (None, None))
    wall_tile_width_m = wall_dims[0]
    wall_tile_height_m = wall_dims[1]

    for solid in wall_solids:
        name = f"wall:{solid.wall_id}:{solid.segment_index}:{solid.solid_index}"
        # Create wall-specific mesh with proper UV tiling
        wall_width_m = solid.length_mm * MM_TO_M
        wall_height_m = solid.height_mm * MM_TO_M
        wall_depth_m = solid.thickness_mm * MM_TO_M
        wall_pos, wall_uvs, wall_idx = _wall_box_mesh(
            wall_width_m,
            wall_height_m,
            wall_depth_m,
            tile_width_m=wall_tile_width_m,
            tile_height_m=wall_tile_height_m,
        )
        wall_mesh_index = add_mesh(wall_pos, wall_idx, 0, uvs=wall_uvs)
        # Wall node at actual position (no scaling needed since mesh is already sized)
        nodes.append(
            {
                "name": name,
                "mesh": wall_mesh_index,
                "translation": [
                    solid.center_x_mm * MM_TO_M,
                    (solid.bottom_mm + solid.height_mm * 0.5) * MM_TO_M,
                    solid.center_z_mm * MM_TO_M,
                ],
                "rotation": _quat_yaw_deg(solid.yaw_deg),
                "extras": {
                    "semantic_id": solid.wall_id,
                    "kind": "wall_solid",
                    "segment_index": solid.segment_index,
                    "solid_index": solid.solid_index,
                    "compiler": GLB_WRITER_VERSION,
                },
            }
        )
        manifest_nodes.append(
            ManifestNodeRef(
                semantic_id=solid.wall_id,
                kind="wall_solid",
                glb_node_name=name,
                world_x_mm=solid.center_x_mm,
                world_y_mm=solid.bottom_mm + solid.height_mm * 0.5,
                world_z_mm=solid.center_z_mm,
                width_mm=solid.length_mm,
                depth_mm=solid.thickness_mm,
                height_mm=solid.height_mm,
                orientation_deg=solid.yaw_deg,
                extras={
                    "segment_index": solid.segment_index,
                    "solid_index": solid.solid_index,
                },
            )
        )

    for opening in openings:
        name = f"opening:{opening.opening_id}"
        add_box_node(
            name=name,
            mesh_index=glass_mesh_index,
            cx=opening.center_x_mm,
            cy=opening.bottom_mm + opening.height_mm * 0.5,
            cz=opening.center_z_mm,
            sx=opening.width_mm,
            sy=opening.height_mm,
            sz=opening.thickness_mm,
            yaw_deg=opening.yaw_deg,
            extras={
                "semantic_id": opening.opening_id,
                "kind": "opening_proxy",
                "opening_kind": opening.kind,
                "non_structural": True,
                "host_wall_id": opening.host_wall_id,
            },
            manifest_kind="opening_proxy",
            width_mm=opening.width_mm,
            depth_mm=opening.thickness_mm,
            height_mm=opening.height_mm,
            orientation_deg=opening.yaw_deg,
        )

    for element in structural_proxies:
        name = f"structure:{element.element_id}"
        add_box_node(
            name=name,
            mesh_index=box_mesh_index,
            cx=element.center_x_mm,
            cy=element.bottom_mm + element.height_mm * 0.5,
            cz=element.center_z_mm,
            sx=element.width_mm,
            sy=element.height_mm,
            sz=element.depth_mm,
            yaw_deg=element.yaw_deg,
            extras={
                "semantic_id": element.element_id,
                "kind": "structure_proxy",
                "structure_kind": element.kind,
            },
            manifest_kind="structure_proxy",
            width_mm=element.width_mm,
            depth_mm=element.depth_mm,
            height_mm=element.height_mm,
            orientation_deg=element.yaw_deg,
        )

    binding_by_slot = {b.slot_id: b for b in furniture_bindings}
    for item in sorted(spec.design.furniture_instances, key=lambda x: x.slot_id):
        binding = binding_by_slot.get(item.slot_id)
        name = f"furniture:{item.slot_id}"
        add_box_node(
            name=name,
            mesh_index=furniture_mesh_index,
            cx=item.world_x_mm,
            cy=(float(item.base_elevation_mm or 0.0) + item.height_mm * 0.5),
            cz=item.world_z_mm,
            sx=item.width_mm,
            sy=item.height_mm,
            sz=item.depth_mm,
            # 与控制图 canonical +Z 正面 → 布局朝向的换算一致。
            yaw_deg=90.0 - item.orientation_deg,
            extras={
                "semantic_id": item.slot_id,
                "kind": "furniture_proxy",
                "resolution_status": binding.status if binding else "unresolved",
                "design_asset_id": binding.design_asset_id if binding else None,
                "design_asset_code": binding.design_asset_code if binding else None,
                "placeholder": True,
            },
            manifest_kind="furniture_proxy",
            width_mm=item.width_mm,
            depth_mm=item.depth_mm,
            height_mm=item.height_mm,
            orientation_deg=item.orientation_deg,
        )

    cam = spec.presentation.camera
    out = spec.presentation.output_size
    vfov = _horizontal_fov_to_vertical(
        float(cam.fov_horizontal_deg.value), out.width, out.height
    )
    camera_index = 0
    cameras = [
        {
            "type": "perspective",
            "perspective": {
                "aspectRatio": out.width / max(out.height, 1),
                "yfov": math.radians(vfov),
                "znear": float(cam.near_mm.value) * MM_TO_M,
                "zfar": float(cam.far_mm.value) * MM_TO_M,
            },
        }
    ]
    camera_rotation = _look_at_rotation(
        (cam.eye_mm.x, cam.eye_mm.y, cam.eye_mm.z),
        (cam.target_mm.x, cam.target_mm.y, cam.target_mm.z),
        (cam.up.x, cam.up.y, cam.up.z),
    )
    nodes.append(
        {
            "name": "camera:main",
            "camera": camera_index,
            "translation": [
                cam.eye_mm.x * MM_TO_M,
                cam.eye_mm.y * MM_TO_M,
                cam.eye_mm.z * MM_TO_M,
            ],
            "rotation": camera_rotation,
            "extras": {
                "semantic_id": "main_camera",
                "kind": "camera",
                "eye_mm": [cam.eye_mm.x, cam.eye_mm.y, cam.eye_mm.z],
                "target_mm": [cam.target_mm.x, cam.target_mm.y, cam.target_mm.z],
                "up": [cam.up.x, cam.up.y, cam.up.z],
                "fov_horizontal_deg": float(cam.fov_horizontal_deg.value),
                "fov_vertical_deg": vfov,
            },
        }
    )
    manifest_nodes.append(
        ManifestNodeRef(
            semantic_id="main_camera",
            kind="camera",
            glb_node_name="camera:main",
            world_x_mm=cam.eye_mm.x,
            world_y_mm=cam.eye_mm.y,
            world_z_mm=cam.eye_mm.z,
            orientation_deg=None,
            extras={
                "target_mm": [cam.target_mm.x, cam.target_mm.y, cam.target_mm.z],
                "fov_horizontal_deg": float(cam.fov_horizontal_deg.value),
                "fov_vertical_deg": vfov,
            },
        )
    )

    root_children = list(range(len(nodes)))
    root_index = len(nodes)
    nodes.append({"name": "scene_root", "children": root_children})
    _ = floor_node

    gltf = {
        "asset": {
            "version": "2.0",
            "generator": GLB_WRITER_VERSION,
            "extras": {
                "scene_spec_content_hash": spec.metadata.content_hash,
                "compiler_version": COMPILER_VERSION,
                "coordinate": "gltf_y_up_meters_from_scenespec_mm",
            },
        },
        "scene": 0,
        "scenes": [{"nodes": [root_index]}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "cameras": cameras,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(buf.data)}],
    }

    json_bytes = json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4:
        json_bytes += b" "
    bin_bytes = bytes(buf.data)
    while len(bin_bytes) % 4:
        bin_bytes += b"\x00"

    total = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    header = struct.pack("<III", _GLB_MAGIC, 2, total)
    json_chunk = struct.pack("<II", len(json_bytes), _JSON_CHUNK) + json_bytes
    bin_chunk = struct.pack("<II", len(bin_bytes), _BIN_CHUNK) + bin_bytes
    glb = header + json_chunk + bin_chunk
    return GlbBuildResult(
        glb_bytes=glb,
        content_hash=sha256_hex(glb),
        nodes=sorted(manifest_nodes, key=lambda n: (n.kind, n.semantic_id, n.glb_node_name)),
    )


def parse_glb_json_chunk(glb: bytes) -> dict[str, Any]:
    if len(glb) < 12:
        raise ValueError("glb too short")
    magic, version, length = struct.unpack_from("<III", glb, 0)
    if magic != _GLB_MAGIC or version != 2:
        raise ValueError("invalid glb header")
    if length != len(glb):
        raise ValueError("glb length mismatch")
    offset = 12
    chunk_len, chunk_type = struct.unpack_from("<II", glb, offset)
    offset += 8
    if chunk_type != _JSON_CHUNK:
        raise ValueError("first chunk must be JSON")
    raw = glb[offset : offset + chunk_len].rstrip(b" ")
    return json.loads(raw.decode("utf-8"))
