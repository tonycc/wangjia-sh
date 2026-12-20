"""按户型方案文档冻结单房间 SceneSpecSnapshot（RENDER-DOC，2026-10-11 新写）。

流程：结构快照 → 空间模型；方案家具 → 冻结布局；按类别绑定设计资产；
机位（用户给定或自动取景）→ 视口合同；组装 SceneSpec V2 并落库。
不求解布局，不读取旧 prepare 快照。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.plan_documents.schemas import PlanDocument
from app.domains.rendering import error_codes
from app.domains.rendering.control_maps import RoomGeometry, SpatialModel, SpatialModelBuilder
from app.domains.rendering.layout_model import FurnitureLayout, layout_structure_hash
from app.domains.rendering.perspective import CameraPlacementError, parse_camera_params
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.rendering.viewport_contract import (
    USER_SELECTED_CAMERA_PRESET_VERSION,
    build_camera_viewport_contract,
)
from app.domains.scenes.document_layout import (
    UNRENDERABLE_ROOM_TYPES,
    DocumentLayoutError,
    document_room_layout,
    match_document_room,
)
from app.domains.scenes.document_spatial import (
    document_has_geometry,
    document_structure_hash,
    spatial_model_from_document,
)
from app.domains.scenes.plan_assets import bind_layout_assets
from app.domains.scenes.plan_camera import NoCameraError, auto_camera, auto_cameras
from app.domains.scenes.plan_scene_builder import (
    PlanSceneInput,
    PlanStyle,
    build_plan_scene_spec,
)
from app.domains.scenes.schemas import ValueSource
from app.domains.scenes.schemas_v2 import FrozenInputContractV2, StyleReferenceSnapshotV1
from app.domains.scenes.service import SceneSpecSnapshotService
from app.domains.scenes.validation import SceneSpecValidationError
from app.domains.styles.reference_repository import StyleReferenceAssetRepository
from app.domains.styles.reference_service import room_family_for_room
from app.domains.styles.style_kit import (
    StyleKitError,
    load_validated_style_kit,
    template_has_style_kit,
)


class DocumentFreezeError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class DocumentRoomContext:
    """一次建单内解析出的结构、目标房间与冻结布局。"""

    spatial_model: SpatialModel
    structure_hash: str
    room: RoomGeometry
    room_type_code: str  # 编辑器房型（living/bedroom/...）
    layout: FurnitureLayout


def resolve_document_room(
    structure_snapshot: db_models.StructureSnapshot,
    document: PlanDocument,
    document_room_id: str,
    *,
    custom_asset_bindings: dict[str, str] | None = None,
    builtin_asset_bindings: dict[str, str] | None = None,
    mismatched_presets: frozenset[tuple[str, str]] = frozenset(),
) -> DocumentRoomContext:
    if document_has_geometry(document):
        doc_room = document.rooms.get(document_room_id)
        if doc_room is None:
            raise DocumentFreezeError(
                "document_room_missing", f"方案中没有房间 {document_room_id}"
            )
        if doc_room.type in UNRENDERABLE_ROOM_TYPES:
            raise DocumentFreezeError(
                "document_room_unrenderable", f"房间类型 {doc_room.type} 不支持出图"
            )
        spatial_model = spatial_model_from_document(document)
        structure_hash = document_structure_hash(document)
        room = next((r for r in spatial_model.rooms if r.id == document_room_id), None)
        if room is None:
            try:
                room = match_document_room(document, spatial_model, document_room_id)
            except DocumentLayoutError as exc:
                raise DocumentFreezeError(exc.code, exc.message) from exc
    else:
        source = structure_snapshot_source(structure_snapshot)
        spatial_model = SpatialModelBuilder().build(source)
        structure_hash = layout_structure_hash(source)
        try:
            room = match_document_room(document, spatial_model, document_room_id)
        except DocumentLayoutError as exc:
            raise DocumentFreezeError(exc.code, exc.message) from exc
    layout = document_room_layout(
        document,
        room,
        structure_hash=structure_hash,
        custom_asset_bindings=custom_asset_bindings,
        builtin_asset_bindings=builtin_asset_bindings,
        mismatched_presets=mismatched_presets,
    )
    return DocumentRoomContext(
        spatial_model=spatial_model,
        structure_hash=structure_hash,
        room=room,
        room_type_code=document.rooms[document_room_id].type,
        layout=layout,
    )


def auto_camera_params(context: DocumentRoomContext) -> dict:
    try:
        camera = auto_camera(
            context.room, context.spatial_model, context.layout, context.room_type_code
        )
    except NoCameraError as exc:
        raise DocumentFreezeError("no_safe_camera", str(exc)) from exc
    return camera.params()


def auto_camera_candidates(context: DocumentRoomContext, limit: int) -> list[dict]:
    """「换个角度」候选机位参数；第一个与 auto_camera_params 相同。"""
    try:
        cameras = auto_cameras(
            context.room, context.spatial_model, context.layout, context.room_type_code,
            limit=limit,
        )
    except NoCameraError as exc:
        raise DocumentFreezeError("no_safe_camera", str(exc)) from exc
    return [camera.params() for camera in cameras]


def _style(template: db_models.StyleTemplate) -> PlanStyle:
    kit = revision = digest = None
    if template_has_style_kit(template):
        try:
            kit = load_validated_style_kit(template).model_dump(mode="python")
        except StyleKitError as exc:
            raise DocumentFreezeError(
                "invalid_style_kit", f"style_template {template.id}: {exc}"
            ) from exc
        revision, digest = template.style_kit_revision, template.style_kit_content_hash
    return PlanStyle(
        template_id=template.id,
        code=template.code,
        name=template.name,
        prompt_config=template.prompt_config,
        kit_config=kit,
        kit_revision=revision,
        kit_content_hash=digest,
    )


def _style_reference(
    db_session: Session,
    *,
    tenant_id: str,
    template: db_models.StyleTemplate,
    room: RoomGeometry,
    contract: FrozenInputContractV2,
) -> StyleReferenceSnapshotV1 | None:
    if contract.style_reference_recipe_version is None:
        return None
    room_family = room_family_for_room(room.room_type, room.name)
    candidates = StyleReferenceAssetRepository(db_session).eligible_for_room(
        tenant_id=tenant_id, style_template_id=template.id, room_family=room_family
    )
    if not candidates:
        if contract.style_reference_mode == "required":
            raise DocumentFreezeError(
                error_codes.INPUT_STYLE_REFERENCE_MISSING,
                f"风格 {template.id} 没有 room_family={room_family} 的已审参考图",
            )
        return None
    chosen = candidates[0]
    return StyleReferenceSnapshotV1(
        asset_id=chosen.id,
        revision=chosen.revision,
        content_hash=chosen.content_hash,
        object_path=chosen.object_path,
        mime_type=chosen.mime_type,
        width=chosen.width,
        height=chosen.height,
        byte_size=chosen.byte_size,
        room_family=chosen.room_family,
        status="active",
        quality_status="approved",
        license_status="approved",
        license_name=chosen.license_name,
    )


def _camera(scene: db_models.RenderScene) -> tuple[tuple, float, float, float, ValueSource]:
    params = scene.camera_params if isinstance(scene.camera_params, dict) else {}
    camera_xy = parse_camera_params(params)
    try:
        heights = (
            float(params["eye_height_mm"]),
            float(params["target_height_mm"]),
            float(params["fov_horizontal_deg"]),
        )
    except (KeyError, TypeError, ValueError):
        camera_xy = None
    if camera_xy is None:
        raise DocumentFreezeError("input_camera_required", f"scene {scene.id} 缺少完整机位")
    source = (
        ValueSource.SYSTEM_DEFAULT if params.get("selection_mode") == "auto"
        else ValueSource.USER_OVERRIDE
    )
    return camera_xy, *heights, source


def freeze_document_scene(
    db_session: Session,
    *,
    job: db_models.RenderJob,
    structure_snapshot: db_models.StructureSnapshot,
    style_template: db_models.StyleTemplate,
    scene: db_models.RenderScene,
    context: DocumentRoomContext,
) -> db_models.SceneSpecSnapshot:
    """为单个方案房间场景构建并绑定不可变 SceneSpecSnapshot；失败由调用方回滚。"""
    try:
        contract = FrozenInputContractV2.model_validate(
            (job.renderer_config_snapshot_json or {}).get("input_contract")
        )
    except Exception as exc:
        raise DocumentFreezeError(
            "scene_spec_build_failed", f"job {job.id} 冻结 input_contract 非法: {exc}"
        ) from exc
    camera_xy, eye_mm, target_mm, fov, camera_source = _camera(scene)
    room, layout = context.room, context.layout
    try:
        viewport = build_camera_viewport_contract(
            room=room,
            spatial_model=context.spatial_model,
            layout=layout,
            structure_hash=context.structure_hash,
            layout_revision=layout.layout_revision,
            camera_preset_id=f"{USER_SELECTED_CAMERA_PRESET_VERSION}:{room.id}",
            camera_xy=camera_xy,
            eye_height_mm=eye_mm,
            target_height_mm=target_mm,
            fov_horizontal_deg=fov,
        )
    except CameraPlacementError as exc:
        raise DocumentFreezeError("input_camera_invalid", f"scene {scene.id}: {exc}") from exc
    try:
        spec = build_plan_scene_spec(
            PlanSceneInput(
                structure_snapshot_id=structure_snapshot.id,
                structure_hash=context.structure_hash,
                spatial_model=context.spatial_model,
                room=room,
                room_type=scene.room_type,
                layout=layout,
                viewport=viewport,
                camera_source=camera_source,
                input_contract=contract,
                style=_style(style_template),
                bindings=bind_layout_assets(
                    db_session,
                    tenant_id=job.tenant_id,
                    style_template_id=style_template.id,
                    room_type_code=context.room_type_code,
                    layout=layout,
                ),
                style_reference=_style_reference(
                    db_session,
                    tenant_id=job.tenant_id,
                    template=style_template,
                    room=room,
                    contract=contract,
                ),
            )
        )
    except DocumentFreezeError:
        raise
    except SceneSpecValidationError as exc:
        raise DocumentFreezeError(exc.code, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — 冻结失败必须整单回滚
        raise DocumentFreezeError("scene_spec_build_failed", f"scene {scene.id}: {exc}") from exc
    row = SceneSpecSnapshotService(db_session).create(tenant_id=job.tenant_id, spec=spec)
    scene.scene_spec_snapshot_id = row.id
    db_session.flush()
    return row
