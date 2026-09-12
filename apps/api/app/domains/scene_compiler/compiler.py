"""纯 SceneCompiler：生成供预览和后续 AI 控制图复用的确定性场景产物。"""

from __future__ import annotations

from dataclasses import dataclass

from app.domains.scene_compiler.assets import ReadyDesignAsset, resolve_furniture_bindings
from app.domains.scene_compiler.binding_context import BindingResolverContextV2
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
    PreviewManifestV1,
)
from app.domains.scene_compiler.spatial_context import normalize_spatial_context
from app.domains.scenes.schemas_v2 import SceneSpecV2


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


def _effective_resolver_context_hash(
    spec: SceneSpecV2,
    context: BindingResolverContextV2,
) -> str:
    target = next(room for room in spec.structure.rooms if room.is_target)
    contexts = [
        normalize_spatial_context(
            room_id=target.id,
            room_type=getattr(item, "room_type_code", None) or target.room_type,
            zone_id=getattr(item, "zone_id", None),
            zone_type=getattr(item, "zone_type_code", None),
            condition_source="scene_spec",
            condition_version=getattr(item, "spatial_context_hash", None) or "unknown",
        )
        for item in spec.design.furniture_instances
    ]
    if not contexts:
        contexts = [
            normalize_spatial_context(
                room_id=target.id,
                room_type=target.room_type,
                condition_source="scene_spec",
                condition_version="unknown",
            )
        ]
    return context.with_spatial_contexts(contexts).resolver_context_hash


def compute_compile_input_hash_for_drift(
    spec: SceneSpecV2,
    *,
    ready_assets: list[ReadyDesignAsset],
    context: BindingResolverContextV2,
) -> str:
    """按编译器相同口径重算完整 compile_input_hash（缓存漂移校验用）。

    仅比对 asset_bindings_hash 会漏掉 context-only 漂移：category_map/name_hints/
    StyleKit 变化但仍选中同一资产时，resolver_context_hash 与 compile_input_hash
    已变，却复用旧 manifest。此处重算含 resolver_context_hash 的完整输入哈希。
    """
    furniture_bindings, _ = resolve_furniture_bindings(
        spec,
        ready_assets=ready_assets,
        context=context,
    )
    bindings_hash = compile_bindings_hash(furniture_bindings)
    return compile_input_hash(
        scene_spec_content_hash=spec.metadata.content_hash,
        compiler_version=COMPILER_VERSION,
        geometry_rules_version=GEOMETRY_RULES_VERSION,
        asset_match_rules_version=ASSET_MATCH_RULES_VERSION,
        glb_writer_version=GLB_WRITER_VERSION,
        bindings_hash=bindings_hash,
        resolver_context_hash=_effective_resolver_context_hash(spec, context),
    )


def compile_preview_scene(
    spec: SceneSpecV2,
    *,
    ready_assets: list[ReadyDesignAsset],
    context: BindingResolverContextV2,
) -> CompileResult:
    """编译不依赖旧材质渲染链的通用空间预览。"""
    if not spec.metadata.content_hash:
        raise CompileError("missing_scene_spec_hash", "SceneSpec content_hash required")

    target = next((room for room in spec.structure.rooms if room.is_target), None)
    if target is None:
        raise CompileError("missing_target_room", "SceneSpec has no target room")

    furniture_bindings, asset_issues = resolve_furniture_bindings(
        spec,
        ready_assets=ready_assets,
        context=context,
    )
    try:
        floor = build_floor_mesh(target)
    except GeometryError as exc:
        raise CompileError(exc.code, str(exc)) from exc

    ceiling_height_mm = float(spec.structure.ceiling_height_mm.value)
    try:
        from app.domains.scene_compiler.geometry import build_ceiling_mesh

        if target.ceiling is not None:
            ceiling_height_mm = target.ceiling.height_mm
        ceiling = (
            build_ceiling_mesh(target, ceiling_height_mm=ceiling_height_mm)
            if target.ceiling is None or target.ceiling.closed else None
        )
        if ceiling is None:
            ceiling_height_mm = None
    except GeometryError:
        ceiling = None
        ceiling_height_mm = None

    wall_solids, openings, geometry_issues = build_wall_solids_and_openings(
        walls=list(spec.structure.walls),
        openings=list(spec.structure.openings),
        wall_height_mm=float(spec.structure.wall_height_mm.value),
    )
    structural_proxies = build_structural_proxies(
        list(spec.structure.structural_elements),
        wall_height_mm=float(spec.structure.wall_height_mm.value),
    )
    issues: list[CompileIssue] = [*asset_issues, *geometry_issues]
    glb = build_preview_glb(
        spec,
        floor=floor,
        ceiling=ceiling,
        wall_solids=wall_solids,
        openings=openings,
        structural_proxies=structural_proxies,
        furniture_bindings=furniture_bindings,
        ceiling_height_mm=ceiling_height_mm,
    )

    bindings_hash = compile_bindings_hash(furniture_bindings)
    input_hash = compile_input_hash(
        scene_spec_content_hash=spec.metadata.content_hash,
        compiler_version=COMPILER_VERSION,
        geometry_rules_version=GEOMETRY_RULES_VERSION,
        asset_match_rules_version=ASSET_MATCH_RULES_VERSION,
        glb_writer_version=GLB_WRITER_VERSION,
        bindings_hash=bindings_hash,
        resolver_context_hash=_effective_resolver_context_hash(spec, context),
    )
    camera = spec.presentation.camera
    instances_by_slot = {item.slot_id: item for item in spec.design.furniture_instances}
    manifest_nodes = []
    for node in glb.nodes:
        item = instances_by_slot.get(node.semantic_id)
        if node.kind == "furniture_proxy" and item is not None:
            node = node.model_copy(update={
                "group_id": item.group_id,
                "parent_slot_id": item.parent_slot_id,
                "seat_index": item.seat_index,
                "dining_rule_version": item.dining_rule_version,
            })
        manifest_nodes.append(node)
    manifest = PreviewManifestV1(
        compiler_version=COMPILER_VERSION,
        scene_spec_content_hash=spec.metadata.content_hash,
        compile_input_hash=input_hash,
        glb_content_hash=glb.content_hash,
        glb_byte_size=len(glb.glb_bytes),
        asset_bindings_hash=bindings_hash,
        furniture_bindings=sorted(furniture_bindings, key=lambda binding: binding.slot_id),
        nodes=manifest_nodes,
        issues=sorted(
            issues,
            key=lambda issue: (issue.code, issue.subject_id or "", issue.message),
        ),
        camera={
            "eye_mm": [camera.eye_mm.x, camera.eye_mm.y, camera.eye_mm.z],
            "target_mm": [camera.target_mm.x, camera.target_mm.y, camera.target_mm.z],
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

    canonical_json = manifest_canonical_json(manifest)
    return CompileResult(
        glb_bytes=glb.glb_bytes,
        glb_content_hash=glb.content_hash,
        manifest=manifest,
        manifest_canonical_json=canonical_json,
        manifest_content_hash=manifest_content_hash(manifest),
    )
