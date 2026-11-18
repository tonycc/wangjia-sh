"""Generate the license-free multi-category sample library at image-build time.

Runs inside the pinned Blender runtime and emits every payload declared in
``sample_catalog.py``. All geometry, materials and textures are built from
primitives with fixed parameters, so no third-party copyrighted asset ever
touches the repository or the worker image.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sample_catalog import SAMPLE_SPECS, SampleSpec  # noqa: E402

_CM_TO_M = 0.01
_MM_TO_M = 0.001


def main() -> None:
    separator = sys.argv.index("--")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--workspace", required=True)
    parser.add_argument(
        "--only",
        default=None,
        help="comma-separated sample names; defaults to the full catalog",
    )
    arguments = parser.parse_args(sys.argv[separator + 1 :])
    workspace = Path(arguments.workspace).resolve()
    workspace.mkdir(mode=0o700, parents=True, exist_ok=True)

    selected = SAMPLE_SPECS
    if arguments.only:
        names = {name.strip() for name in arguments.only.split(",") if name.strip()}
        selected = tuple(spec for spec in SAMPLE_SPECS if spec.name in names)
        missing = names - {spec.name for spec in selected}
        if missing:
            raise RuntimeError(f"unknown sample names: {sorted(missing)}")

    for spec in selected:
        if spec.expect_error == "SOURCE_ARCHIVE_MODEL_COUNT_INVALID":
            _build_multi_model_zip_payload(spec, workspace)
            continue
        builder = _BUILDERS[spec.builder]
        _reset_scene()
        parts = builder()
        _assign_materials(parts)
        if spec.textured:
            _add_procedural_texture(parts)
        _apply_unit_scale(spec)
        if spec.rooted:
            _parent_under_transformed_root(parts)
        sample_directory = workspace / spec.name
        sample_directory.mkdir(mode=0o700)
        if spec.format in {"obj", "zip-obj"}:
            _export_obj(sample_directory / "source.obj")
            if spec.textured:
                # OBJ export writes the MTL next to the OBJ with a relative
                # reference; materialize the texture beside it.
                if spec.windows_texture_path:
                    maps_directory = sample_directory / "maps"
                    maps_directory.mkdir(mode=0o700)
                    _write_texture_image(
                        maps_directory / "source-texture.png",
                        reference="maps\\source-texture.png",
                    )
                else:
                    _write_texture_image(sample_directory / "source-texture.png")
        else:
            _export_fbx(
                sample_directory / "source.fbx",
                animated=spec.expect_error is not None,
            )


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


def _box(
    name: str,
    *,
    location: tuple[float, float, float],
    dimensions: tuple[float, float, float],
    bevel: float = 0.0,
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_cube_add(location=location)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (dimensions[0] / 2.0, dimensions[1] / 2.0, dimensions[2] / 2.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel > 0.0:
        modifier = obj.modifiers.new(name="SampleBevel", type="BEVEL")
        modifier.width = bevel
        modifier.segments = 2
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    return obj


def _cylinder(
    name: str,
    *,
    location: tuple[float, float, float],
    radius: float,
    depth: float,
    vertices: int = 16,
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=vertices, radius=radius, depth=depth, location=location
    )
    obj = bpy.context.active_object
    obj.name = name
    return obj


def _uv_sphere(
    name: str,
    *,
    location: tuple[float, float, float],
    radius: float,
    segments: int = 24,
    rings: int = 12,
    scale_z: float = 1.0,
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=segments,
        ring_count=rings,
        radius=radius,
        location=location,
    )
    obj = bpy.context.active_object
    obj.name = name
    if scale_z != 1.0:
        obj.scale = (1.0, 1.0, scale_z)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return obj


def _cone(
    name: str,
    *,
    location: tuple[float, float, float],
    radius1: float,
    radius2: float,
    depth: float,
    vertices: int = 16,
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_cone_add(
        vertices=vertices,
        radius1=radius1,
        radius2=radius2,
        depth=depth,
        location=location,
    )
    obj = bpy.context.active_object
    obj.name = name
    return obj


def _build_sofa() -> list[bpy.types.Object]:
    parts = [
        _box(
            "SofaBase",
            location=(0.0, 0.0, 0.25),
            dimensions=(2.0, 0.9, 0.3),
            bevel=0.03,
        ),
        _box(
            "SofaBack",
            location=(0.0, 0.36, 0.61),
            dimensions=(2.0, 0.18, 0.42),
            bevel=0.03,
        ),
    ]
    for index, x in enumerate((-0.475, 0.475)):
        parts.append(
            _box(
                f"SofaCushion{index}",
                location=(x, -0.08, 0.47),
                dimensions=(0.95, 0.62, 0.14),
                bevel=0.04,
            )
        )
    for index, x in enumerate((-0.93, 0.93)):
        parts.append(
            _box(
                f"SofaArm{index}",
                location=(x, 0.0, 0.58),
                dimensions=(0.14, 0.9, 0.36),
                bevel=0.03,
            )
        )
    for leg_index, (x, y) in enumerate(
        ((-0.9, -0.35), (0.9, -0.35), (-0.9, 0.35), (0.9, 0.35))
    ):
        parts.append(
            _cylinder(
                f"SofaLeg{leg_index}",
                location=(x, y, 0.05),
                radius=0.03,
                depth=0.1,
                vertices=10,
            )
        )
    return parts


def _build_chair() -> list[bpy.types.Object]:
    parts = [
        _box(
            "ChairSeat",
            location=(0.0, 0.0, 0.44),
            dimensions=(0.44, 0.42, 0.04),
            bevel=0.015,
        ),
        _box(
            "ChairBack",
            location=(0.0, 0.19, 0.67),
            dimensions=(0.42, 0.03, 0.42),
            bevel=0.015,
        ),
    ]
    for leg_index, (x, y) in enumerate(
        ((-0.19, -0.18), (0.19, -0.18), (-0.19, 0.18), (0.19, 0.18))
    ):
        parts.append(
            _cylinder(
                f"ChairLeg{leg_index}",
                location=(x, y, 0.21),
                radius=0.02,
                depth=0.42,
                vertices=10,
            )
        )
    return parts


def _build_animated_chair() -> list[bpy.types.Object]:
    parts = _build_chair()
    seat = parts[0]
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = 30
    seat.rotation_euler = (0.0, 0.0, 0.0)
    seat.keyframe_insert(data_path="rotation_euler", frame=1)
    seat.rotation_euler = (0.0, 0.0, 0.35)
    seat.keyframe_insert(data_path="rotation_euler", frame=30)
    scene.frame_set(1)
    return parts


def _build_table() -> list[bpy.types.Object]:
    parts = [
        _box(
            "TableTop",
            location=(0.0, 0.0, 0.73),
            dimensions=(1.4, 0.8, 0.04),
            bevel=0.02,
        )
    ]
    for leg_index, (x, y) in enumerate(
        ((-0.62, -0.32), (0.62, -0.32), (-0.62, 0.32), (0.62, 0.32))
    ):
        parts.append(
            _cylinder(
                f"TableLeg{leg_index}",
                location=(x, y, 0.355),
                radius=0.035,
                depth=0.71,
                vertices=12,
            )
        )
    return parts


def _build_bed() -> list[bpy.types.Object]:
    parts = [
        _box(
            "BedFrame",
            location=(0.0, 0.0, 0.15),
            dimensions=(1.6, 2.0, 0.2),
            bevel=0.02,
        ),
        _box(
            "BedHeadboard",
            location=(0.0, 0.94, 0.58),
            dimensions=(1.6, 0.08, 0.84),
            bevel=0.02,
        ),
        _box(
            "BedMattress",
            location=(0.0, -0.02, 0.32),
            dimensions=(1.5, 1.9, 0.16),
            bevel=0.05,
        ),
    ]
    for leg_index, (x, y) in enumerate(
        ((-0.72, -0.92), (0.72, -0.92), (-0.72, 0.92), (0.72, 0.92))
    ):
        parts.append(
            _box(
                f"BedFoot{leg_index}",
                location=(x, y, 0.05),
                dimensions=(0.08, 0.08, 0.1),
            )
        )
    return parts


def _build_wardrobe() -> list[bpy.types.Object]:
    parts = [
        _box(
            "WardrobeBody",
            location=(0.0, 0.0, 1.0),
            dimensions=(1.8, 0.7, 2.0),
        ),
        _box(
            "WardrobeTop",
            location=(0.0, 0.0, 2.07),
            dimensions=(1.84, 0.74, 0.06),
        ),
    ]
    for index, x in enumerate((-0.44, 0.44)):
        parts.append(
            _box(
                f"WardrobeDoor{index}",
                location=(x, -0.365, 1.0),
                dimensions=(0.86, 0.03, 1.9),
                bevel=0.01,
            )
        )
    for index, x in enumerate((-0.08, 0.08)):
        parts.append(
            _cylinder(
                f"WardrobeHandle{index}",
                location=(x, -0.4, 1.0),
                radius=0.015,
                depth=0.22,
                vertices=10,
            )
        )
    return parts


def _build_lighting() -> list[bpy.types.Object]:
    return [
        _cylinder(
            "LampBase",
            location=(0.0, 0.0, 0.02),
            radius=0.15,
            depth=0.04,
            vertices=20,
        ),
        _cone(
            "LampPole",
            location=(0.0, 0.0, 0.62),
            radius1=0.025,
            radius2=0.018,
            depth=1.2,
            vertices=12,
        ),
        _uv_sphere(
            "LampShade",
            location=(0.0, 0.0, 1.4),
            radius=0.2,
            segments=24,
            rings=12,
            scale_z=0.75,
        ),
    ]


def _build_coffee_table() -> list[bpy.types.Object]:
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=320, y_subdivisions=190, size=1.0)
    top = bpy.context.active_object
    top.name = "CoffeeTableTop"
    top.scale = (1.2, 0.7, 1.0)
    top.location = (0.0, 0.0, 0.43)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    solidify = top.modifiers.new(name="SampleSolidify", type="SOLIDIFY")
    solidify.thickness = 0.04
    bpy.context.view_layer.objects.active = top
    bpy.ops.object.modifier_apply(modifier=solidify.name)
    parts = [top]
    for leg_index, (x, y) in enumerate(
        ((-0.52, -0.27), (0.52, -0.27), (-0.52, 0.27), (0.52, 0.27))
    ):
        parts.append(
            _cone(
                f"CoffeeTableLeg{leg_index}",
                location=(x, y, 0.2),
                radius1=0.035,
                radius2=0.025,
                depth=0.4,
                vertices=12,
            )
        )
    return parts


def _assign_materials(parts: list[bpy.types.Object]) -> None:
    palette = (
        (0.48, 0.34, 0.24, 1.0),
        (0.62, 0.55, 0.46, 1.0),
        (0.24, 0.3, 0.36, 1.0),
        (0.55, 0.42, 0.32, 1.0),
    )
    for index, obj in enumerate(parts):
        color = palette[index % len(palette)]
        material = bpy.data.materials.new(f"SampleMaterial{index:02d}")
        material.diffuse_color = color
        material.use_nodes = True
        principled = material.node_tree.nodes.get("Principled BSDF")
        principled.inputs["Base Color"].default_value = color
        principled.inputs["Roughness"].default_value = 0.6
        obj.data.materials.append(material)


def _add_procedural_texture(parts: list[bpy.types.Object]) -> None:
    frame = next(obj for obj in parts if obj.name == "BedFrame")
    # Unwrap before linking the texture so the OBJ exporter keeps the map_Kd
    # reference (a texture link without UVs is dropped by the exporter).
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = frame
    frame.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.unwrap(method="ANGLE_BASED", margin=0.001)
    bpy.ops.object.mode_set(mode="OBJECT")
    frame.select_set(False)

    material = frame.data.materials[0]
    principled = material.node_tree.nodes.get("Principled BSDF")
    image = bpy.data.images.new("SampleBedTexture", width=512, height=512, alpha=False)
    pixels: list[float] = []
    for y in range(512):
        for x in range(512):
            ratio = x / 511
            stripe = 1.0 if (y // 32) % 2 == 0 else 0.72
            pixels.extend((ratio * stripe, 0.5 * stripe, (1.0 - ratio) * stripe, 1.0))
    image.pixels = pixels
    texture = material.node_tree.nodes.new("ShaderNodeTexImage")
    texture.image = image
    material.node_tree.links.new(texture.outputs["Color"], principled.inputs["Base Color"])


def _write_texture_image(path: Path, *, reference: str | None = None) -> None:
    image = bpy.data.images.get("SampleBedTexture")
    if image is None:
        raise RuntimeError("procedural texture is missing")
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    _write_mtl_texture_reference(path, reference=reference or path.name)


def _write_mtl_texture_reference(texture_path: Path, *, reference: str) -> None:
    """Attach the saved texture to the exported MTL under the frame material.

    Blender's OBJ exporter drops node-tree texture links even with UVs, so the
    deterministic map_Kd line is appended directly; the ingestion whitelist
    accepts plain ``map_Kd <file>`` references.
    """

    mtl_path = next(
        path
        for path in (texture_path.parent / "source.mtl", texture_path.parent.parent / "source.mtl")
        if path.is_file()
    )
    lines = mtl_path.read_text(encoding="utf-8").splitlines()
    output: list[str] = []
    in_frame_material = False
    inserted = False
    for line in lines:
        if line.startswith("newmtl "):
            in_frame_material = line == "newmtl SampleMaterial00"
        output.append(line)
        if in_frame_material and not inserted and line.startswith("Kd "):
            output.append(f"map_Kd {reference}")
            inserted = True
    if not inserted:
        raise RuntimeError("frame material was not found in the exported MTL")
    mtl_path.write_text("\n".join(output) + "\n", encoding="utf-8")


def _apply_unit_scale(spec: SampleSpec) -> None:
    factor = {"m": 1.0, "cm": _CM_TO_M, "mm": _MM_TO_M}[spec.unit]
    if factor == 1.0:
        return
    # Scale mesh vertices and the object translation together so multi-part
    # assemblies keep their real-world layout in the source unit; scaling only
    # the mesh data would leave part locations at meter-scale numbers while
    # dimensions grew 100/1000x.
    scale = 1.0 / factor
    matrix = Matrix.Scale(scale, 4)
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH":
            obj.data.transform(matrix)
            obj.data.update()
            obj.location = obj.location * scale


def _parent_under_transformed_root(parts: list[bpy.types.Object]) -> None:
    """把部件挂到带旋转与缩放的根空节点下，同时保持各部件世界变换不变。

    转换器若在烘焙世界变换前删除空节点，部件会丢掉这层变换，bounds 随之偏离冻结值。
    """

    root = bpy.data.objects.new("SampleRoot", None)
    bpy.context.scene.collection.objects.link(root)
    root.rotation_euler = (0.0, 0.0, math.radians(90.0))
    root.scale = (0.5, 0.5, 0.5)
    bpy.context.view_layer.update()
    for obj in parts:
        world = obj.matrix_world.copy()
        obj.parent = root
        obj.matrix_parent_inverse = Matrix.Identity(4)
        obj.matrix_world = world
    bpy.context.view_layer.update()


def _export_fbx(path: Path, *, animated: bool = False) -> None:
    bpy.ops.object.select_all(action="SELECT")
    result = bpy.ops.export_scene.fbx(
        filepath=str(path),
        use_selection=True,
        bake_anim=animated,
        path_mode="STRIP",
    )
    if "FINISHED" not in result:
        raise RuntimeError(f"sample FBX export failed: {path.name}")


def _export_obj(path: Path) -> None:
    bpy.ops.object.select_all(action="SELECT")
    result = bpy.ops.wm.obj_export(
        filepath=str(path),
        export_selected_objects=True,
        export_animation=False,
        apply_modifiers=True,
        export_materials=True,
        export_triangulated_mesh=True,
        export_uv=True,
        export_normals=True,
        forward_axis="NEGATIVE_Z",
        up_axis="Y",
        path_mode="RELATIVE",
    )
    if "FINISHED" not in result:
        raise RuntimeError(f"sample OBJ export failed: {path.name}")


def _build_multi_model_zip_payload(spec: SampleSpec, workspace: Path) -> None:
    """Emit both an OBJ and an FBX payload so the runner can zip two models."""

    sample_directory = workspace / spec.name
    sample_directory.mkdir(mode=0o700)
    _reset_scene()
    _assign_materials(_build_table())
    _export_obj(sample_directory / "source.obj")
    _reset_scene()
    _assign_materials(_build_chair())
    _export_fbx(sample_directory / "extra.fbx")


_BUILDERS = {
    "sofa": _build_sofa,
    "chair": _build_chair,
    "animated_chair": _build_animated_chair,
    "table": _build_table,
    "bed": _build_bed,
    "wardrobe": _build_wardrobe,
    "lighting": _build_lighting,
    "coffee_table": _build_coffee_table,
}


if __name__ == "__main__":
    main()
