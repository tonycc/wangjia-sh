"""M4-2 GLB 栅格化器：解析与 canonical→世界变换单测。"""

from __future__ import annotations

import hashlib
import json
import math
import struct

import numpy as np
import pytest

from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.glb_rasterizer import (
    GEOMETRY_CONTROL_RECIPE_VERSION,
    GlbMesh,
    GlbRasterizeError,
    furniture_fit_scale,
    mesh_axis_extents_m,
    parse_glb_mesh,
    placement_matrix,
    rasterize_geometry_control_maps,
    transform_vertices,
)
from app.domains.rendering.layout_model import FurnitureItem, FurnitureLayout
from app.domains.rendering.semantic_map import (
    SEMANTIC_PALETTE_VERSION,
    _semantic_furniture_color,
    build_semantic_canvas,
)


def _pad4(data: bytes, pad: bytes = b"\x00") -> bytes:
    return data + pad * ((4 - len(data) % 4) % 4)


def _minimal_glb(
    *,
    with_indices: bool = True,
    mode: int = 4,
    indices: np.ndarray | None = None,
    index_accessor_type: str = "SCALAR",
    index_component_type: int = 5123,
    extra_vertices: int = 0,
) -> bytes:
    """单个三角形 GLB：默认 3 顶点 float32 VEC3。"""
    base = np.array(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32
    )
    if extra_vertices:
        pad = np.zeros((extra_vertices, 3), dtype=np.float32)
        positions = np.concatenate([base, pad], axis=0)
    else:
        positions = base
    pos_bytes = positions.tobytes()
    if indices is None:
        indices = np.array([0, 1, 2], dtype=np.uint16)
    idx_bytes = _pad4(np.asarray(indices).tobytes())

    binary = pos_bytes + idx_bytes
    buffer_views = [
        {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes)},
    ]
    accessors = [
        {
            "bufferView": 0,
            "componentType": 5126,
            "count": int(len(positions)),
            "type": "VEC3",
            "min": [0.0, 0.0, 0.0],
            "max": [1.0, 1.0, 0.0],
        },
    ]
    primitive: dict = {"attributes": {"POSITION": 0}, "mode": mode}
    if with_indices:
        buffer_views.append(
            {"buffer": 0, "byteOffset": len(pos_bytes), "byteLength": len(indices.tobytes())}
        )
        accessors.append(
            {
                "bufferView": 1,
                "componentType": index_component_type,
                "count": int(np.asarray(indices).size),
                "type": index_accessor_type,
            }
        )
        primitive["indices"] = 1

    document = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
        "meshes": [{"primitives": [primitive]}],
    }
    return _pack_glb(document, binary)


def _pack_glb(document: dict, binary: bytes) -> bytes:
    json_bytes = _pad4(json.dumps(document).encode("utf-8"), b" ")
    return (
        struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(json_bytes) + 8 + len(binary))
        + struct.pack("<II", len(json_bytes), 0x4E4F534A)
        + json_bytes
        + struct.pack("<II", len(binary), 0x004E4942)
        + binary
    )


def _unpack_glb(data: bytes) -> tuple[dict, bytes]:
    json_len = struct.unpack_from("<I", data, 12)[0]
    json_start = 20
    document = json.loads(data[json_start : json_start + json_len].rstrip(b" \t\r\n\x00"))
    binary = data[json_start + json_len + 8 :]
    return document, binary


def _glb_with_nan_position() -> bytes:
    """首个顶点 X 为 NaN：类型/布局合法，但光栅化会炸成 int(NaN)。"""
    document, binary = _unpack_glb(_minimal_glb())
    mutated = bytearray(binary)
    struct.pack_into("<f", mutated, 0, float("nan"))
    return _pack_glb(document, bytes(mutated))


def _glb_with_sparse_position(*, include_base_view: bool = True) -> bytes:
    """POSITION 带 sparse 覆盖：旧逻辑会忽略 overlay，把 base 当最终几何。"""
    document, binary = _unpack_glb(_minimal_glb())
    document["accessors"][0]["sparse"] = {
        "count": 1,
        "indices": {"bufferView": 1, "componentType": 5123, "byteOffset": 0},
        "values": {"bufferView": 0, "byteOffset": 0},
    }
    if not include_base_view:
        document["accessors"][0].pop("bufferView", None)
    return _pack_glb(document, binary)


def _glb_with_short_position_view() -> bytes:
    """POSITION view 只有 24 字节，accessor.count=3；后续 12 字节是垃圾。"""
    real = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=np.float32).tobytes()
    garbage = np.array([9.0, 9.0, 9.0], dtype=np.float32).tobytes()
    indices = np.array([0, 1, 2], dtype=np.uint16)
    idx_bytes = _pad4(indices.tobytes())
    binary = real + garbage + idx_bytes
    document = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 24},
            {"buffer": 0, "byteOffset": 36, "byteLength": len(indices.tobytes())},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
        "meshes": [
            {"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}]}
        ],
    }
    return _pack_glb(document, binary)


def _glb_with_strided_positions() -> bytes:
    """VEC3 + 4 字节 padding，byteStride=16；padding 若被当顶点会得到错误几何。"""
    pad = b"\xff\xff\xff\xff"
    chunks: list[bytes] = []
    for vertex in ([0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]):
        chunks.append(np.array(vertex, dtype=np.float32).tobytes())
        chunks.append(pad)
    pos_bytes = b"".join(chunks)
    indices = np.array([0, 1, 2], dtype=np.uint16)
    idx_bytes = _pad4(indices.tobytes())
    binary = pos_bytes + idx_bytes
    document = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes), "byteStride": 16},
            {
                "buffer": 0,
                "byteOffset": len(pos_bytes),
                "byteLength": len(indices.tobytes()),
            },
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
        "meshes": [
            {"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}]}
        ],
    }
    return _pack_glb(document, binary)


def test_parse_glb_mesh_with_indices() -> None:
    mesh = parse_glb_mesh(_minimal_glb(with_indices=True))
    assert mesh.vertices.shape == (3, 3)
    assert mesh.triangles.shape == (1, 3)
    assert mesh.triangles[0].tolist() == [0, 1, 2]


def test_parse_glb_mesh_without_indices() -> None:
    mesh = parse_glb_mesh(_minimal_glb(with_indices=False))
    assert mesh.triangles[0].tolist() == [0, 1, 2]


def test_parse_glb_mesh_rejects_triangle_strip() -> None:
    with pytest.raises(GlbRasterizeError, match="TRIANGLES"):
        parse_glb_mesh(_minimal_glb(mode=5))


def test_ai_control_strip_rejected_by_validation_and_rasterizer(tmp_path) -> None:
    from pathlib import Path

    from app.domains.design_assets.artifact_validation import (
        ArtifactValidationError,
        validate_converter_artifacts,
    )
    from app.domains.design_assets.derivation import (
        ConverterArtifactV1,
        ResolvedConverterArtifact,
    )

    data = _minimal_glb(mode=5)
    path = Path(tmp_path) / "ai_control_strip.glb"
    path.write_bytes(data)
    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=ConverterArtifactV1.model_validate(
                        {
                            "purpose": "ai_control",
                            "relative_path": path.name,
                            "format": "glb",
                            "mime_type": "model/gltf-binary",
                            "triangle_count": 1,
                            "vertex_count": 3,
                            "material_count": 1,
                            "draw_call_count": 1,
                            "max_texture_edge_px": 0,
                        }
                    ),
                    path=path,
                ),
            )
        )
    assert captured.value.code == "DERIVATION_ARTIFACT_FORMAT_INVALID"
    with pytest.raises(GlbRasterizeError, match="TRIANGLES"):
        parse_glb_mesh(data)


def test_parse_glb_mesh_rejects_out_of_range_indices() -> None:
    data = _minimal_glb(indices=np.array([0, 1, 99], dtype=np.uint16))
    with pytest.raises(GlbRasterizeError, match="索引越界"):
        parse_glb_mesh(data)


def test_parse_glb_mesh_rejects_index_count_not_multiple_of_three() -> None:
    data = _minimal_glb(indices=np.array([0, 1, 2, 0], dtype=np.uint16))
    with pytest.raises(GlbRasterizeError, match="3 的倍数"):
        parse_glb_mesh(data)


def test_parse_glb_mesh_rejects_non_scalar_indices() -> None:
    data = _minimal_glb(index_accessor_type="VEC3")
    with pytest.raises(GlbRasterizeError, match="SCALAR"):
        parse_glb_mesh(data)


def test_parse_glb_mesh_rejects_non_indexed_vertex_count_not_multiple_of_three() -> None:
    data = _minimal_glb(with_indices=False, extra_vertices=1)
    with pytest.raises(GlbRasterizeError, match="3 的倍数"):
        parse_glb_mesh(data)


def test_parse_glb_mesh_rejects_short_buffer_view() -> None:
    with pytest.raises(GlbRasterizeError, match="越界"):
        parse_glb_mesh(_glb_with_short_position_view())


def test_parse_glb_mesh_respects_byte_stride() -> None:
    mesh = parse_glb_mesh(_glb_with_strided_positions())
    assert np.allclose(mesh.vertices[0], [0.0, 0.0, 0.0])
    assert np.allclose(mesh.vertices[1], [1.0, 0.0, 0.0])
    assert np.allclose(mesh.vertices[2], [0.0, 1.0, 0.0])


def test_parse_glb_mesh_rejects_invalid_component_type() -> None:
    data = _minimal_glb()
    # 把 POSITION componentType 改成非法字符串，必须 GlbRasterizeError 而不是 TypeError。
    document, binary = _unpack_glb(data)
    document["accessors"][0]["componentType"] = "5126"
    with pytest.raises(GlbRasterizeError, match="componentType"):
        parse_glb_mesh(_pack_glb(document, binary))


def test_parse_glb_mesh_rejects_non_finite_positions() -> None:
    with pytest.raises(GlbRasterizeError, match="非有限"):
        parse_glb_mesh(_glb_with_nan_position())


def test_parse_glb_mesh_rejects_sparse_accessor() -> None:
    with pytest.raises(GlbRasterizeError, match="sparse"):
        parse_glb_mesh(_glb_with_sparse_position())
    with pytest.raises(GlbRasterizeError, match="sparse"):
        parse_glb_mesh(_glb_with_sparse_position(include_base_view=False))


def _ai_control_declaration(relative_path: str):
    from app.domains.design_assets.derivation import ConverterArtifactV1

    return ConverterArtifactV1.model_validate(
        {
            "purpose": "ai_control",
            "relative_path": relative_path,
            "format": "glb",
            "mime_type": "model/gltf-binary",
            "triangle_count": 1,
            "vertex_count": 3,
            "material_count": 0,
            "draw_call_count": 1,
            "max_texture_edge_px": 0,
        }
    )


def test_ai_control_position_semantics_gate_validator_parser_rasterizer(tmp_path) -> None:
    """NaN / sparse 必须在派生校验与解析阶段失败，不得进入语义图光栅化。"""
    from pathlib import Path

    from app.domains.design_assets.artifact_validation import (
        ArtifactValidationError,
        validate_converter_artifacts,
    )
    from app.domains.design_assets.derivation import ResolvedConverterArtifact

    def validate(name: str, data: bytes):
        path = Path(tmp_path) / name
        path.write_bytes(data)
        return validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=_ai_control_declaration(path.name),
                    path=path,
                ),
            )
        )

    for name, data, match in (
        ("nan.glb", _glb_with_nan_position(), "非有限"),
        ("sparse.glb", _glb_with_sparse_position(), "sparse"),
    ):
        with pytest.raises(ArtifactValidationError) as captured:
            validate(name, data)
        assert captured.value.code == "DERIVATION_ARTIFACT_FORMAT_INVALID"
        assert match in captured.value.message
        with pytest.raises(GlbRasterizeError, match=match):
            parse_glb_mesh(data)

    good = _minimal_glb()
    assert validate("good.glb", good)[0].vertex_count == 3
    mesh = parse_glb_mesh(good)
    model, layout = _semantic_model_and_layout()
    canvas = build_semantic_canvas(
        model,
        "living_room",
        640,
        640,
        room_id="room-living",
        furniture_layout=layout,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION,
        furniture_meshes={layout.items[0].slot_id: mesh},
        **_CAM,
    )
    assert canvas is not None
    color = _semantic_furniture_color("沙发", SEMANTIC_PALETTE_VERSION)
    assert _count_color(canvas, color) > 0


def test_parse_glb_mesh_rejects_bad_magic() -> None:
    with pytest.raises(GlbRasterizeError):
        parse_glb_mesh(b"not-a-glb")


def test_placement_matrix_translation_and_rotation() -> None:
    mesh = parse_glb_mesh(_minimal_glb())
    # orientation=0：顶点 (1,0,0) 经朝向换算(预旋90°)后落 +Z，再平移到 (wx,0,wz)
    m = placement_matrix(orientation_deg=0.0, world_x_m=2.0, world_z_m=3.0)
    world = transform_vertices(mesh, m)
    assert np.allclose(world[0], [2.0, 0.0, 3.0])  # 原点平移
    # (1,0,0) 绕 +Y 旋 90° -> (0,0,-1)，+ 平移 -> (2,0,2)
    assert np.allclose(world[1], [2.0, 0.0, 2.0], atol=1e-6)


def test_placement_aligns_canonical_front_z_with_orientation() -> None:
    """P1-4：canonical 正面 +Z 应对齐 FurnitureItem.orientation_deg 朝向。

    canonical 家具正面固定 +Z；orientation 0° 朝世界 +X，90° 朝世界 +Z（布局 +y
    经 _to_world 映射到世界 +z）。正面顶点 (0,0,1) 必须被旋到对应朝向。
    """
    front = np.array([[0.0, 0.0, 1.0], [0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=np.float32)
    mesh = GlbMesh(vertices=front, triangles=np.array([[0, 1, 2]], dtype=np.int64))
    # orientation=0°：正面 +Z -> 世界 +X
    w0 = transform_vertices(mesh, placement_matrix(
        orientation_deg=0.0, world_x_m=0.0, world_z_m=0.0))
    assert np.allclose(w0[0], [1.0, 0.0, 0.0], atol=1e-6)
    # orientation=90°：正面 +Z -> 世界 +Z（布局 +y）
    w90 = transform_vertices(mesh, placement_matrix(
        orientation_deg=90.0, world_x_m=0.0, world_z_m=0.0))
    assert np.allclose(w90[0], [0.0, 0.0, 1.0], atol=1e-6)


def test_placement_matrix_applies_default_orientation_deg() -> None:
    """default_orientation 与 layout 拆分：R_layout @ R_default，均匀缩放下等价单角叠加。"""
    front = np.array([[0.0, 0.0, 1.0], [0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=np.float32)
    mesh = GlbMesh(vertices=front, triangles=np.array([[0, 1, 2]], dtype=np.int64))
    # ori=0、default=0 → R_layout(90)：正面 +Z → 世界 +X
    base = transform_vertices(
        mesh,
        placement_matrix(orientation_deg=0.0, world_x_m=0.0, world_z_m=0.0),
    )
    assert np.allclose(base[0], [1.0, 0.0, 0.0], atol=1e-6)
    # ori=0、default=90 → R_layout(90) @ R_default(90) = rotY(180)：正面 +Z → 世界 -Z
    with_default = transform_vertices(
        mesh,
        placement_matrix(
            orientation_deg=0.0,
            world_x_m=0.0,
            world_z_m=0.0,
            default_orientation_deg=90.0,
        ),
    )
    assert np.allclose(with_default[0], [0.0, 0.0, -1.0], atol=1e-6)


def test_placement_fit_scale_after_default_orientation_keeps_footprint() -> None:
    """非方形模型 + default_orientation=90°：须先校正再分轴缩放，世界 footprint 不互换。

    模型 canonical 2m×1m（X×Z）；默认朝向 90° 后局部 AABB 变为 1m×2m。
    若在旋转前按 2×1 贴合再叠 default，目标 2m×1m 会变成 1m×2m。
    """
    v = np.array(
        [
            [-1.0, 0.0, -0.5],
            [1.0, 0.0, -0.5],
            [1.0, 0.0, 0.5],
            [-1.0, 0.0, 0.5],
            [-1.0, 0.8, -0.5],
            [1.0, 0.8, 0.5],
        ],
        dtype=np.float32,
    )
    mesh = GlbMesh(vertices=v, triangles=np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64))
    assert mesh_axis_extents_m(mesh) == pytest.approx((2.0, 0.8, 1.0))
    assert mesh_axis_extents_m(mesh, yaw_deg=90.0) == pytest.approx((1.0, 0.8, 2.0))

    default_ori = 90.0
    # 布局 footprint 2m 宽 × 1m 深；ori=90 → 世界 X=宽、Z=深
    scale = furniture_fit_scale(
        mesh_axis_extents_m(mesh, yaw_deg=default_ori),
        width_mm=2000,
        depth_mm=1000,
        height_mm=800,
    )
    assert scale[0] == pytest.approx(2.0)  # 校正后 1m → 2m
    assert scale[2] == pytest.approx(0.5)  # 校正后 2m → 1m

    world = transform_vertices(
        mesh,
        placement_matrix(
            orientation_deg=90.0,
            world_x_m=0.0,
            world_z_m=0.0,
            scale_xyz=scale,
            default_orientation_deg=default_ori,
        ),
    )
    x_span = float(world[:, 0].max() - world[:, 0].min())
    z_span = float(world[:, 2].max() - world[:, 2].min())
    y_span = float(world[:, 1].max() - world[:, 1].min())
    assert x_span == pytest.approx(2.0, abs=1e-6)
    assert z_span == pytest.approx(1.0, abs=1e-6)
    assert y_span == pytest.approx(0.8, abs=1e-6)

    # 对照：旋转前贴合 + 单角叠 default → footprint 互换为 1×2
    broken_scale = furniture_fit_scale(
        mesh_axis_extents_m(mesh),
        width_mm=2000,
        depth_mm=1000,
        height_mm=800,
    )
    theta = math.radians(90.0 - 90.0 + default_ori)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    sx, sy, sz = broken_scale
    broken_m = np.array(
        [
            [cos_t * sx, 0.0, sin_t * sz, 0.0],
            [0.0, sy, 0.0, 0.0],
            [-sin_t * sx, 0.0, cos_t * sz, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    # R @ S applied as (R @ S) @ v — same as old T@R@S with T=I
    broken = transform_vertices(mesh, broken_m)
    assert float(broken[:, 0].max() - broken[:, 0].min()) == pytest.approx(1.0, abs=1e-6)
    assert float(broken[:, 2].max() - broken[:, 2].min()) == pytest.approx(2.0, abs=1e-6)


def test_placement_does_not_reapply_source_transform() -> None:
    """P1-3 回归：ai_control.glb 顶点已 canonical，默认摆放不二次应用源→canonical 缩放。

    派生已把 source scale/offset 烘焙进顶点；placement 默认 scale=1，边长不变。
    （布局 footprint 贴合另见 furniture_fit_scale / scale_xyz，不得与源矩阵混淆。）
    """
    mesh = parse_glb_mesh(_minimal_glb())
    m = placement_matrix(orientation_deg=0.0, world_x_m=10.0, world_z_m=0.0)
    world = transform_vertices(mesh, m)
    # (1,0,0) 经 rotY(90-0)=rotY(90) -> (0,0,-1)，+ 平移(10,0,0) -> (10,0,-1)；模长 1 不变
    assert np.allclose(world[1], [10.0, 0.0, -1.0], atol=1e-6)
    assert np.isclose(np.linalg.norm(world[1] - world[0]), 1.0)  # 边长不被缩放


def test_furniture_fit_scale_shrinks_overdeep_mesh_to_footprint() -> None:
    """进深偏大的 canonical 网格必须按布局 depth_mm 压缩，否则靠背会埋进墙。

    旧路径只做旋转+平移：1.2m 深模型贴 0.9m 足迹时穿墙；分轴贴合后世界进深=足迹。
    """
    # 布局 2000×900×800；模型 bbox 宽 2m、高 1m、深 1.2m
    sx, sy, sz = furniture_fit_scale(
        (2.0, 1.0, 1.2),
        width_mm=2000,
        depth_mm=900,
        height_mm=800,
    )
    assert sx == pytest.approx(1.0)
    assert sy == pytest.approx(0.8)
    assert sz == pytest.approx(0.75)
    assert 1.2 * sz == pytest.approx(0.9)


def test_placement_matrix_applies_fit_scale_before_yaw() -> None:
    """scale_xyz 在 canonical 局部先贴合，再 yaw，使世界进深等于布局足迹。"""
    # 宽 2、高 1、深 1.2 的轴对齐盒（底面中心原点）
    v = np.array(
        [
            [-1.0, 0.0, -0.6],
            [1.0, 0.0, -0.6],
            [1.0, 0.0, 0.6],
            [-1.0, 0.0, 0.6],
            [-1.0, 1.0, -0.6],
            [1.0, 1.0, 0.6],
        ],
        dtype=np.float32,
    )
    mesh = GlbMesh(vertices=v, triangles=np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64))
    extents = mesh_axis_extents_m(mesh)
    assert extents == pytest.approx((2.0, 1.0, 1.2))
    scale = furniture_fit_scale(extents, width_mm=2000, depth_mm=900, height_mm=800)
    # orientation=90°：canonical +Z → 世界 +Z；贴合后世界 Z 跨度应为 0.9m
    m = placement_matrix(
        orientation_deg=90.0,
        world_x_m=0.0,
        world_z_m=0.0,
        scale_xyz=scale,
    )
    world = transform_vertices(mesh, m)
    z_span = float(world[:, 2].max() - world[:, 2].min())
    x_span = float(world[:, 0].max() - world[:, 0].min())
    y_span = float(world[:, 1].max() - world[:, 1].min())
    assert z_span == pytest.approx(0.9, abs=1e-6)
    assert x_span == pytest.approx(2.0, abs=1e-6)
    assert y_span == pytest.approx(0.8, abs=1e-6)


# --- 真几何渲染集成（build_semantic_canvas 注入 furniture_meshes） ---

def _cube_mesh(size_m: float = 1.0) -> GlbMesh:
    """单位立方体（12 三角），canonical 局部帧，原点在底面中心。"""
    s = size_m
    h = size_m
    v = np.array(
        [
            [-s / 2, 0, -s / 2], [s / 2, 0, -s / 2], [s / 2, 0, s / 2], [-s / 2, 0, s / 2],
            [-s / 2, h, -s / 2], [s / 2, h, -s / 2], [s / 2, h, s / 2], [-s / 2, h, s / 2],
        ],
        dtype=np.float32,
    )
    tri = np.array(
        [
            [0, 2, 1], [0, 3, 2],  # 底
            [4, 5, 6], [4, 6, 7],  # 顶
            [0, 1, 5], [0, 5, 4],  # 前
            [1, 2, 6], [1, 6, 5],  # 右
            [2, 3, 7], [2, 7, 6],  # 后
            [3, 0, 4], [3, 4, 7],  # 左
        ],
        dtype=np.int64,
    )
    return GlbMesh(vertices=v, triangles=tri)


def _semantic_model_and_layout():
    room = RoomGeometry(
        id="room-living", name="客厅", room_type="living_room", area=16.0,
        polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 4000), Point2D(0, 4000)],
    )
    model = SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[])
    item = FurnitureItem(
        slot_id="room-living:sofa:0", name="沙发", role="sofa",
        x_mm=2000.0, y_mm=2000.0, width_mm=1000, depth_mm=1000, height_mm=1000,
        orientation_deg=0.0,
    )
    layout = FurnitureLayout(
        room_id="room-living", items=[item], structure_hash="h",
        origin_world_x=0.0, origin_world_y=0.0,
    )
    return model, layout


_CAM = dict(
    camera_xy=((500.0, 3500.0), (3200.0, 2500.0)),
    camera_eye_height_m=1.6, camera_target_height_m=1.0, camera_fov_horizontal_deg=65.0,
)


def _count_color(canvas, color) -> int:
    px = canvas.pixels
    n = 0
    for i in range(0, len(px), 3):
        if (px[i], px[i + 1], px[i + 2]) == color:
            n += 1
    return n


def test_real_geometry_solid_fill_replaces_footprint() -> None:
    model, layout = _semantic_model_and_layout()
    color = _semantic_furniture_color("沙发", SEMANTIC_PALETTE_VERSION)

    footprint_canvas = build_semantic_canvas(
        model, "living_room", 640, 640, room_id="room-living", furniture_layout=layout,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION, **_CAM,
    )
    mesh_canvas = build_semantic_canvas(
        model, "living_room", 640, 640, room_id="room-living", furniture_layout=layout,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION,
        furniture_meshes={"room-living:sofa:0": _cube_mesh(1.0)}, **_CAM,
    )
    assert footprint_canvas is not None and mesh_canvas is not None
    footprint_px = _count_color(footprint_canvas, color)
    mesh_px = _count_color(mesh_canvas, color)
    # 实体填充应明显多于 footprint 轮廓线（轮廓只描边）
    assert mesh_px > footprint_px
    assert mesh_px > 100  # 真几何立方体应有可观填充面积


def test_missing_mesh_falls_back_to_footprint() -> None:
    model, layout = _semantic_model_and_layout()
    color = _semantic_furniture_color("沙发", SEMANTIC_PALETTE_VERSION)
    # 传入空 meshes / 未命中 slot → 回退 footprint，与不传一致
    fallback = build_semantic_canvas(
        model, "living_room", 640, 640, room_id="room-living", furniture_layout=layout,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION, furniture_meshes={}, **_CAM,
    )
    baseline = build_semantic_canvas(
        model, "living_room", 640, 640, room_id="room-living", furniture_layout=layout,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION, **_CAM,
    )
    assert fallback is not None and baseline is not None
    assert _count_color(fallback, color) == _count_color(baseline, color)


def _centroid(canvas, color) -> tuple[float, float] | None:
    px = canvas.pixels
    xs, ys = [], []
    w = canvas.width
    for i in range(0, len(px), 3):
        if (px[i], px[i + 1], px[i + 2]) == color:
            p = i // 3
            xs.append(p % w)
            ys.append(p // w)
    if not xs:
        return None
    return (sum(xs) / len(xs), sum(ys) / len(ys))


def test_nonzero_origin_mesh_aligns_with_footprint() -> None:
    """P1-1 回归：非零布局原点下，真几何与 footprint 落在同一画面位置。

    修复前 origin_world_x/y（毫米）被直接加到米坐标，真几何被多平移数千米、
    与 footprint 完全分离。修复后两者质心应接近（同一世界位置）。
    """
    room = RoomGeometry(
        id="room-living", name="客厅", room_type="living_room", area=16.0,
        polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 4000), Point2D(0, 4000)],
    )
    model = SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[])
    item = FurnitureItem(
        slot_id="room-living:sofa:0", name="沙发", role="sofa",
        x_mm=2000.0, y_mm=2000.0, width_mm=1000, depth_mm=1000, height_mm=1000,
        orientation_deg=0.0,
    )
    # 非零原点（毫米）：模拟真实户型 bbox min 非 0
    layout = FurnitureLayout(
        room_id="room-living", items=[item], structure_hash="h",
        origin_world_x=1500.0, origin_world_y=800.0,
    )
    color = _semantic_furniture_color("沙发", SEMANTIC_PALETTE_VERSION)
    footprint = build_semantic_canvas(
        model, "living_room", 640, 640, room_id="room-living", furniture_layout=layout,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION, **_CAM,
    )
    mesh = build_semantic_canvas(
        model, "living_room", 640, 640, room_id="room-living", furniture_layout=layout,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION,
        furniture_meshes={"room-living:sofa:0": _cube_mesh(1.0)}, **_CAM,
    )
    fc = _centroid(footprint, color)
    mc = _centroid(mesh, color)
    assert fc is not None and mc is not None
    # 修复前真几何被多平移 origin（毫米）值、飞出画面（mesh 无该色）；修复后必有填充，
    # 且水平方向（x）与 footprint 中心对齐（垂直 y 因实体含顶面投影、轮廓底部偏重，
    # 两形态质心天然有差，不作判据）。
    assert _count_color(mesh, color) > 100
    assert abs(fc[0] - mc[0]) < 30


def test_real_geometry_occluded_by_wall() -> None:
    """G2 红线：家具在墙后（房间外、相机反方向）应被墙体 z-buffer 遮挡，不穿透。"""
    model, layout = _semantic_model_and_layout()
    color = _semantic_furniture_color("沙发", SEMANTIC_PALETTE_VERSION)
    # 把家具搬到相机背后远处（z 远小于相机），真几何应被裁剪/遮挡，几乎无该语义色
    far_item = FurnitureItem(
        slot_id="room-living:sofa:0", name="沙发", role="sofa",
        x_mm=-20000.0, y_mm=-20000.0,  # 远在相机后方/房外
        width_mm=1000, depth_mm=1000, height_mm=1000, orientation_deg=0.0,
    )
    far_layout = FurnitureLayout(
        room_id="room-living", items=[far_item], structure_hash="h",
        origin_world_x=0.0, origin_world_y=0.0,
    )
    canvas = build_semantic_canvas(
        model, "living_room", 640, 640, room_id="room-living", furniture_layout=far_layout,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION,
        furniture_meshes={"room-living:sofa:0": _cube_mesh(1.0)}, **_CAM,
    )
    assert canvas is not None
    # 相机背后/视野外的真几何不应对画面贡献该语义色
    assert _count_color(canvas, color) < 50


# --- ai_control GLB 装载（按冻结 object_path 读取，字节即 canonical） ---


class _AiControlStorage:
    """按 object_path 提供 ai_control GLB 字节。"""

    def __init__(self, objects: dict[str, bytes]):
        self._objects = objects

    def open_object(self, path: str):
        import io

        from app.core.storage import StorageDownload

        return StorageDownload(
            body=io.BytesIO(self._objects[path]),
            content_type="model/gltf-binary",
            content_length=len(self._objects[path]),
        )


def _spec_with_ai_control(object_path: str, content_hash: str | None = None) -> object:
    from types import SimpleNamespace

    from app.domains.scenes.schemas_v2 import ArtifactRefSnapshotV1

    snap = ArtifactRefSnapshotV1(
        asset_id="asset-1",
        design_asset_version_id="version-1",
        purpose="ai_control",
        content_hash=content_hash or ("a" * 64),
        object_path=object_path,
        mime_type="model/gltf-binary",
    )
    design = SimpleNamespace(furniture_artifacts={"room-living:sofa:0": [snap]})
    return SimpleNamespace(design=design)


def test_load_furniture_meshes_returns_parsed_mesh() -> None:
    """P1-3：_load_furniture_meshes 直接返回解析结果（canonical），不读快照矩阵。

    GlbMesh 不再有 source_to_canonical 字段；顶点原样来自 ai_control.glb。
    """
    from app.domains.rendering.pipeline import RenderPipeline

    glb = _minimal_glb()
    storage = _AiControlStorage({"assets/ai_control.glb": glb})
    spec = _spec_with_ai_control(
        "assets/ai_control.glb", content_hash=hashlib.sha256(glb).hexdigest()
    )

    pipeline = object.__new__(RenderPipeline)
    pipeline.storage = _AiControlStorage({})
    pipeline.design_model_storage = storage
    meshes = pipeline._load_furniture_meshes(spec)
    mesh = meshes["room-living:sofa:0"]
    # 顶点原样（未被缩放）
    assert mesh.vertices.shape == (3, 3)
    assert np.allclose(mesh.vertices[1], [1.0, 0.0, 0.0])
    assert not hasattr(mesh, "source_to_canonical")


def test_load_furniture_meshes_skips_when_frozen_renderer_is_v5() -> None:
    """M4-5 在线闸：冻结 v5 时不装载 ai_control，即使快照里有产物。"""
    from types import SimpleNamespace

    from app.domains.rendering.control_bundle import CONTROL_RENDERER_VERSION_V5
    from app.domains.rendering.pipeline import RenderPipeline

    glb = _minimal_glb()
    storage = _AiControlStorage({"assets/ai_control.glb": glb})
    spec = _spec_with_ai_control(
        "assets/ai_control.glb", content_hash=hashlib.sha256(glb).hexdigest()
    )
    spec.metadata = SimpleNamespace(
        input_contract=SimpleNamespace(
            control_renderer_version=CONTROL_RENDERER_VERSION_V5
        )
    )
    pipeline = object.__new__(RenderPipeline)
    pipeline.storage = storage
    assert pipeline._load_furniture_meshes(spec) == {}


def test_geometry_source_slots_splits_real_and_footprint() -> None:
    """M4-5/D4：真几何 vs footprint 逐实例拆分（确定性 + 排序）。"""
    from app.domains.rendering.pipeline import _geometry_source_slots

    items = [
        FurnitureItem(
            slot_id=f"s{i}", name=f"家具{i}", role="storage",
            x_mm=0.0, y_mm=0.0, width_mm=1000, depth_mm=1000,
            height_mm=1000, orientation_deg=0.0,
        )
        for i in range(4)
    ]
    layout = FurnitureLayout(
        room_id="A", items=items, structure_hash="h",
        origin_world_x=0.0, origin_world_y=0.0,
    )
    # s1、s3 有真几何 mesh（值无所谓，只看 key 命中）
    meshes = {"s1": object(), "s3": object(), "s999": object()}  # s999 不在 layout
    real, footprint = _geometry_source_slots(layout, meshes)
    assert real == ("s1", "s3")
    assert footprint == ("s0", "s2")
    # layout=None → 空
    assert _geometry_source_slots(None, meshes) == ((), ())


def test_semantic_asset_carries_geometry_source_provenance() -> None:
    """M4-5/D4：semantic 图 parameters 记录真几何/footprint slot 清单。"""
    from app.domains.rendering.control_bundle import build_control_bundle
    from tests.domains.rendering.test_appearance_ref import (
        _CAM,
        _bundle_model,
        _size_contract,
    )

    bundle = build_control_bundle(
        _bundle_model(), "living_room", _size_contract(), room_id="A",
        real_geometry_slot_ids=("s1", "s0"),  # 乱序传入
        footprint_slot_ids=("s2",),
        **_CAM,
    )
    semantic = next(a for a in bundle.control_maps if a.role == "semantic")
    params = dict(semantic.parameters)
    # 排序确定性
    assert params["real_geometry_slot_ids"] == "s0,s1"
    assert params["footprint_slot_ids"] == "s2"


# --- M4-7 / 步骤 2：共享 z-buffer 几何控制图 ---

_GEOM_SIZE = 160


def _geom_kwargs(**extra):
    model, layout = _semantic_model_and_layout()
    args = dict(
        model=model,
        room_type="living_room",
        width=_GEOM_SIZE,
        height=_GEOM_SIZE,
        room_id="room-living",
        furniture_layout=layout,
        **_CAM,
    )
    args.update(extra)
    return args


def _open_png(data: bytes):
    from io import BytesIO

    from PIL import Image

    image = Image.open(BytesIO(data))
    image.load()
    return image


def _filter0_rows(width: int, height: int, pixels: bytes, channels: int) -> bytes:
    raw_rows = bytearray()
    stride = width * channels
    for row in range(height):
        raw_rows.append(0)
        start = row * stride
        raw_rows.extend(pixels[start : start + stride])
    return bytes(raw_rows)


def _layout_with_items(*items: FurnitureItem) -> FurnitureLayout:
    return FurnitureLayout(
        room_id="room-living",
        items=list(items),
        structure_hash="h",
        origin_world_x=0.0,
        origin_world_y=0.0,
    )


def _sofa_item(slot_id: str, x_mm: float, y_mm: float) -> FurnitureItem:
    return FurnitureItem(
        slot_id=slot_id,
        name="沙发",
        role="sofa",
        x_mm=x_mm,
        y_mm=y_mm,
        width_mm=1000,
        depth_mm=1000,
        height_mm=1000,
        orientation_deg=0.0,
    )


def test_geometry_control_maps_are_byte_stable() -> None:
    from app.domains.rendering.control_maps import encode_gray_png, encode_rgb_png

    kwargs = _geom_kwargs(furniture_meshes={"room-living:sofa:0": _cube_mesh(1.0)})
    first = rasterize_geometry_control_maps(**kwargs)
    second = rasterize_geometry_control_maps(**kwargs)
    assert first is not None and second is not None
    assert first.recipe_version == GEOMETRY_CONTROL_RECIPE_VERSION
    assert first.depth_png == second.depth_png
    assert first.normal_png == second.normal_png
    assert first.silhouette_png == second.silhouette_png

    depth = _open_png(first.depth_png)
    assert depth.mode == "L"
    assert first.depth_png == encode_gray_png(
        first.width,
        first.height,
        _filter0_rows(first.width, first.height, depth.tobytes(), 1),
    )
    normal = _open_png(first.normal_png)
    assert first.normal_png == encode_rgb_png(
        first.width,
        first.height,
        _filter0_rows(first.width, first.height, normal.convert("RGB").tobytes(), 3),
    )
    silhouette = _open_png(first.silhouette_png)
    assert first.silhouette_png == encode_rgb_png(
        first.width,
        first.height,
        _filter0_rows(first.width, first.height, silhouette.convert("RGB").tobytes(), 3),
    )


def test_nearer_triangle_depth_pixels_are_greater_than_farther() -> None:
    from app.domains.rendering.perspective import project_point
    from app.domains.rendering.semantic_map import control_camera_for_room

    model, _ = _semantic_model_and_layout()
    near = _sofa_item("near", 1800.0, 3000.0)
    far = _sofa_item("far", 3000.0, 2200.0)
    maps = rasterize_geometry_control_maps(
        model,
        "living_room",
        _GEOM_SIZE,
        _GEOM_SIZE,
        room_id="room-living",
        furniture_layout=_layout_with_items(near, far),
        furniture_meshes={"near": _cube_mesh(0.8), "far": _cube_mesh(0.8)},
        **_CAM,
    )
    assert maps is not None
    depth = _open_png(maps.depth_png)
    assert depth.mode == "L"
    camera = control_camera_for_room(
        model.rooms[0],
        _GEOM_SIZE,
        _GEOM_SIZE,
        camera_xy=_CAM["camera_xy"],
        eye_height_m=_CAM["camera_eye_height_m"],
        target_height_m=_CAM["camera_target_height_m"],
        fov_horizontal_deg=_CAM["camera_fov_horizontal_deg"],
    )
    near_px = project_point((1.8, 0.4, 3.0), camera)
    far_px = project_point((3.0, 0.4, 2.2), camera)
    assert near_px is not None and far_px is not None
    assert 0 <= near_px[0] < _GEOM_SIZE and 0 <= near_px[1] < _GEOM_SIZE
    assert 0 <= far_px[0] < _GEOM_SIZE and 0 <= far_px[1] < _GEOM_SIZE
    near_val = depth.getpixel(near_px)
    far_val = depth.getpixel(far_px)
    assert near_val > far_val


def test_camera_facing_plane_normal_encodes_near_128_128_255() -> None:
    from app.domains.rendering.perspective import camera_basis
    from app.domains.rendering.semantic_map import control_camera_for_room

    model, layout = _semantic_model_and_layout()
    item = layout.items[0]
    camera = control_camera_for_room(
        model.rooms[0],
        _GEOM_SIZE,
        _GEOM_SIZE,
        camera_xy=_CAM["camera_xy"],
        eye_height_m=_CAM["camera_eye_height_m"],
        target_height_m=_CAM["camera_target_height_m"],
        fov_horizontal_deg=_CAM["camera_fov_horizontal_deg"],
    )
    basis = camera_basis(camera)
    forward, right, true_up = basis
    eye = camera.eye

    def cam_to_world(xc: float, yc: float, zc: float) -> tuple[float, float, float]:
        return (
            eye[0] + xc * right[0] + yc * true_up[0] + zc * forward[0],
            eye[1] + xc * right[1] + yc * true_up[1] + zc * forward[1],
            eye[2] + xc * right[2] + yc * true_up[2] + zc * forward[2],
        )

    world = [
        cam_to_world(-0.45, -0.35, 1.8),
        cam_to_world(0.45, -0.35, 1.8),
        cam_to_world(0.0, 0.4, 1.8),
    ]
    e1 = tuple(world[1][i] - world[0][i] for i in range(3))
    e2 = tuple(world[2][i] - world[0][i] for i in range(3))
    n_world = (
        e1[1] * e2[2] - e1[2] * e2[1],
        e1[2] * e2[0] - e1[0] * e2[2],
        e1[0] * e2[1] - e1[1] * e2[0],
    )
    n_cam_z = n_world[0] * forward[0] + n_world[1] * forward[1] + n_world[2] * forward[2]
    assert n_cam_z > 0

    matrix = placement_matrix(
        orientation_deg=item.orientation_deg,
        world_x_m=(layout.origin_world_x + item.x_mm) / 1000.0,
        world_z_m=(layout.origin_world_y + item.y_mm) / 1000.0,
    )
    inverse = np.linalg.inv(matrix)
    local = np.array(
        [inverse[:3, :3] @ np.array(vertex) + inverse[:3, 3] for vertex in world],
        dtype=np.float32,
    )
    mesh = GlbMesh(vertices=local, triangles=np.array([[0, 1, 2]], dtype=np.int64))
    # 布局足迹改为与局部三角 AABB 一致，使 furniture_fit_scale≈1，避免各向异性
    # 缩放把「朝向相机的平面」扭成非平面法线测试失效。
    extents = mesh_axis_extents_m(mesh)
    fitted_item = FurnitureItem(
        slot_id=item.slot_id,
        name=item.name,
        role=item.role,
        x_mm=item.x_mm,
        y_mm=item.y_mm,
        width_mm=max(extents[0] * 1000.0, 1.0),
        depth_mm=max(extents[2] * 1000.0, 1.0),
        height_mm=max(extents[1] * 1000.0, 1.0),
        orientation_deg=item.orientation_deg,
    )
    fitted_layout = FurnitureLayout(
        room_id=layout.room_id,
        items=[fitted_item],
        structure_hash=layout.structure_hash,
        origin_world_x=layout.origin_world_x,
        origin_world_y=layout.origin_world_y,
    )
    maps = rasterize_geometry_control_maps(
        **_geom_kwargs(
            model=model,
            furniture_layout=fitted_layout,
            furniture_meshes={fitted_item.slot_id: mesh},
        )
    )
    assert maps is not None
    empty = rasterize_geometry_control_maps(
        **_geom_kwargs(model=model, furniture_layout=None, furniture_meshes=None)
    )
    assert empty is not None
    filled = _open_png(maps.normal_png)
    baseline = _open_png(empty.normal_png)
    assert filled.mode == "RGB"
    hits: list[tuple[int, int, int]] = []
    for y in range(_GEOM_SIZE):
        for x in range(_GEOM_SIZE):
            if filled.getpixel((x, y)) != baseline.getpixel((x, y)):
                hits.append(filled.getpixel((x, y)))
    assert hits
    mean = tuple(sum(channel) / len(hits) for channel in zip(*hits, strict=True))
    assert abs(mean[0] - 128) < 20
    assert abs(mean[1] - 128) < 20
    assert abs(mean[2] - 255) < 20


def test_silhouette_black_without_furniture_and_white_edges_with_furniture() -> None:
    model, layout = _semantic_model_and_layout()
    empty = rasterize_geometry_control_maps(
        model,
        "living_room",
        _GEOM_SIZE,
        _GEOM_SIZE,
        room_id="room-living",
        furniture_layout=None,
        **_CAM,
    )
    assert empty is not None
    empty_img = _open_png(empty.silhouette_png)
    assert empty_img.mode == "RGB"
    assert empty_img.getextrema() == ((0, 0), (0, 0), (0, 0))

    # 足迹与网格同为 0.6m，fit scale=1，剪影边缘不因放大顶到画布角。
    item = layout.items[0]
    compact = FurnitureItem(
        slot_id=item.slot_id,
        name=item.name,
        role=item.role,
        x_mm=item.x_mm,
        y_mm=item.y_mm,
        width_mm=600,
        depth_mm=600,
        height_mm=600,
        orientation_deg=item.orientation_deg,
    )
    compact_layout = FurnitureLayout(
        room_id=layout.room_id,
        items=[compact],
        structure_hash=layout.structure_hash,
        origin_world_x=layout.origin_world_x,
        origin_world_y=layout.origin_world_y,
    )
    filled = rasterize_geometry_control_maps(
        **_geom_kwargs(
            model=model,
            furniture_layout=compact_layout,
            furniture_meshes={compact.slot_id: _cube_mesh(0.6)},
        )
    )
    assert filled is not None
    sil = _open_png(filled.silhouette_png)
    whites: list[tuple[int, int]] = []
    for y in range(_GEOM_SIZE):
        for x in range(_GEOM_SIZE):
            pixel = sil.getpixel((x, y))
            assert pixel in ((0, 0, 0), (255, 255, 255))
            if pixel == (255, 255, 255):
                whites.append((x, y))
    assert whites
    assert len(whites) < _GEOM_SIZE * _GEOM_SIZE * 0.25
    xs = [p[0] for p in whites]
    ys = [p[1] for p in whites]
    cx, cy = (min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2
    assert sil.getpixel((cx, cy)) == (0, 0, 0)
    corners = (
        (0, 0),
        (_GEOM_SIZE - 1, 0),
        (0, _GEOM_SIZE - 1),
        (_GEOM_SIZE - 1, _GEOM_SIZE - 1),
    )
    for corner in corners:
        assert sil.getpixel(corner) == (0, 0, 0)


def test_invalid_mesh_raises_glb_error_and_rasterize_skips_missing() -> None:
    with pytest.raises(GlbRasterizeError):
        parse_glb_mesh(b"not-a-glb")
    parse_glb_mesh(_minimal_glb())

    model, layout = _semantic_model_and_layout()
    empty_mesh = GlbMesh(
        vertices=np.zeros((0, 3), dtype=np.float32),
        triangles=np.zeros((0, 3), dtype=np.int64),
    )
    skipped = rasterize_geometry_control_maps(
        **_geom_kwargs(
            model=model,
            furniture_layout=layout,
            furniture_meshes={layout.items[0].slot_id: empty_mesh},
        )
    )
    assert skipped is not None
    assert skipped.depth_png and skipped.normal_png and skipped.silhouette_png
    assert skipped.width == _GEOM_SIZE and skipped.height == _GEOM_SIZE

    missing = rasterize_geometry_control_maps(
        **_geom_kwargs(model=model, furniture_layout=layout, furniture_meshes={})
    )
    assert missing is not None
    assert missing.depth_png and missing.normal_png and missing.silhouette_png

    shell_only = rasterize_geometry_control_maps(
        model,
        "living_room",
        _GEOM_SIZE,
        _GEOM_SIZE,
        room_id="room-living",
        furniture_layout=None,
        **_CAM,
    )
    assert shell_only is not None
    sil = _open_png(shell_only.silhouette_png)
    assert sil.getextrema() == ((0, 0), (0, 0), (0, 0))


def test_triangle_normal_is_oriented_toward_camera_regardless_of_winding() -> None:
    from app.domains.rendering.semantic_map import _triangle_camera_normal

    basis = ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))  # forward, right, up
    facing = ((0.0, 2.0, 0.0), (0.0, 2.0, 1.0), (1.0, 2.0, 0.0))
    reversed_winding = (facing[0], facing[2], facing[1])
    a = _triangle_camera_normal(facing, basis)
    b = _triangle_camera_normal(reversed_winding, basis)
    assert a is not None and b is not None
    assert a == pytest.approx(b)
    assert a[2] == pytest.approx(1.0)


def test_unbound_kitchen_piece_is_drawn_as_box_volume() -> None:
    """无模型的厨房台面件按长方体体量填充，而不是只描地面轮廓。"""
    from dataclasses import replace

    model, layout = _semantic_model_and_layout()
    base = replace(layout.items[0], name="橱柜", width_mm=900, depth_mm=600, height_mm=850)
    color = _semantic_furniture_color("橱柜", SEMANTIC_PALETTE_VERSION)

    def pixels(category: str | None) -> int:
        item = replace(base, required_category=category)
        canvas = build_semantic_canvas(
            model, "living_room", 640, 640, room_id="room-living",
            furniture_layout=replace(layout, items=[item]),
            semantic_palette_version=SEMANTIC_PALETTE_VERSION, **_CAM,
        )
        assert canvas is not None
        return _count_color(canvas, color)

    outline = pixels(None)
    box = pixels("kitchen_cabinet")
    assert box > outline
    assert box > 100
