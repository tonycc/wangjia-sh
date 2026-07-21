"""RENDER-002 PBR base render pipeline.

Explicit scene-level entrypoint only. It never marks selected assets or changes the
existing AI render scene terminal state.
"""

from __future__ import annotations

import tempfile
import threading
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.logging import log_event
from app.core.storage import Storage, StorageBackendError, StorageObjectNotFoundError
from app.db import models as db_models
from app.domains.scene_compiler.catalog import (
    load_ready_design_assets,
    load_ready_pbr_materials,
)
from app.domains.scene_compiler.compiler import CompileError, compile_render_scene_package
from app.domains.scene_compiler.schemas import ARTIFACT_KIND_RENDER, COMPILER_VERSION
from app.domains.scenes.service import SceneSpecSnapshotService
from app.integrations.scene_renderer.base import (
    AdapterCapabilityReport,
    RenderFileRefV1,
    SceneRendererAdapter,
    SceneRendererError,
)
from app.integrations.scene_renderer.bundle import (
    bundle_manifest_canonical_json,
    bundle_manifest_content_hash,
)
from app.integrations.scene_renderer.canonical import canonical_json_bytes, sha256_hex

PBR_ATTEMPT_TYPE = "pbr_render"
_RENDER_SEMAPHORES: dict[int, threading.BoundedSemaphore] = {}
_RENDER_SEMAPHORES_LOCK = threading.Lock()


class PbrRenderPipelineError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class PbrRenderPipeline:
    def __init__(
        self,
        *,
        db_session: Session,
        storage: Storage,
        renderer: SceneRendererAdapter,
        settings: Settings,
    ) -> None:
        self.db_session = db_session
        self.storage = storage
        self.renderer = renderer
        self.settings = settings

    def run_scene(
        self, *, scene_id: str, claim_token: str | None = None
    ) -> db_models.RenderAsset | None:
        if not self.settings.pbr_base_pipeline_enabled:
            log_event("pbr.pipeline.disabled", render_scene_id=scene_id)
            return None
        scene = self.db_session.get(db_models.RenderScene, scene_id)
        if scene is None:
            raise PbrRenderPipelineError("scene_not_found", scene_id)
        self._assert_fencing(scene, claim_token)
        job = scene.render_job
        if not scene.scene_spec_snapshot_id:
            raise PbrRenderPipelineError(
                "missing_scene_spec_snapshot",
                "scene has no frozen SceneSpecSnapshot",
            )
        spec = SceneSpecSnapshotService(self.db_session).load_spec(
            tenant_id=job.tenant_id,
            snapshot_id=scene.scene_spec_snapshot_id,
        )

        artifact_id = str(
            uuid5(
                NAMESPACE_URL,
                f"render-artifact:{scene.scene_spec_snapshot_id}:{COMPILER_VERSION}",
            )
        )
        glb_path = _render_object_path(
            tenant_id=job.tenant_id,
            snapshot_id=scene.scene_spec_snapshot_id,
            artifact_id=artifact_id,
            filename="render.glb",
        )
        package_path = _render_object_path(
            tenant_id=job.tenant_id,
            snapshot_id=scene.scene_spec_snapshot_id,
            artifact_id=artifact_id,
            filename="render-package.json",
        )
        try:
            compiled = compile_render_scene_package(
                spec,
                tenant_id=job.tenant_id,
                render_job_id=job.id,
                render_scene_id=scene.id,
                scene_spec_snapshot_id=scene.scene_spec_snapshot_id,
                render_artifact_id=artifact_id,
                render_glb_object_path=glb_path,
                render_manifest_object_path=package_path,
                ready_assets=load_ready_design_assets(
                    self.db_session, tenant_id=job.tenant_id
                ),
                ready_materials=load_ready_pbr_materials(
                    self.db_session, tenant_id=job.tenant_id
                ),
            )
        except CompileError as exc:
            raise PbrRenderPipelineError(exc.code, str(exc)) from exc

        capability = self.renderer.preflight()
        renderer_config_hash = _renderer_config_hash(
            renderer=self.renderer,
            capability=capability,
            settings=self.settings,
        )
        existing = self._find_success_asset(
            scene_id=scene.id,
            input_hash=compiled.package_content_hash,
            renderer_config_hash=renderer_config_hash,
        )
        if existing is not None:
            return existing

        attempt = self._create_attempt(
            scene_id=scene.id,
            input_hash=compiled.package_content_hash,
            renderer_config_hash=renderer_config_hash,
            runtime_version={
                "compiler_version": COMPILER_VERSION,
                "renderer_mode": self.settings.scene_renderer_mode,
                "renderer_config_hash": renderer_config_hash,
                "adapter_id": capability.adapter_id,
                "adapter_version": capability.adapter_version,
                "engine_version": capability.engine_version,
            },
        )
        started = perf_counter()
        try:
            self.storage.put_bytes(glb_path, "model/gltf-binary", compiled.glb_bytes)
            self.storage.put_bytes(
                package_path,
                "application/json",
                compiled.package_canonical_json.encode("utf-8"),
            )
            artifact = self._get_render_artifact(
                tenant_id=job.tenant_id,
                snapshot_id=scene.scene_spec_snapshot_id,
            )
            if artifact is None:
                artifact = db_models.CompiledSceneArtifact(
                    id=artifact_id,
                    tenant_id=job.tenant_id,
                    scene_spec_snapshot_id=scene.scene_spec_snapshot_id,
                    artifact_kind=ARTIFACT_KIND_RENDER,
                    compiler_version=COMPILER_VERSION,
                    scene_spec_content_hash=compiled.package.scene_spec_content_hash,
                    asset_bindings_hash=compiled.package_content_hash,
                    compile_input_hash=compiled.package.compile_input_hash,
                    glb_object_path=glb_path,
                    glb_content_hash=compiled.glb_content_hash,
                    glb_byte_size=len(compiled.glb_bytes),
                    glb_content_type="model/gltf-binary",
                    manifest_object_path=package_path,
                    manifest_canonical_json=compiled.package_canonical_json,
                    manifest_content_hash=compiled.package_content_hash,
                )
                self.db_session.add(artifact)
            attempt.compiled_scene_artifact_id = artifact.id
            self.db_session.commit()
        except StorageBackendError as exc:
            self._fail_attempt(attempt, "storage_write_failed", started)
            raise PbrRenderPipelineError("storage_write_failed", str(exc)) from exc
        except Exception as exc:
            self._fail_attempt(attempt, "artifact_write_failed", started)
            raise PbrRenderPipelineError("artifact_write_failed", str(exc)) from exc

        try:
            with tempfile.TemporaryDirectory(prefix="pbr-render-") as tmp:
                self._stage_package_inputs(compiled.package, Path(tmp) / "inputs")
                with _local_render_gate(self.settings.scene_renderer_concurrency):
                    with self._heartbeat_until_done(scene.id, claim_token):
                        bundle = self.renderer.render(
                            compiled.package,
                            Path(tmp),
                            float(self.settings.scene_renderer_timeout_seconds),
                            run_id=compiled.package_content_hash,
                        )
        except SceneRendererError as exc:
            self._fail_attempt(attempt, exc.code.value, started)
            raise PbrRenderPipelineError(exc.code.value, exc.message) from exc
        except PbrRenderPipelineError as exc:
            self._fail_attempt(attempt, exc.code, started)
            raise
        except Exception as exc:
            self._fail_attempt(attempt, "renderer_failed", started)
            raise PbrRenderPipelineError("renderer_failed", str(exc)) from exc

        if bundle.manifest.package_content_hash != compiled.package_content_hash:
            self._fail_attempt(attempt, "output_package_hash_mismatch", started)
            raise PbrRenderPipelineError(
                "output_package_hash_mismatch",
                "renderer bundle package hash does not match input package",
            )
        if bundle.manifest.renderer_config_hash != renderer_config_hash:
            self._fail_attempt(attempt, "renderer_config_hash_mismatch", started)
            raise PbrRenderPipelineError(
                "renderer_config_hash_mismatch",
                "renderer bundle config hash does not match preflight config",
            )
        total_output_bytes = sum(len(blob) for blob in bundle.files.values())
        if total_output_bytes > self.settings.scene_renderer_max_output_bytes:
            self._fail_attempt(attempt, "output_too_large", started)
            raise PbrRenderPipelineError(
                "output_too_large",
                f"renderer output {total_output_bytes} exceeds configured limit",
            )

        manifest_hash = bundle_manifest_content_hash(bundle.manifest)
        manifest_json = bundle_manifest_canonical_json(bundle.manifest)
        try:
            for name, blob in bundle.files.items():
                output = bundle.manifest.output_files[name]
                self.storage.put_bytes(output.object_path, output.content_type, blob)
            manifest_object_path = (
                f"pbr-render/{job.tenant_id}/{scene.scene_spec_snapshot_id}/"
                f"{bundle.manifest.renderer_config_hash}/"
                f"{compiled.package_content_hash}/{manifest_hash}/manifest.json"
            )
            self.storage.put_bytes(
                manifest_object_path,
                "application/json",
                manifest_json.encode("utf-8"),
            )
        except StorageBackendError as exc:
            self._fail_attempt(attempt, "storage_write_failed", started)
            raise PbrRenderPipelineError("storage_write_failed", str(exc)) from exc
        except Exception as exc:
            self._fail_attempt(attempt, "storage_write_failed", started)
            raise PbrRenderPipelineError("storage_write_failed", str(exc)) from exc

        pbr = bundle.manifest.output_files["pbr_base.png"]
        try:
            image_url = self.storage.signed_url(
                pbr.object_path,
                expires_seconds=self.settings.storage_url_expire_seconds,
            )
        except Exception as exc:
            self._fail_attempt(attempt, "storage_signed_url_failed", started)
            raise PbrRenderPipelineError("storage_signed_url_failed", str(exc)) from exc
        try:
            self.db_session.refresh(scene)
            self._assert_fencing(scene, claim_token)
        except PbrRenderPipelineError as exc:
            self._fail_attempt(attempt, exc.code, started)
            raise
        asset = db_models.RenderAsset(
            id=str(uuid4()),
            render_scene_id=scene.id,
            image_url=image_url,
            width=bundle.manifest.width_px,
            height=bundle.manifest.height_px,
            status="candidate",
            variant="pbr_base",
            object_path=pbr.object_path,
            content_hash=pbr.sha256,
            render_input_hash=compiled.package_content_hash,
            renderer_config_hash=renderer_config_hash,
            mime_type=pbr.content_type,
            provenance_manifest_json={
                "manifest_object_path": manifest_object_path,
                "manifest_hash": manifest_hash,
                "package_content_hash": compiled.package_content_hash,
                "renderer_config_hash": bundle.manifest.renderer_config_hash,
            },
        )
        self.db_session.add(asset)
        attempt.status = "SUCCEEDED"
        attempt.asset_id = asset.id
        attempt.output_manifest_hash = manifest_hash
        attempt.duration_ms = int((perf_counter() - started) * 1000)
        attempt.finished_at = datetime.now(UTC)
        try:
            self.db_session.commit()
        except IntegrityError:
            self.db_session.rollback()
            existing = self._find_success_asset(
                scene_id=scene.id,
                input_hash=compiled.package_content_hash,
                renderer_config_hash=renderer_config_hash,
            )
            if existing is not None:
                self._mark_attempt_deduplicated(
                    attempt_id=attempt.id,
                    asset_id=existing.id,
                    started=started,
                )
                return existing
            raise
        return asset

    def _find_success_asset(
        self, *, scene_id: str, input_hash: str, renderer_config_hash: str
    ) -> db_models.RenderAsset | None:
        attempt = self.db_session.scalar(
            select(db_models.RenderAttempt).where(
                db_models.RenderAttempt.render_scene_id == scene_id,
                db_models.RenderAttempt.attempt_type == PBR_ATTEMPT_TYPE,
                db_models.RenderAttempt.input_hash == input_hash,
                db_models.RenderAttempt.renderer_config_hash == renderer_config_hash,
                db_models.RenderAttempt.status == "SUCCEEDED",
                db_models.RenderAttempt.asset_id.is_not(None),
            )
        )
        if attempt is None or attempt.asset_id is None:
            return None
        return self.db_session.get(db_models.RenderAsset, attempt.asset_id)

    def _get_render_artifact(
        self, *, tenant_id: str, snapshot_id: str
    ) -> db_models.CompiledSceneArtifact | None:
        return self.db_session.scalar(
            select(db_models.CompiledSceneArtifact).where(
                db_models.CompiledSceneArtifact.tenant_id == tenant_id,
                db_models.CompiledSceneArtifact.scene_spec_snapshot_id == snapshot_id,
                db_models.CompiledSceneArtifact.artifact_kind == ARTIFACT_KIND_RENDER,
                db_models.CompiledSceneArtifact.compiler_version == COMPILER_VERSION,
            )
        )

    def _create_attempt(
        self,
        *,
        scene_id: str,
        input_hash: str,
        renderer_config_hash: str,
        runtime_version: dict,
    ) -> db_models.RenderAttempt:
        for _ in range(3):
            attempt_no = (
                self.db_session.scalar(
                    select(func.max(db_models.RenderAttempt.attempt_no)).where(
                        db_models.RenderAttempt.render_scene_id == scene_id,
                        db_models.RenderAttempt.attempt_type == PBR_ATTEMPT_TYPE,
                    )
                )
                or 0
            ) + 1
            attempt = db_models.RenderAttempt(
                id=str(uuid4()),
                render_scene_id=scene_id,
                attempt_type=PBR_ATTEMPT_TYPE,
                attempt_no=attempt_no,
                status="RUNNING",
                started_at=datetime.now(UTC),
                input_hash=input_hash,
                renderer_config_hash=renderer_config_hash,
                runtime_version_json=runtime_version,
            )
            self.db_session.add(attempt)
            try:
                self.db_session.commit()
                return attempt
            except IntegrityError:
                self.db_session.rollback()
        raise PbrRenderPipelineError("attempt_create_conflict", "attempt_no conflict")

    def _fail_attempt(
        self,
        attempt: db_models.RenderAttempt,
        error_code: str,
        started: float,
    ) -> None:
        attempt.status = "FAILED"
        attempt.error_code = error_code
        attempt.duration_ms = int((perf_counter() - started) * 1000)
        attempt.finished_at = datetime.now(UTC)
        self.db_session.commit()

    def _assert_fencing(
        self, scene: db_models.RenderScene, claim_token: str | None
    ) -> None:
        if not claim_token or scene.claim_token != claim_token:
            raise PbrRenderPipelineError("fencing_failed", "claim_token mismatch")
        if scene.lease_expires_at is None:
            raise PbrRenderPipelineError("fencing_failed", "missing lease expiry")
        expires_at = scene.lease_expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= datetime.now(UTC):
            raise PbrRenderPipelineError("fencing_failed", "lease expired")

    @contextmanager
    def _heartbeat_until_done(self, scene_id: str, claim_token: str | None):
        if not claim_token:
            raise PbrRenderPipelineError("fencing_failed", "claim_token required")
        self._heartbeat_once(scene_id=scene_id, claim_token=claim_token, strict=True)
        stop = threading.Event()
        bind = self.db_session.get_bind()
        interval = max(1.0, min(30.0, self.settings.render_scene_lease_seconds / 3))

        def loop() -> None:
            factory = sessionmaker(bind=bind, autoflush=False, autocommit=False)
            while not stop.wait(interval):
                session = factory()
                try:
                    _heartbeat_scene_with_session(
                        session=session,
                        scene_id=scene_id,
                        claim_token=claim_token,
                        lease_seconds=self.settings.render_scene_lease_seconds,
                        strict=False,
                    )
                finally:
                    session.close()

        thread = threading.Thread(target=loop, name=f"pbr-heartbeat-{scene_id}", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=2)
            self._heartbeat_once(scene_id=scene_id, claim_token=claim_token, strict=True)

    def _heartbeat_once(
        self, *, scene_id: str, claim_token: str, strict: bool
    ) -> None:
        _heartbeat_scene_with_session(
            session=self.db_session,
            scene_id=scene_id,
            claim_token=claim_token,
            lease_seconds=self.settings.render_scene_lease_seconds,
            strict=strict,
        )

    def _mark_attempt_deduplicated(
        self, *, attempt_id: str, asset_id: str, started: float
    ) -> None:
        attempt = self.db_session.get(db_models.RenderAttempt, attempt_id)
        if attempt is None:
            return
        attempt.status = "FAILED"
        attempt.error_code = "deduplicated"
        attempt.asset_id = asset_id
        attempt.duration_ms = int((perf_counter() - started) * 1000)
        attempt.finished_at = datetime.now(UTC)
        self.db_session.commit()

    def _stage_package_inputs(
        self, package, staging_dir: Path
    ) -> dict[str, dict[str, str | int]]:
        staging_dir.mkdir(parents=True, exist_ok=True)
        refs = _package_file_refs(package)
        staged: dict[str, dict[str, str | int]] = {}
        for ref in refs:
            blob = self._read_object_bytes(ref)
            if len(blob) != ref.byte_size:
                raise PbrRenderPipelineError(
                    "input_byte_size_mismatch",
                    f"{ref.object_path} expected {ref.byte_size}, got {len(blob)}",
                )
            digest = sha256_hex(blob)
            if digest != ref.sha256:
                raise PbrRenderPipelineError(
                    "input_hash_mismatch",
                    f"{ref.object_path} expected {ref.sha256}, got {digest}",
                )
            suffix = Path(ref.object_path).suffix or ".bin"
            local_path = staging_dir / digest[:2] / f"{digest}{suffix}"
            local_path.parent.mkdir(parents=True, exist_ok=True)
            local_path.write_bytes(blob)
            staged[ref.object_path] = {
                "local_path": str(local_path),
                "sha256": digest,
                "byte_size": len(blob),
                "content_type": ref.content_type,
                "kind": ref.kind,
            }
        (staging_dir.parent / "staged-files.json").write_text(
            canonical_json_bytes(staged).decode("utf-8"),
            encoding="utf-8",
        )
        return staged

    def _read_object_bytes(self, ref: RenderFileRefV1) -> bytes:
        try:
            download = self.storage.open_object(ref.object_path)
        except StorageObjectNotFoundError as exc:
            raise PbrRenderPipelineError(
                "input_object_missing", ref.object_path
            ) from exc
        except Exception as exc:
            raise PbrRenderPipelineError("input_staging_failed", str(exc)) from exc
        body = download.body
        if hasattr(body, "read"):
            data = body.read()
        else:
            data = body
        if not isinstance(data, bytes):
            data = bytes(data)
        if download.content_length is not None and download.content_length != len(data):
            raise PbrRenderPipelineError(
                "input_byte_size_mismatch",
                f"{ref.object_path} advertised {download.content_length}, read {len(data)}",
            )
        return data


def _render_object_path(
    *,
    tenant_id: str,
    snapshot_id: str,
    artifact_id: str,
    filename: str,
) -> str:
    return (
        f"compiled-scenes/{tenant_id}/{snapshot_id}/"
        f"{COMPILER_VERSION}/render/{artifact_id}/{filename}"
    )


def _package_file_refs(package) -> list[RenderFileRefV1]:
    refs: dict[str, RenderFileRefV1] = {
        package.render_glb.object_path: package.render_glb,
        package.manifest_object.object_path: package.manifest_object,
    }
    for ref in package.assets:
        refs.setdefault(ref.object_path, ref)
    for slot in package.material_slots.values():
        for ref in (
            slot.base_color,
            slot.normal,
            slot.roughness,
            slot.metallic,
            slot.ao,
        ):
            if ref is not None:
                refs.setdefault(ref.object_path, ref)
    for instance in package.instances:
        if instance.asset_file is not None:
            refs.setdefault(instance.asset_file.object_path, instance.asset_file)
    return list(refs.values())


def _renderer_config_hash(
    *,
    renderer: SceneRendererAdapter,
    capability: AdapterCapabilityReport,
    settings: Settings,
) -> str:
    explicit = getattr(renderer, "renderer_config_hash", None)
    if isinstance(explicit, str) and len(explicit) == 64:
        return explicit
    payload = {
        "adapter_id": capability.adapter_id,
        "adapter_version": capability.adapter_version,
        "engine": capability.engine,
        "engine_version": capability.engine_version,
        "mode": settings.scene_renderer_mode,
        "timeout_seconds": settings.scene_renderer_timeout_seconds,
        "max_output_bytes": settings.scene_renderer_max_output_bytes,
    }
    return sha256_hex(canonical_json_bytes(payload))


def _heartbeat_scene_with_session(
    *,
    session: Session,
    scene_id: str,
    claim_token: str,
    lease_seconds: int,
    strict: bool,
) -> None:
    now = datetime.now(UTC)
    result = session.execute(
        update(db_models.RenderScene)
        .where(
            db_models.RenderScene.id == scene_id,
            db_models.RenderScene.claim_token == claim_token,
            db_models.RenderScene.lease_expires_at.is_not(None),
            db_models.RenderScene.lease_expires_at > now,
        )
        .values(
            heartbeat_at=now,
            lease_expires_at=now + timedelta(seconds=lease_seconds),
        )
        .execution_options(synchronize_session=False)
    )
    session.commit()
    if strict and result.rowcount != 1:
        raise PbrRenderPipelineError("fencing_failed", "lease heartbeat failed")


@contextmanager
def _local_render_gate(limit: int):
    normalized = max(1, int(limit or 1))
    with _RENDER_SEMAPHORES_LOCK:
        semaphore = _RENDER_SEMAPHORES.get(normalized)
        if semaphore is None:
            semaphore = threading.BoundedSemaphore(normalized)
            _RENDER_SEMAPHORES[normalized] = semaphore
    semaphore.acquire()
    try:
        yield
    finally:
        semaphore.release()
