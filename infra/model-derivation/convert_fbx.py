"""Blender 4.5 LTS entrypoint for static FBX design-model derivation.

Run only through the fixed worker command. The parent process owns cloud
credentials and validates every output again before upload.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Vector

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

CONVERTER_VERSION = "fbx-derivation-v1"
OPTIMIZER_VERSION = "blender-decimate-v1"
PLAN_RESOLUTION = 1024
APPEARANCE_RESOLUTION = 768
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
    _import_fbx(request)
    objects, source_images = _validate_and_normalize_scene(request)
    blender_bounds, canonical_bounds, transform = _canonicalize(objects)

    artifacts: list[dict[str, Any]] = []
    canonical_path = request.output_directory / "canonical.glb"
    artifacts.append(_export_glb(request, objects, "canonical", canonical_path))

    _configure_cpu_renderer(blender_bounds)
    plan_path = request.output_directory / "plan_2d.webp"
    _render_view(
        plan_path,
        blender_bounds,
        direction=Vector((0.0, 0.0, 1.0)),
        resolution=PLAN_RESOLUTION,
        max_bytes=_required_int(request.profiles["plan_2d"], "max_byte_size"),
        orthographic=True,
        transparent=True,
    )
    artifacts.append(_image_artifact(request, "plan_2d", "default", plan_path))

    appearance_directory = request.output_directory / "appearance"
    appearance_directory.mkdir(mode=0o700)
    for variant, direction in APPEARANCE_VARIANTS:
        path = appearance_directory / f"{variant}.webp"
        _render_view(
            path,
            blender_bounds,
            direction=direction,
            resolution=APPEARANCE_RESOLUTION,
            max_bytes=_required_int(
                request.profiles["appearance_ref"], "max_byte_size"
            ),
            orthographic=False,
            transparent=False,
        )
        artifacts.append(_image_artifact(request, "appearance_ref", variant, path))

    _resize_source_images(source_images, _texture_limit(request, "preview_lod1"))
    _simplify_to_target(objects, _triangle_target(request, "preview_lod1"))
    lod1_path = request.output_directory / "preview_lod1.glb"
    artifacts.append(_export_glb(request, objects, "preview_lod1", lod1_path))

    ai_path = request.output_directory / "ai_control.glb"
    artifacts.append(
        _export_glb(request, objects, "ai_control", ai_path, export_materials="NONE")
    )

    _resize_source_images(source_images, _texture_limit(request, "preview_lod2"))
    _simplify_to_target(objects, _triangle_target(request, "preview_lod2"))
    lod2_path = request.output_directory / "preview_lod2.glb"
    artifacts.append(_export_glb(request, objects, "preview_lod2", lod2_path))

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
        raise ConversionFailure("DERIVATION_REQUEST_INVALID", "missing argument separator") from error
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
        raise ConversionFailure("DERIVATION_FBX_IMPORT_FAILED", "Blender cannot import FBX") from error
    if "FINISHED" not in result:
        raise ConversionFailure("DERIVATION_FBX_IMPORT_FAILED", "FBX import did not finish")


def _validate_and_normalize_scene(
    request: ConversionRequest,
) -> tuple[list[bpy.types.Object], list[bpy.types.Image]]:
    if bpy.data.actions:
        raise ConversionFailure(
            "DERIVATION_STATIC_MESH_REQUIRED", "animated FBX is not supported"
        )
    unsupported = sorted(
        {obj.type for obj in bpy.context.scene.objects if obj.type not in {"MESH", "EMPTY"}}
    )
    if unsupported:
        raise ConversionFailure(
            "DERIVATION_STATIC_MESH_REQUIRED",
            f"FBX contains unsupported object types: {','.join(unsupported)}",
        )

    objects = sorted(
        (obj for obj in bpy.context.scene.objects if obj.type == "MESH"),
        key=lambda item: item.name,
    )
    if not objects:
        raise ConversionFailure("DERIVATION_STATIC_MESH_REQUIRED", "FBX contains no mesh")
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
                    "DERIVATION_TEXTURE_MISSING", "FBX texture is missing"
                ) from error
            if not resolved.is_relative_to(request.workspace):
                raise ConversionFailure(
                    "DERIVATION_TEXTURE_UNSAFE", "FBX texture escaped workspace"
                )

    for empty in [obj for obj in bpy.context.scene.objects if obj.type == "EMPTY"]:
        bpy.data.objects.remove(empty, do_unlink=True)
    for obj in objects:
        world = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = world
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
    return objects, source_images


def _canonicalize(
    objects: list[bpy.types.Object],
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
        1.0,
        0.0,
        0.0,
        float(offset.x),
        0.0,
        0.0,
        1.0,
        float(offset.z),
        0.0,
        -1.0,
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
    from mathutils import Matrix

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
    metrics = inspect_glb(path)
    enforce_budget(path, request.profiles[purpose], metrics)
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
    scene.cycles.samples = 8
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
    camera.location = center + normalized_direction * max(radius * 3.2, 1.0)
    camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
    if orthographic:
        camera_data.ortho_scale = max(dimensions.x, dimensions.y, 0.1) * 1.25
    else:
        camera_data.lens = 58
    try:
        bpy.ops.render.render(write_still=False)
    except Exception as error:
        raise ConversionFailure("DERIVATION_IMAGE_RENDER_FAILED", f"cannot render {path.name}") from error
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
