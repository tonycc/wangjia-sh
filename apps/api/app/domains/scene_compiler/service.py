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
from app.domains.scene_compiler.canonical import sha256_hex
from app.domains.scene_compiler.catalog import (
    load_ready_design_assets,
)
from app.domains.scene_compiler.compiler import CompileError, compile_preview_scene
from app.domains.scene_compiler.models import CompiledSceneArtifact
from app.domains.scene_compiler.schemas import (
    ARTIFACT_KIND_PREVIEW,
    COMPILER_VERSION,
    CompiledPreviewArtifactResponse,
    PreviewManifestV1,
)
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

        existing = self._get_artifact(
            tenant_id=tenant_id,
            snapshot_id=scene.scene_spec_snapshot_id,
        )
        if existing is not None:
            return self._to_response(existing, reused=True)

        try:
            spec = SceneSpecSnapshotService(self.db_session).load_spec(
                tenant_id=tenant_id,
                snapshot_id=scene.scene_spec_snapshot_id,
            )
        except SceneSpecValidationError as exc:
            raise SceneCompilerError(
                getattr(exc, "code", "scene_spec_invalid") or "scene_spec_invalid",
                str(exc),
            ) from exc
        ready_assets = load_ready_design_assets(self.db_session, tenant_id=tenant_id)
        try:
            compiled = compile_preview_scene(spec, ready_assets=ready_assets)
        except CompileError as exc:
            raise SceneCompilerError(exc.code, str(exc)) from exc

        glb_path, manifest_path = artifact_object_paths(
            tenant_id=tenant_id,
            snapshot_id=scene.scene_spec_snapshot_id,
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
            scene_spec_snapshot_id=scene.scene_spec_snapshot_id,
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
                snapshot_id=scene.scene_spec_snapshot_id,
            )
            if existing is None:
                raise SceneCompilerError(
                    "artifact_persist_conflict",
                    "unique artifact conflict without readable row",
                ) from None
            return self._to_response(existing, reused=True)

        self.db_session.refresh(row)
        return self._to_response(row, reused=False)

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
        translated_bindings = [
            binding.model_copy(
                update={
                    "preview_lod": binding.preview_lod.model_copy(
                        update={"uri": self._resolve_lod_uri(binding.preview_lod.uri)}
                    )
                    if binding.preview_lod is not None
                    else None,
                    "render_lod": binding.render_lod.model_copy(
                        update={"uri": self._resolve_lod_uri(binding.render_lod.uri)}
                    )
                    if binding.render_lod is not None
                    else None,
                }
            )
            for binding in manifest.furniture_bindings
        ]
        response_manifest = manifest.model_copy(
            update={"furniture_bindings": translated_bindings}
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
