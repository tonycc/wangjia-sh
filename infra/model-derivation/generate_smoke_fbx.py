"""Generate license-free FBX/OBJ sources used only while building the worker image."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import bpy
from mathutils import Matrix


def main() -> None:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--workspace", required=True)
    separator = sys.argv.index("--")
    arguments = parser.parse_args(sys.argv[separator + 1 :])
    workspace = Path(arguments.workspace).resolve()
    workspace.mkdir(mode=0o700, parents=True, exist_ok=True)

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.mesh.primitive_cube_add(location=(0.0, 0.0, 0.5), scale=(0.5, 0.4, 0.5))
    cube = bpy.context.active_object
    cube.name = "ImageBuildSmokeCube"
    material = bpy.data.materials.new("ImageBuildSmokeMaterial")
    material.diffuse_color = (0.16, 0.42, 0.72, 1.0)
    material.use_nodes = True
    principled = material.node_tree.nodes.get("Principled BSDF")
    principled.inputs["Base Color"].default_value = (0.16, 0.42, 0.72, 1.0)
    principled.inputs["Roughness"].default_value = 0.55
    cube.data.materials.append(material)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    cube.select_set(True)
    result = bpy.ops.export_scene.fbx(
        filepath=str(workspace / "source.fbx"),
        use_selection=True,
        bake_anim=False,
        path_mode="STRIP",
    )
    if "FINISHED" not in result:
        raise RuntimeError("smoke FBX export failed")

    # OBJ has no unit metadata; emit this fixture in millimeters to exercise
    # deterministic m/cm/mm normalization back to the same one-meter bounds.
    cube.data.transform(Matrix.Scale(1000.0, 4))
    cube.data.update()
    bpy.context.view_layer.objects.active = cube
    cube.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.subdivide(number_cuts=1)
    bpy.ops.object.mode_set(mode="OBJECT")

    texture_width = 5000
    texture_height = 2
    image = bpy.data.images.new(
        "ImageBuildSmokeTexture",
        width=texture_width,
        height=texture_height,
        alpha=True,
    )
    pixels: list[float] = []
    for y in range(texture_height):
        for x in range(texture_width):
            ratio = x / (texture_width - 1)
            pixels.extend((ratio, y / texture_height, 1.0 - ratio, 1.0))
    image.pixels = pixels
    image.filepath_raw = str(workspace / "source-texture.png")
    image.file_format = "PNG"
    image.save()
    texture = material.node_tree.nodes.new("ShaderNodeTexImage")
    texture.image = image
    material.node_tree.links.new(texture.outputs["Color"], principled.inputs["Base Color"])
    materials = [material]
    for index in range(1, 12):
        extra = bpy.data.materials.new(f"ImageBuildSmokeMaterial{index:02d}")
        extra.diffuse_color = (
            ((index * 3) % 11) / 10,
            ((index * 5) % 11) / 10,
            ((index * 7) % 11) / 10,
            1.0,
        )
        extra.use_nodes = True
        extra_principled = extra.node_tree.nodes.get("Principled BSDF")
        extra_principled.inputs["Base Color"].default_value = extra.diffuse_color
        extra_principled.inputs["Roughness"].default_value = 0.55
        extra_texture = extra.node_tree.nodes.new("ShaderNodeTexImage")
        extra_texture.image = image
        extra.node_tree.links.new(
            extra_texture.outputs["Color"],
            extra_principled.inputs["Base Color"],
        )
        cube.data.materials.append(extra)
        materials.append(extra)
    for index, polygon in enumerate(cube.data.polygons):
        polygon.material_index = index % len(materials)
    result = bpy.ops.wm.obj_export(
        filepath=str(workspace / "source.obj"),
        export_selected_objects=True,
        export_animation=False,
        apply_modifiers=True,
        export_materials=True,
        export_triangulated_mesh=True,
        forward_axis="NEGATIVE_Z",
        up_axis="Y",
        path_mode="RELATIVE",
    )
    if "FINISHED" not in result:
        raise RuntimeError("smoke OBJ export failed")


if __name__ == "__main__":
    main()
