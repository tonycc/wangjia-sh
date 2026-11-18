"""Blender 4.5 LTS entrypoint for static FBX/OBJ design-model derivation.

Run only through the fixed worker command. The parent process owns cloud
credentials and validates every output again before upload.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Any

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))

from converter_protocol import (  # noqa: E402 - Blender script directory is explicit
    MANIFEST_SCHEMA_VERSION,
    ConversionFailure,
    ConversionRequest,
    enforce_budget,
    image_dimensions,
    inspect_glb,
    load_request,
    write_manifest,
)

CONVERTER_VERSION = "fbx-obj-derivation-v8"
OPTIMIZER_VERSION = "blender-mobile-budget-v3"
CANONICAL_TEXTURE_EDGE = 4096
MIN_TEXTURE_EDGE = 128
APPEARANCE_RESOLUTION = 768
APPEARANCE_SAMPLES = 32
# 朝向判定：每个三角面两侧各发 1 条法线方向 + 4 条斜 35° 的射线，统计逃出模型的条数。
ORIENTATION_TILT_DEG = 35.0
ORIENTATION_TILTED_RAYS = 4
# 拐角法线修整：按 30° 分界重算平滑法线，原法线偏离超过 15° 才替换（保留曲面上的作者法线）。
NORMAL_SMOOTH_ANGLE_DEG = 30.0
NORMAL_KEEP_ANGLE_DEG = 15.0
APPEARANCE_VARIANTS = (
    ("front", Vector((0.0, -1.0, 0.15))),
    ("right", Vector((1.0, 0.0, 0.15))),
    ("back", Vector((0.0, 1.0, 0.15))),
    ("iso", Vector((1.0, -1.0, 0.75))),
)


def main() -> None:
    arguments = _arguments()
    request = load_request(Path(arguments.request))
    _reset_scene()
    _import_source_model(request)
    objects, source_images = _validate_and_normalize_scene(request)
    source_scale = _normalize_source_scale(request, objects)
    blender_bounds, canonical_bounds, transform = _canonicalize(
        objects,
        source_scale=source_scale,
    )

    artifacts: list[dict[str, Any]] = []
    canonical_path = request.output_directory / "canonical.glb"
    artifacts.append(
        _export_glb_with_texture_fallback(
            request,
            objects,
            source_images,
            "canonical",
            canonical_path,
            max_texture_edge=CANONICAL_TEXTURE_EDGE,
        )
    )

    _configure_cpu_renderer(blender_bounds)
    appearance_directory = request.output_directory / "appearance"
    appearance_directory.mkdir(mode=0o700)
    for variant, direction in APPEARANCE_VARIANTS:
        # 套组保留四张外观图预算，后视图改为无透视、透明的真实俯视图。
        plan_top = request.document.get("generate_plan_top") is True and variant == "back"
        if plan_top:
            variant, direction = "top", Vector((0.0, 0.0, 1.0))
        path = appearance_directory / f"{variant}.webp"
        _render_view(
            path,
            blender_bounds,
            direction=direction,
            resolution=APPEARANCE_RESOLUTION,
            max_bytes=_required_int(
                request.profiles["appearance_ref"], "max_byte_size"
            ),
            orthographic=plan_top,
            transparent=plan_top,
        )
        artifacts.append(_image_artifact(request, "appearance_ref", variant, path))

    objects = _join_mesh_objects(objects)
    _consolidate_materials(objects, _material_limit(request, "preview_lod1"))
    _simplify_to_target(objects, _triangle_target(request, "preview_lod1"))
    lod1_path = request.output_directory / "preview_lod1.glb"
    artifacts.append(
        _export_glb_with_texture_fallback(
            request,
            objects,
            source_images,
            "preview_lod1",
            lod1_path,
            max_texture_edge=_texture_limit(request, "preview_lod1"),
        )
    )

    ai_path = request.output_directory / "ai_control.glb"
    artifacts.append(
        _export_glb(request, objects, "ai_control", ai_path, export_materials="NONE")
    )

    _consolidate_materials(objects, _material_limit(request, "preview_lod2"))
    _simplify_to_target(objects, _triangle_target(request, "preview_lod2"))
    lod2_path = request.output_directory / "preview_lod2.glb"
    artifacts.append(
        _export_glb_with_texture_fallback(
            request,
            objects,
            source_images,
            "preview_lod2",
            lod2_path,
            max_texture_edge=_texture_limit(request, "preview_lod2"),
        )
    )

    manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "profile_version": request.document["profile_version"],
        "profile_hash": request.document["profile_hash"],
        "source_content_hash": request.document["source_content_hash"],
        "canonical_frame_version": 1,
        "canonical_forward_axis": "+Z",
        "source_to_canonical_matrix": transform,
        "canonical_bounds": {
            "min_m": canonical_bounds[0],
            "max_m": canonical_bounds[1],
        },
        "toolchain": {
            "runtime": "blender",
            "runtime_version": bpy.app.version_string,
            "converter_version": CONVERTER_VERSION,
            "optimizer_version": OPTIMIZER_VERSION,
        },
        "artifacts": artifacts,
    }
    write_manifest(request.output_directory, manifest)


def _arguments() -> argparse.Namespace:
    try:
        separator = sys.argv.index("--")
    except ValueError as error:
        raise ConversionFailure(
            "DERIVATION_REQUEST_INVALID", "missing argument separator"
        ) from error
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--request", required=True)
    return parser.parse_args(sys.argv[separator + 1 :])


def _reset_scene() -> None:
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for collection in (
        bpy.data.meshes,
        bpy.data.curves,
        bpy.data.materials,
        bpy.data.cameras,
        bpy.data.lights,
        bpy.data.images,
    ):
        for item in list(collection):
            if item.users == 0:
                collection.remove(item)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    scene.frame_set(0)


def _import_source_model(request: ConversionRequest) -> None:
    suffix = request.source_file.suffix.lower()
    if suffix == ".fbx":
        _import_fbx(request)
    elif suffix == ".obj":
        _import_obj(request)
    else:
        raise ConversionFailure(
            "DERIVATION_SOURCE_FORMAT_UNSUPPORTED",
            f"unsupported source model format: {suffix or 'missing'}",
        )
    _normalize_windows_texture_paths()


def _normalize_windows_texture_paths() -> None:
    """把 Windows 反斜杠贴图路径改成 POSIX 分隔符后重新加载。

    Windows 上导出的 MTL/FBX 常写 ``maps\\x.jpg``；准入校验按 ``/`` 解析并确认依赖在包内，
    但 Linux 上的 Blender 把反斜杠当作文件名字符，导致贴图找不到。只在原路径不存在、替换后
    路径存在时改写，越界与缺失检查仍由 ``_validate_and_normalize_scene`` 负责。
    """

    for image in bpy.data.images:
        if image.source != "FILE" or image.packed_file is not None or "\\" not in image.filepath:
            continue
        original = Path(bpy.path.abspath(image.filepath))
        candidate = Path(bpy.path.abspath(image.filepath.replace("\\", "/")))
        if original.exists() or not candidate.is_file():
            continue
        image.filepath = str(candidate)
        image.reload()


def _import_fbx(request: ConversionRequest) -> None:
    try:
        result = bpy.ops.import_scene.fbx(
            filepath=str(request.source_file),
            global_scale=1.0,
            bake_space_transform=True,
            use_custom_normals=True,
            use_image_search=True,
            use_anim=True,
            use_subsurf=False,
            use_custom_props=False,
        )
    except Exception as error:
        raise ConversionFailure(
            "DERIVATION_FBX_IMPORT_FAILED", "Blender cannot import FBX"
        ) from error
    if "FINISHED" not in result:
        raise ConversionFailure("DERIVATION_FBX_IMPORT_FAILED", "FBX import did not finish")


def _import_obj(request: ConversionRequest) -> None:
    try:
        result = bpy.ops.wm.obj_import(
            filepath=str(request.source_file),
            global_scale=1.0,
            clamp_size=0.0,
            forward_axis="NEGATIVE_Z",
            up_axis="Y",
            use_split_objects=True,
            use_split_groups=False,
            import_vertex_groups=False,
            validate_meshes=True,
            close_spline_loops=False,
        )
    except Exception as error:
        raise ConversionFailure(
            "DERIVATION_OBJ_IMPORT_FAILED", "Blender cannot import OBJ"
        ) from error
    if "FINISHED" not in result:
        raise ConversionFailure("DERIVATION_OBJ_IMPORT_FAILED", "OBJ import did not finish")


def _validate_and_normalize_scene(
    request: ConversionRequest,
) -> tuple[list[bpy.types.Object], list[bpy.types.Image]]:
    if bpy.data.actions:
        raise ConversionFailure(
            "DERIVATION_STATIC_MESH_REQUIRED", "animated source models are not supported"
        )
    unsupported = sorted(
        {obj.type for obj in bpy.context.scene.objects if obj.type not in {"MESH", "EMPTY"}}
    )
    if unsupported:
        raise ConversionFailure(
            "DERIVATION_STATIC_MESH_REQUIRED",
            f"source model contains unsupported object types: {','.join(unsupported)}",
        )

    objects = sorted(
        (obj for obj in bpy.context.scene.objects if obj.type == "MESH"),
        key=lambda item: item.name,
    )
    if not objects:
        raise ConversionFailure("DERIVATION_STATIC_MESH_REQUIRED", "source model contains no mesh")
    for obj in objects:
        if obj.animation_data is not None or obj.data.shape_keys is not None:
            raise ConversionFailure(
                "DERIVATION_STATIC_MESH_REQUIRED", "animated meshes are not supported"
            )

    source_images = sorted(
        (image for image in bpy.data.images if image.type == "IMAGE"),
        key=lambda item: item.name,
    )
    for image in source_images:
        if image.source not in {"FILE", "GENERATED"}:
            raise ConversionFailure(
                "DERIVATION_TEXTURE_UNSAFE", f"unsupported image source: {image.source}"
            )
        if image.source == "FILE" and image.packed_file is None:
            raw_path = Path(bpy.path.abspath(image.filepath))
            try:
                resolved = raw_path.resolve(strict=True)
            except OSError as error:
                raise ConversionFailure(
                    "DERIVATION_TEXTURE_MISSING", "source model texture is missing"
                ) from error
            if not resolved.is_relative_to(request.workspace):
                raise ConversionFailure(
                    "DERIVATION_TEXTURE_UNSAFE", "source model texture escaped workspace"
                )

    # 先把网格从父级上解开并保留世界变换，再删空节点。3ds Max 等导出的 FBX 常把轴向旋转与
    # 单位缩放挂在根空节点上；先删空节点会让子网格丢掉这层变换，模型被转成侧躺或尺寸错误。
    for obj in objects:
        world = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = world
    for empty in [obj for obj in bpy.context.scene.objects if obj.type == "EMPTY"]:
        bpy.data.objects.remove(empty, do_unlink=True)
    for obj in objects:
        _activate(obj)
        try:
            bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
            for modifier in list(obj.modifiers):
                bpy.ops.object.modifier_apply(modifier=modifier.name)
            triangulate = obj.modifiers.new(name="DerivationTriangulate", type="TRIANGULATE")
            bpy.ops.object.modifier_apply(modifier=triangulate.name)
        except Exception as error:
            raise ConversionFailure(
                "DERIVATION_MESH_NORMALIZATION_FAILED", f"cannot normalize mesh: {obj.name}"
            ) from error
        obj.data.validate(verbose=False, clean_customdata=False)
        obj.data.calc_loop_triangles()
        if not obj.data.vertices or not obj.data.loop_triangles:
            raise ConversionFailure(
                "DERIVATION_STATIC_MESH_REQUIRED", f"mesh has no triangles: {obj.name}"
            )
        for key in list(obj.keys()):
            del obj[key]
    _orient_faces_outward(objects)
    for obj in objects:
        _repair_corner_normals(obj)
    return objects, source_images


def _orient_faces_outward(objects: list[bpy.types.Object]) -> None:
    """把绕序朝内的三角面翻成朝外，并让拐角法线与面朝向一致。

    酷家乐等来源的 FBX 常有约一半三角反绕、导入的自定义法线也跟着反绕方向；Cycles 外观图里
    这些面全黑，呈碎片状黑白花纹，控制图法线也随之错乱。逐面从两侧向外打射线（BVH，覆盖全部
    物体），逃出模型更多的一侧为外侧；两侧相同（全封闭或两面都敞开的薄片）时取背离包围盒中心
    的一侧。结果只取决于几何，转换可重复。
    """
    vertices: list[Vector] = []
    polygons: list[list[int]] = []
    owners: list[tuple[bpy.types.Object, int]] = []
    for obj in objects:
        offset = len(vertices)
        vertices.extend(obj.matrix_world @ vertex.co for vertex in obj.data.vertices)
        for polygon in obj.data.polygons:
            polygons.append([offset + index for index in polygon.vertices])
            owners.append((obj, polygon.index))
    if not polygons:
        return
    tree = BVHTree.FromPolygons(vertices, polygons, all_triangles=True)
    minimum, maximum = _bounds(objects)
    center = (minimum + maximum) / 2.0
    diagonal = max((maximum - minimum).length, 1e-6)
    origin_offset = diagonal * 1e-5
    reach = diagonal * 2.0
    flips: dict[str, list[int]] = {}
    for obj, index in owners:
        polygon = obj.data.polygons[index]
        normal = (obj.matrix_world.to_3x3() @ polygon.normal).normalized()
        if normal.length < 0.5:
            continue
        position = obj.matrix_world @ polygon.center
        outside = _escaping_rays(tree, position, normal, origin_offset, reach)
        inside = _escaping_rays(tree, position, -normal, origin_offset, reach)
        if outside < inside or (
            outside == inside and normal.dot(position - center) < -origin_offset
        ):
            flips.setdefault(obj.name, []).append(index)
    for obj in objects:
        indices = flips.get(obj.name)
        if indices:
            _flip_polygons(obj, indices)


def _repair_corner_normals(obj: bpy.types.Object) -> None:
    """修整跨越硬边平滑的拐角法线。

    柜门、台面等平板的拐角法线常被源模型与相邻侧面平均（偏离面法线 25°–55°），两个三角各自
    插值后呈大块斜向明暗。对每个拐角按同一位置上、与本面夹角不超过 30° 的面面积加权求平滑
    法线（等同按角度分界的平滑着色），原法线与之相差超过 15° 时替换；曲面上作者给的平滑法线
    与重算结果接近，保持不变。
    """
    mesh = obj.data
    smooth_limit = math.cos(math.radians(NORMAL_SMOOTH_ANGLE_DEG))
    keep_limit = math.cos(math.radians(NORMAL_KEEP_ANGLE_DEG))
    quantum = 1e-5
    positions = [
        (round(v.co.x / quantum), round(v.co.y / quantum), round(v.co.z / quantum))
        for v in mesh.vertices
    ]
    faces_at: dict[tuple[int, int, int], list[tuple[Vector, float]]] = {}
    for polygon in mesh.polygons:
        weighted = (polygon.normal.copy(), polygon.area)
        for index in polygon.vertices:
            faces_at.setdefault(positions[index], []).append(weighted)
    normals = mesh.corner_normals
    values: list[tuple[float, float, float]] = [tuple(n.vector) for n in normals]
    changed = 0
    for polygon in mesh.polygons:
        face_normal = polygon.normal
        if face_normal.length < 0.5:
            continue
        for loop_index in polygon.loop_indices:
            target = Vector((0.0, 0.0, 0.0))
            for normal, area in faces_at[positions[mesh.loops[loop_index].vertex_index]]:
                if normal.dot(face_normal) >= smooth_limit:
                    target += normal * area
            target = target.normalized() if target.length > 0 else face_normal.copy()
            current = normals[loop_index].vector
            if current.length < 0.5 or current.normalized().dot(target) < keep_limit:
                values[loop_index] = tuple(target)
                changed += 1
    if changed:
        mesh.normals_split_custom_set(values)
        mesh.update()


def _escaping_rays(
    tree: BVHTree, position: Vector, normal: Vector, origin_offset: float, reach: float
) -> int:
    tangent = normal.orthogonal().normalized()
    bitangent = normal.cross(tangent)
    tilt = math.radians(ORIENTATION_TILT_DEG)
    directions = [normal]
    for step in range(ORIENTATION_TILTED_RAYS):
        angle = 2.0 * math.pi * step / ORIENTATION_TILTED_RAYS
        sideways = tangent * math.cos(angle) + bitangent * math.sin(angle)
        directions.append((normal * math.cos(tilt) + sideways * math.sin(tilt)).normalized())
    origin = position + normal * origin_offset
    return sum(1 for direction in directions if tree.ray_cast(origin, direction, reach)[0] is None)


def _flip_polygons(obj: bpy.types.Object, indices: list[int]) -> None:
    mesh = obj.data
    flipped = set(indices)
    corner_normals: dict[tuple[int, int], Vector] = {}
    if mesh.has_custom_normals:
        normals = mesh.corner_normals
        for polygon in mesh.polygons:
            for loop_index in polygon.loop_indices:
                key = (polygon.index, mesh.loops[loop_index].vertex_index)
                corner_normals[key] = normals[loop_index].vector.copy()
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        bm.faces.ensure_lookup_table()
        bmesh.ops.reverse_faces(
            bm, faces=[bm.faces[index] for index in sorted(flipped)], flip_multires=False
        )
        bm.to_mesh(mesh)
    finally:
        bm.free()
    if corner_normals:
        # 反绕后按（面, 顶点）对回原拐角法线，与面法线相背的取反（源自定义法线随错误绕序）。
        values: list[tuple[float, float, float]] = [(0.0, 0.0, 0.0)] * len(mesh.loops)
        for polygon in mesh.polygons:
            for loop_index in polygon.loop_indices:
                vector = corner_normals[(polygon.index, mesh.loops[loop_index].vertex_index)]
                if vector.dot(polygon.normal) < 0.0:
                    vector = -vector
                values[loop_index] = tuple(vector)
        mesh.normals_split_custom_set(values)
    mesh.update()


def _normalize_source_scale(
    request: ConversionRequest,
    objects: list[bpy.types.Object],
) -> float:
    if request.source_file.suffix.lower() != ".obj":
        return 1.0
    minimum, maximum = _bounds(objects)
    max_dimension = max(maximum - minimum)
    if not math.isfinite(max_dimension) or max_dimension <= 1e-9:
        raise ConversionFailure("DERIVATION_CANONICAL_BOUNDS_INVALID", "mesh bounds are invalid")
    # OBJ has no unit metadata. Choose among the common m/cm/mm conventions so
    # a single design asset lands near furniture scale without changing the source package.
    candidates = (1.0, 0.01, 0.001)
    target_dimension = 2.0
    minimum_dimension = 0.02
    maximum_dimension = 20.0
    scale = min(
        candidates,
        key=lambda candidate: (
            not minimum_dimension <= max_dimension * candidate <= maximum_dimension,
            abs(math.log(max(max_dimension * candidate, 1e-12) / target_dimension)),
            candidates.index(candidate),
        ),
    )
    if scale != 1.0:
        matrix = Matrix.Scale(scale, 4)
        for obj in objects:
            obj.data.transform(matrix)
            obj.data.update()
    return scale


def _canonicalize(
    objects: list[bpy.types.Object],
    *,
    source_scale: float,
) -> tuple[
    tuple[tuple[float, float, float], tuple[float, float, float]],
    tuple[tuple[float, float, float], tuple[float, float, float]],
    list[float],
]:
    minimum, maximum = _bounds(objects)
    center_x = (minimum.x + maximum.x) / 2.0
    center_y = (minimum.y + maximum.y) / 2.0
    offset = Vector((-center_x, -center_y, -minimum.z))
    for obj in objects:
        obj.data.transform(_translation_matrix(offset))
        obj.data.update()
    normalized_minimum, normalized_maximum = _bounds(objects)
    dimensions = normalized_maximum - normalized_minimum
    values = (*normalized_minimum, *normalized_maximum, *dimensions)
    if not all(math.isfinite(value) for value in values) or max(dimensions) <= 1e-6:
        raise ConversionFailure("DERIVATION_CANONICAL_BOUNDS_INVALID", "mesh bounds are invalid")
    # Blender imports into a Z-up workspace. The glTF exporter serializes Y-up
    # coordinates as (x, z, -y), so the manifest and database must use the same
    # frame as the exported GLB and the scene compiler.
    canonical_minimum = (
        float(normalized_minimum.x),
        float(normalized_minimum.z),
        float(-normalized_maximum.y),
    )
    canonical_maximum = (
        float(normalized_maximum.x),
        float(normalized_maximum.z),
        float(-normalized_minimum.y),
    )
    transform = [
        source_scale,
        0.0,
        0.0,
        float(offset.x),
        0.0,
        0.0,
        source_scale,
        float(offset.z),
        0.0,
        -source_scale,
        0.0,
        float(-offset.y),
        0.0,
        0.0,
        0.0,
        1.0,
    ]
    return (
        (
            tuple(float(value) for value in normalized_minimum),
            tuple(float(value) for value in normalized_maximum),
        ),
        (canonical_minimum, canonical_maximum),
        transform,
    )


def _translation_matrix(offset: Vector):
    return Matrix.Translation(offset)


def _bounds(objects: list[bpy.types.Object]) -> tuple[Vector, Vector]:
    coordinates = [obj.matrix_world @ vertex.co for obj in objects for vertex in obj.data.vertices]
    if not coordinates:
        raise ConversionFailure("DERIVATION_CANONICAL_BOUNDS_INVALID", "mesh is empty")
    return (
        Vector(tuple(min(point[index] for point in coordinates) for index in range(3))),
        Vector(tuple(max(point[index] for point in coordinates) for index in range(3))),
    )


def _export_glb(
    request: ConversionRequest,
    objects: list[bpy.types.Object],
    purpose: str,
    path: Path,
    *,
    export_materials: str = "EXPORT",
) -> dict[str, Any]:
    metrics = _write_glb(objects, purpose, path, export_materials=export_materials)
    enforce_budget(path, request.profiles[purpose], metrics)
    return _glb_artifact(request, purpose, path, metrics)


def _export_glb_with_texture_fallback(
    request: ConversionRequest,
    objects: list[bpy.types.Object],
    images: list[bpy.types.Image],
    purpose: str,
    path: Path,
    *,
    max_texture_edge: int,
) -> dict[str, Any]:
    profile = request.profiles[purpose]
    max_bytes = _required_int(profile, "max_byte_size")
    edges = _texture_fallback_edges(max_texture_edge) if images else (0,)
    for index, edge in enumerate(edges):
        if edge:
            _resize_source_images(images, edge)
        metrics = _write_glb(objects, purpose, path)
        if 0 < path.stat().st_size <= max_bytes:
            enforce_budget(path, profile, metrics)
            return _glb_artifact(request, purpose, path, metrics)
        if index == len(edges) - 1:
            enforce_budget(path, profile, metrics)
        path.unlink(missing_ok=True)
    raise ConversionFailure(
        "DERIVATION_ARTIFACT_BUDGET_EXCEEDED",
        f"{path.name} cannot satisfy the artifact budget",
    )


def _write_glb(
    objects: list[bpy.types.Object],
    purpose: str,
    path: Path,
    *,
    export_materials: str = "EXPORT",
) -> dict[str, int]:
    _select(objects)
    try:
        result = bpy.ops.export_scene.gltf(
            filepath=str(path),
            export_format="GLB",
            use_selection=True,
            export_apply=True,
            export_yup=True,
            export_texcoords=export_materials == "EXPORT",
            export_normals=True,
            export_tangents=False,
            export_materials=export_materials,
            export_image_format="AUTO",
            export_image_quality=82,
            export_animations=False,
            export_skins=False,
            export_morph=False,
            export_cameras=False,
            export_lights=False,
            export_extras=False,
            export_draco_mesh_compression_enable=False,
        )
    except Exception as error:
        raise ConversionFailure(
            "DERIVATION_GLB_EXPORT_FAILED", f"cannot export {purpose}"
        ) from error
    if "FINISHED" not in result or not path.is_file():
        raise ConversionFailure("DERIVATION_GLB_EXPORT_FAILED", f"{purpose} export failed")
    return inspect_glb(path)


def _glb_artifact(
    request: ConversionRequest,
    purpose: str,
    path: Path,
    metrics: dict[str, int],
) -> dict[str, Any]:
    return {
        "purpose": purpose,
        "variant": "default",
        "relative_path": path.relative_to(request.output_directory).as_posix(),
        "format": "glb",
        "mime_type": "model/gltf-binary",
        **metrics,
    }


def _configure_cpu_renderer(
    bounds: tuple[tuple[float, float, float], tuple[float, float, float]],
) -> None:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    # 8 采样颗粒过重；不开降噪以保持构建期两次转换逐字节一致的确定性验收。
    scene.cycles.samples = APPEARANCE_SAMPLES
    scene.cycles.use_denoising = False
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.08
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "WEBP"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.use_file_extension = False
    scene.render.resolution_percentage = 100
    scene.render.image_settings.quality = 82

    world = scene.world or bpy.data.worlds.new("DerivationWorld")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes.get("Background")
    background.inputs["Color"].default_value = (0.055, 0.055, 0.055, 1.0)
    background.inputs["Strength"].default_value = 0.35

    minimum, maximum = Vector(bounds[0]), Vector(bounds[1])
    center = (minimum + maximum) / 2.0
    extent = max(maximum - minimum, default=0.1)
    radius = max(extent, 0.1)
    _add_area_light(
        "DerivationKey", center + Vector((2.0, -3.0, 4.0)) * radius, center, 900
    )
    _add_area_light(
        "DerivationFill", center + Vector((-3.0, -1.0, 2.0)) * radius, center, 500
    )
    _add_area_light(
        "DerivationRim", center + Vector((0.0, 3.0, 3.0)) * radius, center, 700
    )


def _add_area_light(name: str, location: Vector, target: Vector, energy: float) -> None:
    light_data = bpy.data.lights.new(name=name, type="AREA")
    light_data.energy = energy
    light_data.shape = "DISK"
    light_data.size = max((location - target).length * 0.4, 0.5)
    light = bpy.data.objects.new(name, light_data)
    bpy.context.scene.collection.objects.link(light)
    light.location = location
    light.rotation_euler = (target - location).to_track_quat("-Z", "Y").to_euler()


def _render_view(
    path: Path,
    bounds: tuple[tuple[float, float, float], tuple[float, float, float]],
    *,
    direction: Vector,
    resolution: int,
    max_bytes: int,
    orthographic: bool,
    transparent: bool,
) -> None:
    minimum, maximum = Vector(bounds[0]), Vector(bounds[1])
    center = (minimum + maximum) / 2.0
    dimensions = maximum - minimum
    radius = max(dimensions.length / 2.0, 0.1)
    camera_data = bpy.data.cameras.get("DerivationCamera") or bpy.data.cameras.new(
        "DerivationCamera"
    )
    camera = bpy.data.objects.get("DerivationCamera")
    if camera is None:
        camera = bpy.data.objects.new("DerivationCamera", camera_data)
        bpy.context.scene.collection.objects.link(camera)
    scene = bpy.context.scene
    scene.camera = camera
    scene.render.resolution_x = resolution
    scene.render.resolution_y = resolution
    scene.render.film_transparent = transparent
    scene.render.image_settings.color_mode = "RGBA" if transparent else "RGB"
    camera_data.type = "ORTHO" if orthographic else "PERSP"
    normalized_direction = direction.normalized()
    camera_distance = max(radius * 3.2, 1.0)
    camera.location = center + normalized_direction * camera_distance
    camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera_data.clip_start = max(min(radius * 0.001, camera_distance * 0.01), 0.0001)
    camera_data.clip_end = max(camera_distance + radius * 4.0, 10.0)
    if orthographic:
        # 方形画布无额外留白；2D 消费端按包围盒长边缩放，不拉伸模型。
        camera_data.ortho_scale = max(dimensions.x, dimensions.y, 0.1)
    else:
        camera_data.lens = 58
    try:
        bpy.ops.render.render(write_still=False)
    except Exception as error:
        raise ConversionFailure(
            "DERIVATION_IMAGE_RENDER_FAILED", f"cannot render {path.name}"
        ) from error
    render_result = bpy.data.images.get("Render Result")
    if render_result is None:
        raise ConversionFailure("DERIVATION_IMAGE_RENDER_FAILED", "render result is missing")
    for quality in (82, 72, 60, 48, 36):
        scene.render.image_settings.quality = quality
        render_result.save_render(filepath=str(path), scene=scene)
        if path.is_file() and 0 < path.stat().st_size <= max_bytes:
            return
    raise ConversionFailure(
        "DERIVATION_ARTIFACT_BUDGET_EXCEEDED", f"{path.name} exceeds {max_bytes} bytes"
    )


def _image_artifact(
    request: ConversionRequest,
    purpose: str,
    variant: str,
    path: Path,
) -> dict[str, Any]:
    width, height = image_dimensions(path.read_bytes())
    metrics = {"max_image_edge_px": max(width, height)}
    enforce_budget(path, request.profiles[purpose], metrics)
    return {
        "purpose": purpose,
        "variant": variant,
        "relative_path": path.relative_to(request.output_directory).as_posix(),
        "format": "webp",
        "mime_type": "image/webp",
        "pixel_width": width,
        "pixel_height": height,
    }


def _resize_source_images(images: list[bpy.types.Image], max_edge: int) -> None:
    for image in images:
        width, height = image.size
        if width <= 0 or height <= 0:
            raise ConversionFailure("DERIVATION_TEXTURE_MISSING", "texture dimensions are invalid")
        if max(width, height) <= max_edge:
            continue
        scale = max_edge / max(width, height)
        try:
            image.scale(max(1, round(width * scale)), max(1, round(height * scale)))
        except Exception as error:
            raise ConversionFailure(
                "DERIVATION_TEXTURE_PROCESSING_FAILED", f"cannot resize texture: {image.name}"
            ) from error


def _texture_fallback_edges(max_edge: int) -> tuple[int, ...]:
    edges: list[int] = []
    current = max_edge
    while True:
        edges.append(current)
        if current <= MIN_TEXTURE_EDGE:
            return tuple(edges)
        current = max(MIN_TEXTURE_EDGE, current // 2)


def _join_mesh_objects(objects: list[bpy.types.Object]) -> list[bpy.types.Object]:
    if len(objects) <= 1:
        return objects
    _select(objects)
    active = objects[0]
    try:
        result = bpy.ops.object.join()
    except Exception as error:
        raise ConversionFailure(
            "DERIVATION_LOD_GENERATION_FAILED", "cannot join meshes for mobile LOD"
        ) from error
    if "FINISHED" not in result:
        raise ConversionFailure(
            "DERIVATION_LOD_GENERATION_FAILED", "mesh join did not finish"
        )
    active.name = "DerivationMobileMesh"
    active.data.name = "DerivationMobileMesh"
    return [active]


def _consolidate_materials(objects: list[bpy.types.Object], max_materials: int) -> None:
    fallback = _fallback_material()
    usage: dict[int, list[Any]] = {}
    polygon_materials: dict[int, list[bpy.types.Material]] = {}
    for obj in objects:
        slots = list(obj.data.materials)
        assigned: list[bpy.types.Material] = []
        for polygon in obj.data.polygons:
            material = (
                slots[polygon.material_index]
                if 0 <= polygon.material_index < len(slots)
                and slots[polygon.material_index] is not None
                else fallback
            )
            assigned.append(material)
            key = material.as_pointer()
            if key not in usage:
                usage[key] = [material, 0]
            usage[key][1] += 1
        polygon_materials[obj.as_pointer()] = assigned

    ranked = sorted(
        (entry[0] for entry in usage.values()),
        key=lambda material: (
            -int(usage[material.as_pointer()][1]),
            material.name_full,
        ),
    )
    kept = ranked[:max_materials]
    kept_keys = {material.as_pointer() for material in kept}
    for obj in objects:
        replacements = [
            material
            if material.as_pointer() in kept_keys
            else _nearest_material(material, kept)
            for material in polygon_materials[obj.as_pointer()]
        ]
        used_keys = {material.as_pointer() for material in replacements}
        local_materials = [
            material for material in kept if material.as_pointer() in used_keys
        ]
        local_indices = {
            material.as_pointer(): index for index, material in enumerate(local_materials)
        }
        obj.data.materials.clear()
        for material in local_materials:
            obj.data.materials.append(material)
        for polygon, material in zip(obj.data.polygons, replacements, strict=True):
            polygon.material_index = local_indices[material.as_pointer()]


def _fallback_material() -> bpy.types.Material:
    material = bpy.data.materials.get("DerivationFallbackMaterial")
    if material is None:
        material = bpy.data.materials.new("DerivationFallbackMaterial")
        material.diffuse_color = (0.5, 0.5, 0.5, 1.0)
    return material


def _nearest_material(
    source: bpy.types.Material,
    candidates: list[bpy.types.Material],
) -> bpy.types.Material:
    if not candidates:
        raise ConversionFailure(
            "DERIVATION_LOD_GENERATION_FAILED", "mobile LOD has no material candidate"
        )
    source_color = _material_color(source)
    return min(
        candidates,
        key=lambda candidate: (
            sum(
                (left - right) ** 2
                for left, right in zip(
                    source_color,
                    _material_color(candidate),
                    strict=True,
                )
            ),
            candidate.name_full,
        ),
    )


def _material_color(material: bpy.types.Material) -> tuple[float, float, float, float]:
    if material.use_nodes and material.node_tree is not None:
        principled = next(
            (node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"),
            None,
        )
        if principled is not None:
            base_color = principled.inputs.get("Base Color")
            if base_color is not None:
                return tuple(float(value) for value in base_color.default_value)
    return tuple(float(value) for value in material.diffuse_color)


def _simplify_to_target(objects: list[bpy.types.Object], target: int) -> None:
    for _attempt in range(3):
        current = _triangle_count(objects)
        if current <= target:
            return
        ratio = max(0.01, min(1.0, target / current * 0.92))
        for obj in objects:
            obj.data.calc_loop_triangles()
            if len(obj.data.loop_triangles) <= 4:
                continue
            _activate(obj)
            modifier = obj.modifiers.new(name="DerivationDecimate", type="DECIMATE")
            modifier.decimate_type = "COLLAPSE"
            modifier.ratio = ratio
            modifier.use_collapse_triangulate = True
            try:
                bpy.ops.object.modifier_apply(modifier=modifier.name)
            except Exception as error:
                raise ConversionFailure(
                    "DERIVATION_LOD_GENERATION_FAILED", f"cannot simplify mesh: {obj.name}"
                ) from error
    if _triangle_count(objects) > target * 1.1:
        raise ConversionFailure(
            "DERIVATION_LOD_GENERATION_FAILED", f"cannot reach triangle target {target}"
        )


def _triangle_count(objects: list[bpy.types.Object]) -> int:
    total = 0
    for obj in objects:
        obj.data.calc_loop_triangles()
        total += len(obj.data.loop_triangles)
    return total


def _activate(obj: bpy.types.Object) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def _select(objects: list[bpy.types.Object]) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]


def _triangle_target(request: ConversionRequest, purpose: str) -> int:
    return _required_int(request.profiles[purpose], "target_triangle_count")


def _texture_limit(request: ConversionRequest, purpose: str) -> int:
    return _required_int(request.profiles[purpose], "max_texture_edge_px")


def _material_limit(request: ConversionRequest, purpose: str) -> int:
    return _required_int(request.profiles[purpose], "max_material_count")


def _required_int(profile: dict[str, Any], field: str) -> int:
    value = profile.get(field)
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ConversionFailure("DERIVATION_PROFILE_MISMATCH", f"invalid profile field: {field}")
    return value


if __name__ == "__main__":
    try:
        main()
    except ConversionFailure as error:
        print(f"DERIVATION_ERROR[{error.code}]: {error.message}", file=sys.stderr, flush=True)
        raise
