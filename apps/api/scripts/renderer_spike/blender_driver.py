"""Blender-side driver for RENDER-001 (executed by Blender 4.5 LTS --python).

Host adapter writes job.json; this script must stay stdlib+bpy only.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import socket
import struct
import sys
import time
from pathlib import Path


def _parse_args(argv: list[str]) -> argparse.Namespace:
    # Blender leaves its own args before "--"
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    parser = argparse.ArgumentParser(description="RENDER-001 Blender EEVEE driver")
    parser.add_argument("--job", required=True, type=Path)
    return parser.parse_args(argv)


def _is_loopback_address(address) -> bool:
    host = None
    if isinstance(address, tuple) and address:
        host = str(address[0])
    elif isinstance(address, str):
        host = address.split("%", 1)[0]
    return host in {"127.0.0.1", "::1", "localhost"}


def _install_offline_guard() -> None:
    if os.environ.get("RENDER_SPIKE_OFFLINE") != "1":
        raise RuntimeError("RENDER_SPIKE_OFFLINE=1 is required for Blender spike driver")
    original_connect = socket.socket.connect
    original_getaddrinfo = socket.getaddrinfo

    def blocked_connect(self, address):
        if _is_loopback_address(address):
            return original_connect(self, address)
        raise RuntimeError(f"offline mode forbids network connect to {address!r}")

    def blocked_getaddrinfo(*args, **kwargs):
        host = str(args[0]) if args else ""
        if host in {"127.0.0.1", "::1", "localhost"}:
            return original_getaddrinfo(*args, **kwargs)
        raise RuntimeError(f"offline mode forbids DNS/getaddrinfo args={args!r}")

    socket.socket.connect = blocked_connect
    socket.getaddrinfo = blocked_getaddrinfo


def _clear_scene() -> None:
    import bpy

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for block in (
        bpy.data.meshes,
        bpy.data.materials,
        bpy.data.cameras,
        bpy.data.lights,
        bpy.data.images,
    ):
        for item in list(block):
            block.remove(item)


def _set_eevee(
    scene, width: int, height: int, exposure: float, tone_mapping: str = "aces"
) -> None:
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.filepath = ""
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.film_transparent = False
    # Package contracts use "aces"; EEVEE 4.5 maps that to AgX for deliverable look.
    transform = "AgX" if str(tone_mapping).lower() in {"aces", "agx"} else "Filmic"
    try:
        scene.view_settings.view_transform = transform
    except TypeError:
        scene.view_settings.view_transform = "Filmic"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = float(exposure)
    scene.view_settings.gamma = 1.0

    eevee = scene.eevee
    # Freeze deterministic-ish EEVEE knobs for spike comparisons.
    if hasattr(eevee, "taa_render_samples"):
        eevee.taa_render_samples = 96
    if hasattr(eevee, "use_shadows"):
        eevee.use_shadows = False
    if hasattr(eevee, "shadow_ray_count"):
        eevee.shadow_ray_count = 4
    if hasattr(eevee, "shadow_step_count"):
        eevee.shadow_step_count = 8
    if hasattr(eevee, "use_gtao"):
        eevee.use_gtao = False
    if hasattr(eevee, "gtao_distance"):
        eevee.gtao_distance = 0.55
    if hasattr(eevee, "gtao_quality"):
        eevee.gtao_quality = 0.6
    if hasattr(eevee, "use_fast_gi"):
        # Fast GI/AO creates large triangular screen-space artifacts on wall boxes
        # in this spike scene. Keep it off for structure readability.
        eevee.use_fast_gi = False
    if hasattr(eevee, "fast_gi_method"):
        try:
            eevee.fast_gi_method = "AMBIENT_OCCLUSION_ONLY"
        except TypeError:
            pass
    if hasattr(eevee, "fast_gi_quality"):
        eevee.fast_gi_quality = 0.5
    if hasattr(eevee, "fast_gi_ray_count"):
        eevee.fast_gi_ray_count = 4
    if hasattr(eevee, "fast_gi_step_count"):
        eevee.fast_gi_step_count = 12
    if hasattr(eevee, "fast_gi_distance"):
        eevee.fast_gi_distance = 1.2
    if hasattr(eevee, "use_raytracing"):
        # Keep off for spike determinism / macOS headless stability.
        eevee.use_raytracing = False


def _import_glb(path: Path) -> list:
    import bpy

    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    imported = [obj for obj in bpy.data.objects if obj not in before]
    # Blender's glTF importer converts asset Y-up → Blender Z-up. Spike packages,
    # cameras, and Three.js all stay Y-up (X east, Y up, Z north). Parent imported
    # roots under a -90° X correction so world space matches the package contract.
    correction = bpy.data.objects.new("spike_yup_correction", None)
    bpy.context.scene.collection.objects.link(correction)
    correction.rotation_euler = (-math.pi / 2.0, 0.0, 0.0)
    for obj in imported:
        if obj.parent is None and obj != correction:
            obj.parent = correction
    bpy.context.view_layer.update()
    return imported


def _horizontal_fov_to_sensor_fit(
    horizontal_fov_deg: float, width: int, height: int
) -> tuple[float, str]:
    """Return (camera.angle radians, sensor_fit) for Blender camera."""
    # Blender camera.angle is FOV along the larger sensor axis when AUTO;
    # FORCE horizontal via sensor_fit='HORIZONTAL'.
    return math.radians(horizontal_fov_deg), "HORIZONTAL"


def _setup_camera(package_camera: dict) -> None:
    import bpy
    from mathutils import Matrix, Vector

    cam_data = bpy.data.cameras.new("spike_camera")
    cam_obj = bpy.data.objects.new("spike_camera", cam_data)
    bpy.context.scene.collection.objects.link(cam_obj)

    eye = Vector(
        (
            float(package_camera["eye"]["x"]),
            float(package_camera["eye"]["y"]),
            float(package_camera["eye"]["z"]),
        )
    )
    target = Vector(
        (
            float(package_camera["target"]["x"]),
            float(package_camera["target"]["y"]),
            float(package_camera["target"]["z"]),
        )
    )
    up = Vector(
        (
            float(package_camera["up"]["x"]),
            float(package_camera["up"]["y"]),
            float(package_camera["up"]["z"]),
        )
    ).normalized()

    # Match app.domains.rendering.perspective / glTF: camera looks along -Z.
    forward = (target - eye).normalized()
    z_axis = -forward
    x_axis = up.cross(z_axis)
    if x_axis.length < 1e-8:
        x_axis = Vector((1.0, 0.0, 0.0))
    x_axis.normalize()
    y_axis = z_axis.cross(x_axis).normalized()
    mat = Matrix(
        (
            (x_axis.x, y_axis.x, z_axis.x, eye.x),
            (x_axis.y, y_axis.y, z_axis.y, eye.y),
            (x_axis.z, y_axis.z, z_axis.z, eye.z),
            (0.0, 0.0, 0.0, 1.0),
        )
    )
    cam_obj.matrix_world = mat

    angle, sensor_fit = _horizontal_fov_to_sensor_fit(
        float(package_camera["horizontal_fov_deg"]),
        int(package_camera["width_px"]),
        int(package_camera["height_px"]),
    )
    cam_data.sensor_fit = sensor_fit
    cam_data.angle = angle
    cam_data.clip_start = float(package_camera["near_m"])
    cam_data.clip_end = float(package_camera["far_m"])
    bpy.context.scene.camera = cam_obj


def _mesh_world_bounds():
    import bpy
    from mathutils import Vector

    mins = Vector((1e9, 1e9, 1e9))
    maxs = Vector((-1e9, -1e9, -1e9))
    found = False
    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj.hide_render:
            continue
        for corner in obj.bound_box:
            world = obj.matrix_world @ Vector(corner)
            mins.x = min(mins.x, world.x)
            mins.y = min(mins.y, world.y)
            mins.z = min(mins.z, world.z)
            maxs.x = max(maxs.x, world.x)
            maxs.y = max(maxs.y, world.y)
            maxs.z = max(maxs.z, world.z)
            found = True
    if not found:
        return Vector((0.0, 0.0, 0.0)), Vector((4.0, 2.8, 4.0))
    return mins, maxs


def _setup_lights(lighting: dict) -> None:
    import bpy

    # Neutral world fill
    world = bpy.data.worlds.new("spike_world")
    bpy.context.scene.world = world
    world.use_nodes = True
    nodes = world.node_tree.nodes
    links = world.node_tree.links
    nodes.clear()
    bg = nodes.new(type="ShaderNodeBackground")
    out = nodes.new(type="ShaderNodeOutputWorld")
    intensity = float((lighting.get("environment") or {}).get("intensity") or 1.0)
    # Soft indoor ambient: enough to read room boundaries without flattening AO.
    bg.inputs["Color"].default_value = (0.50, 0.52, 0.54, 1.0)
    bg.inputs["Strength"].default_value = 0.36 * intensity
    links.new(bg.outputs["Background"], out.inputs["Surface"])

    lights = lighting.get("lights") or []
    key = lights[0] if lights else {}
    key_intensity = float(key.get("intensity") or 1.0)
    # Exposure is applied via view_settings only (avoid double multiply on energy).
    light_data = bpy.data.lights.new(name="spike_key", type="POINT")
    # Point emitters avoid the hard projected edge that an area light produces
    # when it sits only centimeters below the spike-only ceiling.
    light_data.energy = 180.0 * key_intensity
    if hasattr(light_data, "use_shadow"):
        light_data.use_shadow = False
    if hasattr(light_data, "shadow_soft_size"):
        light_data.shadow_soft_size = 0.65
    if hasattr(light_data, "shadow_filter_radius"):
        light_data.shadow_filter_radius = 1.5
    light_obj = bpy.data.objects.new("spike_key", light_data)
    bpy.context.scene.collection.objects.link(light_obj)

    mins, maxs = _mesh_world_bounds()
    cx = 0.5 * (mins.x + maxs.x)
    cz = 0.5 * (mins.z + maxs.z)
    # Blender Z-up after Y-up correction: ceiling is high Y.
    cy = maxs.y - 0.08
    if str(key.get("placement") or "ceiling_center") == "ceiling_center":
        light_obj.location = (cx, cy, cz)
    else:
        light_obj.location = (cx, cy, cz)
    light_obj.rotation_euler = (0.0, 0.0, 0.0)

    # Soft fill opposite the key — no shadow, used only to keep wall/ceiling seams readable.
    fill_data = bpy.data.lights.new(name="spike_fill", type="POINT")
    fill_data.energy = 90.0 * key_intensity
    if hasattr(fill_data, "use_shadow"):
        fill_data.use_shadow = False
    if hasattr(fill_data, "shadow_soft_size"):
        fill_data.shadow_soft_size = 0.25
    fill_obj = bpy.data.objects.new("spike_fill", fill_data)
    bpy.context.scene.collection.objects.link(fill_obj)
    fill_obj.location = (
        cx + 0.35 * (maxs.x - mins.x),
        mins.y + 0.85 * (maxs.y - mins.y),
        cz - 0.25 * (maxs.z - mins.z),
    )
    fill_obj.rotation_euler = (0.0, 0.0, 0.0)


def _make_emission_material(name: str, rgb: tuple[float, float, float]):
    import bpy

    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    emission = nodes.new(type="ShaderNodeEmission")
    emission.inputs["Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
    emission.inputs["Strength"].default_value = 1.0
    out = nodes.new(type="ShaderNodeOutputMaterial")
    links.new(emission.outputs["Emission"], out.inputs["Surface"])
    return mat


def _make_diffuse_material(name: str, rgb: tuple[float, float, float]):
    import bpy

    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    bsdf = nodes.new(type="ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = 0.55
    out = nodes.new(type="ShaderNodeOutputMaterial")
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _tex_scale_from_tile(obj, tile_mm) -> tuple[float, float]:
    """Map physical tile size to UV scale using object world footprint."""
    from mathutils import Vector

    if not tile_mm or len(tile_mm) < 2:
        return 1.0, 1.0
    tile_u = max(float(tile_mm[0]), 1.0) / 1000.0
    tile_v = max(float(tile_mm[1]), 1.0) / 1000.0
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    xs = [c.x for c in corners]
    ys = [c.y for c in corners]
    zs = [c.z for c in corners]
    size_x = max(max(xs) - min(xs), 1e-3)
    size_y = max(max(ys) - min(ys), 1e-3)
    size_z = max(max(zs) - min(zs), 1e-3)
    # Walls are thin in one axis; pick the two dominant extents.
    extents = sorted((size_x, size_y, size_z), reverse=True)
    return max(extents[0] / tile_u, 0.25), max(extents[1] / tile_v, 0.25)


def _apply_pbr_texture_material(
    name: str,
    maps: dict | None,
    rgb_fallback,
    *,
    obj=None,
    roughness_default: float = 0.5,
    normal_strength: float = 1.0,
    force_non_metal: bool = False,
    roughness_floor: float | None = None,
):
    import bpy

    maps = maps or {}
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    bsdf = nodes.new(type="ShaderNodeBsdfPrincipled")
    out = nodes.new(type="ShaderNodeOutputMaterial")
    tex_coord = nodes.new(type="ShaderNodeTexCoord")
    mapping = nodes.new(type="ShaderNodeMapping")
    links.new(tex_coord.outputs["UV"], mapping.inputs["Vector"])
    su, sv = _tex_scale_from_tile(obj, maps.get("tile_mm")) if obj is not None else (1.0, 1.0)
    mapping.inputs["Scale"].default_value = (su, sv, 1.0)

    basecolor_path = Path(maps["basecolor"]) if maps.get("basecolor") else None
    if basecolor_path is not None and basecolor_path.is_file():
        tex = nodes.new(type="ShaderNodeTexImage")
        img = bpy.data.images.load(str(basecolor_path))
        img.colorspace_settings.name = "sRGB"
        tex.image = img
        tex.extension = "REPEAT"
        links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
        links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = (
            rgb_fallback[0],
            rgb_fallback[1],
            rgb_fallback[2],
            1.0,
        )

    normal_path = Path(maps["normal"]) if maps.get("normal") else None
    if normal_path is not None and normal_path.is_file() and "Normal" in bsdf.inputs:
        ntex = nodes.new(type="ShaderNodeTexImage")
        nimg = bpy.data.images.load(str(normal_path))
        nimg.colorspace_settings.name = "Non-Color"
        ntex.image = nimg
        ntex.extension = "REPEAT"
        links.new(mapping.outputs["Vector"], ntex.inputs["Vector"])
        nmap = nodes.new(type="ShaderNodeNormalMap")
        if "Strength" in nmap.inputs:
            nmap.inputs["Strength"].default_value = float(normal_strength)
        links.new(ntex.outputs["Color"], nmap.inputs["Color"])
        links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

    rough_path = Path(maps["roughness"]) if maps.get("roughness") else None
    metal_path = Path(maps["metallic"]) if maps.get("metallic") else None
    # Packed ORM (R=AO unused here, G=rough, B=metal) when same file.
    if rough_path is not None and rough_path.is_file() and "Roughness" in bsdf.inputs:
        rtex = nodes.new(type="ShaderNodeTexImage")
        rimg = bpy.data.images.load(str(rough_path))
        rimg.colorspace_settings.name = "Non-Color"
        rtex.image = rimg
        rtex.extension = "REPEAT"
        links.new(mapping.outputs["Vector"], rtex.inputs["Vector"])
        sep = nodes.new(type="ShaderNodeSeparateColor")
        links.new(rtex.outputs["Color"], sep.inputs["Color"])
        rough_out = sep.outputs["Green"]
        if roughness_floor is not None:
            # Lift plaster ORM roughness so walls don't look wet/metal under keys.
            math_max = nodes.new(type="ShaderNodeMath")
            math_max.operation = "MAXIMUM"
            math_max.inputs[1].default_value = float(roughness_floor)
            links.new(rough_out, math_max.inputs[0])
            rough_out = math_max.outputs["Value"]
        links.new(rough_out, bsdf.inputs["Roughness"])
        if (
            not force_non_metal
            and metal_path is not None
            and metal_path == rough_path
            and "Metallic" in bsdf.inputs
        ):
            links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])
    elif "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = roughness_default

    if (
        not force_non_metal
        and metal_path is not None
        and metal_path.is_file()
        and rough_path != metal_path
        and "Metallic" in bsdf.inputs
    ):
        mtex = nodes.new(type="ShaderNodeTexImage")
        mimg = bpy.data.images.load(str(metal_path))
        mimg.colorspace_settings.name = "Non-Color"
        mtex.image = mimg
        links.new(mapping.outputs["Vector"], mtex.inputs["Vector"])
        links.new(mtex.outputs["Color"], bsdf.inputs["Metallic"])
    elif "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = 0.0

    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _make_glass_material(name: str = "opening_glass"):
    import bpy

    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    if hasattr(mat, "blend_method"):
        mat.blend_method = "OPAQUE"
    if hasattr(mat, "shadow_method"):
        mat.shadow_method = "OPAQUE"
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    bsdf = nodes.new(type="ShaderNodeBsdfPrincipled")
    out = nodes.new(type="ShaderNodeOutputMaterial")
    bsdf.inputs["Base Color"].default_value = (0.50, 0.58, 0.62, 1.0)
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = 0.72
    if "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = 0.0
    elif "Transmission" in bsdf.inputs:
        bsdf.inputs["Transmission"].default_value = 0.0
    if "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = 1.0
    if "IOR" in bsdf.inputs:
        bsdf.inputs["IOR"].default_value = 1.45
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _force_material_opaque(mat) -> None:
    if mat is None:
        return
    if hasattr(mat, "blend_method"):
        mat.blend_method = "OPAQUE"
    if hasattr(mat, "shadow_method"):
        mat.shadow_method = "OPAQUE"
    if not getattr(mat, "use_nodes", False) or mat.node_tree is None:
        mat.diffuse_color = (
            mat.diffuse_color[0],
            mat.diffuse_color[1],
            mat.diffuse_color[2],
            1.0,
        )
        return
    for node in mat.node_tree.nodes:
        if node.type != "BSDF_PRINCIPLED":
            continue
        if "Alpha" in node.inputs:
            node.inputs["Alpha"].default_value = 1.0
        for name in ("Transmission Weight", "Transmission"):
            if name in node.inputs:
                node.inputs[name].default_value = 0.0


def _ensure_mesh_uvs(obj) -> None:
    import bpy

    if obj.type != "MESH" or obj.data is None:
        return
    if obj.data.uv_layers and len(obj.data.uv_layers) > 0:
        return
    was_hidden = bool(obj.hide_get())
    was_hide_viewport = bool(obj.hide_viewport)
    was_hide_render = bool(obj.hide_render)
    obj.hide_set(False)
    obj.hide_viewport = False
    obj.hide_render = False
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.cube_project(cube_size=1.0, correct_aspect=True)
    finally:
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError:
            pass
        obj.hide_set(was_hidden)
        obj.hide_viewport = was_hide_viewport
        obj.hide_render = was_hide_render
    bpy.ops.object.select_all(action="DESELECT")


def _pack_id_rgb(code: int) -> tuple[float, float, float]:
    if code < 0 or code > 0xFFFFFF:
        raise ValueError(f"id code out of 24-bit range: {code}")
    r = ((code >> 16) & 255) / 255.0
    g = ((code >> 8) & 255) / 255.0
    b = (code & 255) / 255.0
    return r, g, b


def _unpack_id_rgb(r: float, g: float, b: float) -> int:
    return (
        (int(round(r * 255.0)) << 16)
        | (int(round(g * 255.0)) << 8)
        | int(round(b * 255.0))
    )


def _furniture_fallback_rgb(code: str | None) -> tuple[float, float, float]:
    text = (code or "").lower()
    if "bed" in text and "side" not in text and "table" not in text:
        return (0.42, 0.38, 0.34)
    if "sofa" in text or "couch" in text:
        return (0.35, 0.38, 0.42)
    if "table" in text or "nightstand" in text or "bedside" in text:
        return (0.48, 0.36, 0.26)
    if "closet" in text or "cabinet" in text or "wardrobe" in text:
        return (0.40, 0.33, 0.28)
    if "toilet" in text:
        return (0.86, 0.86, 0.84)
    return (0.45, 0.40, 0.36)


def _assign_materials_for_pbr(objects, job: dict) -> None:
    colors = {
        "floor": (0.55, 0.42, 0.28),
        "wall_solid": (0.82, 0.80, 0.76),
        "ceiling": (0.78, 0.78, 0.76),
        "opening_proxy": (0.55, 0.72, 0.85),
        "furniture_proxy": (0.45, 0.40, 0.36),
        "furniture_lod": (0.45, 0.40, 0.36),
        "structure_proxy": (0.60, 0.60, 0.60),
        "default": (0.5, 0.5, 0.5),
    }
    pbr_maps = job.get("pbr_maps_by_kind") or {}
    # Legacy: only basecolor paths.
    if not pbr_maps:
        pbr_maps = {
            k: {"basecolor": v} for k, v in (job.get("pbr_basecolor_by_kind") or {}).items()
        }
    glass = _make_glass_material()
    for obj in objects:
        if obj.type != "MESH":
            continue
        kind = str(obj.get("spike_kind") or "default")
        _ensure_mesh_uvs(obj)
        if kind == "opening_proxy":
            mat = glass
        elif kind in {"furniture_proxy", "furniture_lod"}:
            # Prefer materials shipped with the LOD GLB when present.
            if kind == "furniture_lod" and obj.data.materials and obj.data.materials[0]:
                for existing in obj.data.materials:
                    _force_material_opaque(existing)
                continue
            rgb = _furniture_fallback_rgb(obj.get("spike_design_asset_code"))
            mat = _apply_pbr_texture_material(
                f"pbr_{obj.name}",
                {},
                rgb,
                obj=obj,
                roughness_default=0.45,
            )
        elif kind == "ceiling":
            mat = _make_emission_material(f"pbr_{kind}_{obj.name}", (0.46, 0.47, 0.48))
        elif kind == "wall_solid":
            mat = _apply_pbr_texture_material(
                f"pbr_{kind}_{obj.name}",
                {},
                colors[kind],
                obj=obj,
                roughness_default=0.88,
                normal_strength=0.0,
                force_non_metal=True,
            )
        else:
            maps = pbr_maps.get(kind) or {}
            mat = _apply_pbr_texture_material(
                f"pbr_{kind}_{obj.name}",
                maps,
                colors.get(kind, colors["default"]),
                obj=obj,
                roughness_default=0.5,
                normal_strength=0.85,
            )
        if obj.data.materials:
            obj.data.materials[0] = mat
        else:
            obj.data.materials.append(mat)


def _add_synthetic_ceiling_from_floor(job: dict) -> dict:
    """Create a Blender-only ceiling plane from the imported floor footprint.

    The spike preview GLB currently has floor/walls/openings but no ceiling mesh.
    For structure-look evaluation we derive a deterministic ceiling from the floor
    triangles and the wall-top height carried by the adapter job.
    """

    import bpy

    payload = job.get("synthetic_ceiling") or {}
    semantic_id = str(payload.get("semantic_id") or "")
    instance_id = str(payload.get("instance_id") or "")
    if not semantic_id or not instance_id:
        return {"created": False, "reason": "missing_payload"}
    height_m = float(payload.get("height_m") or 2.8)
    height_m = max(2.2, min(height_m, 4.5))

    floor_meshes = [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH" and str(obj.get("spike_kind") or "") == "floor"
    ]
    if not floor_meshes:
        return {"created": False, "reason": "no_floor_mesh"}

    floor_triangles = _floor_triangles_xz()
    if not floor_triangles:
        return {"created": False, "reason": "empty_floor_mesh"}

    # Duplicate vertices per triangle and reverse the floor winding. This keeps
    # concave/L-shaped footprints exact and points ceiling normals into the room.
    vertices: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int]] = []
    for a, b, c in floor_triangles:
        base = len(vertices)
        vertices.extend(
            [
                (a[0], height_m, a[1]),
                (b[0], height_m, b[1]),
                (c[0], height_m, c[1]),
            ]
        )
        faces.append((base, base + 2, base + 1))

    mesh = bpy.data.meshes.new("spike_synthetic_ceiling_mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(instance_id, mesh)
    bpy.context.scene.collection.objects.link(obj)

    instance_map = job.get("instance_id_to_code") or {}
    semantic_map = job.get("semantic_id_to_code") or {}
    obj["spike_instance_id"] = instance_id
    obj["spike_semantic_id"] = semantic_id
    obj["spike_kind"] = "ceiling"
    obj["spike_instance_code"] = int(instance_map.get(instance_id, 0))
    obj["spike_semantic_code"] = int(semantic_map.get(semantic_id, 0))
    return {
        "created": True,
        "semantic_id": semantic_id,
        "instance_id": instance_id,
        "height_m": height_m,
        "footprint_strategy": "mirror_floor_triangles",
        "triangle_count": len(faces),
        "vertex_count": len(vertices),
        "face_count": len(faces),
    }


def _floor_triangles_xz() -> list[
    tuple[tuple[float, float], tuple[float, float], tuple[float, float]]
]:
    import bpy

    triangles: list[
        tuple[tuple[float, float], tuple[float, float], tuple[float, float]]
    ] = []
    for floor in bpy.data.objects:
        if floor.type != "MESH" or str(floor.get("spike_kind") or "") != "floor":
            continue
        mesh = floor.data
        for poly in mesh.polygons:
            indices = list(poly.vertices)
            if len(indices) < 3:
                continue
            first = floor.matrix_world @ mesh.vertices[indices[0]].co
            for i in range(1, len(indices) - 1):
                second = floor.matrix_world @ mesh.vertices[indices[i]].co
                third = floor.matrix_world @ mesh.vertices[indices[i + 1]].co
                triangles.append(
                    (
                        (float(first.x), float(first.z)),
                        (float(second.x), float(second.z)),
                        (float(third.x), float(third.z)),
                    )
                )
    return triangles


def _point_in_triangle_xz(
    point: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    *,
    eps: float = 1e-4,
) -> bool:
    px, pz = point
    ax, az = a
    bx, bz = b
    cx, cz = c
    v0x, v0z = cx - ax, cz - az
    v1x, v1z = bx - ax, bz - az
    v2x, v2z = px - ax, pz - az
    dot00 = v0x * v0x + v0z * v0z
    dot01 = v0x * v1x + v0z * v1z
    dot02 = v0x * v2x + v0z * v2z
    dot11 = v1x * v1x + v1z * v1z
    dot12 = v1x * v2x + v1z * v2z
    denom = dot00 * dot11 - dot01 * dot01
    if abs(denom) < 1e-12:
        return False
    inv = 1.0 / denom
    u = (dot11 * dot02 - dot01 * dot12) * inv
    v = (dot00 * dot12 - dot01 * dot02) * inv
    return u >= -eps and v >= -eps and (u + v) <= 1.0 + eps


def _point_inside_floor_xz(
    point: tuple[float, float],
    floor_triangles: list[
        tuple[tuple[float, float], tuple[float, float], tuple[float, float]]
    ],
) -> bool:
    return any(_point_in_triangle_xz(point, a, b, c) for a, b, c in floor_triangles)


def _replace_wall_boxes_with_interior_planes() -> dict:
    """Hide wall cuboid caps and replace them with interior vertical wall planes."""

    import bpy
    from mathutils import Vector

    floor_triangles = _floor_triangles_xz()
    if not floor_triangles:
        return {"created": 0, "hidden_boxes": 0, "reason": "no_floor_triangles"}

    floor_points = [pt for tri in floor_triangles for pt in tri]
    centroid = Vector(
        (
            sum(p[0] for p in floor_points) / len(floor_points),
            0.0,
            sum(p[1] for p in floor_points) / len(floor_points),
        )
    )
    wall_boxes = [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH" and str(obj.get("spike_kind") or "") == "wall_solid"
    ]
    created = 0
    hidden = 0
    details: list[dict] = []

    for wall in wall_boxes:
        mesh = wall.data
        candidates: list[tuple[bool, float, list[Vector]]] = []
        for poly in mesh.polygons:
            verts = [wall.matrix_world @ mesh.vertices[int(i)].co for i in poly.vertices]
            if len(verts) < 3:
                continue
            y_span = max(v.y for v in verts) - min(v.y for v in verts)
            if y_span < 0.5:
                continue
            xz_span = max(
                math.hypot(a.x - b.x, a.z - b.z)
                for a in verts
                for b in verts
            )
            # Keep long interior/exterior wall faces; drop thickness end-caps.
            if xz_span < 0.15:
                continue
            center = Vector(
                (
                    sum(v.x for v in verts) / len(verts),
                    sum(v.y for v in verts) / len(verts),
                    sum(v.z for v in verts) / len(verts),
                )
            )
            inside = _point_inside_floor_xz((float(center.x), float(center.z)), floor_triangles)
            candidates.append((inside, float(xz_span), verts))

        if not candidates:
            details.append({"wall": wall.name, "status": "no_candidate_face"})
            continue
        inside_candidates = [c for c in candidates if c[0]]
        _inside, _span, verts = max(
            inside_candidates or candidates,
            key=lambda item: item[1],
        )
        center = Vector(
            (
                sum(v.x for v in verts) / len(verts),
                sum(v.y for v in verts) / len(verts),
                sum(v.z for v in verts) / len(verts),
            )
        )
        normal = (verts[1] - verts[0]).cross(verts[2] - verts[0])
        to_room = Vector((centroid.x - center.x, 0.0, centroid.z - center.z))
        if normal.length > 1e-9 and to_room.length > 1e-9:
            if normal.normalized().dot(to_room.normalized()) < 0.0:
                verts = list(reversed(verts))

        plane_mesh = bpy.data.meshes.new(f"{wall.name}:interior_mesh")
        plane_mesh.from_pydata([(v.x, v.y, v.z) for v in verts], [], [tuple(range(len(verts)))])
        plane_mesh.update()
        plane = bpy.data.objects.new(f"{wall.name}:interior", plane_mesh)
        bpy.context.scene.collection.objects.link(plane)
        for key in (
            "spike_instance_id",
            "spike_semantic_id",
            "spike_kind",
            "spike_instance_code",
            "spike_semantic_code",
        ):
            if key in wall:
                plane[key] = wall[key]
        plane["spike_wall_source"] = wall.name
        wall.hide_render = True
        wall.hide_viewport = True
        hidden += 1
        created += 1
        details.append({"wall": wall.name, "status": "replaced"})

    return {"created": created, "hidden_boxes": hidden, "details": details}


def _world_bbox(obj):
    from mathutils import Vector

    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    mins = Vector(
        (
            min(c.x for c in corners),
            min(c.y for c in corners),
            min(c.z for c in corners),
        )
    )
    maxs = Vector(
        (
            max(c.x for c in corners),
            max(c.y for c in corners),
            max(c.z for c in corners),
        )
    )
    return mins, maxs


def _union_world_bbox(meshes):
    from mathutils import Vector

    mins, maxs = _world_bbox(meshes[0])
    for mesh in meshes[1:]:
        amin, amax = _world_bbox(mesh)
        mins = Vector((min(mins.x, amin.x), min(mins.y, amin.y), min(mins.z, amin.z)))
        maxs = Vector((max(maxs.x, amax.x), max(maxs.y, amax.y), max(maxs.z, amax.z)))
    return mins, maxs


def _aabb_overlap(
    lo1, hi1, lo2, hi2, *, gap: float = 0.0
) -> bool:
    return (
        max(float(lo1.x), float(lo2.x)) + gap < min(float(hi1.x), float(hi2.x)) - gap
        and max(float(lo1.y), float(lo2.y)) + gap < min(float(hi1.y), float(hi2.y)) - gap
        and max(float(lo1.z), float(lo2.z)) + gap < min(float(hi1.z), float(hi2.z)) - gap
    )


def _aabb_hits_obstacles(lo, hi, obstacles: list, *, gap: float = 0.02) -> bool:
    for olo, ohi in obstacles:
        if _aabb_overlap(lo, hi, olo, ohi, gap=gap):
            return True
    return False


def _vec_from_list(vtype, coords: list[float]):
    try:
        return vtype(coords)
    except TypeError:
        return vtype(coords[0], coords[1], coords[2])


def _clip_aabb_away_from(
    lo, hi, center, olo, ohi, ocenter, *, gap: float
) -> tuple:
    out_lo = [float(lo.x), float(lo.y), float(lo.z)]
    out_hi = [float(hi.x), float(hi.y), float(hi.z)]
    ctr = [float(center.x), float(center.y), float(center.z)]
    octr = [float(ocenter.x), float(ocenter.y), float(ocenter.z)]
    for axis in range(3):
        if out_hi[axis] <= olo[axis] or out_lo[axis] >= ohi[axis]:
            continue
        if ctr[axis] >= octr[axis]:
            out_lo[axis] = max(out_lo[axis], float(ohi[axis]) + gap)
        else:
            out_hi[axis] = min(out_hi[axis], float(olo[axis]) - gap)
    return _vec_from_list(type(lo), out_lo), _vec_from_list(type(hi), out_hi)


_XYZ = ("x", "y", "z")


def _clip_aabb_from_wall(lo, hi, center, wlo, whi, *, gap: float) -> tuple:
    """Keep furniture on the room side of thin wall solids overlapping the slot.

    A wall only carves an axis when it actually overlaps the *original* slot box
    on the other two axes (true 3D overlap). Without this guard a wall that merely
    shares one coordinate range — e.g. the south wall spanning the full room width
    in X while sitting ~1.5 m south of a sofa in Z — would collapse the slot's X
    extent to a sliver (the sofa shrank to 0.11 m and aspect-rejected / rendered
    tiny across v1–v8).

    Accepts mathutils Vectors (runtime) or plain indexable triples (tests).
    """

    def _c(v: object, i: int) -> float:
        return float(v[i]) if isinstance(v, (tuple, list)) else float(getattr(v, _XYZ[i]))

    out_lo = [_c(lo, 0), _c(lo, 1), _c(lo, 2)]
    out_hi = [_c(hi, 0), _c(hi, 1), _c(hi, 2)]
    ctr = [_c(center, 0), _c(center, 1), _c(center, 2)]
    orig_lo = list(out_lo)
    orig_hi = list(out_hi)
    wlo_c = [_c(wlo, 0), _c(wlo, 1), _c(wlo, 2)]
    whi_c = [_c(whi, 0), _c(whi, 1), _c(whi, 2)]
    wsize = [whi_c[i] - wlo_c[i] for i in range(3)]
    for axis in range(3):
        if out_hi[axis] <= wlo_c[axis] or out_lo[axis] >= whi_c[axis]:
            continue
        if wsize[axis] > 0.25:
            continue
        # Require genuine overlap on the two perpendicular axes (vs the original
        # slot box); otherwise this wall is beside the slot, not through it.
        if any(
            orig_hi[a] <= wlo_c[a] or orig_lo[a] >= whi_c[a]
            for a in range(3)
            if a != axis
        ):
            continue
        mid = (wlo_c[axis] + whi_c[axis]) * 0.5
        if ctr[axis] >= mid:
            out_lo[axis] = max(out_lo[axis], whi_c[axis] + gap)
        else:
            out_hi[axis] = min(out_hi[axis], wlo_c[axis] - gap)
    if isinstance(lo, (tuple, list)):
        return (type(lo)(out_lo), type(hi)(out_hi))
    return _vec_from_list(type(lo), out_lo), _vec_from_list(type(hi), out_hi)


def _furniture_fit_box(
    proxy,
    inst_id: str,
    walls: list,
    other_proxies: list,
    *,
    gap: float = 0.04,
    slot_box: tuple | None = None,
) -> tuple:
    """Proxy slots may overlap walls / neighbours; return room-side clearance AABB.

    ``slot_box`` (when given) is the authoritative footprint (e.g. from the asset's
    declared size); the proxy's own bbox is only used to derive the centre when no
    slot box is supplied. This avoids the compiler's mis-sized proxy bbox corrupting
    the clearance (and the min-extent reset below).
    """
    from mathutils import Vector

    pmin, pmax = _world_bbox(proxy)
    if slot_box is not None:
        lo, hi = Vector(slot_box[0]), Vector(slot_box[1])
        center = (lo + hi) * 0.5
    else:
        center = (pmin + pmax) * 0.5
        lo, hi = Vector(pmin), Vector(pmax)
    base_lo, base_hi = Vector(lo), Vector(hi)
    for wall in walls:
        wlo, whi = _world_bbox(wall)
        lo, hi = _clip_aabb_from_wall(lo, hi, center, wlo, whi, gap=gap)
    for other in other_proxies:
        if other.get("spike_instance_id") == inst_id:
            continue
        olo, ohi = _world_bbox(other)
        if _aabb_overlap(lo, hi, olo, ohi):
            ocenter = (olo + ohi) * 0.5
            lo, hi = _clip_aabb_away_from(lo, hi, center, olo, ohi, ocenter, gap=gap)
    min_extent = 0.08
    if (
        hi.x - lo.x < min_extent
        or hi.y - lo.y < min_extent
        or hi.z - lo.z < min_extent
    ):
        lo, hi = base_lo, base_hi
    return lo, hi


def _shrink_lod_clear_obstacles(
    meshes,
    obstacles: list,
    apply_world,
    aabb_fn,
    *,
    gap: float = 0.02,
    steps: int = 14,
    shrink: float = 0.965,
) -> bool:
    """Uniform shrink until LOD AABB clears walls and other furniture slots."""
    from mathutils import Matrix

    for _ in range(steps):
        lo, hi = aabb_fn()
        if not _aabb_hits_obstacles(lo, hi, obstacles, gap=gap):
            return True
        center = (lo + hi) * 0.5
        apply_world(
            Matrix.Translation(center)
            @ Matrix.Diagonal((shrink, shrink, shrink, 1.0))
            @ Matrix.Translation(-center)
        )
    lo, hi = aabb_fn()
    return not _aabb_hits_obstacles(lo, hi, obstacles, gap=gap)


def _set_furniture_pass(mode: str) -> None:
    """Keep PBR and G-buffer on the same furniture geometry."""
    import bpy

    del mode
    for obj in bpy.data.objects:
        if obj.type != "MESH":
            continue
        kind = obj.get("spike_kind")
        if kind == "furniture_proxy":
            hide_proxy = bool(obj.get("spike_has_lod"))
            obj.hide_render = hide_proxy
            obj.hide_viewport = hide_proxy
        elif kind == "furniture_lod":
            obj.hide_render = False
            obj.hide_viewport = False
    bpy.context.view_layer.update()


def declared_footprint_box(
    center,
    yaw_deg: float,
    width_mm: float,
    depth_mm: float,
    height_mm: float,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Axis-aligned world footprint from the asset's declared real size + yaw.

    The compiled furniture proxy's bounding box is unreliable (the compiler can
    mis-assign the dimension slots — the sofa's 2.2 m length lands in the vertical
    slot and its horizontal footprint collapses), which corrupts both the basis
    standing-pick and the proxy fit. The declared size + the instance yaw are the
    authoritative footprint, so we rebuild the slot box from them and use the proxy
    only for its centre position. width/depth are the furniture's local horizontal
    axes; yaw rotates them into world X/Z (height stays vertical). Returns plain
    ((lox,loy,loz),(hix,hiy,hiz)) so it stays importable without mathutils/Blender.
    """
    w = max(float(width_mm or 0.0) / 1000.0, 1e-4)
    d = max(float(depth_mm or 0.0) / 1000.0, 1e-4)
    h = max(float(height_mm or 0.0) / 1000.0, 1e-4)
    c = abs(math.cos(math.radians(float(yaw_deg or 0.0))))
    s = abs(math.sin(math.radians(float(yaw_deg or 0.0))))
    hx = (w * c + d * s) * 0.5
    hz = (w * s + d * c) * 0.5
    cx = float(center[0])
    cy = float(center[1])
    cz = float(center[2])
    return (
        (cx - hx, cy - h * 0.5, cz - hz),
        (cx + hx, cy + h * 0.5, cz + hz),
    )


def furniture_world_yaw_deg(
    default_orientation_deg: float, layout_orientation_deg: float
) -> float:
    """Authoritative furniture facing = calibrated native offset + layout yaw.

    Mirrors the mini-program preview (lib/gltf/furniture-models.ts
    placeFurnitureModel): inner rotation = offset, outer rotation = layout
    orientation, both about the up axis, so they sum. Deterministic — the v1–v4b
    blind failures (sofa lying flat, wardrobe edge-on) came from guessing the
    twist/standing pose off the raw LOD AABB instead of using these two facts.
    """
    return (
        float(default_orientation_deg or 0.0) + float(layout_orientation_deg or 0.0)
    ) % 360.0


def horizontal_fit_ratio(
    model_xz: tuple[float, float],
    target_xz: tuple[float, float],
    *,
    margin: float = 0.96,
) -> float:
    """Uniform scale that fits the LOD footprint inside the slot, aspect-preserving.

    Per-axis min so neither horizontal edge overflows the slot (no wall
    penetration). Because authoritative orientation already aligns the model axes
    to the slot axes, this preserves true model proportions — unlike the old
    uniform-into-3D-AABB fit, which squashed tall/long pieces (the tiny sofa).
    Unit-independent: the ratio of two horizontal extents cancels any mm/cm/m.
    """
    mx = max(float(model_xz[0]), 1e-4)
    mz = max(float(model_xz[1]), 1e-4)
    tx = max(float(target_xz[0]), 1e-4)
    tz = max(float(target_xz[1]), 1e-4)
    return float(margin) * min(tx / mx, tz / mz)


def declared_fit_ratio(
    measured_model_m: tuple[float, float],
    declared_target_m: tuple[float, float],
    *,
    margin: float = 0.98,
) -> float | None:
    """Uniform scale that lands the LOD body at its declared real size.

    measured_model_m is the imported model's horizontal extent AFTER unit
    normalisation (metres); declared_target_m is the asset's declared footprint
    (metres). ratio = declared / measured forces the body to its true size and is
    unit-independent once the model is in metres. Crucially the *target* is the
    declared size, NOT the compiled proxy box — that proxy AABB is unreliable
    (observed 0.11 m wide for a 2.2 m sofa), and fitting to it shrank correct LODs
    to a speck. Using the measured extent as the divisor (not the declared size)
    also avoids the stray-geometry trap: a clean sofa measures ≈ its declared size
    (ratio ≈ 1) instead of being squashed. Returns None when no declared size is
    available so the caller can fall back to a footprint fit.
    """
    tw = float(declared_target_m[0])
    td = float(declared_target_m[1])
    if tw <= 1e-4 or td <= 1e-4:
        return None
    mw = max(float(measured_model_m[0]), 1e-4)
    md = max(float(measured_model_m[1]), 1e-4)
    return float(margin) * min(tw / mw, td / md)


def declared_unit_scale(
    raw_bbox: tuple[float, float, float],
    declared_size_mm: tuple[float, float, float],
    *,
    margin: float = 0.98,
) -> float | None:
    """Unit-AND-fit scale derived from the asset's declared real size.

    Seed GLBs carry no reliable unit metadata and disagree wildly (the sofa
    imports in metres, the coffee table in mm, the bed in ~decimetres), so the
    old raw-max threshold heuristic mis-scales them (a 17.66-unit bed read as cm
    → 0.18 m → an 11× blow-up). The declared real size is the only trustworthy
    reference: ``declared_m / raw`` is the model's true metres-per-raw-unit,
    independent of which unit it was authored in.

    Only the two *horizontal* axes are used (raw X/Z vs declared width/depth,
    sorted descending so the pairing is yaw-independent): the vertical raw axis
    reflects the model's native up — which may be "lying down" (the bed's 12.78
    raw extent is its length, not its height) — so including it in the min would
    pick a wrong, too-small factor. The vertical size falls out correctly from
    the same uniform factor. Taking the min over the two horizontal axes keeps
    the footprint inside the declared size with no distortion. Returns None when
    no declared footprint is available so the caller can fall back.
    """
    raw_h = sorted(
        (max(float(raw_bbox[0]), 1e-4), max(float(raw_bbox[2]), 1e-4)), reverse=True
    )
    decl_h = sorted(
        (
            float(declared_size_mm[0]) / 1000.0,
            float(declared_size_mm[1]) / 1000.0,
        ),
        reverse=True,
    )
    if min(decl_h) <= 1e-4:
        return None
    return float(margin) * min(decl_h[0] / raw_h[0], decl_h[1] / raw_h[1])


def _replace_furniture_with_lods(job: dict) -> dict:
    """Add render_lod meshes for PBR; keep proxies for structure G-buffer.

    Seed furniture GLBs disagree on up-axis and meters/mm. Proxy object.scale
    after Blender's glTF import is also not a reliable (W,H,D) in local XYZ
    (yaw + Y-up↔Z-up round-trip shuffles axes). Strategy:
    1) parent LOD under the same Y-up correction as the preview shell;
    2) work in **world** space (package Y-up): target = proxy world AABB;
    3) normalize mm/cm → meters;
    4) search 24 proper rotations; score aspect + world-Y height match;
    5) uniform-scale + translate into the proxy world AABB;
    6) reject if aspect error is still large — keep upright proxy instead.

    Default ON; set job["enable_furniture_lod"]=false to force proxies.
    """
    import bpy
    from mathutils import Matrix, Vector

    proxies = [
        obj
        for obj in list(bpy.data.objects)
        if obj.type == "MESH" and obj.get("spike_kind") == "furniture_proxy"
    ]
    # Default enabled; explicit false keeps v2 proxy-only look.
    if job.get("enable_furniture_lod") is False:
        return {
            "replaced": 0,
            "skipped": len(proxies),
            "disabled": True,
            "reason": "enable_furniture_lod=false",
        }

    meta = {row["instance_id"]: row for row in job.get("instances") or []}
    correction = bpy.data.objects.get("spike_yup_correction")
    walls = [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH" and obj.get("spike_kind") == "wall_solid"
    ]
    clearance_gap = float(job.get("furniture_clearance_m") or 0.04)
    clearance_boxes: dict[str, tuple] = {}
    declared_boxes: dict[str, tuple] = {}
    for proxy in proxies:
        pid = str(proxy.get("spike_instance_id") or "")
        prow = meta.get(pid) or {}
        pmin0, pmax0 = _world_bbox(proxy)
        pcenter = (pmin0 + pmax0) * 0.5
        dbox = declared_footprint_box(
            pcenter,
            float((prow.get("rotation_deg") or {}).get("y") or 0.0),
            float(prow.get("asset_width_mm") or 0.0),
            float(prow.get("asset_depth_mm") or 0.0),
            float(prow.get("asset_height_mm") or 0.0),
        )
        declared_boxes[pid] = dbox
        clearance_boxes[pid] = _furniture_fit_box(
            proxy, pid, walls, proxies, gap=clearance_gap, slot_box=dbox
        )

    def _box_volume(lo, hi) -> float:
        d = hi - lo
        return max(float(d.x), 0.0) * max(float(d.y), 0.0) * max(float(d.z), 0.0)

    proxies = sorted(
        proxies,
        key=lambda p: _box_volume(*clearance_boxes[str(p.get("spike_instance_id") or "")]),
        reverse=True,
    )
    placed_obstacles: list[tuple] = []
    replaced = 0
    skipped = 0
    details: list[dict] = []
    for proxy in proxies:
        inst_id = proxy.get("spike_instance_id")
        row = meta.get(inst_id) or {}
        lod_path = row.get("asset_path")
        if not lod_path or not Path(lod_path).is_file():
            skipped += 1
            details.append({"instance_id": inst_id, "status": "missing_lod"})
            continue
        fit_lo, fit_hi = clearance_boxes[str(inst_id or "")]
        pmin, pmax = Vector(fit_lo), Vector(fit_hi)
        obstacles: list = [(_world_bbox(w)[0], _world_bbox(w)[1]) for w in walls]
        obstacles.extend(placed_obstacles)
        for other in proxies:
            oid = str(other.get("spike_instance_id") or "")
            if oid != inst_id and not other.get("spike_has_lod"):
                obstacles.append(clearance_boxes[oid])
        tags = {
            "spike_instance_id": proxy.get("spike_instance_id"),
            "spike_semantic_id": proxy.get("spike_semantic_id"),
            "spike_instance_code": int(proxy.get("spike_instance_code") or 0),
            "spike_semantic_code": int(proxy.get("spike_semantic_code") or 0),
            "spike_kind": "furniture_lod",
            "spike_design_asset_code": row.get("design_asset_code"),
        }

        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(lod_path))
        imported = [obj for obj in bpy.data.objects if obj not in before]
        meshes = [obj for obj in imported if obj.type == "MESH"]
        if not meshes:
            for obj in imported:
                bpy.data.objects.remove(obj, do_unlink=True)
            skipped += 1
            details.append({"instance_id": inst_id, "status": "no_meshes"})
            continue

        if correction is not None:
            for obj in imported:
                if obj.parent is None:
                    obj.parent = correction
        bpy.context.view_layer.update()

        def _aabb(mesh_list=meshes) -> tuple[Vector, Vector]:
            return _union_world_bbox(mesh_list)

        def _apply_world(xform: Matrix, mesh_list=meshes) -> None:
            for mesh in mesh_list:
                mesh.matrix_world = xform @ mesh.matrix_world
            bpy.context.view_layer.update()

        # v4b sizing + standing pipeline (unit heuristic + 24-basis search + proxy
        # No basis / standing search: the diag proved the yup-correction parent
        # already stands every seed LOD (correction-only vertical is the short
        # height axis for sofa/bed/table), exactly as the mini-program's Y-only
        # calibrator relies on. The old 24-basis search did NOT stand models — it
        # tilted them to match the (corrupted) proxy aspect, which is why the bed
        # rendered on edge and the sofa lay down. Facing is the calibrated native
        # offset + the layout yaw, both pure Y rotations (the mini-program's inner
        # + outer rotations). Sizing is a horizontal-only uniform fit into the
        # asset's DECLARED footprint, NOT the compiled proxy's horizontal span: the
        # proxy's dimension slots are mis-assigned for some assets (the sofa's proxy
        # is only 0.12×0.81 m), and fitting to it shrank the sofa to ~40% (a lying
        # speck). The declared footprint is authoritative; the proxy is used only
        # for its centre position.
        dlo, dhi = declared_boxes.get(str(inst_id or ""), (pmin, pmax))
        fit_target = Vector(
            (
                max(float(dhi[0] - dlo[0]), 1e-4),
                1.0,  # vertical ignored by the horizontal-only fit below
                max(float(dhi[2] - dlo[2]), 1e-4),
            )
        )
        proxy_center = (pmin + pmax) * 0.5
        offset_deg = float(row.get("default_orientation_deg") or 0.0)
        layout_yaw = float((row.get("rotation_deg") or {}).get("y") or 0.0)

        # Unit-normalise from the asset's declared real size, NOT the raw-max
        # threshold heuristic. The heuristic mis-scales models whose raw magnitude
        # is ambiguous: the sofa imports at raw ~2 (read as metres → a 22 cm sofa
        # after proxy-fit) and the bed at raw ~17 (read as cm); both are really
        # ~decimetre-scale and only declared_size / raw recovers the true
        # metres-per-raw-unit (horizontal axes, yaw-independent). Falls back to the
        # heuristic only when no declared size is present.
        lo0, hi0 = _aabb()
        raw = hi0 - lo0
        declared_mm = (
            float(row.get("asset_width_mm") or 0.0),
            float(row.get("asset_depth_mm") or 0.0),
            float(row.get("asset_height_mm") or 0.0),
        )
        unit_scale = declared_unit_scale(
            (float(raw.x), float(raw.y), float(raw.z)), declared_mm
        )
        if unit_scale is None:
            raw_max = max(float(raw.x), float(raw.y), float(raw.z), 1e-6)
            if raw_max > 100.0:
                unit_scale = 0.001  # mm
            elif raw_max > 12.0:
                unit_scale = 0.01  # cm
            else:
                unit_scale = 1.0
        if unit_scale != 1.0:
            c0 = (lo0 + hi0) * 0.5
            _apply_world(
                Matrix.Translation(c0)
                @ Matrix.Diagonal((unit_scale, unit_scale, unit_scale, 1.0))
                @ Matrix.Translation(-c0)
            )

        # --- Placement mirrors the mini-program's placeFurnitureModel exactly ---
        # (lib/gltf/furniture-models.ts), which is the accepted-good reference. A
        # standing diagnostic (correction-only vs +offset vertical/horizontal spans)
        # proved the yup-correction parent already stands every seed LOD — the old
        # 24-basis search did NOT stand them, it *tilted* them to match the proxy's
        # (corrupted) aspect, which is why the bed rendered on its edge and the sofa
        # lay down. So: no basis search. The correction parent stands the model; we
        # only ever rotate about world +Y (offset then layout yaw), exactly like the
        # mini-program's inner + outer groups.
        # ① native facing offset (mini-program inner rotation)
        if offset_deg:
            lo, hi = _aabb()
            center = (lo + hi) * 0.5
            _apply_world(
                Matrix.Translation(center)
                @ Matrix.Rotation(math.radians(offset_deg), 4, "Y")
                @ Matrix.Translation(-center)
            )
        # ② fit-to-footprint — the mini-program's rotation-invariant uniform scale:
        #    ratio = max(slot horizontal) / max(model horizontal), measured AFTER the
        #    offset and BEFORE the layout yaw (so it never depends on whether the
        #    model's long edge currently lines up with the slot's long edge — a
        #    per-axis fit taken pre-yaw shrank the sofa to a speck because its 2 m
        #    length sat on the slot's 0.9 m axis). Uniform, so proportions are kept.
        lo, hi = _aabb()
        size = Vector(
            (
                max(float(hi.x - lo.x), 1e-4),
                max(float(hi.y - lo.y), 1e-4),
                max(float(hi.z - lo.z), 1e-4),
            )
        )
        center = (lo + hi) * 0.5
        fit_margin = 0.96
        fit_ratio = fit_margin * (
            max(fit_target.x, fit_target.z) / max(size.x, size.z, 1e-4)
        )
        if not math.isfinite(fit_ratio) or fit_ratio <= 0.0:
            for obj in imported:
                if obj.name in bpy.data.objects:
                    bpy.data.objects.remove(obj, do_unlink=True)
            skipped += 1
            details.append(
                {
                    "instance_id": inst_id,
                    "status": "fit_reject",
                    "code": row.get("design_asset_code"),
                }
            )
            continue
        _apply_world(
            Matrix.Translation(center)
            @ Matrix.Diagonal((fit_ratio, fit_ratio, fit_ratio, 1.0))
            @ Matrix.Translation(-center)
        )
        # ③ ground to the floor plane (y=0), exactly as the mini-program does
        #    (position.y = -box.min.y). Do NOT snap to the proxy's bottom: the
        #    compiled proxy's vertical slot is unreliable for some assets (the
        #    sofa's proxy sits ~0.49 m up with a 0.36 m span), and snapping to it
        #    floated the sofa off the floor.
        lo_s, hi_s = _aabb()
        y_snap = 0.0 - float(lo_s.y)
        if abs(y_snap) > 1e-5:
            _apply_world(Matrix.Translation((0.0, y_snap, 0.0)))
        # ④ layout yaw (mini-program outer rotation) — applied AFTER the fit, exactly
        #    as the mini-program nests it in the outer group; the driver previously
        #    never applied this at all, so facing ignored the slot orientation.
        if layout_yaw:
            lo, hi = _aabb()
            center = (lo + hi) * 0.5
            _apply_world(
                Matrix.Translation(center)
                @ Matrix.Rotation(math.radians(layout_yaw), 4, "Y")
                @ Matrix.Translation(-center)
            )
        # ⑤ horizontal centre on the slot (vertical stays grounded)
        lo, hi = _aabb()
        _apply_world(
            Matrix.Translation(
                (
                    float(proxy_center.x) - (float(lo.x) + float(hi.x)) * 0.5,
                    0.0,
                    float(proxy_center.z) - (float(lo.z) + float(hi.z)) * 0.5,
                )
            )
        )

        cleared = _shrink_lod_clear_obstacles(
            meshes, obstacles, _apply_world, _aabb, gap=clearance_gap * 0.5
        )
        if not cleared:
            for obj in imported:
                if obj.name in bpy.data.objects:
                    bpy.data.objects.remove(obj, do_unlink=True)
            skipped += 1
            details.append({"instance_id": inst_id, "status": "penetration_reject"})
            continue

        for mesh in meshes:
            for key, value in tags.items():
                mesh[key] = value

        bpy.context.view_layer.update()
        mins_w, maxs_w = _aabb()
        # Horizontal-only overlap: the compiled proxy's vertical slot is unreliable
        # (the sofa's proxy sits ~0.49 m up), and after grounding to y=0 the model's
        # vertical span legitimately differs from the proxy's. Including Y here
        # falsely rejects a correctly-placed piece as "no_overlap" and falls it back
        # to the proxy. Positioning is already enforced by the horizontal centre +
        # clearance, so only the footprint overlap matters.
        overlap = (
            max(mins_w.x, pmin.x) < min(maxs_w.x, pmax.x)
            and max(mins_w.z, pmin.z) < min(maxs_w.z, pmax.z)
        )
        if not overlap or _aabb_hits_obstacles(
            mins_w, maxs_w, obstacles, gap=clearance_gap * 0.5
        ):
            for obj in imported:
                if obj.name in bpy.data.objects:
                    bpy.data.objects.remove(obj, do_unlink=True)
            skipped += 1
            details.append(
                {
                    "instance_id": inst_id,
                    "status": "no_overlap" if not overlap else "penetration_reject",
                }
            )
            continue

        proxy["spike_has_lod"] = True
        placed_obstacles.append(_aabb())
        replaced += 1
        details.append(
            {
                "instance_id": inst_id,
                "status": "replaced",
                "fit_ratio": fit_ratio,
                "unit_scale": unit_scale,
                "fit_margin": fit_margin,
                "offset_deg": offset_deg,
                "yaw_deg": layout_yaw,
                "code": row.get("design_asset_code"),
            }
        )
    return {"replaced": replaced, "skipped": skipped, "details": details}


def _replace_furniture_with_authoritative_lods(job: dict) -> dict:
    """Load every required LOD and apply its frozen source→world matrix verbatim."""

    import bpy
    from mathutils import Matrix

    proxies = {
        str(obj.get("spike_instance_id") or ""): obj
        for obj in bpy.data.objects
        if obj.type == "MESH" and obj.get("spike_kind") == "furniture_proxy"
    }
    correction = bpy.data.objects.get("spike_yup_correction")
    replaced = 0
    skipped = 0
    details: list[dict] = []

    for row in job.get("instances") or []:
        if row.get("kind") != "furniture":
            continue
        instance_id = str(row.get("instance_id") or "")
        lod_path = row.get("asset_path")
        frozen = row.get("source_to_world_matrix")
        required = bool(row.get("required"))
        if not lod_path or not Path(lod_path).is_file():
            detail = {"instance_id": instance_id, "status": "missing_lod"}
            if required:
                raise RuntimeError(f"required furniture LOD missing: {detail}")
            skipped += 1
            details.append(detail)
            continue
        if not isinstance(frozen, list) or len(frozen) != 16:
            detail = {"instance_id": instance_id, "status": "missing_frozen_matrix"}
            if required:
                raise RuntimeError(f"required furniture matrix missing: {detail}")
            skipped += 1
            details.append(detail)
            continue

        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(lod_path))
        imported = [obj for obj in bpy.data.objects if obj not in before]
        meshes = [obj for obj in imported if obj.type == "MESH"]
        if not meshes:
            detail = {"instance_id": instance_id, "status": "empty_lod"}
            if required:
                raise RuntimeError(f"required furniture has no mesh: {detail}")
            skipped += 1
            details.append(detail)
            continue

        if correction is not None:
            for obj in imported:
                if obj.parent is None:
                    obj.parent = correction
        bpy.context.view_layer.update()

        # JSON/glTF matrices are column-major; mathutils constructor accepts rows.
        world = Matrix(
            (
                (frozen[0], frozen[4], frozen[8], frozen[12]),
                (frozen[1], frozen[5], frozen[9], frozen[13]),
                (frozen[2], frozen[6], frozen[10], frozen[14]),
                (frozen[3], frozen[7], frozen[11], frozen[15]),
            )
        )
        tags = {
            "spike_instance_id": instance_id,
            "spike_semantic_id": row.get("semantic_id"),
            "spike_instance_code": int(
                (job.get("instance_id_to_code") or {}).get(instance_id, 0)
            ),
            "spike_semantic_code": int(
                (job.get("semantic_id_to_code") or {}).get(row.get("semantic_id"), 0)
            ),
            "spike_kind": "furniture_lod",
            "spike_design_asset_code": row.get("design_asset_code"),
            "spike_matrix_rule": "frozen_source_to_world",
        }
        for mesh in meshes:
            mesh.matrix_world = world @ mesh.matrix_world
            for key, value in tags.items():
                if value is not None:
                    mesh[key] = value
        proxy = proxies.get(instance_id)
        if proxy is not None:
            proxy["spike_has_lod"] = True
        bpy.context.view_layer.update()
        replaced += 1
        details.append(
            {
                "instance_id": instance_id,
                "status": "replaced",
                "matrix_rule": "frozen_source_to_world",
            }
        )

    required_count = sum(
        1
        for row in job.get("instances") or []
        if row.get("kind") == "furniture" and row.get("required")
    )
    if replaced < required_count:
        raise RuntimeError(
            f"required furniture replacement incomplete: {replaced}/{required_count}"
        )
    return {"replaced": replaced, "skipped": skipped, "details": details}


def _assign_emission_ids(objects, attr: str, code_attr: str) -> None:
    for obj in objects:
        if obj.type != "MESH":
            continue
        code = int(obj.get(code_attr) or 0)
        mat = _make_emission_material(f"{attr}_{obj.name}", _pack_id_rgb(code))
        if obj.data.materials:
            obj.data.materials[0] = mat
        else:
            obj.data.materials.append(mat)


def _render_still(path: Path) -> None:
    import bpy

    scene = bpy.context.scene
    scene.render.filepath = str(path)
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    # Disable anti-aliasing for ID-like renders when samples low; PBR uses 64.
    bpy.ops.render.render(write_still=True)


def _render_id_png(path: Path) -> None:
    import bpy

    scene = bpy.context.scene
    # ID pass needs zero AA / low samples for exact codes
    if hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = 1
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.exposure = 0.0
    world = scene.world
    if world and world.use_nodes:
        for node in world.node_tree.nodes:
            if node.type == "BACKGROUND":
                node.inputs["Strength"].default_value = 0.0
    # mute lights
    for obj in bpy.data.objects:
        if obj.type == "LIGHT":
            obj.hide_render = True
    _render_still(path)
    for obj in bpy.data.objects:
        if obj.type == "LIGHT":
            obj.hide_render = False


def _png_to_u32le(path: Path, width: int, height: int) -> bytes:
    import bpy

    img = bpy.data.images.load(str(path))
    if tuple(img.size) != (width, height):
        # Blender may flip; still require exact size
        raise RuntimeError(f"id png size {tuple(img.size)} != {(width, height)}")
    pixels = list(img.pixels)  # RGBA float bottom-up in Blender
    # Blender image pixels are bottom-up; flip to top-left origin for contract
    out = bytearray(width * height * 4)
    for y in range(height):
        src_y = height - 1 - y
        for x in range(width):
            i = (src_y * width + x) * 4
            code = _unpack_id_rgb(pixels[i], pixels[i + 1], pixels[i + 2])
            struct.pack_into("<I", out, (y * width + x) * 4, code)
    bpy.data.images.remove(img)
    return bytes(out)


def _extract_gbuffer_camera_rays(
    camera_obj, width: int, height: int, far_m: float
) -> tuple[bytes, bytes, bytes, bytes]:
    """Depth/normal/semantic/instance via BVH ray cast (avoids EEVEE color-managed ID PNG)."""
    import bpy
    from mathutils import Vector

    depsgraph = bpy.context.evaluated_depsgraph_get()
    scene = bpy.context.scene
    cam_eval = camera_obj.evaluated_get(depsgraph)
    cam_matrix = cam_eval.matrix_world.copy()
    cam_data = camera_obj.data

    aspect = width / height
    sensor_fit = cam_data.sensor_fit
    if cam_data.sensor_fit == "HORIZONTAL" or (
        sensor_fit == "AUTO" and aspect >= 1.0
    ):
        h_fov = cam_data.angle
        v_fov = 2.0 * math.atan(math.tan(h_fov * 0.5) / aspect)
    else:
        v_fov = cam_data.angle
        h_fov = 2.0 * math.atan(math.tan(v_fov * 0.5) * aspect)

    origin = cam_matrix.to_translation()
    rot = cam_matrix.to_quaternion()

    depth = [-1.0] * (width * height)
    normals = [0.0] * (width * height * 3)
    semantic = [0] * (width * height)
    instance = [0] * (width * height)

    for y in range(height):
        ndc_y = 1.0 - 2.0 * ((y + 0.5) / height)
        for x in range(width):
            ndc_x = -1.0 + 2.0 * ((x + 0.5) / width)
            dir_cam = Vector(
                (
                    math.tan(h_fov * 0.5) * ndc_x,
                    math.tan(v_fov * 0.5) * ndc_y,
                    -1.0,
                )
            ).normalized()
            direction = (rot @ dir_cam).normalized()
            hit, loc, normal, _face, obj, _mat = scene.ray_cast(
                depsgraph, origin, direction, distance=far_m
            )
            idx = y * width + x
            if not hit or obj is None:
                continue
            # Camera-forward depth (meters), matching evaluator.camera_depth_m.
            forward_world = rot @ Vector((0.0, 0.0, -1.0))
            depth[idx] = float((loc - origin).dot(forward_world))
            n = normal.normalized()
            normals[idx * 3] = float(n.x)
            normals[idx * 3 + 1] = float(n.y)
            normals[idx * 3 + 2] = float(n.z)
            semantic[idx] = int(obj.get("spike_semantic_code") or 0)
            instance[idx] = int(obj.get("spike_instance_code") or 0)

    return (
        struct.pack(f"<{width * height}f", *depth),
        struct.pack(f"<{width * height * 3}f", *normals),
        struct.pack(f"<{width * height}I", *semantic),
        struct.pack(f"<{width * height}I", *instance),
    )


def _match_instance_id(name: str, meta_by_instance: dict) -> str | None:
    base = name.split(".", 1)[0]
    if base in meta_by_instance:
        return base
    if name in meta_by_instance:
        return name
    for key in meta_by_instance:
        if base == key or base.startswith(key) or key in base or key in name:
            return key
    return None


def _tag_objects_from_job(imported, job: dict) -> dict:
    import bpy

    instance_map = job["instance_id_to_code"]
    semantic_map = job["semantic_id_to_code"]
    meta_by_instance = {row["instance_id"]: row for row in job.get("instances", [])}
    tagged = 0
    # Tag every mesh in the scene (importer may parent/rename beyond `imported`)
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"]
    del imported
    for obj in meshes:
        inst_id = _match_instance_id(obj.name, meta_by_instance)
        if inst_id is None and obj.data is not None:
            inst_id = _match_instance_id(obj.data.name, meta_by_instance)
        if inst_id is None:
            obj["spike_instance_code"] = 0
            obj["spike_semantic_code"] = 0
            obj["spike_kind"] = "default"
            continue
        row = meta_by_instance[inst_id]
        sid = row["semantic_id"]
        obj["spike_instance_id"] = inst_id
        obj["spike_semantic_id"] = sid
        obj["spike_kind"] = row.get("kind_detail") or row.get("kind") or "default"
        if row.get("design_asset_code"):
            obj["spike_design_asset_code"] = row["design_asset_code"]
        obj["spike_instance_code"] = int(instance_map.get(inst_id, 0))
        obj["spike_semantic_code"] = int(semantic_map.get(sid, 0))
        tagged += 1
    return {"mesh_count": len(meshes), "tagged_count": tagged}


def _force_structure_flat_normals() -> dict:
    import bpy

    target_kinds = {
        "floor",
        "wall_solid",
        "opening_proxy",
        "furniture_proxy",
        "structure_proxy",
        "ceiling",
    }
    changed = 0
    rebuilt_polygons = 0
    for obj in bpy.data.objects:
        if obj.type != "MESH" or str(obj.get("spike_kind") or "") not in target_kinds:
            continue
        old_mesh = obj.data
        vertices: list[tuple[float, float, float]] = []
        faces: list[tuple[int, ...]] = []
        material_indices: list[int] = []
        for poly in old_mesh.polygons:
            base = len(vertices)
            vertices.extend(
                tuple(float(axis) for axis in old_mesh.vertices[index].co)
                for index in poly.vertices
            )
            faces.append(tuple(range(base, base + len(poly.vertices))))
            material_indices.append(int(poly.material_index))
        if not faces:
            continue
        # glTF boxes share corner vertices and may retain imported split normals.
        # Rebuilding with per-polygon vertices removes the diagonal normal seam
        # without changing any face position, winding, material or object transform.
        new_mesh = bpy.data.meshes.new(f"{old_mesh.name}:flat")
        new_mesh.from_pydata(vertices, [], faces)
        for material in old_mesh.materials:
            new_mesh.materials.append(material)
        for poly, material_index in zip(new_mesh.polygons, material_indices, strict=True):
            poly.material_index = material_index
            poly.use_smooth = False
        new_mesh.update()
        obj.data = new_mesh
        rebuilt_polygons += len(faces)
        changed += 1
    return {"objects": changed, "rebuilt_polygons": rebuilt_polygons}


def main(argv: list[str] | None = None) -> int:
    _install_offline_guard()
    args = _parse_args(argv if argv is not None else sys.argv)
    job = json.loads(args.job.read_text(encoding="utf-8"))
    output_dir = Path(job["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)
    width = int(job["camera"]["width_px"])
    height = int(job["camera"]["height_px"])
    timings: dict[str, float] = {}

    t0 = time.perf_counter()
    import bpy

    _clear_scene()
    scene = bpy.context.scene
    lighting = job.get("lighting") or {}
    _set_eevee(
        scene,
        width,
        height,
        float(lighting.get("exposure") or 1.0),
        tone_mapping=str(lighting.get("tone_mapping") or "aces"),
    )
    timings["init_ms"] = (time.perf_counter() - t0) * 1000.0

    t1 = time.perf_counter()
    glb_path = Path(job["preview_glb"])
    imported = _import_glb(glb_path)
    tag_stats = _tag_objects_from_job(imported, job)
    ceiling_stats = _add_synthetic_ceiling_from_floor(job)
    normal_stats = _force_structure_flat_normals()
    lod_stats = _replace_furniture_with_authoritative_lods(job)
    wall_surface_stats = {
        "created": 0,
        "hidden_boxes": 0,
        "strategy": "wall_boxes_preserved_with_floor_footprint_ceiling",
    }
    timings["import_ms"] = (time.perf_counter() - t1) * 1000.0

    t2 = time.perf_counter()
    _setup_camera(job["camera"])
    _setup_lights(lighting)
    timings["setup_ms"] = (time.perf_counter() - t2) * 1000.0

    # PBR render (EEVEE). ID/depth/normal come from ray cast to avoid color-managed PNG.
    t3 = time.perf_counter()
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"]
    _assign_materials_for_pbr(meshes, job)
    _set_furniture_pass("pbr")
    if hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = 96
    pbr_path = output_dir / "pbr_base.png"
    _render_still(pbr_path)
    timings["pbr_ms"] = (time.perf_counter() - t3) * 1000.0

    t4 = time.perf_counter()
    _set_furniture_pass("gbuffer")
    bpy.context.view_layer.update()
    cam_obj = scene.camera
    depth_bin, normal_bin, semantic_bin, instance_bin = _extract_gbuffer_camera_rays(
        cam_obj, width, height, float(job["camera"]["far_m"])
    )
    (output_dir / "depth-f32le.bin").write_bytes(depth_bin)
    (output_dir / "normal-world-f32le.bin").write_bytes(normal_bin)
    (output_dir / "semantic-u32le.bin").write_bytes(semantic_bin)
    (output_dir / "instance-u32le.bin").write_bytes(instance_bin)
    timings["gbuffer_raycast_ms"] = (time.perf_counter() - t4) * 1000.0

    meta = {
        "ok": True,
        "engine": "BLENDER_EEVEE_NEXT",
        "blender_version": bpy.app.version_string,
        "width_px": width,
        "height_px": height,
        "timings_ms": timings,
        "tag_stats": tag_stats,
        "ceiling_stats": ceiling_stats,
        "normal_stats": normal_stats,
        "wall_surface_stats": wall_surface_stats,
        "lod_stats": lod_stats,
        "look_pass": job.get("look_pass"),
        "warnings": [],
    }
    (output_dir / "driver_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
