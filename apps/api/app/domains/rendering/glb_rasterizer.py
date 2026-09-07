"""GLB→相机投影栅格化器（M4-2 / 阶段 B1）。

把 `ai_control`（无纹理、纯三角形、canonical 局部帧的 GLB）按冻结 spec 的家具摆放
变换到世界，再复用 `semantic_map` 的相机投影/z-buffer 填充（G2 相机/坐标/遮挡同源），
按语义色实体填充，替换原 2D footprint 轮廓。

设计约束：
- 只支持自包含 GLB + TRIANGLES primitive（mode=4）+ POSITION。
  `ai_control` 派生校验与栅格化同一约束；preview/canonical 仍可接受 strip/fan。
- numpy 仅用于「顶点 canonical→世界批量变换」（矩阵乘），投影/填充复用 semantic_map
  的 `_raster_triangle`，保证与房间外壳共享同一 z-buffer、同一投影约定（不穿墙）。
- 解析/变换失败一律回退（由调用方决定回退 footprint），不向渲染主链抛异常。
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass

import numpy as np

_GLB_HEADER = struct.Struct("<4sII")
_GLB_CHUNK_HEADER = struct.Struct("<II")
_GLB_MAGIC = b"glTF"
_GLB_JSON_CHUNK = 0x4E4F534A
_GLB_BINARY_CHUNK = 0x004E4942

# glTF componentType
_COMPONENT_FLOAT32 = 5126
_COMPONENT_UINT8 = 5121
_COMPONENT_UINT16 = 5123
_COMPONENT_UINT32 = 5125
_INDEX_DTYPES = {
    _COMPONENT_UINT8: np.uint8,
    _COMPONENT_UINT16: np.uint16,
    _COMPONENT_UINT32: np.uint32,
}


class GlbRasterizeError(Exception):
    """GLB 解析/变换不可用（调用方据此回退 footprint）。"""


# 摆放/光栅算法变更时必须递增（v1→v2：default_orientation + 分轴 footprint，
# 组合 T @ R_layout @ S @ R_default）。
GEOMETRY_CONTROL_RECIPE_VERSION = "geometry-control-recipe-v2"


@dataclass(frozen=True)
class GeometryControlMaps:
    """一次共享 z-buffer 派生的 depth / normal / silhouette PNG。"""

    depth_png: bytes
    normal_png: bytes
    silhouette_png: bytes
    width: int
    height: int
    recipe_version: str


@dataclass(frozen=True)
class GlbMesh:
    """解析出的三角形网格（canonical 局部帧，单位米）。

    ai_control.glb 顶点在派生阶段已归一到 canonical（convert_fbx._canonicalize
    把 source scale/offset 烘焙进顶点，导出 export_apply=True），渲染侧不再
    携带/应用 source_to_canonical——源→canonical 只在派生执行。

    摆放：先 R_default（资产 default_orientation），再按该坐标系分轴贴合 footprint
    （furniture_fit_scale），再 R_layout + 平移。组合为
    ``T @ R_layout @ S @ R_default``。不得用均匀 max 边缩放，否则进深偏大的沙发
    靠背会埋进墙；也不得在旋转前对未校正包围盒分轴缩放，否则 90° 默认朝向会
    把非方形模型的 width/depth 互换。
    """

    vertices: np.ndarray  # [N,3] float32
    triangles: np.ndarray  # [M,3] int64（顶点索引）


def _rotation_y_matrix(deg: float) -> np.ndarray:
    """绕 +Y 的 4×4 旋转（与 placement_matrix / glb rotY 约定一致）。"""
    theta = math.radians(deg)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    return np.array(
        [
            [cos_t, 0.0, sin_t, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [-sin_t, 0.0, cos_t, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def mesh_axis_extents_m(
    mesh: GlbMesh, *, yaw_deg: float = 0.0
) -> tuple[float, float, float]:
    """轴对齐包围盒边长（米）：+X 面宽、+Y 高、+Z 进深。

    ``yaw_deg`` 非零时先绕 +Y 旋转再量 AABB，供 default_orientation 校正后贴合 footprint。
    """
    if mesh.vertices.size == 0:
        return (0.0, 0.0, 0.0)
    verts = mesh.vertices.astype(np.float64, copy=False)
    if abs(yaw_deg) > 1e-12:
        theta = math.radians(yaw_deg)
        cos_t, sin_t = math.cos(theta), math.sin(theta)
        x = verts[:, 0]
        z = verts[:, 2]
        rotated = np.empty_like(verts, dtype=np.float64)
        rotated[:, 0] = cos_t * x + sin_t * z
        rotated[:, 1] = verts[:, 1]
        rotated[:, 2] = -sin_t * x + cos_t * z
        verts = rotated
    mins = verts.min(axis=0)
    maxs = verts.max(axis=0)
    extents = maxs - mins
    return (float(extents[0]), float(extents[1]), float(extents[2]))


def furniture_fit_scale(
    model_size_m: tuple[float, float, float],
    *,
    width_mm: float,
    depth_mm: float,
    height_mm: float,
) -> tuple[float, float, float]:
    """将（已按 default_orientation 校正后的）局部尺寸贴到布局 footprint（毫米→米）。

    必须分轴：若用 max(宽,深)/max(sx,sz) 均匀放大，进深偏大的沙发会穿墙/靠背消失。
    """
    eps = 1e-4
    sx = (width_mm / 1000.0) / max(model_size_m[0], eps)
    sy = (height_mm / 1000.0) / max(model_size_m[1], eps)
    sz = (depth_mm / 1000.0) / max(model_size_m[2], eps)
    return (sx, sy, sz)


def _split_chunks(data: bytes) -> tuple[dict, bytes]:
    if len(data) < _GLB_HEADER.size:
        raise GlbRasterizeError("GLB 头不完整")
    magic, version, declared_length = _GLB_HEADER.unpack_from(data)
    if magic != _GLB_MAGIC or version != 2 or declared_length != len(data):
        raise GlbRasterizeError("GLB 头或声明长度无效")
    json_doc: dict | None = None
    binary = b""
    offset = _GLB_HEADER.size
    while offset < len(data):
        if len(data) - offset < _GLB_CHUNK_HEADER.size:
            raise GlbRasterizeError("GLB chunk 头不完整")
        chunk_length, chunk_type = _GLB_CHUNK_HEADER.unpack_from(data, offset)
        offset += _GLB_CHUNK_HEADER.size
        end = offset + chunk_length
        if chunk_length % 4 or end > len(data):
            raise GlbRasterizeError("GLB chunk 长度无效")
        payload = data[offset:end]
        offset = end
        if chunk_type == _GLB_JSON_CHUNK:
            if json_doc is not None:
                raise GlbRasterizeError("GLB 包含多个 JSON chunk")
            try:
                json_doc = json.loads(payload.rstrip(b" \t\r\n\x00").decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise GlbRasterizeError("GLB JSON 无法解码") from exc
        elif chunk_type == _GLB_BINARY_CHUNK:
            if binary:
                raise GlbRasterizeError("GLB 包含多个 BIN chunk")
            binary = payload
        else:
            raise GlbRasterizeError("GLB 包含未知 chunk")
    if json_doc is None:
        raise GlbRasterizeError("GLB 缺少 JSON chunk")
    return json_doc, binary


def _as_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise GlbRasterizeError(f"GLB {name} 无效")
    return value


def _optional_int(value: object, name: str, default: int) -> int:
    if value is None:
        return default
    return _as_int(value, name)


def _read_accessor(document: dict, binary: bytes, index: int) -> tuple[np.ndarray, str, int]:
    accessors = document.get("accessors")
    if not isinstance(accessors, list) or not (0 <= index < len(accessors)):
        raise GlbRasterizeError("GLB accessor 索引无效")
    accessor = accessors[index]
    if not isinstance(accessor, dict):
        raise GlbRasterizeError("GLB accessor 无效")
    if accessor.get("sparse") is not None:
        raise GlbRasterizeError("GLB 不支持 sparse accessor")
    buffer_views = document.get("bufferViews") or []
    if not isinstance(buffer_views, list):
        raise GlbRasterizeError("GLB bufferViews 无效")
    view_index = accessor.get("bufferView")
    if not isinstance(view_index, int) or isinstance(view_index, bool):
        raise GlbRasterizeError("GLB accessor 缺少有效 bufferView")
    if not (0 <= view_index < len(buffer_views)):
        raise GlbRasterizeError("GLB accessor 缺少有效 bufferView")
    view = buffer_views[view_index]
    if not isinstance(view, dict):
        raise GlbRasterizeError("GLB bufferView 无效")
    view_offset = _optional_int(view.get("byteOffset"), "bufferView.byteOffset", 0)
    view_length = _as_int(view.get("byteLength"), "bufferView.byteLength")
    if view_offset < 0 or view_length < 0:
        raise GlbRasterizeError("GLB bufferView 偏移或长度无效")
    if view_offset + view_length > len(binary):
        raise GlbRasterizeError("GLB bufferView 越界")
    accessor_offset = _optional_int(accessor.get("byteOffset"), "accessor.byteOffset", 0)
    if accessor_offset < 0:
        raise GlbRasterizeError("GLB accessor.byteOffset 无效")
    count = _as_int(accessor.get("count"), "accessor.count")
    if count < 0:
        raise GlbRasterizeError("GLB accessor count 无效")
    component_type = _as_int(accessor.get("componentType"), "componentType")
    accessor_type = accessor.get("type")
    if not isinstance(accessor_type, str):
        raise GlbRasterizeError("GLB accessor type 无效")
    byte_stride = view.get("byteStride")
    if byte_stride is not None:
        byte_stride = _as_int(byte_stride, "bufferView.byteStride")
        if byte_stride <= 0:
            raise GlbRasterizeError("GLB byteStride 无效")
    decoded = _decode_accessor(
        binary,
        start=view_offset + accessor_offset,
        count=count,
        component_type=component_type,
        accessor_type=accessor_type,
        view_start=view_offset,
        view_end=view_offset + view_length,
        byte_stride=byte_stride,
    )
    return decoded, accessor_type, component_type


def _decode_accessor(
    binary: bytes,
    *,
    start: int,
    count: int,
    component_type: int,
    accessor_type: str,
    view_start: int,
    view_end: int,
    byte_stride: int | None,
) -> np.ndarray:
    components = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}.get(accessor_type)
    if components is None:
        raise GlbRasterizeError(f"GLB 不支持的 accessor type: {accessor_type}")
    if component_type == _COMPONENT_FLOAT32:
        dtype = np.float32
    elif component_type in _INDEX_DTYPES:
        dtype = _INDEX_DTYPES[component_type]
    else:
        raise GlbRasterizeError(f"GLB 不支持的 componentType: {component_type}")
    itemsize = int(np.dtype(dtype).itemsize) * components
    stride = itemsize if byte_stride is None else byte_stride
    if stride < itemsize:
        raise GlbRasterizeError("GLB byteStride 小于元素大小")
    if count == 0:
        if components > 1:
            return np.zeros((0, components), dtype=dtype)
        return np.zeros(0, dtype=dtype)
    span = (count - 1) * stride + itemsize
    if start < view_start or start + span > view_end:
        raise GlbRasterizeError("GLB accessor 越界")
    try:
        if stride == itemsize:
            arr = np.frombuffer(binary, dtype=dtype, count=count * components, offset=start)
            return arr.reshape(count, components) if components > 1 else arr.copy()
        out = (
            np.empty((count, components), dtype=dtype)
            if components > 1
            else np.empty(count, dtype=dtype)
        )
        for index in range(count):
            chunk = np.frombuffer(
                binary, dtype=dtype, count=components, offset=start + index * stride
            )
            out[index] = chunk[0] if components == 1 else chunk
        return out
    except (ValueError, TypeError) as exc:
        raise GlbRasterizeError("GLB accessor 无法解码") from exc


def _validated_triangles(
    indices: np.ndarray,
    *,
    vertex_count: int,
    accessor_type: str,
    component_type: int,
) -> np.ndarray:
    """校验 index accessor：SCALAR、无符号整数、3 的倍数、落在当前 primitive 顶点范围内。"""
    if accessor_type != "SCALAR":
        raise GlbRasterizeError("GLB indices 必须为 SCALAR")
    if component_type not in _INDEX_DTYPES:
        raise GlbRasterizeError("GLB indices componentType 必须为无符号整数")
    flat = np.asarray(indices, dtype=np.int64).reshape(-1)
    if flat.size == 0 or flat.size % 3 != 0:
        raise GlbRasterizeError("GLB 三角形索引数量必须是 3 的倍数")
    if int(flat.min()) < 0 or int(flat.max()) >= vertex_count:
        raise GlbRasterizeError("GLB 三角形索引越界")
    return flat.reshape(-1, 3)


def parse_glb_mesh(data: bytes) -> GlbMesh:
    """解析自包含 GLB 的 POSITION + indices，返回 canonical 局部帧三角网格。"""
    document, binary = _split_chunks(data)
    meshes = document.get("meshes")
    if not isinstance(meshes, list) or not meshes:
        raise GlbRasterizeError("GLB 缺少 mesh")

    vertex_blocks: list[np.ndarray] = []
    triangle_blocks: list[np.ndarray] = []
    vertex_base = 0
    for mesh in meshes:
        primitives = mesh.get("primitives")
        if not isinstance(primitives, list):
            raise GlbRasterizeError("GLB mesh 缺少 primitives")
        for primitive in primitives:
            if not isinstance(primitive, dict):
                raise GlbRasterizeError("GLB primitive 无效")
            mode = _optional_int(primitive.get("mode"), "primitive.mode", 4)
            if mode != 4:  # 仅 TRIANGLES；ai_control 派生校验同步只接受 mode=4
                raise GlbRasterizeError(f"GLB 栅格化仅支持 TRIANGLES mode，得到 {mode}")
            attributes = primitive.get("attributes")
            if not isinstance(attributes, dict) or "POSITION" not in attributes:
                raise GlbRasterizeError("GLB primitive 缺少 POSITION")
            positions, pos_type, pos_ctype = _read_accessor(
                document, binary, _as_int(attributes["POSITION"], "POSITION accessor")
            )
            if pos_type != "VEC3" or pos_ctype != _COMPONENT_FLOAT32:
                raise GlbRasterizeError("GLB POSITION 必须为 float32 VEC3")
            positions = np.asarray(positions, dtype=np.float32).reshape(-1, 3)
            if not np.isfinite(positions).all():
                raise GlbRasterizeError("GLB POSITION 包含非有限坐标")
            vertex_count = len(positions)

            if "indices" in primitive:
                idx_acc_index = _as_int(primitive["indices"], "indices accessor")
                accessors = document.get("accessors")
                if not isinstance(accessors, list) or not (
                    0 <= idx_acc_index < len(accessors)
                ):
                    raise GlbRasterizeError("GLB indices accessor 索引无效")
                idx_acc = accessors[idx_acc_index]
                if not isinstance(idx_acc, dict):
                    raise GlbRasterizeError("GLB indices accessor 无效")
                idx_type = idx_acc.get("type")
                idx_ctype = _as_int(idx_acc.get("componentType"), "indices componentType")
                if idx_type != "SCALAR" or idx_ctype not in _INDEX_DTYPES:
                    raise GlbRasterizeError(
                        "GLB indices 必须为 SCALAR 无符号整数"
                        if idx_type != "SCALAR"
                        else "GLB indices componentType 必须为无符号整数"
                    )
                indices, _, _ = _read_accessor(document, binary, idx_acc_index)
                tri = _validated_triangles(
                    indices,
                    vertex_count=vertex_count,
                    accessor_type=idx_type,
                    component_type=idx_ctype,
                )
            else:
                if vertex_count == 0 or vertex_count % 3 != 0:
                    raise GlbRasterizeError("无索引 GLB 顶点数必须是 3 的倍数")
                tri = np.arange(vertex_count, dtype=np.int64).reshape(-1, 3)
            vertex_blocks.append(positions)
            triangle_blocks.append(tri + vertex_base)
            vertex_base += vertex_count

    if not vertex_blocks:
        raise GlbRasterizeError("GLB 无可用顶点")
    vertices = np.concatenate(vertex_blocks, axis=0)
    triangles = np.concatenate(triangle_blocks, axis=0)
    return GlbMesh(vertices=vertices, triangles=triangles)


def placement_matrix(
    *,
    orientation_deg: float,
    world_x_m: float,
    world_z_m: float,
    world_y_m: float = 0.0,
    model_min_y_m: float = 0.0,
    scale_xyz: tuple[float, float, float] = (1.0, 1.0, 1.0),
    default_orientation_deg: float = 0.0,
) -> np.ndarray:
    """canonical 局部帧 → 世界 的 4×4 变换（G2：摆放取自冻结 spec）。

    ai_control.glb 顶点已是 canonical（派生阶段归一），组合顺序为：

        T @ R_layout @ S @ R_default

    1) ``R_default``：资产 ``default_orientation_deg``（绕 +Y），先校正模型正面
    2) ``S``：分轴缩放（贴合布局 width/depth/height_mm；包围盒须在 R_default 之后量）
    3) ``R_layout``：``rotY(90° - orientation_deg)``，布局朝向
    4) ``T``：平移到 ``(world_x_m, world_y_m, world_z_m)``，并用
       ``model_min_y_m`` 把非底面原点的模型底部对齐到 ``world_y_m``

    世界系 (x东, 高度, y北)。不再乘 source_to_canonical——源→canonical 归一在
    派生阶段一次性完成，渲染侧重复应用会把缩放/位移/轴转换执行两次。

    朝向换算（P1-4）：设计资产契约的家具正面轴是 canonical +Z（canonical_forward_axis
    ="+Z"），而 FurnitureItem.orientation_deg 定义 0° 朝世界 +X、逆时针为正（布局 +y
    经 _to_world 映射到世界 +z，故 90° 朝世界 +Z）。glb_rasterizer 的 rotY 正角度把
    +X 转向 -Z（与世界 +z 反向），故取 90° - orientation_deg：先把 canonical 正面 +Z
    预旋到 +X 基准，再按布局朝向反向叠加。

    当 S 为均匀缩放时，``R_layout @ R_default`` 等价于单角
    ``90 - orientation_deg + default_orientation_deg``（与小程序
    ``90 + orientation_deg + default`` 同号叠加 default）。非均匀 S 时必须保持上述
    拆分顺序，否则 90° 默认朝向会把非方形模型的 width/depth 互换。
    """
    sx, sy, sz = scale_xyz
    scale = np.array(
        [
            [sx, 0.0, 0.0, 0.0],
            [0.0, sy, 0.0, 0.0],
            [0.0, 0.0, sz, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    r_default = _rotation_y_matrix(default_orientation_deg)
    r_layout = _rotation_y_matrix(90.0 - orientation_deg)
    translation = np.array(
        [
            [1.0, 0.0, 0.0, world_x_m],
            [0.0, 1.0, 0.0, world_y_m - sy * model_min_y_m],
            [0.0, 0.0, 1.0, world_z_m],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    return translation @ r_layout @ scale @ r_default


def transform_vertices(mesh: GlbMesh, matrix: np.ndarray) -> np.ndarray:
    """批量顶点 canonical→世界（numpy 矩阵乘），返回 [N,3] float64 世界坐标。"""
    homogeneous = np.concatenate(
        [mesh.vertices.astype(np.float64), np.ones((len(mesh.vertices), 1))], axis=1
    )
    world = homogeneous @ matrix.T
    return world[:, :3]


def rasterize_mesh_solid(
    canvas,
    zbuffer: list,
    world_vertices: np.ndarray,
    triangles: np.ndarray,
    color: tuple[int, int, int],
    camera,
    basis,
    width: int,
    height: int,
    *,
    bias: float = 0.0,
    normals: list | None = None,
    furniture_mask: bytearray | None = None,
    write_furniture: bool = False,
) -> None:
    """把世界坐标三角网格按语义色实体填充进 canvas（与房间外壳共享 z-buffer）。

    逐三角复用 semantic_map._raster_triangle（近裁剪 + 透视校正 z-buffer 填充），
    与 _assemble_faces 房间外壳同一 zbuffer —— 墙体在近处时正确遮挡家具（G2）。
    延迟导入避免与 semantic_map 形成模块级循环。
    """
    from app.domains.rendering.semantic_map import _raster_triangle

    for tri in triangles:
        i0, i1, i2 = int(tri[0]), int(tri[1]), int(tri[2])
        v0 = tuple(float(c) for c in world_vertices[i0])
        v1 = tuple(float(c) for c in world_vertices[i1])
        v2 = tuple(float(c) for c in world_vertices[i2])
        _raster_triangle(
            canvas,
            zbuffer,
            (v0, v1, v2),
            color,
            camera,
            basis,
            width,
            height,
            bias=bias,
            normals=normals,
            furniture_mask=furniture_mask,
            write_furniture=write_furniture,
        )


def _filter0_rows(width: int, height: int, pixels: bytes, channels: int) -> bytes:
    raw_rows = bytearray()
    stride = width * channels
    for row in range(height):
        raw_rows.append(0)
        start = row * stride
        raw_rows.extend(pixels[start : start + stride])
    return bytes(raw_rows)


def _encode_unit_channel(value: float) -> int:
    return max(0, min(255, int(round((value + 1.0) * 127.5))))


def _encode_depth_png(zbuffer: list[float], width: int, height: int) -> bytes:
    from app.domains.rendering.control_maps import encode_gray_png

    pixels = bytearray(width * height)
    hits = [w for w in zbuffer if w > 0.0]
    if hits:
        wmin = min(hits)
        wmax = max(hits)
        if wmin == wmax:
            for index, w in enumerate(zbuffer):
                if w > 0.0:
                    pixels[index] = 128
        else:
            scale = 255.0 / (wmax - wmin)
            for index, w in enumerate(zbuffer):
                if w > 0.0:
                    pixels[index] = max(0, min(255, int(round((w - wmin) * scale))))
    return encode_gray_png(width, height, _filter0_rows(width, height, bytes(pixels), 1))


def _encode_normal_png(
    zbuffer: list[float],
    normals: list[tuple[float, float, float]],
    width: int,
    height: int,
) -> bytes:
    from app.domains.rendering.control_maps import encode_rgb_png

    pixels = bytearray(width * height * 3)
    for index, w in enumerate(zbuffer):
        offset = index * 3
        if w <= 0.0:
            pixels[offset] = 128
            pixels[offset + 1] = 128
            pixels[offset + 2] = 255
            continue
        nx, ny, nz = normals[index]
        pixels[offset] = _encode_unit_channel(nx)
        pixels[offset + 1] = _encode_unit_channel(ny)
        pixels[offset + 2] = _encode_unit_channel(nz)
    return encode_rgb_png(width, height, _filter0_rows(width, height, bytes(pixels), 3))


def _encode_silhouette_png(furniture_mask: bytearray, width: int, height: int) -> bytes:
    from app.domains.rendering.control_maps import encode_rgb_png

    pixels = bytearray(width * height * 3)
    for y in range(height):
        row = y * width
        for x in range(width):
            current = furniture_mask[row + x]
            edge = False
            if x + 1 < width and furniture_mask[row + x + 1] != current:
                edge = True
            elif x > 0 and furniture_mask[row + x - 1] != current:
                edge = True
            elif y + 1 < height and furniture_mask[row + width + x] != current:
                edge = True
            elif y > 0 and furniture_mask[row - width + x] != current:
                edge = True
            elif current and (x == 0 or y == 0 or x == width - 1 or y == height - 1):
                edge = True
            if edge:
                offset = (row + x) * 3
                pixels[offset] = 255
                pixels[offset + 1] = 255
                pixels[offset + 2] = 255
    return encode_rgb_png(width, height, _filter0_rows(width, height, bytes(pixels), 3))


def rasterize_geometry_control_maps(
    model,
    room_type: str,
    width: int,
    height: int,
    ceiling_height: float = 2.8,
    room_id: str | None = None,
    camera_xy=None,
    furniture_layout=None,
    camera_eye_height_m: float | None = None,
    camera_target_height_m: float | None = None,
    camera_fov_horizontal_deg: float | None = None,
    furniture_meshes: dict[str, GlbMesh] | None = None,
) -> GeometryControlMaps | None:
    """房间外壳 + 家具一次 z-buffer，派生 depth / normal / silhouette PNG。

    相机与 `render_room_solid` / `build_semantic_canvas` 同源。找不到目标房间返回 None。
    """
    from app.domains.rendering.control_maps import select_target_room
    from app.domains.rendering.perspective import camera_basis
    from app.domains.rendering.semantic_map import (
        _assemble_faces,
        _draw_furniture,
        _raster_triangle,
        control_camera_for_room,
    )

    room = select_target_room(model.rooms, room_id, room_type)
    if room is None:
        return None
    camera = control_camera_for_room(
        room,
        width,
        height,
        camera_xy=camera_xy,
        eye_height_m=camera_eye_height_m,
        target_height_m=camera_target_height_m,
        fov_horizontal_deg=camera_fov_horizontal_deg,
    )
    basis = camera_basis(camera)
    zbuffer = [0.0] * (width * height)
    normals: list[tuple[float, float, float]] = [(0.0, 0.0, 1.0)] * (width * height)
    furniture_mask = bytearray(width * height)
    dummy_color = (0, 0, 0)

    for tri, _color, is_opening in _assemble_faces(model, room, ceiling_height):
        if is_opening:
            continue
        _raster_triangle(
            None,
            zbuffer,
            tri,
            dummy_color,
            camera,
            basis,
            width,
            height,
            normals=normals,
        )

    if furniture_layout is not None:
        _draw_furniture(
            None,
            zbuffer,
            furniture_layout,
            camera,
            basis,
            width,
            height,
            furniture_meshes=furniture_meshes,
            normals=normals,
            furniture_mask=furniture_mask,
            write_furniture=True,
            fill_footprint=True,
        )

    return GeometryControlMaps(
        depth_png=_encode_depth_png(zbuffer, width, height),
        normal_png=_encode_normal_png(zbuffer, normals, width, height),
        silhouette_png=_encode_silhouette_png(furniture_mask, width, height),
        width=width,
        height=height,
        recipe_version=GEOMETRY_CONTROL_RECIPE_VERSION,
    )
