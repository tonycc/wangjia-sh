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
from app.domains.rendering.perspective import parse_camera_params, validate_user_camera
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.rendering.viewport_contract import (
    USER_SELECTED_CAMERA_PRESET_VERSION,
    build_camera_viewport_contract,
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


def _active_version_id_for_asset(asset) -> str | None:
    """资产当前生效版本 id（与 resolve_active_artifacts 同源口径）。"""
    return asset.active_version_id


def _snapshot_to_resolution(
    slot_id: str,
    asset,
    snapshot,
    *,
    resolution_source: str | None = None,
) -> SlotAssetResolution:
    return SlotAssetResolution(
        asset_id=asset.id,
        design_asset_version_id=snapshot.design_asset_version_id,
        resolved=True,
        resolution_source=resolution_source,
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
        resolve_snapshot_for_derivation_job,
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
    by_slot = {rec["slot_id"]: rec for rec in room_records}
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
        if rec is None or rec["status"] != "resolved":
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
        snapshot = resolve_snapshot_for_derivation_job(
            db_session, asset, rec["derivation_job_id"]
        )
        if not snapshot.resolved:
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: prepare 钉定派生任务无法装载，请重新 prepare",
            )
        # 产物身份逐项核对（P1-2）：version / profile / 完整 artifact hash 任一漂移
        # → asset_binding_stale，不允许静默进入 SceneSpec。
        if snapshot.design_asset_version_id != rec.get("design_asset_version_id"):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: 钉定 design_asset_version_id 漂移，请重新 prepare",
            )
        if snapshot.profile_hash != rec.get("profile_hash"):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: 钉定 profile_hash 漂移，请重新 prepare",
            )
        current_hashes = {
            f"{p}/{v}": h for (p, v), h in snapshot.artifact_hashes().items()
        }
        if current_hashes != (rec.get("artifact_hashes") or {}):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {slot_id}: 钉定 artifact hash 集漂移，请重新 prepare",
            )
        resolutions[slot_id] = _snapshot_to_resolution(
            slot_id, asset, snapshot, resolution_source="prepared_snapshot"
        )
    return resolutions


def _resolve_scene_slot_bindings(
    db_session: Session,
    *,
    tenant_id: str,
    layout,
    room_type: str,
    style_template_id: str | None,
    asset_binding_refs: dict | None,
    structure_snapshot_id: str,
    room_id: str,
    layout_revision: int,
    shared_resolver_context=None,
    shared_ready_assets=None,
) -> dict[str, SlotAssetResolution]:
    """逐 slot 校验并冻结所见资产绑定（M4-6 不透明 token，fail-closed）。

    asset_binding_refs: slot_id -> ResolvedSlotBinding|UnresolvedSlotBinding。
    - None（未提交）：仅兼容路径，逐 slot 增量 re-resolve；成功则 resolved=True
      且 resolution_source=server_compat（非客户端所见，但几何语义与客户端 resolved 一致）。
    - 非 None：调用方须先按全部待渲房间做并集覆盖校验，再传入本房间子集。
      此处仍检查 missing（防御不完整子集）。
      resolved：验 binding_token（重算 version+job+profile+全 artifact hash）+
      asset.status==active → 冻结同一次解析的 artifact 快照；
      unresolved：验 token，冻结为未解析（禁重解析，渲染走 footprint）。
    token 不符 → asset_binding_stale 422（提示刷新预览）。
    """
    # 延迟导入以打破 scenes/__init__ → freezing → scene_compiler → scenes.schemas 循环
    from app.core.config import get_settings
    from app.domains.design_assets import constants as C
    from app.domains.design_assets.active_artifacts import (
        BINDING_TOKEN_PURPOSES,
        resolve_asset_binding_snapshot,
    )
    from app.domains.design_assets.binding_token import (
        binding_token_document,
        verify_binding_token,
    )
    from app.domains.design_assets.models import DesignAsset
    from app.domains.scene_compiler.assets import resolve_slot_binding
    from app.domains.scene_compiler.binding_context import build_binding_resolver_context
    from app.domains.scene_compiler.catalog import load_ready_design_assets

    secret = get_settings().jwt_secret_key
    expected_slot_ids = {item.slot_id for item in layout.items}

    if asset_binding_refs is not None:
        # 逐房间子集覆盖：调用方须先按全部待渲房间做并集校验，再传入本房间子集。
        # 此处仍做 missing 检查（防御传入不完整子集）；不再把其他房间的 slot
        # 判为 unexpected（那是并集校验的职责）。
        provided = set(asset_binding_refs.keys())
        missing = sorted(expected_slot_ids - provided)
        if missing:
            raise SceneSpecFreezeError(
                "asset_binding_incomplete",
                f"所见资产绑定与渲染范围不符：缺少 slot={missing}，"
                "请刷新预览后重试",
            )

    def _verify_token(binding, snapshot) -> None:
        artifact_hashes = (            snapshot.artifact_hashes()
            if snapshot is not None
            else {key: None for key in BINDING_TOKEN_PURPOSES}
        )
        resolved = snapshot is not None and snapshot.resolved
        document = binding_token_document(
            tenant_id=tenant_id,
            structure_snapshot_id=structure_snapshot_id,
            room_id=room_id,
            slot_id=binding.slot_id,
            status="resolved" if resolved else "unresolved",
            asset_id=binding.asset_id if resolved else None,
            design_asset_version_id=(
                snapshot.design_asset_version_id if resolved else None
            ),
            derivation_job_id=snapshot.derivation_job_id if resolved else None,
            profile_hash=snapshot.profile_hash if resolved else None,
            artifact_hashes=artifact_hashes,
            unresolved_reason=None if resolved else binding.reason_code,
            layout_revision=layout_revision,
        )
        if not verify_binding_token(binding.binding_token, document, secret):
            raise SceneSpecFreezeError(
                "asset_binding_stale",
                f"slot {binding.slot_id}: 所见绑定已失效（资产重派生/换版/上下文变化），"
                "请刷新预览后重试",
            )

    ready_assets = None  # 仅 None 兼容路径需要
    resolver_context = None  # 仅 None 兼容路径需要：完整动态上下文，避免静态退化
    resolutions: dict[str, SlotAssetResolution] = {}
    for item in layout.items:
        slot_id = item.slot_id
        binding = asset_binding_refs.get(slot_id) if asset_binding_refs else None

        if binding is not None and binding.status == "unresolved":
            # unresolved：验 token，冻结为未解析，禁止重解析（渲染走 footprint）。
            _verify_token(binding, None)
            resolutions[slot_id] = SlotAssetResolution(
                asset_id=None,
                design_asset_version_id=None,
                resolved=False,
                artifacts=(),
            )
            continue

        if binding is not None:  # resolved
            asset = db_session.get(DesignAsset, binding.asset_id)
            if (
                asset is None
                or asset.tenant_id != tenant_id
                or getattr(asset, "deleted_at", None) is not None
            ):
                raise SceneSpecFreezeError(
                    "asset_binding_invalid",
                    f"slot {slot_id}: 所见资产 {binding.asset_id} 不存在或已下线，"
                    "请刷新预览后重试",
                )
            if asset.status != C.ASSET_STATUS_ACTIVE:
                raise SceneSpecFreezeError(
                    "asset_binding_invalid",
                    f"slot {slot_id}: 所见资产 {binding.asset_id} 已下线/停用"
                    f"（status={asset.status}），请刷新预览后重试",
                )
            snapshot = resolve_asset_binding_snapshot(db_session, asset)
            if not snapshot.resolved:
                raise SceneSpecFreezeError(
                    "asset_binding_stale",
                    f"slot {slot_id}: 所见资产 {binding.asset_id} 当前无生效产物，"
                    "请刷新预览后重试",
                )
            _verify_token(binding, snapshot)
            resolutions[slot_id] = _snapshot_to_resolution(slot_id, asset, snapshot)
            continue

        # None 兼容路径：增量 re-resolve（非用户所见，服务端补解析）。
        # 必须使用完整 BindingResolverContextV2（含动态类别/名称提示/风格），
        # 不能只补 style_template_id，否则与编译主路径漂移（#5）。同一 RenderJob
        # 多房间冻结共享调用方传入的 context/ready_assets，避免逐房间重建导致
        # 上下文混用与重复查询。
        if ready_assets is None:
            ready_assets = (
                shared_ready_assets
                if shared_ready_assets is not None
                else load_ready_design_assets(db_session, tenant_id=tenant_id)
            )
        if resolver_context is None:
            resolver_context = (
                shared_resolver_context
                if shared_resolver_context is not None
                else build_binding_resolver_context(
                    db_session,
                    tenant_id=tenant_id,
                    style_template_id=style_template_id,
                )
            )
        re_binding = resolve_slot_binding(
            slot_id=slot_id,
            name=item.name,
            role=item.role,
            asset_id=None,
            width_mm=float(item.width_mm),
            depth_mm=float(item.depth_mm),
            height_mm=float(item.height_mm),
            room_type=room_type,
            ready_assets=ready_assets,
            context=resolver_context,
        )
        if re_binding.status != "resolved" or re_binding.design_asset_id is None:
            continue
        asset = db_session.get(DesignAsset, re_binding.design_asset_id)
        if asset is None or asset.status != C.ASSET_STATUS_ACTIVE:
            continue
        snapshot = resolve_asset_binding_snapshot(db_session, asset)
        if not snapshot.resolved:
            continue
        resolutions[slot_id] = _snapshot_to_resolution(
            slot_id, asset, snapshot, resolution_source="server_compat"
        )
    return resolutions


def freeze_job_scenes(
    db_session: Session,
    *,
    job: db_models.RenderJob,
    structure_snapshot: db_models.StructureSnapshot,
    style_template: db_models.StyleTemplate,
    scenes: list[db_models.RenderScene],
    asset_binding_refs: dict | None = None,
    preparation_snapshot: db_models.RenderBindingPreparationSnapshot | None = None,
) -> None:
    """为每个 RenderScene 构建并绑定不可变 SceneSpecSnapshot。

    asset_binding_refs: slot_id -> ResolvedSlotBinding|UnresolvedSlotBinding（M4-6
    判别联合），由 rendering.service 从请求原样构造（含 binding_token）。失败抛
    SceneSpecFreezeError / SceneSpecValidationError，由调用方保证事务回滚。

    preparation_snapshot（BINDING-CONTEXT-001-B）：prepare 持久化快照。提供时
    按快照 slot_bindings_json 装载冻结（不重解析、不逐 slot 验 bnd1 token），
    与 asset_binding_refs 互斥；渲染结果严格等于用户 prepare 时所见。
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
    # 混用与重复查询。
    from app.domains.scene_compiler.binding_context import build_binding_resolver_context
    from app.domains.scene_compiler.catalog import load_ready_design_assets

    shared_resolver_context = None
    shared_ready_assets = None
    if asset_binding_refs is None:
        shared_resolver_context = build_binding_resolver_context(
            db_session,
            tenant_id=job.tenant_id,
            style_template_id=style_template.id,
        )
        shared_ready_assets = load_ready_design_assets(db_session, tenant_id=job.tenant_id)

    if asset_binding_refs is not None:
        expected_all: set[str] = set()
        for scene in scenes:
            if not scene.structure_room_id:
                raise SceneSpecFreezeError(
                    "missing_structure_room_id",
                    f"scene {scene.id} missing structure_room_id",
                )
            target_room = next(
                (
                    room
                    for room in spatial_model.rooms
                    if room.id == scene.structure_room_id
                ),
                None,
            )
            if target_room is None:
                raise SceneSpecFreezeError(
                    "target_room_missing",
                    f"scene {scene.id} room {scene.structure_room_id!r} not in SpatialModel",
                )
            layout = solve_room_layout(
                target_room,
                structure_hash=structure_hash,
                room_label=scene.room_type or target_room.name or target_room.room_type,
                layout_revision=layout_revision,
                openings=spatial_model.openings,
                fixed_items=fixed_by_room.get(target_room.id) or None,
                kitchen_hint=kitchen_hint,
            )
            expected_all.update(item.slot_id for item in layout.items)
        provided = set(asset_binding_refs.keys())
        missing = sorted(expected_all - provided)
        unexpected = sorted(provided - expected_all)
        if missing or unexpected:
            raise SceneSpecFreezeError(
                "asset_binding_incomplete",
                f"所见资产绑定与渲染范围不符：缺少 slot={missing}，"
                f"多余 slot={unexpected}，请刷新预览后重试",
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
            room_binding_refs = (
                {slot_id: asset_binding_refs[slot_id] for slot_id in known_slots}
                if asset_binding_refs is not None
                else None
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
                camera_preset_id=(
                    f"{USER_SELECTED_CAMERA_PRESET_VERSION}:{target_room.id}"
                ),
                camera_xy=user_camera_xy,
                eye_height_mm=eye_height_mm,
                target_height_mm=target_height_mm,
                fov_horizontal_deg=fov_horizontal_deg,
            )
            if preparation_snapshot is not None:
                slot_bindings = _resolve_scene_slot_bindings_from_snapshot(
                    db_session,
                    tenant_id=job.tenant_id,
                    layout=layout,
                    room_id=target_room.id,
                    snapshot_records=preparation_snapshot.slot_bindings_json,
                )
            else:
                slot_bindings = _resolve_scene_slot_bindings(
                    db_session,
                    tenant_id=job.tenant_id,
                    layout=layout,
                    room_type=scene.room_type or target_room.room_type or "",
                    style_template_id=style_template.id,
                    asset_binding_refs=room_binding_refs,
                    structure_snapshot_id=structure_snapshot.id,
                    room_id=target_room.id,
                    layout_revision=layout_revision,
                    shared_resolver_context=shared_resolver_context,
                    shared_ready_assets=shared_ready_assets,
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
