"""渲染绑定 prepare 编排服务（BINDING-CONTEXT-001-B，规格 §5）。

prepare 创建一份服务端持久化的不可变快照 ``RenderBindingPreparationSnapshot``：
structure/rooms/style/StyleKit/resolver_context 解析后，把**完整 slot 集**、每 slot
的内部 ``binding_result_hash``、整包 ``binding_set_hash`` 与过期时间写入快照，
返回单个 ``binding_preparation_token``。客户端提交渲染只回传该 token；服务端不重
解析，仅按 8 步校验装载同一份快照冻结，实现「所见即所得」。

快照只保存 ``storage://`` 句柄与内部 hash，不保存签名 URL；签名 URL 仅在出参
边界（slot bindings 公开字段）临时生成。
"""

import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy import update as sa_update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db import models as db_models
from app.domains.design_assets.active_artifacts import (
    resolve_asset_binding_snapshot,
    resolve_snapshot_for_derivation_job,
)
from app.domains.design_assets.binding_token import (
    binding_set_token_document,
    compute_binding_set_token,
    parse_binding_set_token,
    verify_binding_set_token,
)
from app.domains.design_assets.models import DesignAsset
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.cp_sat_layout import (
    LAYOUT_REQUEST_DEADLINE_SECONDS,
    LayoutSolverError,
)
from app.domains.rendering.dining_groups import dining_member_snapshot
from app.domains.rendering.furniture_layout import (
    LAYOUT_SOLVER_VERSION,
    kitchen_hint_from_rooms,
    layout_structure_hash,
)
from app.domains.rendering.placement_rules import PlacementResolutionError
from app.domains.rendering.placement_snapshot import (
    placement_contract_document,
    placement_evidence_document,
)
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.scene_compiler.binding_context import (
    build_binding_resolver_context,
    compute_binding_result_hash,
)
from app.domains.scene_compiler.canonical import canonical_json_bytes, sha256_hex
from app.domains.scene_compiler.catalog import load_ready_design_assets
from app.domains.scene_compiler.dining_runtime import validate_dining_source_records
from app.domains.scene_compiler.layout_cache import cached_room_layout
from app.domains.scene_compiler.model_aware_layout import (
    solve_model_aware_room_layout,
)
from app.domains.scene_compiler.placement_runtime import validate_installation_source_records
from app.domains.scene_compiler.schemas import DesignAssetBinding
from app.domains.scene_compiler.spatial_context import normalize_spatial_context

# prepare 快照有效期（提交窗口）：过期 token fail-closed，提示重新 prepare。
PREPARATION_TTL = timedelta(minutes=30)


# prepare 记录，提交时与当前求解器比对，版本变化 → stale。
SOLVER_VERSION = LAYOUT_SOLVER_VERSION


class BindingPreparationError(Exception):
    """prepare / token 校验失败；code 供路由映射 HTTP 状态。"""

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
        super().__init__(message)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _canonical_expires(expires_at: datetime) -> str:
    """token HMAC 的 expires_at 统一格式：强制 UTC + 固定微秒精度。

    SQLite/Postgres 对 timezone/微秒的往返表示不同；签发与校验必须用同一
    规范化字符串，否则 HMAC 不匹配。
    """
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    return expires_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")


def _preview_lod_path(snapshot) -> str | None:  # noqa: ANN001
    """取预览 LOD 的内部 object_path（preview_lod1/default）。"""
    for (purpose, _variant), artifact in snapshot.artifacts.items():
        if purpose == "preview_lod1" and getattr(artifact, "object_path", None):
            return artifact.object_path
    return None


class BindingPreparationService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    # ------------------------------------------------------------------
    # prepare：解析 + 持久化快照 + 签发 binding-set token
    # ------------------------------------------------------------------
    def prepare(
        self,
        *,
        user_id: str,
        tenant_id: str,
        structure_snapshot_id: str,
        style_template_id: str,
        structure_room_ids: list[str] | None,
        expires_at: datetime | None = None,
    ) -> tuple[db_models.RenderBindingPreparationSnapshot, str]:
        """解析并持久化 prepare 快照，返回 (snapshot, binding_preparation_token)。"""
        structure_snapshot = self._get_structure_snapshot(structure_snapshot_id, user_id)
        style_template = self._get_style_template(style_template_id, tenant_id)

        source = structure_snapshot_source(structure_snapshot)
        spatial_model = SpatialModelBuilder().build(source)
        structure_hash = layout_structure_hash(source)
        # 与冻结侧同一覆盖事实源：装载有效 FurnitureLayoutOverride（按 structure_hash
        # 过滤失效覆盖），否则 prepare 解析默认布局、冻结用覆盖布局 → 漂移。
        from app.domains.scenes.freezing import _load_override_fixed_items

        fixed_by_room, layout_revision = _load_override_fixed_items(
            self.db_session,
            tenant_id=tenant_id,
            user_id=user_id,
            structure_snapshot=structure_snapshot,
            structure_hash=structure_hash,
        )

        selected = self._select_rooms(spatial_model, structure_room_ids)
        base_context = build_binding_resolver_context(
            self.db_session, tenant_id=tenant_id, style_template_id=style_template.id
        )
        spatial_contexts = [
            normalize_spatial_context(
                room_id=room.id,
                room_type=room.room_type or room.name,
                condition_source="structure_snapshot",
                condition_version="unknown",
            )
            for room in selected
        ]
        effective_context = base_context.with_spatial_contexts(spatial_contexts)
        ready_assets = load_ready_design_assets(self.db_session, tenant_id=tenant_id)
        kitchen_hint = kitchen_hint_from_rooms(spatial_model.rooms)

        slot_records: list[dict] = []
        layout_deadline = time.monotonic() + LAYOUT_REQUEST_DEADLINE_SECONDS
        for room in selected:
            try:
                result = cached_room_layout(
                    self.db_session, tenant_id=tenant_id, user_id=user_id,
                    snapshot_id=structure_snapshot_id, solve=solve_model_aware_room_layout,
                    room=room, structure_hash=structure_hash,
                    room_label=room.name or room.room_type,
                    ready_assets=ready_assets,
                    context=base_context,
                    layout_revision=layout_revision,
                    openings=spatial_model.openings,
                    walls=spatial_model.walls,
                    structural_elements=spatial_model.structural_elements,
                    fixed_items=fixed_by_room.get(room.id) or None,
                    kitchen_hint=kitchen_hint,
                    deadline_monotonic=layout_deadline,
                )
            except LayoutSolverError as exc:
                raise BindingPreparationError(
                    exc.code,
                    str(exc),
                    room_id=exc.room_id,
                    retryable=exc.retryable,
                ) from exc
            selected_slot_ids = {item.slot_id for item in result.layout.items}
            # 模型尺寸会使初轮可放置的 slot 在最终布局中被跳过。这些尺寸仍是
            # 最终求解的输入，必须一并冻结，否则建单重放会改用目录尺寸把它们加回。
            input_slot_ids = [
                *result.bindings_by_slot,
                *sorted(set(result.placement_evidence_by_slot) - set(result.bindings_by_slot)),
            ]
            input_slot_ids = list(
                dict.fromkeys([*input_slot_ids, *result.dining_generation_by_slot])
            )
            for slot_id in input_slot_ids:
                binding = result.bindings_by_slot.get(slot_id)
                if binding is None:
                    # 未选入过布局的输入槽位只用于重放，不伪造已匹配资产或公开家具。
                    binding = DesignAssetBinding(
                        status="unresolved",
                        slot_id=slot_id,
                        reason_code="slot_not_selected",
                    )
                item = next(
                    (
                        candidate
                        for candidate in result.layout.items
                        if candidate.slot_id == slot_id
                    ),
                    None,
                )
                record = self._slot_record(
                    room.id,
                    binding,
                    tenant_id,
                    spatial_context_hash=getattr(item, "spatial_context_hash", None),
                )
                record["selected_in_layout"] = slot_id in selected_slot_ids
                sofa_shape = result.sofa_geometry_by_slot.get(slot_id)
                record["sofa_geometry"] = sofa_shape.model_dump(mode="json") if sofa_shape else None
                record["placement_evidence"] = placement_evidence_document(
                    result.placement_evidence_by_slot.get(slot_id)
                )
                record["placement_contract"] = (
                    placement_contract_document(item) if item is not None else None
                )
                record["installation_sources"] = result.installation_sources_by_slot.get(slot_id)
                record["placement_geometry_hash"] = result.placement_geometry_hash
                device = result.device_generation_by_slot.get(slot_id)
                record["device_generation"] = device.model_dump() if device is not None else None
                optional = result.supplemental_generation_by_slot.get(slot_id)
                record["supplemental_generation"] = optional.model_dump() if optional else None
                dining = result.dining_generation_by_slot.get(slot_id)
                record["dining_generation"] = dining.model_dump(mode="json") if dining else None
                record["dining_attempts"] = list(result.dining_attempts) if dining else []
                record["dining_sources"] = result.dining_sources_by_slot.get(slot_id)
                record["dining_member"] = dining_member_snapshot(item)
                for key in ("group_id", "parent_slot_id", "seat_index", "dining_rule_version"):
                    record[key] = getattr(item, key, None)
                slot_records.append(record)

        binding_set_hash = self._compute_binding_set_hash(
            slot_records, [room.id for room in selected]
        )

        # P2-2：写快照前复核 prepare 上下文——并发修改发生在解析与持久化之间时，
        # 返回 409 而非签发一枚已 stale 的 token。
        # P2-1：此前 structure_snapshot/override/style_template/类别行均已装入本 session
        # 的 identity map，并发事务更新不会覆盖已加载属性。复核前 expire_all 强制
        # 下一次访问重查数据库，确保读到的是最新 hash/revision，而非缓存快照。
        self.db_session.expire_all()
        recheck_source = structure_snapshot_source(
            self._get_structure_snapshot(structure_snapshot_id, user_id)
        )
        if layout_structure_hash(recheck_source) != structure_hash:
            raise BindingPreparationError(
                "binding_prepare_context_changed", "结构在 prepare 期间已变化，请重试"
            )
        from app.domains.scenes.freezing import _load_override_fixed_items

        _, recheck_revision = _load_override_fixed_items(
            self.db_session,
            tenant_id=tenant_id,
            user_id=user_id,
            structure_snapshot=self._get_structure_snapshot(structure_snapshot_id, user_id),
            structure_hash=structure_hash,
        )
        if recheck_revision != layout_revision:
            raise BindingPreparationError(
                "binding_prepare_context_changed", "布局在 prepare 期间已变化，请重试"
            )
        recheck_base_context = build_binding_resolver_context(
            self.db_session, tenant_id=tenant_id, style_template_id=style_template.id
        )
        recheck_effective_context = recheck_base_context.with_spatial_contexts(
            [
                normalize_spatial_context(
                    room_id=room.id,
                    room_type=room.room_type or room.name,
                    condition_source="structure_snapshot",
                    condition_version="unknown",
                )
                for room in selected
            ]
        )
        if (
            recheck_effective_context.resolver_context_hash
            != effective_context.resolver_context_hash
        ):
            raise BindingPreparationError(
                "binding_prepare_context_changed", "解析上下文在 prepare 期间已变化，请重试"
            )

        try:
            validate_dining_source_records(
                self.db_session, tenant_id=tenant_id, records=slot_records
            )
            validate_installation_source_records(
                self.db_session,
                tenant_id=tenant_id,
                records=slot_records,
                rooms=SpatialModelBuilder().build(recheck_source).rooms,
            )
        except PlacementResolutionError as exc:
            raise BindingPreparationError("binding_prepare_context_changed", exc.message) from exc

        snapshot = db_models.RenderBindingPreparationSnapshot(
            id=str(uuid4()),
            tenant_id=tenant_id,
            identity_user_id=user_id,
            structure_snapshot_id=structure_snapshot_id,
            structure_hash=structure_hash,
            layout_revision=layout_revision,
            solver_version=SOLVER_VERSION,
            style_template_id=style_template.id,
            style_kit_content_hash=style_template.style_kit_content_hash,
            resolver_context_hash=effective_context.resolver_context_hash,
            slot_bindings_json=slot_records,
            # selected 的精确房间列表（含无家具 slot 的房间），不从 slot 记录反推
            structure_room_ids=[room.id for room in selected],
            binding_set_hash=binding_set_hash,
            expires_at=expires_at or (_utcnow() + PREPARATION_TTL),
        )
        self.db_session.add(snapshot)
        self.db_session.flush()

        token = self._issue_token(snapshot)
        return snapshot, token

    # ------------------------------------------------------------------
    # 提交侧校验（不重解析）：装载 + 8 步校验
    # ------------------------------------------------------------------
    def load_for_submit(
        self,
        *,
        token: str,
        user_id: str,
        tenant_id: str,
        structure_snapshot_id: str,
        structure_room_ids: list[str] | None,
        style_template_id: str,
    ) -> db_models.RenderBindingPreparationSnapshot:
        """按 token 装载快照并做不重解析校验；非法/过期/漂移 fail-closed。

        校验步骤（规格 §6.3）：
        1. token 解析 + preparation_id 定位快照 + HMAC。
        2. tenant/user/structure_snapshot 一致。
        3. structure_hash / layout_revision / solver_version / 房间范围一致。
        4. resolver_context_hash 与当前一致（StyleKit/目录映射漂移 → stale）。
        5. 过期时间未过。
        6. 未被其它 job 消费（幂等消费由调用方在同一事务标记）。
        逐 slot 的资产 active / content_hash 复核在冻结装载 artifact 时进行。
        """
        parsed = parse_binding_set_token(token)
        if parsed is None:
            raise BindingPreparationError(
                "binding_preparation_token_invalid", "binding_preparation_token 非法"
            )
        preparation_id, _ = parsed
        snapshot = self.db_session.get(db_models.RenderBindingPreparationSnapshot, preparation_id)
        if snapshot is None:
            raise BindingPreparationError("binding_preparation_token_invalid", "prepare 快照不存在")
        # 0. 快照完整性：从 slot_bindings_json + structure_room_ids 重算 binding_set_hash，
        # 常量时间比对保存值；防止快照 JSON 被篡改后旧 token 仍通过。
        import hmac as _hmac

        recomputed = self._compute_binding_set_hash(
            list(snapshot.slot_bindings_json or []),
            list(snapshot.structure_room_ids or []),
        )
        if not _hmac.compare_digest(recomputed, snapshot.binding_set_hash):
            raise BindingPreparationError(
                "binding_preparation_snapshot_corrupt", "prepare 快照内容已被篡改"
            )
        # 1. HMAC（用快照字段重算文档，常量时间比对）
        if not verify_binding_set_token(
            token, self._token_document(snapshot), get_settings().jwt_secret_key
        ):
            raise BindingPreparationError(
                "binding_preparation_token_invalid", "binding_preparation_token 校验失败"
            )
        # 2. scope（含风格：style A 签发的 token 不得随 style B 请求通过）
        if snapshot.tenant_id != tenant_id or snapshot.identity_user_id != user_id:
            raise BindingPreparationError(
                "binding_preparation_scope_mismatch", "prepare 快照与当前租户/用户不符"
            )
        if snapshot.style_template_id != style_template_id:
            raise BindingPreparationError(
                "binding_preparation_scope_mismatch", "prepare 快照与当前风格不符"
            )
        if snapshot.structure_snapshot_id != structure_snapshot_id:
            raise BindingPreparationError(
                "binding_preparation_structure_mismatch", "prepare 快照与结构快照不符"
            )
        # 3. structure / layout / solver / 房间范围
        self.db_session.expire_all()
        structure_snapshot = self._get_structure_snapshot(structure_snapshot_id, user_id)
        source = structure_snapshot_source(structure_snapshot)
        spatial_model = SpatialModelBuilder().build(source)
        if layout_structure_hash(source) != snapshot.structure_hash:
            raise BindingPreparationError("binding_preparation_stale", "结构已变化，请重新 prepare")
        from app.domains.scenes.freezing import _load_override_fixed_items

        _, current_revision = _load_override_fixed_items(
            self.db_session,
            tenant_id=tenant_id,
            user_id=user_id,
            structure_snapshot=structure_snapshot,
            structure_hash=snapshot.structure_hash,
        )
        if current_revision != snapshot.layout_revision:
            raise BindingPreparationError("binding_preparation_stale", "布局已变化，请重新 prepare")
        if snapshot.solver_version != SOLVER_VERSION:
            raise BindingPreparationError(
                "binding_preparation_stale", "布局求解器版本已变化，请重新 prepare"
            )
        requested = self._select_rooms(spatial_model, structure_room_ids)
        try:
            from app.domains.rendering.sofa_geometry import validate_sofa_source_records

            validate_sofa_source_records(
                self.db_session, tenant_id=tenant_id,
                records=list(snapshot.slot_bindings_json or []),
            )
            validate_dining_source_records(
                self.db_session,
                tenant_id=tenant_id,
                records=list(snapshot.slot_bindings_json or []),
            )
            validate_installation_source_records(
                self.db_session,
                tenant_id=tenant_id,
                records=list(snapshot.slot_bindings_json or []),
                rooms=spatial_model.rooms,
            )
        except PlacementResolutionError as exc:
            raise BindingPreparationError("binding_preparation_stale", exc.message) from exc
        # 与快照持久化的 selected 精确房间列表比对（不从 slot 记录反推）
        if {room.id for room in requested} != set(snapshot.structure_room_ids or []):
            raise BindingPreparationError(
                "binding_preparation_scope_mismatch", "渲染房间范围与 prepare 快照不符"
            )
        # 4. resolver context 漂移
        base_context = build_binding_resolver_context(
            self.db_session, tenant_id=tenant_id, style_template_id=snapshot.style_template_id
        )
        effective_context = base_context.with_spatial_contexts(
            [
                normalize_spatial_context(
                    room_id=room.id,
                    room_type=room.room_type or room.name,
                    condition_source="structure_snapshot",
                    condition_version="unknown",
                )
                for room in requested
            ]
        )
        if effective_context.resolver_context_hash != snapshot.resolver_context_hash:
            raise BindingPreparationError(
                "binding_preparation_stale", "风格/目录上下文已变化，请重新 prepare"
            )
        # 5. 过期（SQLite 可能返回 naive datetime，统一按 UTC 处理）
        expires_at = snapshot.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if _utcnow() > expires_at:
            raise BindingPreparationError(
                "binding_preparation_expired", "prepare 快照已过期，请重新 prepare"
            )
        # 6. 消费标记（重复提交由幂等键处理；同 token 第二次提交拒绝）
        if snapshot.consumed_render_job_id is not None:
            raise BindingPreparationError(
                "binding_preparation_consumed", "prepare 快照已被消费，请重新 prepare"
            )
        return snapshot

    def mark_consumed(
        self, snapshot: db_models.RenderBindingPreparationSnapshot, render_job_id: str
    ) -> None:
        """同一事务内 CAS 消费：仅当未被消费时更新，竞争失败则拒绝并回滚。

        两个并发事务用不同幂等键读到 NULL 时，只有一个 CAS 成功，另一个
        rowcount=0 → 抛错 → 整个建单事务回滚，避免重复消费同一 token。
        """
        result = self.db_session.execute(
            sa_update(db_models.RenderBindingPreparationSnapshot)
            .where(
                db_models.RenderBindingPreparationSnapshot.id == snapshot.id,
                db_models.RenderBindingPreparationSnapshot.consumed_render_job_id.is_(None),
            )
            .values(consumed_render_job_id=render_job_id)
        )
        if result.rowcount != 1:
            raise BindingPreparationError(
                "binding_preparation_consumed", "prepare 快照已被消费，请重新 prepare"
            )
        snapshot.consumed_render_job_id = render_job_id

    # ------------------------------------------------------------------
    # 内部：slot 记录 / hash / token
    # ------------------------------------------------------------------
    def _slot_record(
        self,
        room_id: str,
        binding,
        tenant_id: str,
        *,
        spatial_context_hash: str | None = None,
    ) -> dict:  # noqa: ANN001
        resolved = binding.status == "resolved" and binding.design_asset_id is not None
        record: dict = {
            "slot_id": binding.slot_id,
            "required_category": binding.required_category,
            "room_id": room_id,
            "status": "resolved" if resolved else "unresolved",
            "reason_code": None if resolved else binding.reason_code,
            "design_asset_id": binding.design_asset_id if resolved else None,
            "design_asset_code": None,
            "design_asset_version_id": None,
            "derivation_job_id": None,
            "profile_hash": None,
            "binding_result_hash": compute_binding_result_hash(binding),
            "spatial_context_hash": spatial_context_hash,
            "artifact_hashes": {},
            "preview_lod_path": None,
            "default_orientation_deg": 0.0,
            "asset_width_mm": binding.width_mm if resolved else None,
            "asset_depth_mm": binding.depth_mm if resolved else None,
            "asset_height_mm": binding.height_mm if resolved else None,
        }
        if not resolved:
            return record
        asset = self.db_session.get(DesignAsset, binding.design_asset_id)
        if asset is None:
            record["status"] = "unresolved"
            record["reason_code"] = "asset_not_ready"
            return record
        record["design_asset_code"] = asset.code
        record["default_orientation_deg"] = float(asset.default_orientation_deg)
        job_id = binding.derivation_job_id
        snapshot = (
            resolve_snapshot_for_derivation_job(self.db_session, asset, job_id)
            if job_id
            else resolve_asset_binding_snapshot(self.db_session, asset)
        )
        if not snapshot.resolved:
            record["status"] = "unresolved"
            record["reason_code"] = snapshot.reason_code or "derivation_job_missing"
            return record
        record.update(
            {
                "design_asset_version_id": snapshot.design_asset_version_id,
                "derivation_job_id": snapshot.derivation_job_id,
                "profile_hash": snapshot.profile_hash,
                "artifact_hashes": {
                    f"{p}/{v}": h for (p, v), h in snapshot.artifact_hashes().items()
                },
                # 内部 object_path（服务端事实）；响应时签名，不直接下发
                "preview_lod_path": _preview_lod_path(snapshot),
            }
        )
        return record

    def _compute_binding_set_hash(
        self, slot_records: list[dict], selected_room_ids: list[str]
    ) -> str:
        ordered = sorted(slot_records, key=lambda r: (r["room_id"], r["slot_id"]))
        # 纳入 selected 精确房间列表（含无家具 slot 的房间），房间范围漂移也令 hash 变化
        payload = {"rooms": sorted(selected_room_ids), "slots": ordered}
        return sha256_hex(canonical_json_bytes(payload))

    def _issue_token(self, snapshot: db_models.RenderBindingPreparationSnapshot) -> str:
        return compute_binding_set_token(
            self._token_document(snapshot), get_settings().jwt_secret_key
        )

    def _token_document(self, snapshot: db_models.RenderBindingPreparationSnapshot) -> dict:
        return binding_set_token_document(
            preparation_id=snapshot.id,
            tenant_id=snapshot.tenant_id,
            identity_user_id=snapshot.identity_user_id,
            structure_snapshot_id=snapshot.structure_snapshot_id,
            layout_revision=snapshot.layout_revision,
            solver_version=snapshot.solver_version,
            style_template_id=snapshot.style_template_id,
            resolver_context_hash=snapshot.resolver_context_hash,
            binding_set_hash=snapshot.binding_set_hash,
            expires_at=_canonical_expires(snapshot.expires_at),
        )

    # ------------------------------------------------------------------
    # 数据访问
    # ------------------------------------------------------------------
    def _get_structure_snapshot(
        self, snapshot_id: str, user_id: str
    ) -> db_models.StructureSnapshot:
        row = self.db_session.get(db_models.StructureSnapshot, snapshot_id)
        if row is None or (
            row.created_by_user_id is not None and row.created_by_user_id != user_id
        ):
            raise BindingPreparationError(
                "structure_snapshot_not_found", f"structure snapshot not found: {snapshot_id}"
            )
        return row

    def _get_style_template(self, template_id: str, tenant_id: str) -> db_models.StyleTemplate:
        row = self.db_session.get(db_models.StyleTemplate, template_id)
        if row is None:
            raise BindingPreparationError(
                "style_template_not_found", f"style template not found: {template_id}"
            )
        # 与建单同一可用性闸：停用风格不得 prepare（否则泄漏绑定与模型签名 URL）
        if not row.enabled:
            raise BindingPreparationError(
                "style_template_not_found", f"style template not available: {template_id}"
            )
        return row

    def _select_rooms(self, spatial_model, structure_room_ids):  # noqa: ANN001
        renderable = [room for room in spatial_model.rooms if len(room.polygon) >= 3]
        if structure_room_ids is None:
            return renderable
        wanted = {rid.strip() for rid in structure_room_ids if rid and rid.strip()}
        selected = [room for room in renderable if room.id in wanted]
        if not selected:
            raise BindingPreparationError(
                "no_renderable_rooms",
                f"no renderable rooms matched selection: {sorted(wanted)}",
            )
        # P2-6：wanted 与实际选中必须完全一致，部分无效房间不得静默丢弃
        selected_ids = {room.id for room in selected}
        missing = wanted - selected_ids
        if missing:
            raise BindingPreparationError(
                "structure_room_not_found",
                f"rooms not found or not renderable: {sorted(missing)}",
            )
        return selected


# ----------------------------------------------------------------------
# P2-3：短期快照保留与清理
# ----------------------------------------------------------------------
# 已过期的未消费快照对提交已无用（load_for_submit 会拒绝过期 token），
# 过期后再保留一个宽限期用于排查，随后可被批量清理。
PREPARATION_EXPIRED_GRACE = timedelta(days=1)
# 已消费快照仅用于审计/幂等追溯，保留更久后可清理。
PREPARATION_CONSUMED_RETENTION = timedelta(days=7)


def cleanup_preparation_snapshots(
    db_session: Session,
    *,
    now: datetime | None = None,
    batch_size: int = 500,
) -> dict[str, int]:
    """删除超过保留期的 prepare 快照（幂等、可重入、分批）。

    清理两类：
      1. 未消费且 expires_at 早于 ``now - PREPARATION_EXPIRED_GRACE``（过期 + 宽限期）；
      2. 已消费且 updated_at 早于 ``now - PREPARATION_CONSUMED_RETENTION``。
    分批提交，单批失败不影响后续；重复执行安全（已删除的行不再匹配）。
    """
    from sqlalchemy import delete as sql_delete

    now = now or datetime.now(UTC)
    expired_cutoff = now - PREPARATION_EXPIRED_GRACE
    consumed_cutoff = now - PREPARATION_CONSUMED_RETENTION
    report = {"expired_deleted": 0, "consumed_deleted": 0, "batches": 0}

    def _purge(predicate, key: str) -> None:  # noqa: ANN001
        while True:
            ids = list(
                db_session.scalars(
                    select(db_models.RenderBindingPreparationSnapshot.id)
                    .where(predicate)
                    .limit(batch_size)
                ).all()
            )
            if not ids:
                break
            result = db_session.execute(
                sql_delete(db_models.RenderBindingPreparationSnapshot).where(
                    db_models.RenderBindingPreparationSnapshot.id.in_(ids)
                )
            )
            db_session.commit()
            report["batches"] += 1
            report[key] += result.rowcount or 0  # type: ignore[attr-defined]

    _purge(
        (db_models.RenderBindingPreparationSnapshot.consumed_render_job_id.is_(None))
        & (db_models.RenderBindingPreparationSnapshot.expires_at < expired_cutoff),
        "expired_deleted",
    )
    _purge(
        (db_models.RenderBindingPreparationSnapshot.consumed_render_job_id.is_not(None))
        & (db_models.RenderBindingPreparationSnapshot.updated_at < consumed_cutoff),
        "consumed_deleted",
    )
    return report
