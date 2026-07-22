"""Blender-side RENDER-002 scene renderer.

This script is executed by Blender's bundled Python. It consumes the production
render package plus the pipeline's staged-files map, imports the frozen GLB and
render LOD assets, then writes the six files required by the frame bundle.
"""

from __future__ import annotations

import json
import math
import os
import struct
import sys
import zlib
from pathlib import Path


def _load_blender_modules():
    try:
        import bpy  # type: ignore
        from mathutils import Matrix, Vector  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("blender_driver must run inside Blender Python") from exc
    return bpy, Matrix, Vector


def _png_rgba(width: int, height: int, pixels: bytes) -> bytes:
    raw = bytearray()
    row_width = width * 4
    for y in range(height):
        raw.append(0)
        start = y * row_width
        raw.extend(pixels[start : start + row_width])
    body = zlib.compress(bytes(raw), level=1)

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", body)
        + chunk(b"IEND", b"")
    )


def _object_path(staging: dict, object_path: str) -> str:
    item = staging.get(object_path)
    if not isinstance(item, dict) or not item.get("local_path"):
        raise RuntimeError(f"staged input missing: {object_path}")
    return str(item["local_path"])


def _world_to_blender(vector: dict) -> tuple[float, float, float]:
    return (float(vector["x"]), -float(vector["z"]), float(vector["y"]))


def _kelvin_to_rgb(kelvin: float) -> tuple[float, float, float]:
    """Approximate a black-body colour in sRGB for Blender light inputs."""
    temperature = min(400.0, max(10.0, float(kelvin) / 100.0))
    if temperature <= 66.0:
        red = 255.0
        green = 99.4708025861 * math.log(temperature) - 161.1195681661
        blue = (
            0.0
            if temperature <= 19.0
            else 138.5177312231 * math.log(temperature - 10.0) - 305.0447927307
        )
    else:
        red = 329.698727446 * ((temperature - 60.0) ** -0.1332047592)
        green = 288.1221695283 * ((temperature - 60.0) ** -0.0755148492)
        blue = 255.0

    def channel(value: float) -> float:
        return min(255.0, max(0.0, value)) / 255.0

    return channel(red), channel(green), channel(blue)


def _view_transform_for_tone_mapping(tone_mapping: str) -> str:
    return "AgX" if tone_mapping.lower() in {"aces", "agx"} else "Filmic"


def _matrix_to_blender(matrix_values: list[float], Matrix):
    rows = [matrix_values[index : index + 4] for index in range(0, 16, 4)]
    matrix = Matrix(rows)
    # Package frame is X east, Y up, Z north. Blender is X right, Y depth, Z up.
    frame = Matrix(
        (
            (1.0, 0.0, 0.0, 0.0),
            (0.0, 0.0, -1.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 0.0, 1.0),
        )
    )
    return frame @ matrix @ frame.inverted()


def _import_glb(bpy, path: str) -> list:
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    return [obj for obj in bpy.context.scene.objects if obj not in before]


def _load_image(bpy, texture: dict | str | None, staging: dict):
    if not texture:
        return None
    if isinstance(texture, dict):
        object_path = texture.get("object_path")
        if not object_path:
            return None
        path = _object_path(staging, str(object_path))
    else:
        path = texture[7:] if texture.startswith("file://") else texture
        if path in staging:
            path = _object_path(staging, path)
    if not isinstance(path, str):
        return None
    if not os.path.isabs(path) or not os.path.exists(path):
        return None
    return bpy.data.images.load(path, check_existing=True)


def _slot_texture(slot: dict, name: str):
    return slot.get(name) or slot.get(f"{name}_uri")


def _make_pbr_material(
    bpy,
    name: str,
    slot: dict | None,
    fallback: tuple[float, ...],
    staging: dict,
):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    # Find Principled BSDF node by type (not name, which is localized)
    bsdf = None
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            bsdf = node
            break
    if bsdf is not None:
        # Get PBR factors from render_params (glTF 2.0 spec: texture × factor)
        render_params = slot.get("render_params", {}) if slot else {}
        base_color_factor = render_params.get("base_color_factor", [1.0, 1.0, 1.0, 1.0])
        metallic_factor = render_params.get("metallic_factor", 1.0)
        roughness_factor = render_params.get("roughness_factor", 1.0)
        normal_scale = render_params.get("normal_scale", 1.0)
        ao_strength = render_params.get("ao_strength", 1.0)
        use_textures = render_params.get("surface_preset") != "white_latex"

        # Set default values using factors
        bsdf.inputs["Base Color"].default_value = tuple(base_color_factor)
        bsdf.inputs["Roughness"].default_value = roughness_factor
        bsdf.inputs["Metallic"].default_value = metallic_factor

        if slot is not None:
            # Track the final base color output socket for AO composition
            # This ensures AO multiplies the color AFTER baseColorFactor is applied
            base_color_output_socket = None

            base_image = (
                _load_image(bpy, _slot_texture(slot, "base_color"), staging)
                if use_textures
                else None
            )
            if base_image is not None:
                tex = material.node_tree.nodes.new("ShaderNodeTexImage")
                tex.image = base_image
                # Apply baseColorFactor: texture × factor
                if base_color_factor != [1.0, 1.0, 1.0, 1.0]:
                    mix = material.node_tree.nodes.new("ShaderNodeMixRGB")
                    mix.blend_type = "MULTIPLY"
                    mix.inputs["Fac"].default_value = 1.0
                    mix.inputs["Color2"].default_value = tuple(base_color_factor)
                    material.node_tree.links.new(tex.outputs["Color"], mix.inputs["Color1"])
                    # Track the factor-applied output for AO
                    base_color_output_socket = mix.outputs["Color"]
                    material.node_tree.links.new(mix.outputs["Color"], bsdf.inputs["Base Color"])
                else:
                    # No factor, use texture directly
                    base_color_output_socket = tex.outputs["Color"]
                    material.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])

            # Handle metallic-roughness textures
            # glTF standard packs roughness in G channel and metallic in B channel
            # Check if roughness and metallic point to the same packed texture
            roughness_ref = _slot_texture(slot, "roughness") if use_textures else None
            metallic_ref = _slot_texture(slot, "metallic") if use_textures else None

            # Detect packed texture: same object_path for roughness and metallic
            is_packed_mr = False
            if roughness_ref and metallic_ref:
                roughness_path = (
                    roughness_ref.get("object_path")
                    if isinstance(roughness_ref, dict)
                    else roughness_ref
                )
                metallic_path = (
                    metallic_ref.get("object_path")
                    if isinstance(metallic_ref, dict)
                    else metallic_ref
                )
                if roughness_path and roughness_path == metallic_path:
                    is_packed_mr = True

            if is_packed_mr:
                # Packed metallic-roughness: use G for roughness, B for metallic
                mr_image = _load_image(bpy, roughness_ref, staging)
                if mr_image is not None:
                    tex = material.node_tree.nodes.new("ShaderNodeTexImage")
                    tex.image = mr_image
                    tex.image.colorspace_settings.name = "Non-Color"
                    separate = material.node_tree.nodes.new("ShaderNodeSeparateRGB")
                    material.node_tree.links.new(tex.outputs["Color"], separate.inputs["Image"])

                    # Apply roughnessFactor: texture.G × factor
                    if roughness_factor != 1.0:
                        rough_mult = material.node_tree.nodes.new("ShaderNodeMath")
                        rough_mult.operation = "MULTIPLY"
                        rough_mult.inputs[1].default_value = roughness_factor
                        material.node_tree.links.new(
                            separate.outputs["G"], rough_mult.inputs[0]
                        )
                        material.node_tree.links.new(
                            rough_mult.outputs["Value"], bsdf.inputs["Roughness"]
                        )
                    else:
                        material.node_tree.links.new(
                            separate.outputs["G"], bsdf.inputs["Roughness"]
                        )

                    # Apply metallicFactor: texture.B × factor
                    if metallic_factor != 1.0:
                        metal_mult = material.node_tree.nodes.new("ShaderNodeMath")
                        metal_mult.operation = "MULTIPLY"
                        metal_mult.inputs[1].default_value = metallic_factor
                        material.node_tree.links.new(
                            separate.outputs["B"], metal_mult.inputs[0]
                        )
                        material.node_tree.links.new(
                            metal_mult.outputs["Value"], bsdf.inputs["Metallic"]
                        )
                    else:
                        material.node_tree.links.new(
                            separate.outputs["B"], bsdf.inputs["Metallic"]
                        )
            else:
                # Separate roughness/metallic textures
                roughness_image = _load_image(bpy, roughness_ref, staging)
                if roughness_image is not None:
                    tex = material.node_tree.nodes.new("ShaderNodeTexImage")
                    tex.image = roughness_image
                    tex.image.colorspace_settings.name = "Non-Color"
                    # Apply roughnessFactor
                    if roughness_factor != 1.0:
                        rough_mult = material.node_tree.nodes.new("ShaderNodeMath")
                        rough_mult.operation = "MULTIPLY"
                        rough_mult.inputs[1].default_value = roughness_factor
                        material.node_tree.links.new(
                            tex.outputs["Color"], rough_mult.inputs[0]
                        )
                        material.node_tree.links.new(
                            rough_mult.outputs["Value"], bsdf.inputs["Roughness"]
                        )
                    else:
                        material.node_tree.links.new(
                            tex.outputs["Color"], bsdf.inputs["Roughness"]
                        )
                metallic_image = _load_image(bpy, metallic_ref, staging)
                if metallic_image is not None:
                    tex = material.node_tree.nodes.new("ShaderNodeTexImage")
                    tex.image = metallic_image
                    tex.image.colorspace_settings.name = "Non-Color"
                    # Apply metallicFactor
                    if metallic_factor != 1.0:
                        metal_mult = material.node_tree.nodes.new("ShaderNodeMath")
                        metal_mult.operation = "MULTIPLY"
                        metal_mult.inputs[1].default_value = metallic_factor
                        material.node_tree.links.new(
                            tex.outputs["Color"], metal_mult.inputs[0]
                        )
                        material.node_tree.links.new(
                            metal_mult.outputs["Value"], bsdf.inputs["Metallic"]
                        )
                    else:
                        material.node_tree.links.new(
                            tex.outputs["Color"], bsdf.inputs["Metallic"]
                        )

            # Handle AO (Ambient Occlusion) texture
            # glTF 2.0 spec: occlusionTexture only uses R channel, G/B/A MUST be ignored.
            # This applies to both packed ORM (shared with MR) and separate AO textures.
            # Final AO = mix(1.0, texture.R, strength)
            # AO multiplies the FINAL base color (after baseColorFactor is applied)
            ao_ref = _slot_texture(slot, "ao") if use_textures else None
            ao_image = _load_image(bpy, ao_ref, staging)
            if ao_image is not None and base_color_output_socket is not None:
                tex = material.node_tree.nodes.new("ShaderNodeTexImage")
                tex.image = ao_image
                tex.image.colorspace_settings.name = "Non-Color"

                # Always extract R channel for AO (glTF spec requirement)
                separate_ao = material.node_tree.nodes.new("ShaderNodeSeparateRGB")
                material.node_tree.links.new(tex.outputs["Color"], separate_ao.inputs["Image"])

                # Apply ao_strength: mix(1.0, R, strength) = 1.0 + strength × (R - 1.0)
                # Using MixRGB with Fac=strength: result = Color1 × (1-Fac) + Color2 × Fac
                # We want: result = 1.0 × (1-strength) + R × strength
                mix = material.node_tree.nodes.new("ShaderNodeMixRGB")
                mix.blend_type = "MIX"
                mix.inputs["Fac"].default_value = ao_strength
                mix.inputs["Color1"].default_value = (1.0, 1.0, 1.0, 1.0)  # White (no occlusion)
                material.node_tree.links.new(separate_ao.outputs["R"], mix.inputs["Color2"])

                # Multiply AO with FINAL base color (after baseColorFactor)
                ao_multiply = material.node_tree.nodes.new("ShaderNodeMixRGB")
                ao_multiply.blend_type = "MULTIPLY"
                ao_multiply.inputs["Fac"].default_value = 1.0
                material.node_tree.links.new(mix.outputs["Color"], ao_multiply.inputs["Color2"])

                # Connect the factor-applied base color to AO multiply
                material.node_tree.links.new(
                    base_color_output_socket, ao_multiply.inputs["Color1"]
                )
                material.node_tree.links.new(
                    ao_multiply.outputs["Color"], bsdf.inputs["Base Color"]
                )

            normal_image = (
                _load_image(bpy, _slot_texture(slot, "normal"), staging)
                if use_textures
                else None
            )
            if normal_image is not None:
                tex = material.node_tree.nodes.new("ShaderNodeTexImage")
                tex.image = normal_image
                tex.image.colorspace_settings.name = "Non-Color"
                normal = material.node_tree.nodes.new("ShaderNodeNormalMap")
                # Apply normal_scale (glTF normalTexture.scale)
                normal.inputs["Strength"].default_value = normal_scale
                material.node_tree.links.new(tex.outputs["Color"], normal.inputs["Color"])
                material.node_tree.links.new(normal.outputs["Normal"], bsdf.inputs["Normal"])
    return material


def _assign_material(imported_objects: list, material, *, replace: bool = True) -> None:
    for obj in imported_objects:
        if getattr(obj, "type", None) == "MESH":
            has_material = any(slot is not None for slot in obj.data.materials)
            if not replace and has_material:
                continue
            obj.data.materials.clear()
            obj.data.materials.append(material)


def _material_for_structure_name(name: str) -> str | None:
    lowered = name.lower()
    if lowered.startswith("floor:") or "floor:" in lowered:
        return "floor"
    if lowered.startswith("wall:") or "wall:" in lowered:
        return "wall"
    if lowered.startswith("ceiling:") or "ceiling:" in lowered:
        return "ceiling"
    return None


def _semantic_for_object_name(name: str) -> str:
    clean = name.split(".", 1)[0]
    if clean.startswith("opening:"):
        return clean
    if clean.startswith("wall:"):
        parts = clean.split(":")
        return ":".join(parts[1:3]) if len(parts) >= 3 else clean
    if clean.startswith("floor:"):
        return clean.removeprefix("floor:")
    if clean.startswith("ceiling:"):
        return clean.removeprefix("ceiling:")
    if clean.startswith("structure:"):
        return clean.removeprefix("structure:")
    return clean


def _delete_preview_furniture_proxies(bpy, imported_objects: list) -> list:
    kept = []
    for obj in imported_objects:
        if "furniture:" in obj.name:
            bpy.data.objects.remove(obj, do_unlink=True)
        else:
            kept.append(obj)
    return kept


def _tag_objects(
    imported_objects: list,
    *,
    semantic_id: str,
    instance_id: str,
    protect: bool,
) -> None:
    for obj in imported_objects:
        if getattr(obj, "type", None) == "MESH":
            obj["render_semantic_id"] = semantic_id
            obj["render_instance_id"] = instance_id
            obj["render_protect"] = bool(protect)


def _configure_camera_and_lighting(bpy, Vector, package: dict) -> None:
    camera_cfg = package["camera"]
    camera_data = bpy.data.cameras.new("render-package-camera")
    camera_obj = bpy.data.objects.new("render-package-camera", camera_data)
    bpy.context.collection.objects.link(camera_obj)
    camera_obj.location = _world_to_blender(camera_cfg["eye"])
    target = Vector(_world_to_blender(camera_cfg["target"]))
    direction = target - Vector(camera_obj.location)
    camera_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    camera_data.angle = math.radians(float(camera_cfg["horizontal_fov_deg"]))
    camera_data.clip_start = float(camera_cfg["near_m"])
    camera_data.clip_end = float(camera_cfg["far_m"])
    bpy.context.scene.camera = camera_obj

    world = bpy.context.scene.world or bpy.data.worlds.new("render-package-world")
    bpy.context.scene.world = world
    lighting = package.get("lighting") or {}
    environment = lighting.get("environment") or {}
    color = environment.get("color") or [0.50, 0.52, 0.54]
    strength = float(environment.get("strength", 0.36))
    world.use_nodes = True
    nodes = world.node_tree.nodes
    links = world.node_tree.links
    nodes.clear()
    background = nodes.new(type="ShaderNodeBackground")
    output = nodes.new(type="ShaderNodeOutputWorld")
    background.inputs["Color"].default_value = (
        float(color[0]),
        float(color[1]),
        float(color[2]),
        1.0,
    )
    background.inputs["Strength"].default_value = strength
    links.new(background.outputs["Background"], output.inputs["Surface"])

    type_map = {
        "area": "AREA",
        "directional": "SUN",
        "point": "POINT",
        "spot": "SPOT",
    }
    for index, config in enumerate(lighting.get("lights") or [], start=1):
        light_id = str(config.get("id") or f"light-{index}")
        light_type = type_map.get(str(config.get("type") or "point").lower(), "POINT")
        light_data = bpy.data.lights.new(f"render-package-{light_id}", light_type)
        light_obj = bpy.data.objects.new(f"render-package-{light_id}", light_data)
        bpy.context.collection.objects.link(light_obj)
        position = config.get("position_world") or camera_cfg["target"]
        light_obj.location = _world_to_blender(position)
        light_data.energy = float(config.get("energy_w", 0.0))
        light_data.color = _kelvin_to_rgb(
            float(config.get("color_temperature_k", 4000.0))
        )
        if hasattr(light_data, "use_shadow"):
            light_data.use_shadow = bool(config.get("cast_shadow", False))
        if light_type == "POINT" and hasattr(light_data, "shadow_soft_size"):
            light_data.shadow_soft_size = float(config.get("radius_m", 0.25))
        if light_type == "AREA":
            light_data.size = float(config.get("size_m", 2.0))


def _dilate_protect_mask(
    mask_pixels: bytearray, width: int, height: int, radius: int = 1
) -> bytearray:
    """Apply morphological dilation to protect mask.

    For each pixel, if any pixel within radius is protected (255), mark as protected.
    This expands protected regions slightly to provide edge safety margin.
    """
    if radius <= 0:
        return mask_pixels

    # Extract alpha channel (protection value) for dilation
    protected = bytearray(width * height)
    for i in range(width * height):
        # mask_pixels is RGBA, protection is in R channel
        protected[i] = 1 if mask_pixels[i * 4] > 127 else 0

    # Dilate
    dilated = bytearray(width * height)
    for y in range(height):
        for x in range(width):
            idx = y * width + x
            # Check if current pixel or any neighbor within radius is protected
            is_protected = False
            for dy in range(-radius, radius + 1):
                for dx in range(-radius, radius + 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < height and 0 <= nx < width:
                        if protected[ny * width + nx]:
                            is_protected = True
                            break
                if is_protected:
                    break
            dilated[idx] = 1 if is_protected else 0

    # Write back to mask_pixels (RGBA format)
    result = bytearray(len(mask_pixels))
    for i in range(width * height):
        val = 255 if dilated[i] else 0
        result[i * 4] = val      # R
        result[i * 4 + 1] = val  # G
        result[i * 4 + 2] = val  # B
        result[i * 4 + 3] = 255  # A
    return result


def _ordered_camera_frame(frame):
    """Return Blender camera corners as bottom-left → top-left screen bounds.

    ``Camera.view_frame()`` returns corners in this fixed order:
    top-right, bottom-right, bottom-left, top-left.  The control-buffer raster
    loop interpolates from the bottom edge to the top edge, so make that
    conversion explicit instead of relying on a misleading tuple unpack.
    """
    top_right, bottom_right, bottom_left, top_left = frame
    return bottom_left, bottom_right, top_right, top_left


def _write_control_buffers(bpy, Vector, package: dict, output_dir: Path) -> None:
    width = int(package["camera"]["width_px"])
    height = int(package["camera"]["height_px"])
    camera = bpy.context.scene.camera
    if camera is None:
        raise RuntimeError("camera missing")
    depsgraph = bpy.context.evaluated_depsgraph_get()
    frame = camera.data.view_frame(scene=bpy.context.scene)
    bottom_left, bottom_right, top_right, top_left = _ordered_camera_frame(frame)
    semantic_id_to_code = package.get("semantic_id_to_code", {})
    instance_id_to_code = package.get("instance_id_to_code", {})
    camera_forward = camera.matrix_world.to_3x3() @ Vector((0.0, 0.0, -1.0))
    camera_forward.normalize()

    depth = bytearray()
    normal = bytearray()
    semantic = bytearray()
    instance = bytearray()
    mask_pixels = bytearray()
    for y in range(height):
        for x in range(width):
            u = (x + 0.5) / width
            v = 1.0 - ((y + 0.5) / height)
            left = bottom_left.lerp(top_left, v)
            right = bottom_right.lerp(top_right, v)
            local_target = left.lerp(right, u)
            origin = camera.matrix_world.translation
            direction = (camera.matrix_world.to_3x3() @ local_target).normalized()
            hit, location, hit_normal, _face_index, obj, _matrix = bpy.context.scene.ray_cast(
                depsgraph, origin, direction
            )
            if not hit or obj is None:
                depth.extend(struct.pack("<f", -1.0))
                # Background normal points up (0, 1, 0) as declared in manifest
                normal.extend(struct.pack("<fff", 0.0, 1.0, 0.0))
                semantic.extend(struct.pack("<I", 0))
                instance.extend(struct.pack("<I", 0))
                mask_pixels.extend((0, 0, 0, 255))
                continue
            depth_m = (Vector(location) - Vector(origin)).dot(camera_forward)
            world_normal = Vector(hit_normal).normalized()
            semantic_id = str(obj.get("render_semantic_id", _semantic_for_object_name(obj.name)))
            instance_id = str(obj.get("render_instance_id", obj.name.split(".", 1)[0]))
            depth.extend(struct.pack("<f", float(depth_m)))
            normal.extend(
                struct.pack(
                    "<fff",
                    float(world_normal.x),
                    float(world_normal.z),
                    float(-world_normal.y),
                )
            )
            semantic.extend(struct.pack("<I", int(semantic_id_to_code.get(semantic_id, 0))))
            instance.extend(struct.pack("<I", int(instance_id_to_code.get(instance_id, 0))))
            mask = 255 if bool(obj.get("render_protect", False)) else 0
            mask_pixels.extend((mask, mask, mask, 255))

    # Apply 1px dilation to protect mask as declared in manifest (protect_dilate_px=1)
    mask_pixels = _dilate_protect_mask(mask_pixels, width, height, radius=1)

    (output_dir / "depth-f32le.bin").write_bytes(bytes(depth))
    (output_dir / "normal-world-f32le.bin").write_bytes(bytes(normal))
    (output_dir / "semantic-u32le.bin").write_bytes(bytes(semantic))
    (output_dir / "instance-u32le.bin").write_bytes(bytes(instance))
    (output_dir / "protect-mask.png").write_bytes(_png_rgba(width, height, bytes(mask_pixels)))
    if width * height <= 0:
        raise RuntimeError("empty output")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else argv or [])
    if len(args) != 2:
        print("usage: blender_driver.py -- <package.json> <output_dir>", file=sys.stderr)
        return 2
    package_path = Path(args[0])
    output_dir = Path(args[1])
    staging_path = output_dir / "staged-files.json"
    package = json.loads(package_path.read_text(encoding="utf-8"))
    staging = json.loads(staging_path.read_text(encoding="utf-8"))
    bpy, Matrix, Vector = _load_blender_modules()

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    output_dir.mkdir(parents=True, exist_ok=True)

    imported_scene = _import_glb(bpy, _object_path(staging, package["render_glb"]["object_path"]))
    imported_scene = _delete_preview_furniture_proxies(bpy, imported_scene)
    material_slots = package.get("material_slots", {})
    structure_materials = {
        "floor": _make_pbr_material(
            bpy,
            "pbr-floor",
            material_slots.get("floor"),
            (0.58, 0.50, 0.42, 1.0),
            staging,
        ),
        "wall": _make_pbr_material(
            bpy,
            "pbr-wall",
            material_slots.get("wall"),
            (0.72, 0.72, 0.68, 1.0),
            staging,
        ),
        "ceiling": _make_pbr_material(
            bpy,
            "pbr-ceiling",
            material_slots.get("ceiling"),
            (0.78, 0.78, 0.76, 1.0),
            staging,
        ),
    }
    for obj in imported_scene:
        if getattr(obj, "type", None) != "MESH":
            continue
        semantic_id = _semantic_for_object_name(obj.name)
        instance_id = obj.name.split(".", 1)[0]
        protect = (
            obj.name.startswith("wall:")
            or obj.name.startswith("opening:")
            or obj.name.startswith("structure:")
        )
        _tag_objects([obj], semantic_id=semantic_id, instance_id=instance_id, protect=protect)
        slot = _material_for_structure_name(obj.name)
        if slot is not None:
            _assign_material([obj], structure_materials[slot])
    for index, instance in enumerate(package.get("instances", []), start=1):
        asset_file = instance.get("asset_file")
        matrix_values = instance.get("source_to_world_matrix")
        if not asset_file or not matrix_values:
            continue
        imported = _import_glb(bpy, _object_path(staging, asset_file["object_path"]))
        transform = _matrix_to_blender([float(v) for v in matrix_values], Matrix)
        for obj in imported:
            obj.matrix_world = transform @ obj.matrix_world
        _tag_objects(
            imported,
            semantic_id=instance["semantic_id"],
            instance_id=instance["instance_id"],
            protect=False,
        )
        furniture_material = _make_pbr_material(
            bpy,
            f"render-lod-{index:03d}",
            None,
            (
                0.45 + (index % 3) * 0.12,
                0.38 + (index % 5) * 0.06,
                0.32 + (index % 7) * 0.04,
                1.0,
            ),
            staging,
        )
        _assign_material(imported, furniture_material, replace=False)

    _configure_camera_and_lighting(bpy, Vector, package)
    scene = bpy.context.scene
    scene.render.resolution_x = int(package["camera"]["width_px"])
    scene.render.resolution_y = int(package["camera"]["height_px"])
    scene.render.film_transparent = False
    try:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    except TypeError:
        scene.render.engine = "BLENDER_EEVEE"
    lighting = package.get("lighting") or {}
    try:
        scene.view_settings.view_transform = _view_transform_for_tone_mapping(
            str(lighting.get("tone_mapping") or "aces")
        )
    except TypeError:
        scene.view_settings.view_transform = "Filmic"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = float(lighting.get("exposure", 1.0))
    scene.view_settings.gamma = 1.0
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(output_dir / "pbr_base.png")
    bpy.ops.render.render(write_still=True)
    _write_control_buffers(bpy, Vector, package, output_dir)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"blender_driver_error: {exc}", file=sys.stderr)
        raise
