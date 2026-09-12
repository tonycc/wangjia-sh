"""按 RenderScene 冻结 SceneSpecSnapshot（SCENE-002）。

在 create_render_job 事务内、扣配额/写 outbox 之前调用。不改正式 RenderPipeline 消费路径。
"""

from __future__ import annotations

import time

from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.rendering import error_codes
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.cp_sat_layout import (
    LAYOUT_REQUEST_DEADLINE_SECONDS,
    LayoutSolverError,
)
from app.domains.rendering.device_generation import snapshot_device_generation
from app.domains.rendering.dining_generation import snapshot_dining_generation
from app.domains.rendering.dining_groups import dining_member_snapshot
from app.domains.rendering.furniture_layout import (
    LAYOUT_SOLVER_VERSION,
    align_model_dimensions_to_category,
    kitchen_hint_from_rooms,
    layout_structure_hash,
    rebuild_fixed_items,
    solve_room_layout,
)
from app.domains.rendering.furniture_model_dimensions import (
    oriented_model_dimensions,
    snapshot_model_dimensions_by_slot,
)
from app.domains.rendering.perspective import (
    CameraPlacementError,
    parse_camera_params,
    validate_user_camera,
)
from app.domains.rendering.placement_rules import PlacementResolutionError
from app.domains.rendering.placement_snapshot import (
    placement_contract_document,
    snapshot_placement_evidence_by_slot,
)
from app.domains.rendering.sofa_geometry import snapshot_sofa_geometry, validate_sofa_source_records
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.rendering.supplemental_generation import snapshot_supplemental_generation
from app.domains.rendering.viewport_contract import (
    USER_SELECTED_CAMERA_PRESET_VERSION,
    build_camera_viewport_contract,
)
from app.domains.scene_compiler.dining_runtime import validate_dining_source_records
from app.domains.scene_compiler.placement_runtime import (
    installation_geometry_hash,
    validate_installation_source_records,
)
from app.domains.scenes.builder import (
    SceneSpecBuildInput,
    SlotArtifactRef,
    SlotAssetResolution,
)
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
        "input_camera_required",
        "no_safe_camera",
        "target_room_missing",
        "input_camera_invalid",
        "asset_binding_invalid",
        "asset_binding_stale",
        "asset_binding_incomplete",
    }
)


class SceneSpecFreezeError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        room_id: str | None = None,
        retryable: bool = False,
    ) -> None:
        self.code = code
        self.message = message
        self.room_id = room_id
        self.retryable = retryable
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
    return fixed_items_from_override(override, structure_hash)


def fixed_items_from_override(override, structure_hash: str) -> tuple[dict[str, list], int]:
    """从已读取覆盖生成求解输入，供版本摘要与求解共用同一事实。"""
    if override is None:
        return {}, 0
    if (
        override.structure_hash != structure_hash
        or override.solver_version != LAYOUT_SOLVER_VERSION
    ):
        return {}, 0
    return rebuild_fixed_items(override.overrides), int(override.layout_revision)


def _active_version_id_for_asset(asset) -> str | None:
    """资产当前生效版本 id（与 resolve_active_artifacts 同源口径）。"""
    return asset.active_version_id


def _snapshot_to_resolution(
    slot_id: str,
    asset,
    snapshot,
    *,
    resolution_source: str | None = None,
    default_orientation_deg: float | None = None,
) -> SlotAssetResolution:
    orientation = (
        float(default_orientation_deg)
        if default_orientation_deg is not None
        else float(getattr(asset, "default_orientation_deg", 0.0) or 0.0)
    )
    return SlotAssetResolution(
        asset_id=asset.id,
        design_asset_version_id=snapshot.design_asset_version_id,
        resolved=True,
        resolution_source=resolution_source,
        default_orientation_deg=orientation,
        artifacts=tuple(
            SlotArtifactRef(
                purpose=a.purpose,
                content_hash=a.content_hash or "",
                object_path=a.object_path,
                mime_type=a.mime_type or "",
                byte_size=a.byte_size,
                derivation_job_id=a.derivation_job_id,
                derivation_profile_hash=a.profile_hash,
            )
            for a in sorted(
                snapshot.artifacts.values(),
                key=lambda art: (art.purpose, art.variant, art.id),
            )
        ),
    )


def _resolve_scene_slot_bindings_from_snapshot(
    db_session: Session,
    *,
    tenant_id: str,
    layout,
    room_id: str,
    snapshot_records: list[dict],
) -> dict[str, SlotAssetResolution]:
    """按 prepare 快照 slot_bindings_json 装载本房间 resolutions（不重解析）。

    对快照钉定的 derivation_job_id 装载 artifact 快照，复核资产仍 active 且
    content_hash 未漂移（规格 §6.3 步骤 4-6）；unresolved 保持 unresolved。
    """
    from app.domains.design_assets import constants as C
    from app.domains.design_assets.active_artifacts import (
        resolve_asset_binding_snapshot,
    )
    from app.domains.design_assets.models import DesignAsset

    # 先保留该房间原始 record 列表查重（构造 dict 前），重复 slot 一律拒绝
    room_records = [rec for rec in snapshot_records if rec["room_id"] == room_id]
    raw_slot_ids = [rec["slot_id"] for rec in room_records]
    if len(raw_slot_ids) != len(set(raw_slot_ids)):
        raise SceneSpecFreezeError(
            "asset_binding_stale",
            f"room {room_id}: prepare 快照存在重复 slot，请重新 prepare",
        )
    # 未选中的记录仅用于恢复完整求解尺寸，不属于待渲染家具绑定集。
    by_slot = {rec["slot_id"]: rec for rec in room_records if rec.get("selected_in_layout", True)}
    # slot 集漂移（P1-5）：快照中该房间的 slot 集必须与当前 layout 产出的 slot 集
    # 完全一致；缺失/多余一律拒绝，不静默降级为 unresolved。
    layout_slot_ids = [item.slot_id for item in layout.items]
    if len(layout_slot_ids) != len(set(layout_slot_ids)):
        raise SceneSpecFreezeError(
            "asset_binding_stale",
            f"room {room_id}: 当前 layout 产出重复 slot，请重新 prepare",
        )
    snapshot_slot_ids = list(by_slot.keys())
    if set(layout_slot_ids) != set(snapshot_slot_ids):
        raise SceneSpecFreezeError(
            "asset_binding_stale",
            f"room {room_id}: prepare 快照 slot 集与当前 layout 不一致，请重新 prepare",
        )

    resolutions: dict[str, SlotAssetResolution] = {}
    for item in layout.items:
        slot_id = item.slot_id
        rec = by_slot.get(slot_id)
        if rec is None:
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: prepare 快照缺少空间上下文记录，请重新 prepare",
            )
        if "spatial_context_hash" in rec and rec.get("spatial_context_hash") != getattr(
            item, "spatial_context_hash", None
        ):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: 空间上下文已变化，请重新 prepare",
            )
        if "placement_contract" in rec and rec["placement_contract"] != (
            placement_contract_document(item)
        ):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: 安装合同与 prepare 不一致，请重新 prepare",
            )
        if "dining_member" in rec and rec["dining_member"] != dining_member_snapshot(item):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: 餐组关系或成员姿态已变化，请重新 prepare",
            )
        if rec["status"] != "resolved":
            # 仅快照明确记录为 unresolved 的 slot 才允许保持 unresolved
            resolutions[slot_id] = SlotAssetResolution(
                asset_id=None,
                design_asset_version_id=None,
                resolved=False,
                artifacts=(),
            )
            continue
        asset = db_session.get(DesignAsset, rec["design_asset_id"])
        if (
            asset is None
            or asset.tenant_id != tenant_id
            or getattr(asset, "deleted_at", None) is not None
            or asset.status != C.ASSET_STATUS_ACTIVE
        ):
            raise SceneSpecFreezeError(
                "asset_binding_invalid",
                f"slot {slot_id}: prepare 钉定资产 {rec['design_asset_id']} 已下线/删除，"
                "请重新 prepare",
            )
        # P1-3：以「当前生效快照」为准比对钉定记录。仅按钉定 derivation_job_id 重装载
        # 无法检测 active_version 切换或同 version 更新的成功 job（旧 token 仍冻结旧产物）。
        # 当前生效 version/job/profile/artifact 与钉定记录任一漂移 → stale，强制重新 prepare。
        snapshot = resolve_asset_binding_snapshot(db_session, asset)
        if not snapshot.resolved:
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: prepare 钉定派生任务无法装载，请重新 prepare",
            )
        # 产物身份逐项核对：version / derivation job / profile / 完整 artifact hash
        # 任一漂移 → asset_binding_stale，不允许静默进入 SceneSpec。
        if snapshot.design_asset_version_id != rec.get("design_asset_version_id"):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: 生效 design_asset_version_id 漂移，请重新 prepare",
            )
        if snapshot.derivation_job_id != rec.get("derivation_job_id"):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: 生效 derivation_job_id 漂移，请重新 prepare",
            )
        if snapshot.profile_hash != rec.get("profile_hash"):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: 生效 profile_hash 漂移，请重新 prepare",
            )
        current_hashes = {f"{p}/{v}": h for (p, v), h in snapshot.artifact_hashes().items()}
        if current_hashes != (rec.get("artifact_hashes") or {}):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: 生效 artifact hash 集漂移，请重新 prepare",
            )
        oriented_dimensions = oriented_model_dimensions(
            width_mm=rec.get("asset_width_mm"),
            depth_mm=rec.get("asset_depth_mm"),
            height_mm=rec.get("asset_height_mm"),
            default_orientation_deg=rec.get("default_orientation_deg"),
        )
        orientation_correction = (
            align_model_dimensions_to_category(item.name, oriented_dimensions)[1]
            if oriented_dimensions is not None
            else 0.0
        )
        resolutions[slot_id] = _snapshot_to_resolution(
            slot_id,
            asset,
            snapshot,
            resolution_source="prepared_snapshot",
            default_orientation_deg=(
                float(rec.get("default_orientation_deg") or 0.0) + orientation_correction
            ),
        )
    return resolutions


def freeze_job_scenes(
    db_session: Session,
    *,
    job: db_models.RenderJob,
    structure_snapshot: db_models.StructureSnapshot,
    style_template: db_models.StyleTemplate,
    scenes: list[db_models.RenderScene],
    preparation_snapshot: db_models.RenderBindingPreparationSnapshot,
) -> None:
    """为每个 RenderScene 构建并绑定不可变 SceneSpecSnapshot。

    BINDING-CONTEXT-001-C：preparation_snapshot 必填（prepare 持久化快照），按快照
    slot_bindings_json 装载冻结（不重解析）。失败抛 SceneSpecFreezeError /
    SceneSpecValidationError，由调用方保证事务回滚。渲染结果严格等于用户 prepare 时所见。
    """
    if not scenes:
        raise SceneSpecFreezeError("no_scenes", f"job {job.id} has no scenes to freeze")

    has_installation_sources = any(
        record.get("installation_sources") is not None
        for record in preparation_snapshot.slot_bindings_json
    )
    if has_installation_sources:
        db_session.refresh(
            structure_snapshot,
            attribute_names=["rooms", "walls", "openings", "element_mesh_summary"],
        )
    source = structure_snapshot_source(structure_snapshot)
    if (
        has_installation_sources
        and layout_structure_hash(source) != preparation_snapshot.structure_hash
    ):
        raise SceneSpecFreezeError(
            "asset_binding_stale",
            "现场结构或安装来源已变化，请重新 prepare",
        )
    spatial_model = SpatialModelBuilder().build(source)
    try:
        validate_sofa_source_records(
            db_session, tenant_id=job.tenant_id,
            records=list(preparation_snapshot.slot_bindings_json or []),
        )
        validate_dining_source_records(
            db_session,
            tenant_id=job.tenant_id,
            records=preparation_snapshot.slot_bindings_json,
        )
        validate_installation_source_records(
            db_session,
            tenant_id=job.tenant_id,
            records=preparation_snapshot.slot_bindings_json,
            rooms=spatial_model.rooms,
        )
    except PlacementResolutionError as exc:
        raise SceneSpecFreezeError("asset_binding_stale", exc.message) from exc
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
        renderer_snapshot.get("input_contract") if isinstance(renderer_snapshot, dict) else None
    )
    if raw_input_contract is None:
        raise SceneSpecFreezeError(
            "scene_spec_build_failed",
            f"job {job.id} 缺少冻结 input_contract",
        )
    try:
        input_contract = FrozenInputContractV2.model_validate(raw_input_contract)
    except Exception as exc:
        raise SceneSpecFreezeError(
            "scene_spec_build_failed",
            f"job {job.id} 冻结 input_contract 非法: {exc}",
        ) from exc

    # None 兼容路径（旧客户端未提交 asset_bindings）：同一 RenderJob 的所有房间
    # 共享一次构建的 resolver context 与 ready_assets，避免逐房间重建导致上下文
    # BINDING-CONTEXT-001-C：唯一快照路径——slot 集完整性校验已在
    # _resolve_scene_slot_bindings_from_snapshot 中 fail-closed 执行，此处不再构建
    # 旧 shared resolver context / ready assets。

    layout_deadline = time.monotonic() + LAYOUT_REQUEST_DEADLINE_SECONDS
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
        # 统一校验(有限+整段在房内+最小间距 300mm,与 preflight.check_camera
        # 同一事实源);非法 → 客户端错误(→422)整单回滚,
        # 绝不把非法机位静默替换成系统默认机位再冻结——否则 worker 收到的合法
        # 默认机位掩盖了用户原始输入。布局求解后 Builder 还会增加家具/结构避障。
        user_camera_xy = parse_camera_params(scene.camera_params)
        raw_camera = scene.camera_params if isinstance(scene.camera_params, dict) else {}
        if user_camera_xy is None:
            raise SceneSpecFreezeError(
                "input_camera_required",
                f"scene {scene.id} 缺少用户选定机位",
            )
        try:
            eye_height_mm = float(raw_camera["eye_height_mm"])
            target_height_mm = float(raw_camera["target_height_mm"])
            fov_horizontal_deg = float(raw_camera["fov_horizontal_deg"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SceneSpecFreezeError(
                "input_camera_required",
                f"scene {scene.id} 缺少完整用户相机参数",
            ) from exc
        camera_invalid_reason = validate_user_camera(
            user_camera_xy,
            target_room.polygon,
            eye_height_mm=eye_height_mm,
            target_height_mm=target_height_mm,
            fov_horizontal_deg=fov_horizontal_deg,
        )
        if camera_invalid_reason is not None:
            raise SceneSpecFreezeError(
                "input_camera_invalid",
                f"scene {scene.id} 用户机位非法: {camera_invalid_reason}",
            )
        try:
            model_dimensions = snapshot_model_dimensions_by_slot(
                preparation_snapshot.slot_bindings_json,
                room_id=target_room.id,
            )
            placement_evidence = snapshot_placement_evidence_by_slot(
                preparation_snapshot.slot_bindings_json,
                room_id=target_room.id,
            )
            layout = solve_room_layout(
                target_room,
                structure_hash=structure_hash,
                # 与 prepare 同一 room_label 事实源（structure 房间名/类型），否则
                # room_name_overrides 改 scene.room_type 会令 prepare/freeze 布局漂移。
                # override 仅作 scene 展示名，不参与布局语义。
                room_label=target_room.name or target_room.room_type,
                layout_revision=layout_revision,
                openings=spatial_model.openings,
                walls=spatial_model.walls,
                structural_elements=spatial_model.structural_elements,
                fixed_items=fixed_items or None,
                kitchen_hint=kitchen_hint,
                model_dimensions_by_slot=model_dimensions,
                sofa_geometry_by_slot=snapshot_sofa_geometry(
                    preparation_snapshot.slot_bindings_json, room_id=target_room.id,
                ),
                placement_evidence_by_slot=placement_evidence,
                device_generation_by_slot=snapshot_device_generation(
                    preparation_snapshot.slot_bindings_json,
                    room_id=target_room.id,
                ),
                dining_generation_by_slot=snapshot_dining_generation(
                    preparation_snapshot.slot_bindings_json,
                    room_id=target_room.id,
                ),
                supplemental_generation_by_slot=snapshot_supplemental_generation(
                    preparation_snapshot.slot_bindings_json,
                    room_id=target_room.id,
                ),
                deadline_monotonic=layout_deadline,
            )
            # 仅安装字段相同不足以证明审核仍适用，必须复核整个房间的摆位身份。
            room_records = [
                record
                for record in preparation_snapshot.slot_bindings_json
                if record.get("room_id") == target_room.id
            ]
            expected_hashes = {record.get("placement_geometry_hash") for record in room_records}
            if expected_hashes - {None}:
                sources = {
                    record["slot_id"]: record["installation_sources"]
                    for record in room_records
                    if record.get("installation_sources") is not None
                }
                actual_hash = installation_geometry_hash(
                    target_room,
                    layout,
                    sources,
                    walls=spatial_model.walls,
                    openings=spatial_model.openings,
                    structural_elements=spatial_model.structural_elements,
                )
                if expected_hashes != {actual_hash}:
                    raise SceneSpecFreezeError(
                        "asset_binding_stale",
                        "安装审核几何与冻结重放不一致，请重新 prepare",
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
            viewport_contract = build_camera_viewport_contract(
                room=target_room,
                spatial_model=spatial_model,
                layout=layout,
                structure_hash=structure_hash,
                layout_revision=layout_revision,
                camera_preset_id=(f"{USER_SELECTED_CAMERA_PRESET_VERSION}:{target_room.id}"),
                camera_xy=user_camera_xy,
                eye_height_mm=eye_height_mm,
                target_height_mm=target_height_mm,
                fov_horizontal_deg=fov_horizontal_deg,
            )
            # BINDING-CONTEXT-001-C：唯一路径——按 prepare 快照装载冻结
            slot_bindings = _resolve_scene_slot_bindings_from_snapshot(
                db_session,
                tenant_id=job.tenant_id,
                layout=layout,
                room_id=target_room.id,
                snapshot_records=preparation_snapshot.slot_bindings_json,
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
                slot_bindings=slot_bindings,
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
                if selected is None and input_contract.style_reference_mode == "required":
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
        except CameraPlacementError as exc:
            raise SceneSpecFreezeError(
                "input_camera_invalid",
                f"scene {scene.id} 用户机位非法: {exc}",
                room_id=target_room.id,
            ) from exc
        except LayoutSolverError as exc:
            raise SceneSpecFreezeError(
                exc.code,
                str(exc),
                room_id=exc.room_id,
                retryable=exc.retryable,
            ) from exc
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
