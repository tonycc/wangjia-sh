"""CompiledSceneArtifact insert-only 服务与 preview 组装。"""

from __future__ import annotations

import json
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.storage import Storage, StorageBackendError, StorageObjectNotFoundError
from app.db import models as db_models
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.furniture_layout import (
    kitchen_hint_from_rooms,
    layout_structure_hash,
    solve_room_layout,
)
from app.domains.rendering.perspective import (
    CameraPlacementError,
    camera_obstacles_for_layout,
    preview_placeholder_camera_xy,
    structural_camera_obstacles,
)
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.rendering.viewport_contract import (
    build_camera_viewport_contract,
    render_size_contract,
)
from app.domains.scene_compiler.canonical import sha256_hex
from app.domains.scene_compiler.catalog import (
    load_name_hints,
    load_ready_design_assets,
    load_semantic_category_map,
)
from app.domains.scene_compiler.compiler import (
    CompileError,
    compile_preview_scene,
    compute_furniture_bindings_hash,
)
from app.domains.scene_compiler.models import CompiledSceneArtifact
from app.domains.scene_compiler.schemas import (
    ARTIFACT_KIND_PREVIEW,
    COMPILER_VERSION,
    CompiledPreviewArtifactResponse,
    DesignAssetBindingResponse,
    PreviewManifestResponse,
    PreviewManifestV1,
)
from app.domains.scenes.builder import SceneSpecBuildInput
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from app.domains.scenes.freezing import (
    USER_SELECTED_CAMERA_PRESET_VERSION,
    _load_override_fixed_items,
)
from app.domains.scenes.preview_contract import build_preview_input_contract
from app.domains.scenes.service import SceneSpecSnapshotService
from app.domains.scenes.validation import SceneSpecValidationError


class SceneCompilerError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class SceneCompilerNotFoundError(SceneCompilerError):
    def __init__(self, code: str = "not_found", message: str = "not found") -> None:
        super().__init__(code, message)


def artifact_object_paths(
    *,
    tenant_id: str,
    snapshot_id: str,
    compiler_version: str,
    glb_hash: str,
    manifest_hash: str,
) -> tuple[str, str]:
    base = f"compiled-scenes/{tenant_id}/{snapshot_id}/{compiler_version}"
    return f"{base}/{glb_hash}.glb", f"{base}/{manifest_hash}.manifest.json"


class SceneCompilerService:
    def __init__(
        self,
        db_session: Session,
        *,
        storage: Storage,
        settings: Settings,
        design_model_storage: Storage | None = None,
    ) -> None:
        self.db_session = db_session
        self.storage = storage
        self.settings = settings
        # 设计模型私有桶：派生/上传 GLB 的 storage:// 句柄在此签名。缺省时回退通用桶。
        self.design_model_storage = (
            design_model_storage if design_model_storage is not None else storage
        )

    def _resolve_lod_uri(self, uri: str) -> str:
        # 仅出参翻译；canonical manifest 中的 storage:// 句柄保持不变（hash 语义锁定）。
        if uri.startswith("storage://"):
            return self.design_model_storage.signed_url(
                uri[len("storage://") :],
                expires_seconds=self.settings.storage_url_expire_seconds,
            )
        return uri

    def ensure_preview_artifact(
        self,
        *,
        user_id: str,
        tenant_id: str,
        job_id: str,
        scene_id: str,
    ) -> CompiledPreviewArtifactResponse:
        job = self.db_session.scalar(
            select(db_models.RenderJob).where(
                db_models.RenderJob.id == job_id,
                db_models.RenderJob.user_id == user_id,
                db_models.RenderJob.tenant_id == tenant_id,
            )
        )
        if job is None:
            raise SceneCompilerNotFoundError("job_not_found", "render job not found")

        scene = self.db_session.scalar(
            select(db_models.RenderScene).where(
                db_models.RenderScene.id == scene_id,
                db_models.RenderScene.render_job_id == job.id,
            )
        )
        if scene is None:
            raise SceneCompilerNotFoundError("scene_not_found", "render scene not found")
        if not scene.scene_spec_snapshot_id:
            raise SceneCompilerError(
                "missing_scene_spec_snapshot",
                "scene has no frozen SceneSpecSnapshot",
            )

        existing = self._get_fresh_artifact(
            tenant_id=tenant_id,
            snapshot_id=scene.scene_spec_snapshot_id,
            style_template_id=job.style_template_id,
        )
        if existing is not None:
            return self._to_response(existing, reused=True)

        return self._compile_for_snapshot(
            tenant_id=tenant_id,
            snapshot_id=scene.scene_spec_snapshot_id,
            style_template_id=job.style_template_id,
        )

    def _compile_for_snapshot(
        self, *, tenant_id: str, snapshot_id: str, style_template_id: str | None = None
    ) -> CompiledPreviewArtifactResponse:
        """按 SceneSpec 快照编译并持久化 preview artifact；不区分渲染/预览入口。"""
        try:
            spec = SceneSpecSnapshotService(self.db_session).load_spec(
                tenant_id=tenant_id,
                snapshot_id=snapshot_id,
            )
        except SceneSpecValidationError as exc:
            raise SceneCompilerError(
                getattr(exc, "code", "scene_spec_invalid") or "scene_spec_invalid",
                str(exc),
            ) from exc
        ready_assets = load_ready_design_assets(self.db_session, tenant_id=tenant_id)
        category_map = load_semantic_category_map(self.db_session, tenant_id=tenant_id)
        name_hints = load_name_hints(self.db_session, tenant_id=tenant_id)
        try:
            compiled = compile_preview_scene(
                spec,
                ready_assets=ready_assets,
                category_map=category_map,
                name_hints=name_hints,
                style_template_id=style_template_id,
            )
        except CompileError as exc:
            raise SceneCompilerError(exc.code, str(exc)) from exc

        glb_path, manifest_path = artifact_object_paths(
            tenant_id=tenant_id,
            snapshot_id=snapshot_id,
            compiler_version=COMPILER_VERSION,
            glb_hash=compiled.glb_content_hash,
            manifest_hash=compiled.manifest_content_hash,
        )
        try:
            self.storage.put_bytes(
                glb_path, "model/gltf-binary", compiled.glb_bytes
            )
            self.storage.put_bytes(
                manifest_path,
                "application/json",
                compiled.manifest_canonical_json.encode("utf-8"),
            )
        except StorageBackendError as exc:
            raise SceneCompilerError("storage_write_failed", str(exc)) from exc

        row = CompiledSceneArtifact(
            id=str(uuid4()),
            tenant_id=tenant_id,
            scene_spec_snapshot_id=snapshot_id,
            artifact_kind=ARTIFACT_KIND_PREVIEW,
            compiler_version=COMPILER_VERSION,
            scene_spec_content_hash=compiled.manifest.scene_spec_content_hash,
            asset_bindings_hash=compiled.manifest.asset_bindings_hash,
            compile_input_hash=compiled.manifest.compile_input_hash,
            glb_object_path=glb_path,
            glb_content_hash=compiled.glb_content_hash,
            glb_byte_size=len(compiled.glb_bytes),
            glb_content_type="model/gltf-binary",
            manifest_object_path=manifest_path,
            manifest_canonical_json=compiled.manifest_canonical_json,
            manifest_content_hash=compiled.manifest_content_hash,
        )
        self.db_session.add(row)
        try:
            self.db_session.commit()
        except IntegrityError:
            self.db_session.rollback()
            existing = self._get_artifact(
                tenant_id=tenant_id,
                snapshot_id=snapshot_id,
            )
            if existing is None:
                raise SceneCompilerError(
                    "artifact_persist_conflict",
                    "unique artifact conflict without readable row",
                ) from None
            return self._to_response(existing, reused=True)

        self.db_session.refresh(row)
        return self._to_response(row, reused=False)

    def ensure_room_preview_artifact(
        self,
        *,
        user_id: str,
        tenant_id: str,
        structure_snapshot_id: str,
        room_id: str,
    ) -> CompiledPreviewArtifactResponse:
        """免费 3D 预览：直接由结构快照 + 布局覆盖编译单房间 preview artifact。

        不创建 RenderJob、不扣额度、不触发 AI。预览是自由漫游场景，相机由客户端
        漫游决定；占位机位仅为满足 SceneSpecV2 冻结契约。优先启发式安全机位，
        密铺房间没有可出图机位时仍编译 GLB，避免出图校验把预览打成 500。
        产物按 scene_spec_content_hash 幂等缓存：布局/结构未变则复用，变了重编译。
        """
        structure_snapshot = self.db_session.get(
            db_models.StructureSnapshot, structure_snapshot_id
        )
        if structure_snapshot is None or (
            structure_snapshot.created_by_user_id is not None
            and structure_snapshot.created_by_user_id != user_id
        ):
            raise SceneCompilerNotFoundError(
                "structure_snapshot_not_found", "structure snapshot not found"
            )

        source = structure_snapshot_source(structure_snapshot)
        spatial_model = SpatialModelBuilder().build(source)
        structure_hash = layout_structure_hash(source)
        target_room = next(
            (room for room in spatial_model.rooms if room.id == room_id), None
        )
        if target_room is None:
            raise SceneCompilerNotFoundError(
                "room_not_found", f"room {room_id!r} not in structure snapshot"
            )

        fixed_by_room, layout_revision = _load_override_fixed_items(
            self.db_session,
            tenant_id=tenant_id,
            user_id=user_id,
            structure_snapshot=structure_snapshot,
            structure_hash=structure_hash,
        )
        fixed_items = fixed_by_room.get(target_room.id) or []
        kitchen_hint = kitchen_hint_from_rooms(spatial_model.rooms)
        layout = solve_room_layout(
            target_room,
            structure_hash=structure_hash,
            room_label=target_room.name or target_room.room_type,
            layout_revision=layout_revision,
            openings=spatial_model.openings,
            fixed_items=fixed_items or None,
            kitchen_hint=kitchen_hint,
        )
        known_slots = {item.slot_id for item in layout.items}
        user_override_slot_ids = frozenset(
            item.slot_id for item in fixed_items if item.slot_id in known_slots
        )

        # 占位机位只为冻结契约；客户端漫游不使用它。
        if len(target_room.polygon) < 3:
            raise SceneCompilerError(
                "room_polygon_invalid",
                f"room {room_id!r} polygon invalid",
            )
        size_contract = render_size_contract()
        preview_obstacles = [
            *camera_obstacles_for_layout(layout),
            *structural_camera_obstacles(spatial_model, target_room),
        ]
        try:
            camera_xy, placement_validated = preview_placeholder_camera_xy(
                target_room,
                width=size_contract.logical_viewport[0],
                height=size_contract.logical_viewport[1],
                obstacles=preview_obstacles,
            )
        except CameraPlacementError as exc:
            raise SceneCompilerError("no_safe_preview_camera", str(exc)) from exc
        try:
            viewport_contract = build_camera_viewport_contract(
                room=target_room,
                spatial_model=spatial_model,
                layout=layout,
                structure_hash=structure_hash,
                layout_revision=layout_revision,
                camera_preset_id=f"{USER_SELECTED_CAMERA_PRESET_VERSION}:{target_room.id}",
                camera_xy=camera_xy,
                eye_height_mm=1600.0,
                target_height_mm=1000.0,
                fov_horizontal_deg=65.0,
                validate_placement=placement_validated,
            )
        except CameraPlacementError:
            viewport_contract = build_camera_viewport_contract(
                room=target_room,
                spatial_model=spatial_model,
                layout=layout,
                structure_hash=structure_hash,
                layout_revision=layout_revision,
                camera_preset_id=f"{USER_SELECTED_CAMERA_PRESET_VERSION}:{target_room.id}",
                camera_xy=camera_xy,
                eye_height_mm=1600.0,
                target_height_mm=1000.0,
                fov_horizontal_deg=65.0,
                validate_placement=False,
            )
            placement_validated = False

        build_input = SceneSpecBuildInput(
            structure_snapshot_id=structure_snapshot.id,
            structure_hash=structure_hash,
            spatial_model=spatial_model,
            target_room_id=target_room.id,
            furniture_layout=layout,
            camera_xy=camera_xy,
            viewport_contract=viewport_contract,
            relax_camera_validation=not placement_validated,
            output_width=viewport_contract.logical_viewport.width,
            output_height=viewport_contract.logical_viewport.height,
            user_override_slot_ids=user_override_slot_ids,
        )
        try:
            spec = build_scene_spec_v2(
                build_input,
                input_contract=build_preview_input_contract(),
                style_name="",
                room_type=target_room.room_type or target_room.name or "room",
            )
        except SceneSpecValidationError as exc:
            raise SceneCompilerError(
                getattr(exc, "code", "scene_spec_invalid") or "scene_spec_invalid",
                str(exc),
            ) from exc

        # 预览幂等：spec content_hash 命中既有快照则复用其 artifact，否则新建快照。
        content_hash_value = spec.metadata.content_hash
        snapshot_row = self.db_session.scalar(
            select(db_models.SceneSpecSnapshot).where(
                db_models.SceneSpecSnapshot.tenant_id == tenant_id,
                db_models.SceneSpecSnapshot.content_hash == content_hash_value,
            )
        )
        if snapshot_row is None:
            snapshot_row = SceneSpecSnapshotService(self.db_session).create(
                tenant_id=tenant_id, spec=spec
            )
            self.db_session.commit()
        existing = self._get_fresh_artifact(
            tenant_id=tenant_id, snapshot_id=snapshot_row.id
        )
        if existing is not None:
            return self._to_response(existing, reused=True)
        return self._compile_for_snapshot(
            tenant_id=tenant_id, snapshot_id=snapshot_row.id
        )

    def _get_artifact(
        self, *, tenant_id: str, snapshot_id: str
    ) -> CompiledSceneArtifact | None:
        return self.db_session.scalar(
            select(CompiledSceneArtifact).where(
                CompiledSceneArtifact.tenant_id == tenant_id,
                CompiledSceneArtifact.scene_spec_snapshot_id == snapshot_id,
                CompiledSceneArtifact.artifact_kind == ARTIFACT_KIND_PREVIEW,
                CompiledSceneArtifact.compiler_version == COMPILER_VERSION,
            )
        )

    def _get_fresh_artifact(
        self, *, tenant_id: str, snapshot_id: str, style_template_id: str | None = None
    ) -> CompiledSceneArtifact | None:
        """命中缓存后校验资产绑定是否漂移（ASSET-ROOT-001 P5）。

        缓存命中键只含 (tenant, snapshot, kind, compiler_version)，不含目录状态；
        资产激活/下线后旧 manifest 会 stuck。此处用当前目录重算 asset_bindings_hash
        与缓存行比对，漂移则视为未命中（返回 None 触发重编译）。
        style_template_id 必须与首次编译同口径，否则风格专属资产会反复触发漂移重编译。
        """
        existing = self._get_artifact(tenant_id=tenant_id, snapshot_id=snapshot_id)
        if existing is None:
            return None
        try:
            spec = SceneSpecSnapshotService(self.db_session).load_spec(
                tenant_id=tenant_id,
                snapshot_id=snapshot_id,
            )
        except SceneSpecValidationError:
            return None
        ready_assets = load_ready_design_assets(self.db_session, tenant_id=tenant_id)
        current_hash = compute_furniture_bindings_hash(
            spec,
            ready_assets=ready_assets,
            category_map=load_semantic_category_map(self.db_session, tenant_id=tenant_id),
            name_hints=load_name_hints(self.db_session, tenant_id=tenant_id),
            style_template_id=style_template_id,
        )
        if current_hash != existing.asset_bindings_hash:
            # 漂移即过期：删除旧行，避免重编译时撞 (tenant,snapshot,kind,version) 唯一约束
            self.db_session.delete(existing)
            self.db_session.flush()
            return None
        return existing

    def _read_object_bytes(self, path: str, *, missing_code: str) -> bytes:
        try:
            opened = self.storage.open_object(path)
        except StorageObjectNotFoundError as exc:
            raise SceneCompilerError(
                missing_code,
                f"compiled object missing: {path}",
            ) from exc
        except StorageBackendError as exc:
            raise SceneCompilerError("storage_read_failed", str(exc)) from exc
        try:
            if hasattr(opened.body, "iter_chunks"):
                return b"".join(opened.body.iter_chunks())
            if hasattr(opened.body, "read"):
                data = opened.body.read()
                return data if isinstance(data, bytes) else bytes(data)
            if isinstance(opened.body, (bytes, bytearray)):
                return bytes(opened.body)
        finally:
            close = getattr(opened.body, "close", None)
            if callable(close):
                close()
        raise SceneCompilerError(
            "storage_read_failed",
            f"unsupported storage body for {path}",
        )

    def _issue_manifest_binding_tokens(
        self,
        *,
        tenant_id: str,
        scene_spec_snapshot_id: str,
        target_room_id: str,
        bindings,
    ) -> dict[str, str]:
        """响应边界为 manifest 绑定签发 binding_token（M4-6，不进任何内容 hash）。

        token 上下文取自冻结 spec（structure_snapshot_id / room_id /
        layout_revision），与渲染提交时 freezing 的校验上下文一致。resolved 绑定
        用 manifest 已钉定的 derivation_job_id 装载快照签发；unresolved 用全 null
        产物集签发。返回 slot_id -> token。spec 快照缺失且存在绑定时 fail-closed
        （binding_token_context_missing），禁止下发空 token。
        """
        from app.core.config import get_settings
        from app.domains.design_assets.active_artifacts import (
            BINDING_TOKEN_PURPOSES,
            resolve_snapshot_for_derivation_job,
        )
        from app.domains.design_assets.binding_token import (
            binding_token_document,
            compute_binding_token,
        )
        from app.domains.design_assets.models import DesignAsset
        from app.domains.scenes.service import (
            SceneSpecSnapshotNotFoundError,
            SceneSpecSnapshotService,
        )

        try:
            spec = SceneSpecSnapshotService(self.db_session).load_spec(
                tenant_id=tenant_id, snapshot_id=scene_spec_snapshot_id
            )
        except SceneSpecSnapshotNotFoundError:
            # 预览 artifact 必伴随 spec 快照。缺失时无法签发与冻结校验同源的 token，
            # fail-closed：禁止下发空 token 让客户端误以为可提交。
            if not bindings:
                return {}
            raise SceneCompilerError(
                "binding_token_context_missing",
                f"scene spec snapshot {scene_spec_snapshot_id} missing; "
                "cannot issue binding_token",
            ) from None
        structure_snapshot_id = spec.metadata.structure_snapshot_id
        layout_revision = int(spec.metadata.layout_revision)
        secret = get_settings().jwt_secret_key

        tokens: dict[str, str] = {}
        for binding in bindings:
            resolved = (
                binding.status == "resolved" and binding.design_asset_id is not None
            )
            snapshot = None
            job_id = getattr(binding, "derivation_job_id", None)
            if resolved:
                asset = self.db_session.get(DesignAsset, binding.design_asset_id)
                if asset is None or not isinstance(job_id, str) or not job_id:
                    raise SceneCompilerError(
                        "binding_token_snapshot_drift",
                        f"slot {binding.slot_id}: resolved 绑定缺少 derivation_job_id",
                    )
                snapshot = resolve_snapshot_for_derivation_job(
                    self.db_session, asset, job_id
                )
                if not snapshot.resolved:
                    raise SceneCompilerError(
                        "binding_token_snapshot_drift",
                        f"slot {binding.slot_id}: 钉定派生任务 {job_id} 无法装载",
                    )
            snap_ok = snapshot is not None and snapshot.resolved
            artifact_hashes = (
                snapshot.artifact_hashes()
                if snap_ok
                else {key: None for key in BINDING_TOKEN_PURPOSES}
            )
            document = binding_token_document(
                tenant_id=tenant_id,
                structure_snapshot_id=structure_snapshot_id,
                room_id=target_room_id,
                slot_id=binding.slot_id,
                status="resolved" if snap_ok else "unresolved",
                asset_id=binding.design_asset_id if snap_ok else None,
                design_asset_version_id=(
                    snapshot.design_asset_version_id if snap_ok else None
                ),
                derivation_job_id=snapshot.derivation_job_id if snap_ok else None,
                profile_hash=snapshot.profile_hash if snap_ok else None,
                artifact_hashes=artifact_hashes,
                unresolved_reason=(
                    None if snap_ok else (binding.reason_code or "no_match")
                ),
                layout_revision=layout_revision,
            )
            tokens[binding.slot_id] = compute_binding_token(document, secret)
        return tokens

    def _to_response(
        self, row: CompiledSceneArtifact, *, reused: bool
    ) -> CompiledPreviewArtifactResponse:
        # 完整性重验：行字段 ↔ manifest JSON ↔ 对象存储
        if sha256_hex(row.manifest_canonical_json.encode("utf-8")) != row.manifest_content_hash:
            raise SceneCompilerError(
                "manifest_hash_drift",
                "stored manifest hash drift",
            )
        try:
            manifest = PreviewManifestV1.model_validate(
                json.loads(row.manifest_canonical_json)
            )
        except Exception as exc:  # noqa: BLE001
            raise SceneCompilerError("invalid_stored_manifest", str(exc)) from exc

        if manifest.compiler_version != row.compiler_version:
            raise SceneCompilerError(
                "compiler_version_drift",
                "manifest compiler_version != artifact row",
            )
        if manifest.scene_spec_content_hash != row.scene_spec_content_hash:
            raise SceneCompilerError(
                "scene_spec_hash_drift",
                "manifest scene_spec hash != artifact row",
            )
        if manifest.compile_input_hash != row.compile_input_hash:
            raise SceneCompilerError(
                "compile_input_hash_drift",
                "manifest compile_input_hash != artifact row",
            )
        if manifest.asset_bindings_hash != row.asset_bindings_hash:
            raise SceneCompilerError(
                "asset_bindings_hash_drift",
                "manifest asset_bindings_hash != artifact row",
            )
        if manifest.glb_content_hash != row.glb_content_hash:
            raise SceneCompilerError(
                "manifest_glb_hash_drift",
                "manifest glb hash != artifact row",
            )
        if manifest.glb_byte_size != row.glb_byte_size:
            raise SceneCompilerError(
                "manifest_glb_size_drift",
                "manifest glb size != artifact row",
            )

        manifest_object = self._read_object_bytes(
            row.manifest_object_path, missing_code="manifest_object_missing"
        )
        if sha256_hex(manifest_object) != row.manifest_content_hash:
            raise SceneCompilerError(
                "manifest_object_hash_drift",
                "stored manifest object hash drift",
            )
        if manifest_object.decode("utf-8") != row.manifest_canonical_json:
            raise SceneCompilerError(
                "manifest_object_content_drift",
                "stored manifest object != row canonical json",
            )

        glb_bytes = self._read_object_bytes(
            row.glb_object_path, missing_code="glb_object_missing"
        )
        if len(glb_bytes) != row.glb_byte_size:
            raise SceneCompilerError(
                "glb_size_drift",
                "stored glb byte size drift",
            )
        if sha256_hex(glb_bytes) != row.glb_content_hash:
            raise SceneCompilerError(
                "glb_hash_drift",
                "stored glb content hash drift",
            )

        glb_url = self.storage.signed_url(
            row.glb_object_path,
            expires_seconds=self.settings.storage_url_expire_seconds,
        )
        # 出参翻译：把 furniture_bindings 内 LOD 的 storage:// 句柄换成签名 URL，
        # 让 C 端可直接加载；canonical manifest（库中存储）保持 storage:// 不变。
        def _tx(lod):  # noqa: ANN001, ANN202
            return (
                lod.model_copy(update={"uri": self._resolve_lod_uri(lod.uri)})
                if lod is not None
                else None
            )

        def _render_lod_for_client(binding):  # noqa: ANN001, ANN202
            # 近景兼容字段不再签发 canonical；存量 manifest 也在出参边界改写。
            return binding.preview_lod1 or binding.preview_lod or binding.render_lod

        # M4-6 响应边界动态签发 binding_token：token 不写入持久化 canonical
        # manifest、不参与任何内容指纹 hash，仅下发客户端原样回传。
        binding_tokens = self._issue_manifest_binding_tokens(
            tenant_id=row.tenant_id,
            scene_spec_snapshot_id=row.scene_spec_snapshot_id,
            target_room_id=manifest.target_room_id,
            bindings=manifest.furniture_bindings,
        )
        translated_bindings = []
        for binding in manifest.furniture_bindings:
            token = binding_tokens.get(binding.slot_id, "").strip()
            if not token:
                raise SceneCompilerError(
                    "binding_token_issue_failed",
                    f"slot {binding.slot_id}: 无法签发 binding_token",
                )
            translated_bindings.append(
                DesignAssetBindingResponse(
                    **{
                        **binding.model_dump(mode="python"),
                        "preview_lod": _tx(binding.preview_lod),
                        "render_lod": _tx(_render_lod_for_client(binding)),
                        "preview_lod1": _tx(binding.preview_lod1),
                        "preview_lod2": _tx(binding.preview_lod2),
                        "plan_2d": _tx(binding.plan_2d),
                        "binding_token": token,
                    }
                )
            )
        dumped = manifest.model_dump(mode="python", exclude={"furniture_bindings"})
        response_manifest = PreviewManifestResponse(
            **dumped,
            furniture_bindings=translated_bindings,
        )
        return CompiledPreviewArtifactResponse(
            artifact_id=row.id,
            artifact_kind=row.artifact_kind,
            compiler_version=row.compiler_version,
            scene_spec_snapshot_id=row.scene_spec_snapshot_id,
            scene_spec_content_hash=row.scene_spec_content_hash,
            compile_input_hash=row.compile_input_hash,
            glb_content_hash=row.glb_content_hash,
            glb_byte_size=row.glb_byte_size,
            glb_url=glb_url,
            manifest=response_manifest,
            reused=reused,
        )
