"""按 RenderScene 冻结 SceneSpecSnapshot（SCENE-002）。

在 create_render_job 事务内、扣配额/写 outbox 之前调用。不改正式 RenderPipeline 消费路径。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.rendering import error_codes
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.furniture_layout import (
    kitchen_hint_from_rooms,
    layout_structure_hash,
    rebuild_fixed_items,
    solve_room_layout,
)
from app.domains.rendering.perspective import parse_camera_params, validate_user_camera_xy
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.rendering.viewport_contract import (
    CAMERA_VIEWPORT_CONTRACT_VERSION,
    SYSTEM_BEST_CAMERA_PRESET_VERSION,
    build_camera_viewport_contract,
)
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from app.domains.scenes.schemas_v2 import (
    FrozenInputContractV2,
    StyleReferenceSnapshotV1,
)
from app.domains.scenes.service import SceneSpecSnapshotService
from app.domains.scenes.validation import SceneSpecValidationError
from app.domains.styles.reference_repository import StyleReferenceAssetRepository
from app.domains.styles.reference_service import room_family_for_room
from app.domains.styles.style_kit import (
    StyleKitError,
    load_validated_style_kit,
    template_has_style_kit,
)

# 可归因于请求/选房输入的冻结错误 → HTTP 422；其余（含 scene_spec_build_failed）→ 500
CLIENT_SCENE_SPEC_FREEZE_CODES = frozenset(
    {
        "missing_structure_room_id",
        "no_safe_camera",
        "target_room_missing",
        "input_camera_invalid",
        error_codes.INPUT_VIEWPORT_MISMATCH,
    }
)


class SceneSpecFreezeError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")

    @property
    def is_client_error(self) -> bool:
        return self.code in CLIENT_SCENE_SPEC_FREEZE_CODES


def _load_override_fixed_items(
    db_session: Session,
    *,
    tenant_id: str,
    user_id: str,
    structure_snapshot: db_models.StructureSnapshot,
    structure_hash: str,
) -> tuple[dict[str, list], int]:
    """返回 (fixed_by_room, layout_revision)。hash 不匹配则忽略覆盖。"""
    override = (
        db_session.query(db_models.FurnitureLayoutOverride)
        .filter_by(
            tenant_id=tenant_id,
            user_id=user_id,
            structure_snapshot_id=structure_snapshot.id,
        )
        .one_or_none()
    )
    if override is None:
        return {}, 0
    if override.structure_hash != structure_hash:
        return {}, 0
    return rebuild_fixed_items(override.overrides), int(override.layout_revision)


def freeze_job_scenes(
    db_session: Session,
    *,
    job: db_models.RenderJob,
    structure_snapshot: db_models.StructureSnapshot,
    style_template: db_models.StyleTemplate,
    scenes: list[db_models.RenderScene],
) -> None:
    """为每个 RenderScene 构建并绑定不可变 SceneSpecSnapshot。

    失败抛 SceneSpecFreezeError / SceneSpecValidationError，由调用方保证事务回滚。
    """
    if not scenes:
        raise SceneSpecFreezeError("no_scenes", f"job {job.id} has no scenes to freeze")

    source = structure_snapshot_source(structure_snapshot)
    spatial_model = SpatialModelBuilder().build(source)
    structure_hash = layout_structure_hash(source)
    fixed_by_room, layout_revision = _load_override_fixed_items(
        db_session,
        tenant_id=job.tenant_id,
        user_id=job.user_id,
        structure_snapshot=structure_snapshot,
        structure_hash=structure_hash,
    )
    kitchen_hint = kitchen_hint_from_rooms(spatial_model.rooms)
    snapshot_service = SceneSpecSnapshotService(db_session)
    style_reference_repository = StyleReferenceAssetRepository(db_session)
    renderer_snapshot = job.renderer_config_snapshot_json
    raw_input_contract = (
        renderer_snapshot.get("input_contract")
        if isinstance(renderer_snapshot, dict)
        else None
    )

    for scene in scenes:
        if not scene.structure_room_id:
            raise SceneSpecFreezeError(
                "missing_structure_room_id",
                f"scene {scene.id} missing structure_room_id",
            )
        # 冻结路径单独精确匹配 ID，不用 select_target_room 的类型/名称/单房回退
        # （避免新建快照绑到错误房间；worker 主链仍保留原回退语义）
        target_room = next(
            (room for room in spatial_model.rooms if room.id == scene.structure_room_id),
            None,
        )
        if target_room is None:
            raise SceneSpecFreezeError(
                "target_room_missing",
                f"scene {scene.id} room {scene.structure_room_id!r} not in SpatialModel",
            )
        fixed_items = fixed_by_room.get(target_room.id) or []
        # 建单机位闸(设计「用户机位不得静默改道」):用户提交的机位在冻结前先经
        # 统一校验(有限+整段在房内+最小间距 300mm,与 preflight.check_camera /
        # camera_for_room 同一事实源);非法 → 客户端错误(→422)整单回滚,
        # 绝不把非法机位静默替换成系统默认机位再冻结——否则 worker 收到的合法
        # 默认机位掩盖了用户原始输入。布局求解后 Builder 还会增加家具/结构避障。
        user_camera_xy = parse_camera_params(scene.camera_params)
        if user_camera_xy is not None:
            camera_invalid_reason = validate_user_camera_xy(
                user_camera_xy, target_room.polygon
            )
            if camera_invalid_reason is not None:
                raise SceneSpecFreezeError(
                    "input_camera_invalid",
                    f"scene {scene.id} 用户机位非法: {camera_invalid_reason}",
                )
        try:
            layout = solve_room_layout(
                target_room,
                structure_hash=structure_hash,
                room_label=scene.room_type or target_room.name or target_room.room_type,
                layout_revision=layout_revision,
                openings=spatial_model.openings,
                fixed_items=fixed_items or None,
                kitchen_hint=kitchen_hint,
            )
            # 布局接口可能保留已退出 catalog 的旧 slot；求解器会丢弃它们。
            # 冻结时只把实际仍出现在布局中的覆盖槽位标为 user_override。
            known_slots = {item.slot_id for item in layout.items}
            user_override_slot_ids = frozenset(
                item.slot_id for item in fixed_items if item.slot_id in known_slots
            )
            style_kit_config = None
            style_kit_revision = None
            style_kit_content_hash = None
            if template_has_style_kit(style_template):
                try:
                    kit = load_validated_style_kit(style_template)
                except StyleKitError as exc:
                    raise SceneSpecFreezeError(
                        "invalid_style_kit",
                        f"style_template {style_template.id}: {exc}",
                    ) from exc
                style_kit_config = kit.model_dump(mode="python")
                style_kit_revision = style_template.style_kit_revision
                style_kit_content_hash = style_template.style_kit_content_hash
            raw_camera = scene.camera_params if isinstance(scene.camera_params, dict) else {}
            camera_preset_id = str(
                raw_camera.get("camera_preset_id")
                or (
                    f"{SYSTEM_BEST_CAMERA_PRESET_VERSION}:"
                    f"{target_room.id}:layout-{layout_revision}"
                )
            )
            viewport_contract = build_camera_viewport_contract(
                room=target_room,
                spatial_model=spatial_model,
                layout=layout,
                structure_hash=structure_hash,
                layout_revision=layout_revision,
                camera_preset_id=camera_preset_id,
                camera_xy=user_camera_xy,
                preview_asset_id=(
                    str(raw_camera["preview_asset_id"])
                    if raw_camera.get("preview_asset_id")
                    else None
                ),
                preview_content_hash=(
                    str(raw_camera["preview_content_hash"])
                    if raw_camera.get("preview_content_hash")
                    else None
                ),
            )
            submitted_version = raw_camera.get("viewport_contract_version")
            submitted_hash = raw_camera.get("camera_hash")
            if submitted_version is not None:
                if submitted_version != CAMERA_VIEWPORT_CONTRACT_VERSION:
                    raise SceneSpecFreezeError(
                        error_codes.INPUT_VIEWPORT_MISMATCH,
                        f"scene {scene.id} viewport contract version unsupported",
                    )
                if submitted_hash != viewport_contract.camera_hash:
                    raise SceneSpecFreezeError(
                        error_codes.INPUT_VIEWPORT_MISMATCH,
                        f"scene {scene.id} camera hash mismatch",
                    )
            build_input = SceneSpecBuildInput(
                structure_snapshot_id=structure_snapshot.id,
                structure_hash=structure_hash,
                spatial_model=spatial_model,
                target_room_id=target_room.id,
                furniture_layout=layout,
                style_template_id=style_template.id,
                style_template_code=style_template.code,
                style_prompt_config=style_template.prompt_config,
                style_kit_config=style_kit_config,
                style_kit_revision=style_kit_revision,
                style_kit_content_hash=style_kit_content_hash,
                camera_xy=user_camera_xy,
                viewport_contract=viewport_contract,
                output_width=viewport_contract.logical_viewport.width,
                output_height=viewport_contract.logical_viewport.height,
                user_override_slot_ids=user_override_slot_ids,
            )
            if raw_input_contract is None:
                # 历史/直接构造任务保持 V1 冻结路径，不把旧数据静默升级为 V2。
                spec = build_scene_spec(build_input)
            else:
                input_contract = FrozenInputContractV2.model_validate(
                    raw_input_contract
                )
                style_reference = None
                if input_contract.style_reference_recipe_version is not None:
                    room_family = room_family_for_room(
                        target_room.room_type,
                        target_room.name,
                    )
                    candidates = style_reference_repository.eligible_for_room(
                        tenant_id=job.tenant_id,
                        style_template_id=style_template.id,
                        room_family=room_family,
                    )
                    selected = candidates[0] if candidates else None
                    if (
                        selected is None
                        and input_contract.style_reference_mode == "required"
                    ):
                        raise SceneSpecFreezeError(
                            error_codes.INPUT_STYLE_REFERENCE_MISSING,
                            "style template "
                            f"{style_template.id} has no approved reference "
                            f"for room_family={room_family}",
                        )
                    if selected is not None:
                        style_reference = StyleReferenceSnapshotV1(
                            asset_id=selected.id,
                            revision=selected.revision,
                            content_hash=selected.content_hash,
                            object_path=selected.object_path,
                            mime_type=selected.mime_type,
                            width=selected.width,
                            height=selected.height,
                            byte_size=selected.byte_size,
                            room_family=selected.room_family,
                            status="active",
                            quality_status="approved",
                            license_status="approved",
                            license_name=selected.license_name,
                        )
                spec = build_scene_spec_v2(
                    build_input,
                    input_contract=input_contract,
                    style_name=style_template.name,
                    room_type=scene.room_type,
                    style_reference=style_reference,
                )
        except SceneSpecFreezeError:
            raise
        except SceneSpecValidationError as exc:
            raise SceneSpecFreezeError(exc.code, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 — 冻结失败必须整单回滚
            raise SceneSpecFreezeError(
                "scene_spec_build_failed",
                f"scene {scene.id}: {exc}",
            ) from exc

        row = snapshot_service.create(tenant_id=job.tenant_id, spec=spec)
        scene.scene_spec_snapshot_id = row.id

    db_session.flush()
