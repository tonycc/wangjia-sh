"""纯 SceneCompiler：不读 DB/时间/随机/网络。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from app.domains.scene_compiler.assets import (
    ReadyDesignAsset,
    ReadyPbrMaterial,
    resolve_furniture_bindings,
    resolve_material_bindings,
)
from app.domains.scene_compiler.canonical import (
    compile_bindings_hash,
    compile_input_hash,
    manifest_content_hash,
)
from app.domains.scene_compiler.geometry import (
    GeometryError,
    build_floor_mesh,
    build_structural_proxies,
    build_wall_solids_and_openings,
)
from app.domains.scene_compiler.glb import build_preview_glb
from app.domains.scene_compiler.schemas import (
    ASSET_MATCH_RULES_VERSION,
    COMPILER_VERSION,
    GEOMETRY_RULES_VERSION,
    GLB_WRITER_VERSION,
    CompileIssue,
    CompileIssueCode,
    PreviewManifestV1,
)
from app.domains.scenes.schemas import SceneSpecV1
from app.integrations.scene_renderer.base import (
    RenderCameraV1,
    RenderExpectedV1,
    RenderFileRefV1,
    RenderInstanceV1,
    RenderLightingV1,
    RenderMaterialSlotV1,
    RenderScenePackageV1,
    Vec3V1,
)
from app.integrations.scene_renderer.base import (
    package_canonical_json as render_package_canonical_json,
)
from app.integrations.scene_renderer.base import (
    package_content_hash as render_package_content_hash,
)


class CompileError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class CompileResult:
    glb_bytes: bytes
    glb_content_hash: str
    manifest: PreviewManifestV1
    manifest_canonical_json: str
    manifest_content_hash: str


@dataclass(frozen=True)
class RenderCompileResult:
    glb_bytes: bytes
    glb_content_hash: str
    package: RenderScenePackageV1
    package_canonical_json: str
    package_content_hash: str


def compile_preview_scene(
    spec: SceneSpecV1,
    *,
    ready_assets: list[ReadyDesignAsset],
    ready_materials: list[ReadyPbrMaterial] | None = None,
) -> CompileResult:
    if not spec.metadata.content_hash:
        raise CompileError("missing_scene_spec_hash", "SceneSpec content_hash required")

    target = next((r for r in spec.structure.rooms if r.is_target), None)
    if target is None:
        raise CompileError("missing_target_room", "SceneSpec has no target room")

    style_kit: dict[str, Any] | None = spec.design.style_kit
    furniture_bindings, asset_issues = resolve_furniture_bindings(
        spec, ready_assets=ready_assets, style_kit=style_kit
    )
    material_bindings, material_issues = resolve_material_bindings(
        style_kit, ready_materials=ready_materials or []
    )

    try:
        floor = build_floor_mesh(target)
    except GeometryError as exc:
        raise CompileError(exc.code, str(exc)) from exc

    wall_height = float(spec.structure.wall_height_mm.value)

    # Build ceiling mesh using ceiling_height_mm from SceneSpec
    # This is the authoritative ceiling height, which may differ from wall height
    ceiling_height = float(spec.structure.ceiling_height_mm.value)
    try:
        from app.domains.scene_compiler.geometry import build_ceiling_mesh
        ceiling = build_ceiling_mesh(target, ceiling_height_mm=ceiling_height)
    except GeometryError:
        # Ceiling generation failed; continue without ceiling (non-fatal)
        ceiling = None
        ceiling_height = None

    wall_solids, openings, geom_issues = build_wall_solids_and_openings(
        walls=list(spec.structure.walls),
        openings=list(spec.structure.openings),
        wall_height_mm=wall_height,
    )
    structural_proxies = build_structural_proxies(
        list(spec.structure.structural_elements),
        wall_height_mm=wall_height,
    )
    issues: list[CompileIssue] = [*asset_issues, *material_issues, *geom_issues]

    # Build material slot dimensions for UV tiling
    # Convert mm to meters for GLB
    material_slot_dimensions: dict[str, tuple[float | None, float | None]] = {}
    for binding in material_bindings:
        width_m = binding.physical_width_mm * 0.001 if binding.physical_width_mm else None
        height_m = binding.physical_height_mm * 0.001 if binding.physical_height_mm else None
        material_slot_dimensions[binding.slot] = (width_m, height_m)

    glb = build_preview_glb(
        spec,
        floor=floor,
        ceiling=ceiling,
        wall_solids=wall_solids,
        openings=openings,
        structural_proxies=structural_proxies,
        furniture_bindings=furniture_bindings,
        ceiling_height_mm=ceiling_height,
        material_slot_dimensions=material_slot_dimensions,
    )

    bindings_hash = compile_bindings_hash(furniture_bindings, material_bindings)
    input_hash = compile_input_hash(
        scene_spec_content_hash=spec.metadata.content_hash,
        compiler_version=COMPILER_VERSION,
        geometry_rules_version=GEOMETRY_RULES_VERSION,
        asset_match_rules_version=ASSET_MATCH_RULES_VERSION,
        glb_writer_version=GLB_WRITER_VERSION,
        bindings_hash=bindings_hash,
    )

    camera = spec.presentation.camera
    manifest = PreviewManifestV1(
        scene_spec_content_hash=spec.metadata.content_hash,
        compile_input_hash=input_hash,
        glb_content_hash=glb.content_hash,
        glb_byte_size=len(glb.glb_bytes),
        asset_bindings_hash=bindings_hash,
        furniture_bindings=sorted(furniture_bindings, key=lambda b: b.slot_id),
        material_bindings=sorted(material_bindings, key=lambda b: b.slot),
        nodes=glb.nodes,
        issues=sorted(issues, key=lambda i: (i.code, i.subject_id or "", i.message)),
        camera={
            "eye_mm": [camera.eye_mm.x, camera.eye_mm.y, camera.eye_mm.z],
            "target_mm": [
                camera.target_mm.x,
                camera.target_mm.y,
                camera.target_mm.z,
            ],
            "up": [camera.up.x, camera.up.y, camera.up.z],
            "fov_horizontal_deg": float(camera.fov_horizontal_deg.value),
            "near_mm": float(camera.near_mm.value),
            "far_mm": float(camera.far_mm.value),
            "output_width": spec.presentation.output_size.width,
            "output_height": spec.presentation.output_size.height,
        },
        target_room_id=target.id,
    )
    from app.domains.scene_compiler.canonical import manifest_canonical_json

    canonical = manifest_canonical_json(manifest)
    return CompileResult(
        glb_bytes=glb.glb_bytes,
        glb_content_hash=glb.content_hash,
        manifest=manifest,
        manifest_canonical_json=canonical,
        manifest_content_hash=manifest_content_hash(manifest),
    )


def compile_render_scene_package(
    spec: SceneSpecV1,
    *,
    tenant_id: str,
    render_job_id: str,
    render_scene_id: str,
    scene_spec_snapshot_id: str,
    render_artifact_id: str,
    render_glb_object_path: str,
    render_manifest_object_path: str,
    ready_assets: list[ReadyDesignAsset],
    ready_materials: list[Any] | None = None,
) -> RenderCompileResult:
    """Compile a strict production render package.

    Preview may carry unresolved placeholders; render packages must be complete and
    content-addressable before a renderer process can start.
    """
    preview = compile_preview_scene(
        spec, ready_assets=ready_assets, ready_materials=ready_materials
    )
    if preview.manifest.issues:
        first = preview.manifest.issues[0]
        raise CompileError(first.code, first.message)

    assets_by_id = {asset.id: asset for asset in ready_assets}
    furniture_by_slot = {
        item.slot_id: item for item in spec.design.furniture_instances
    }
    instances: list[RenderInstanceV1] = []
    expected_semantic_ids: list[str] = []
    expected_instance_ids: list[str] = []
    assets: list[RenderFileRefV1] = []
    material_slots: dict[str, RenderMaterialSlotV1] = {}
    for binding in sorted(preview.manifest.material_bindings, key=lambda b: b.slot):
        if binding.status != "resolved" or not binding.texture_set_hash:
            raise CompileError(
                CompileIssueCode.PBR_UNRESOLVED.value,
                f"PBR material for slot {binding.slot} is unresolved",
            )
        material_slots[binding.slot] = RenderMaterialSlotV1(
            slot=binding.slot,
            texture_set_hash=binding.texture_set_hash,
            content_version=binding.content_version or "unknown",
            base_color=_pbr_texture_file_ref(binding, "base_color"),
            normal=_pbr_texture_file_ref(binding, "normal"),
            roughness=_pbr_texture_file_ref(binding, "roughness"),
            metallic=_pbr_texture_file_ref(binding, "metallic"),
            ao=_pbr_texture_file_ref(binding, "ao"),
            physical_width_m=(
                binding.physical_width_mm * 0.001
                if binding.physical_width_mm is not None
                else None
            ),
            physical_height_m=(
                binding.physical_height_mm * 0.001
                if binding.physical_height_mm is not None
                else None
            ),
            render_params=(
                dict(binding.render_params) if binding.render_params is not None else {}
            ),
        )

    structure_semantic_ids: set[str] = set()
    structure_instance_ids: set[str] = set()
    for node in preview.manifest.nodes:
        if node.kind in {"floor", "ceiling", "wall_solid", "opening_proxy", "structure_proxy"}:
            semantic_id = (
                f"opening:{node.semantic_id}"
                if node.kind == "opening_proxy"
                else node.semantic_id
            )
            instance_id = node.glb_node_name
            structure_semantic_ids.add(semantic_id)
            structure_instance_ids.add(instance_id)
            instances.append(
                RenderInstanceV1(
                    semantic_id=semantic_id,
                    instance_id=instance_id,
                    kind="opening" if node.kind == "opening_proxy" else "structure",
                    required=False,
                    extras={
                        "glb_node_name": node.glb_node_name,
                        "source_kind": node.kind,
                        "protect": node.kind
                        in {"wall_solid", "opening_proxy", "structure_proxy"},
                    },
                )
            )

    for binding in sorted(preview.manifest.furniture_bindings, key=lambda b: b.slot_id):
        if binding.status != "resolved" or not binding.design_asset_id:
            raise CompileError(
                CompileIssueCode.REQUIRED_ASSET_UNRESOLVED.value,
                f"furniture {binding.slot_id} is unresolved",
            )
        item = furniture_by_slot.get(binding.slot_id)
        asset = assets_by_id.get(binding.design_asset_id)
        if item is None or asset is None:
            raise CompileError(
                CompileIssueCode.REQUIRED_ASSET_UNRESOLVED.value,
                f"furniture {binding.slot_id} has no authoritative source",
            )
        if binding.render_lod is None:
            raise CompileError(
                CompileIssueCode.REQUIRED_ASSET_UNRESOLVED.value,
                f"furniture {binding.slot_id} has no render LOD",
            )
        source_to_canonical = _required_matrix(
            asset.source_to_canonical_matrix,
            code=CompileIssueCode.REQUIRED_ASSET_CANONICAL_INCOMPLETE,
            subject=binding.slot_id,
        )
        bounds_min, bounds_max = _canonical_bounds(asset.canonical_bounds, binding.slot_id)
        canonical_to_world = _canonical_to_world_matrix(item)
        source_to_world = _mat4_mul(canonical_to_world, source_to_canonical)
        forward = _forward_world(item.orientation_deg)
        asset_file = _render_lod_file_ref(
            binding.render_lod.uri,
            binding.render_lod.content_hash,
            byte_size=binding.render_lod.byte_size,
            license_id=binding.render_lod.license_id,
            quality_version=binding.render_lod.quality_version,
        )
        assets.append(asset_file)
        semantic_id = f"furniture:{binding.slot_id}"
        instance_id = f"furniture:{binding.slot_id}"
        expected_semantic_ids.append(semantic_id)
        expected_instance_ids.append(instance_id)
        instances.append(
            RenderInstanceV1(
                semantic_id=semantic_id,
                instance_id=instance_id,
                kind="furniture",
                required=True,
                asset_file=asset_file,
                canonical_frame_version=asset.canonical_frame_version,
                source_to_canonical_matrix=list(source_to_canonical),
                canonical_to_world_matrix=list(canonical_to_world),
                source_to_world_matrix=list(source_to_world),
                forward_world=Vec3V1(x=forward[0], y=forward[1], z=forward[2]),
                canonical_bounds_min_m=Vec3V1(
                    x=bounds_min[0], y=bounds_min[1], z=bounds_min[2]
                ),
                canonical_bounds_max_m=Vec3V1(
                    x=bounds_max[0], y=bounds_max[1], z=bounds_max[2]
                ),
            )
        )

    camera = spec.presentation.camera
    package = RenderScenePackageV1(
        tenant_id=tenant_id,
        render_job_id=render_job_id,
        render_scene_id=render_scene_id,
        target_room_id=preview.manifest.target_room_id,
        scene_spec_snapshot_id=scene_spec_snapshot_id,
        scene_spec_content_hash=preview.manifest.scene_spec_content_hash,
        compiler_version=preview.manifest.compiler_version,
        geometry_rules_version=preview.manifest.geometry_rules_version,
        asset_match_rules_version=preview.manifest.asset_match_rules_version,
        compile_input_hash=preview.manifest.compile_input_hash,
        render_artifact_id=render_artifact_id,
        render_glb=RenderFileRefV1(
            object_path=render_glb_object_path,
            sha256=preview.glb_content_hash,
            byte_size=len(preview.glb_bytes),
            content_type="model/gltf-binary",
            kind="render_glb",
        ),
        manifest_object=RenderFileRefV1(
            object_path=render_manifest_object_path,
            sha256="0" * 64,
            byte_size=0,
            content_type="application/json",
            kind="manifest",
        ),
        camera=RenderCameraV1(
            eye=Vec3V1(
                x=camera.eye_mm.x * 0.001,
                y=camera.eye_mm.y * 0.001,
                z=camera.eye_mm.z * 0.001,
            ),
            target=Vec3V1(
                x=camera.target_mm.x * 0.001,
                y=camera.target_mm.y * 0.001,
                z=camera.target_mm.z * 0.001,
            ),
            up=Vec3V1(x=camera.up.x, y=camera.up.y, z=camera.up.z),
            horizontal_fov_deg=float(camera.fov_horizontal_deg.value),
            near_m=float(camera.near_mm.value) * 0.001,
            far_m=float(camera.far_mm.value) * 0.001,
            width_px=spec.presentation.output_size.width,
            height_px=spec.presentation.output_size.height,
        ),
        lighting=RenderLightingV1(
            rig_id="stylekit-default",
            exposure=1.0,
            color_space="srgb",
            tone_mapping="filmic",
        ),
        material_slots=material_slots,
        assets=assets,
        instances=instances,
        expected=RenderExpectedV1(
            visible_semantic_ids=sorted(
                [*structure_semantic_ids, *expected_semantic_ids]
            ),
            visible_instance_ids=sorted(
                [*structure_instance_ids, *expected_instance_ids]
            ),
            required_furniture_instance_ids=expected_instance_ids,
        ),
        semantic_id_to_code={
            semantic_id: index + 1
            for index, semantic_id in enumerate(
                sorted([*structure_semantic_ids, *expected_semantic_ids])
            )
        },
        instance_id_to_code={
            instance_id: index + 1
            for index, instance_id in enumerate(
                sorted([*structure_instance_ids, *expected_instance_ids])
            )
        },
        protect_mask_rule_version="protect-v1",
        package_tool_version="render-package-v1",
    )
    package = _stamp_render_package(package)
    return RenderCompileResult(
        glb_bytes=preview.glb_bytes,
        glb_content_hash=preview.glb_content_hash,
        package=package,
        package_canonical_json=package_canonical_json(package),
        package_content_hash=package.package_content_hash or package_content_hash(package),
    )


def package_canonical_json(package: RenderScenePackageV1) -> str:
    return render_package_canonical_json(package)


def package_content_hash(package: RenderScenePackageV1) -> str:
    return render_package_content_hash(package)


def _stamp_render_package(package: RenderScenePackageV1) -> RenderScenePackageV1:
    package_hash = package_content_hash(package)
    last_size = -1
    stamped = package
    for _ in range(4):
        manifest_object = stamped.manifest_object.model_copy(
            update={"sha256": package_hash, "byte_size": max(last_size, 0)}
        )
        stamped = stamped.model_copy(
            update={
                "manifest_object": manifest_object,
                "package_content_hash": package_hash,
            }
        )
        size = len(package_canonical_json(stamped).encode("utf-8"))
        if size == last_size:
            return stamped
        last_size = size
    manifest_object = stamped.manifest_object.model_copy(
        update={"sha256": package_hash, "byte_size": last_size}
    )
    return stamped.model_copy(
        update={"manifest_object": manifest_object, "package_content_hash": package_hash}
    )


def _render_lod_file_ref(
    object_path: str,
    content_hash: str,
    *,
    byte_size: int,
    license_id: str,
    quality_version: str,
) -> RenderFileRefV1:
    try:
        return RenderFileRefV1(
            object_path=object_path,
            sha256=content_hash,
            byte_size=byte_size,
            content_type="model/gltf-binary",
            kind="render_lod",
            license_id=license_id,
            quality_version=quality_version,
        )
    except ValueError as exc:
        raise CompileError(
            CompileIssueCode.REQUIRED_ASSET_OBJECT_PATH_INVALID.value,
            str(exc),
        ) from exc


def _pbr_texture_file_ref(binding, texture_name: str) -> RenderFileRefV1 | None:
    uri = getattr(binding, f"{texture_name}_uri", None)
    if not uri:
        return None
    render_params = dict(binding.render_params) if binding.render_params else {}
    texture_files = render_params.get("texture_files")
    if not isinstance(texture_files, dict):
        texture_files = render_params.get("textures")
    meta = texture_files.get(texture_name) if isinstance(texture_files, dict) else None
    if not isinstance(meta, dict):
        raise CompileError(
            CompileIssueCode.PBR_UNRESOLVED.value,
            f"PBR texture {binding.slot}.{texture_name} missing frozen hash/size metadata",
        )
    sha256 = str(meta.get("sha256") or meta.get("content_hash") or "")
    byte_size = meta.get("byte_size")
    try:
        byte_size_int = int(byte_size)
    except (TypeError, ValueError) as exc:
        raise CompileError(
            CompileIssueCode.PBR_UNRESOLVED.value,
            f"PBR texture {binding.slot}.{texture_name} has invalid frozen metadata",
        ) from exc
    if len(sha256) != 64 or byte_size_int <= 0:
        raise CompileError(
            CompileIssueCode.PBR_UNRESOLVED.value,
            f"PBR texture {binding.slot}.{texture_name} has invalid frozen metadata",
        )
    try:
        return RenderFileRefV1(
            object_path=str(uri),
            sha256=sha256,
            byte_size=byte_size_int,
            content_type=str(meta.get("content_type") or _texture_content_type(str(uri))),
            kind="pbr_texture",
            license_id=(
                str(meta["license_id"])
                if meta.get("license_id") is not None
                else None
            ),
            quality_version=(
                str(meta["quality_version"])
                if meta.get("quality_version") is not None
                else None
            ),
        )
    except (TypeError, ValueError) as exc:
        raise CompileError(
            CompileIssueCode.PBR_UNRESOLVED.value,
            f"PBR texture {binding.slot}.{texture_name} has invalid object ref: {exc}",
        ) from exc


def _texture_content_type(object_path: str) -> str:
    lowered = object_path.lower()
    if lowered.endswith(".png"):
        return "image/png"
    if lowered.endswith(".jpg") or lowered.endswith(".jpeg"):
        return "image/jpeg"
    if lowered.endswith(".webp"):
        return "image/webp"
    return "application/octet-stream"


def _required_matrix(
    value: tuple[float, ...] | None,
    *,
    code: CompileIssueCode,
    subject: str,
) -> tuple[float, ...]:
    if value is None or len(value) != 16:
        raise CompileError(code.value, f"{subject} missing 4x4 canonical matrix")
    if not all(math.isfinite(v) for v in value):
        raise CompileError(code.value, f"{subject} canonical matrix contains non-finite")
    return value


def _canonical_bounds(
    bounds: dict[str, Any] | None, subject: str
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    if not isinstance(bounds, dict):
        raise CompileError(
            CompileIssueCode.REQUIRED_ASSET_CANONICAL_INCOMPLETE.value,
            f"{subject} missing canonical bounds",
        )
    try:
        raw_min = bounds["min_m"]
        raw_max = bounds["max_m"]
        min_v = tuple(float(raw_min[key]) for key in ("x", "y", "z"))
        max_v = tuple(float(raw_max[key]) for key in ("x", "y", "z"))
    except Exception as exc:  # noqa: BLE001
        raise CompileError(
            CompileIssueCode.REQUIRED_ASSET_CANONICAL_INCOMPLETE.value,
            f"{subject} invalid canonical bounds",
        ) from exc
    if not all(math.isfinite(v) for v in (*min_v, *max_v)):
        raise CompileError(
            CompileIssueCode.REQUIRED_ASSET_CANONICAL_INCOMPLETE.value,
            f"{subject} canonical bounds contain non-finite",
        )
    return min_v, max_v


def _canonical_to_world_matrix(item) -> tuple[float, ...]:
    yaw = math.radians(float(item.orientation_deg))
    c = math.cos(yaw)
    s = math.sin(yaw)
    tx = float(item.world_x_mm) * 0.001
    tz = float(item.world_z_mm) * 0.001
    return (
        c,
        0.0,
        s,
        tx,
        0.0,
        1.0,
        0.0,
        0.0,
        -s,
        0.0,
        c,
        tz,
        0.0,
        0.0,
        0.0,
        1.0,
    )


def _forward_world(yaw_deg: float) -> tuple[float, float, float]:
    yaw = math.radians(float(yaw_deg))
    return (math.sin(yaw), 0.0, math.cos(yaw))


def _mat4_mul(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
    return tuple(
        sum(a[row * 4 + k] * b[k * 4 + col] for k in range(4))
        for row in range(4)
        for col in range(4)
    )
