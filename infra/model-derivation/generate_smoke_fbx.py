"""Generate a license-free binary FBX used only while building the worker image."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import bpy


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


if __name__ == "__main__":
    main()
