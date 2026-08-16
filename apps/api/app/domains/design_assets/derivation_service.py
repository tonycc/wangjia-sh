"""Transactional orchestration for one design-model derivation job."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.storage import (
    Storage,
    StorageBackendError,
    StorageDownload,
    StorageObjectNotFoundError,
)
from app.domains.design_assets.artifact_profiles import (
    DERIVATION_PROFILE_VERSION,
    SOURCE_ASSET_PROFILE,
    derivation_profile_hash,
)
from app.domains.design_assets.artifact_validation import (
    ArtifactValidationError,
    ValidatedArtifact,
    validate_converter_artifacts,
)
from app.domains.design_assets.derivation import (
    DerivationError,
    DerivationManifestV1,
    DerivationRequestV1,
    ResolvedConverterArtifact,
    build_derivation_request,
    write_derivation_request,
)
from app.domains.design_assets.models import (
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetLod,
    DesignAssetValidationReport,
    DesignAssetVersion,
)
from app.domains.design_assets.source_ingestion import (
    SourceIngestionError,
    extract_staged_source_archive,
    validate_staged_fbx,
    validate_staged_obj,
)

DERIVATION_RESULT_SCHEMA_VERSION = "design-asset-derivation-result-v1"
DERIVATION_SYSTEM_ACTOR = "system:model-derivation"
DERIVATION_SUCCESS_STATUS = "awaiting_review"
DERIVATION_TERMINAL_STATUSES = frozenset({DERIVATION_SUCCESS_STATUS, "completed"})
DERIVATION_MAX_ATTEMPTS = 3


class DerivationJobNotFoundError(Exception):
    def __init__(self, job_id: str) -> None:
        super().__init__(f"derivation job not found: {job_id}")
        self.job_id = job_id


class DerivationJobNotTerminalError(Exception):
    def __init__(self, job_id: str, status: str) -> None:
        super().__init__(f"derivation job {job_id} not terminal (status={status})")
        self.job_id = job_id
        self.status = status


class DerivationConverter(Protocol):
    def convert(
        self,
        *,
        request_path: Path,
        request: DerivationRequestV1,
        workspace: Path,
    ) -> tuple[DerivationManifestV1, tuple[ResolvedConverterArtifact, ...]]: ...


@dataclass(frozen=True, slots=True)
class DerivationRunResult:
    job_id: str
    status: str
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class _ClaimedJob:
    job_id: str
    tenant_id: str
    design_asset_id: str
    design_asset_version_id: str
    source_object_path: str
    source_content_hash: str
    source_byte_size: int
    source_format: str
    profile_version: str
    profile_hash: str


class DesignAssetDerivationService:
    def __init__(
        self,
        db: Session,
        storage: Storage,
        converter: DerivationConverter,
        *,
        workspace_root: Path | None = None,
        minimum_free_bytes: int = 0,
        max_attempts: int = DERIVATION_MAX_ATTEMPTS,
    ) -> None:
        if minimum_free_bytes < 0:
            raise ValueError("minimum free bytes cannot be negative")
        if max_attempts <= 0:
            raise ValueError("max attempts must be positive")
        self.db = db
        self.storage = storage
        self.converter = converter
        self.workspace_root = workspace_root
        self.minimum_free_bytes = minimum_free_bytes
        self.max_attempts = max_attempts

    def run(self, job_id: str) -> DerivationRunResult:
        claimed, existing_status = self._claim(job_id)
        if claimed is None:
            return DerivationRunResult(job_id=job_id, status=existing_status)

        try:
            with TemporaryDirectory(
                prefix=f"design-model-{job_id}-",
                dir=self._workspace_parent(),
            ) as raw_workspace:
                workspace = Path(raw_workspace).resolve(strict=True)
                self._check_free_space(workspace)
                self._set_stage(job_id, "downloading")
                staged_source = self._download_source(claimed, workspace)
                if claimed.source_format == "zip":
                    self._set_stage(job_id, "extracting")
                    extracted = workspace / "extracted"
                    extracted.mkdir(mode=0o700)
                    source_file = extract_staged_source_archive(staged_source, extracted)
                elif claimed.source_format == "fbx":
                    validate_staged_fbx(staged_source)
                    source_file = staged_source
                elif claimed.source_format == "obj":
                    validate_staged_obj(staged_source)
                    source_file = staged_source
                else:
                    raise SourceIngestionError(
                        "SOURCE_FORMAT_UNSUPPORTED", "不支持的源文件格式"
                    )

                output = workspace / "output"
                output.mkdir(mode=0o700)
                request = build_derivation_request(
                    job_id=claimed.job_id,
                    tenant_id=claimed.tenant_id,
                    design_asset_id=claimed.design_asset_id,
                    design_asset_version_id=claimed.design_asset_version_id,
                    source_content_hash=claimed.source_content_hash,
                    source_file=source_file,
                    output_directory=output,
                )
                request_path = write_derivation_request(workspace / "request.json", request)
                self._set_stage(job_id, "converting")
                manifest, outputs = self.converter.convert(
                    request_path=request_path,
                    request=request,
                    workspace=workspace,
                )
                self._set_stage(job_id, "validating")
                validated = validate_converter_artifacts(outputs)
                self._set_stage(job_id, "uploading")
                result_manifest = self._upload_outputs(claimed, manifest, validated)
                self._set_stage(job_id, "finalizing")
                self._finalize(claimed, manifest, validated, result_manifest)
            return DerivationRunResult(job_id=job_id, status=DERIVATION_SUCCESS_STATUS)
        except SourceIngestionError as error:
            return self._fail(job_id, error.code, error.message)
        except ArtifactValidationError as error:
            return self._fail(job_id, error.code, error.message)
        except DerivationError as error:
            return self._fail(job_id, error.code, error.message)
        except (StorageBackendError, StorageObjectNotFoundError):
            return self._fail(job_id, "DERIVATION_STORAGE_UNAVAILABLE", "模型对象存储不可用")
        except Exception as error:  # noqa: BLE001 - must converge the durable job to a terminal state
            return self._fail(
                job_id,
                "DERIVATION_INTERNAL_ERROR",
                f"模型派生发生内部错误：{error.__class__.__name__}",
            )

    def _claim(self, job_id: str) -> tuple[_ClaimedJob | None, str]:
        job = self.db.scalar(
            select(DesignAssetDerivationJob)
            .where(
                DesignAssetDerivationJob.id == job_id,
                DesignAssetDerivationJob.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if job is None:
            self.db.rollback()
            return None, "not_found"
        if job.status in DERIVATION_TERMINAL_STATUSES:
            self.db.rollback()
            return None, job.status
        if job.status != "queued":
            self.db.rollback()
            return None, job.status
        if job.attempt_count >= self.max_attempts:
            job.status = "failed"
            job.current_stage = "failed"
            job.error_code = "DERIVATION_ATTEMPTS_EXHAUSTED"
            job.error_message = "模型派生重试次数已耗尽"
            job.finished_at = datetime.now(UTC)
            job.updated_by = DERIVATION_SYSTEM_ACTOR
            self.db.commit()
            return None, "failed"

        version = self.db.scalar(
            select(DesignAssetVersion).where(
                DesignAssetVersion.id == job.design_asset_version_id,
                DesignAssetVersion.tenant_id == job.tenant_id,
                DesignAssetVersion.design_asset_id == job.design_asset_id,
                DesignAssetVersion.deleted_at.is_(None),
            )
        )
        if (
            version is None
            or version.source_object_path != job.source_object_path
            or version.source_content_hash != job.source_content_hash
            or version.source_byte_size is None
            or version.source_format not in {"fbx", "obj", "zip"}
        ):
            job.status = "failed"
            job.current_stage = "failed"
            job.error_code = "DERIVATION_SOURCE_METADATA_INVALID"
            job.error_message = "源版本元数据不完整或与任务不匹配"
            job.finished_at = datetime.now(UTC)
            job.updated_by = DERIVATION_SYSTEM_ACTOR
            self.db.commit()
            return None, "failed"
        current_profile_hash = derivation_profile_hash()
        if (
            job.profile_version != DERIVATION_PROFILE_VERSION
            or job.profile_hash != current_profile_hash
        ):
            job.status = "failed"
            job.current_stage = "failed"
            job.error_code = "DERIVATION_PROFILE_MISMATCH"
            job.error_message = "任务配置版本与当前 Worker 不匹配"
            job.finished_at = datetime.now(UTC)
            job.updated_by = DERIVATION_SYSTEM_ACTOR
            self.db.commit()
            return None, "failed"

        job.status = "processing"
        job.current_stage = "claiming"
        job.attempt_count += 1
        job.started_at = datetime.now(UTC)
        job.finished_at = None
        job.error_code = None
        job.error_message = None
        job.updated_by = DERIVATION_SYSTEM_ACTOR
        claimed = _ClaimedJob(
            job_id=job.id,
            tenant_id=job.tenant_id,
            design_asset_id=job.design_asset_id,
            design_asset_version_id=job.design_asset_version_id,
            source_object_path=job.source_object_path,
            source_content_hash=job.source_content_hash,
            source_byte_size=version.source_byte_size,
            source_format=version.source_format,
            profile_version=job.profile_version,
            profile_hash=job.profile_hash,
        )
        self.db.commit()
        return claimed, "processing"

    def _set_stage(self, job_id: str, stage: str) -> None:
        job = self.db.get(DesignAssetDerivationJob, job_id)
        if job is None or job.status != "processing":
            self.db.rollback()
            raise DerivationError("DERIVATION_JOB_STATE_CONFLICT", "派生任务状态已变化")
        job.current_stage = stage
        job.updated_by = DERIVATION_SYSTEM_ACTOR
        self.db.commit()

    def _download_source(self, claimed: _ClaimedJob, workspace: Path) -> Path:
        opened = self.storage.open_object(claimed.source_object_path)
        if (
            opened.content_length is not None
            and opened.content_length != claimed.source_byte_size
        ):
            self._close_body(opened)
            raise DerivationError(
                "DERIVATION_SOURCE_SIZE_MISMATCH", "源对象大小与入库记录不一致"
            )
        destination = workspace / f"source.{claimed.source_format}"
        digest = hashlib.sha256()
        total = 0
        try:
            with destination.open("xb") as source_file:
                for chunk in self._iter_download(opened):
                    total += len(chunk)
                    if (
                        total > claimed.source_byte_size
                        or total > SOURCE_ASSET_PROFILE.max_byte_size
                    ):
                        raise DerivationError(
                            "DERIVATION_SOURCE_SIZE_MISMATCH", "源对象超过登记大小"
                        )
                    digest.update(chunk)
                    source_file.write(chunk)
        finally:
            self._close_body(opened)
        if total != claimed.source_byte_size:
            raise DerivationError(
                "DERIVATION_SOURCE_SIZE_MISMATCH", "源对象实际大小与入库记录不一致"
            )
        if digest.hexdigest() != claimed.source_content_hash:
            raise DerivationError(
                "DERIVATION_SOURCE_HASH_MISMATCH", "源对象 SHA-256 与入库记录不一致"
            )
        return destination

    def _upload_outputs(
        self,
        claimed: _ClaimedJob,
        manifest: DerivationManifestV1,
        artifacts: tuple[ValidatedArtifact, ...],
    ) -> dict:
        uploaded: list[dict] = []
        root = (
            f"design-assets/{claimed.tenant_id}/{claimed.design_asset_id}/"
            f"{claimed.design_asset_version_id}/derived/{claimed.profile_hash}"
        )
        for artifact in sorted(
            artifacts,
            key=lambda item: (item.declaration.purpose, item.declaration.variant),
        ):
            declaration = artifact.declaration
            object_path = (
                f"{root}/{declaration.purpose}/{declaration.variant}/"
                f"{artifact.content_hash}.{declaration.format}"
            )
            stored = self.storage.put_bytes(
                object_path,
                declaration.mime_type,
                artifact.path.read_bytes(),
                public_read=False,
            )
            if (
                stored.path != object_path
                or stored.size_bytes != artifact.byte_size
                or stored.content_type != declaration.mime_type
            ):
                raise DerivationError(
                    "DERIVATION_UPLOAD_MISMATCH", f"{declaration.purpose} 上传结果不一致"
                )
            stat = self.storage.stat_object(object_path)
            if stat.size_bytes != artifact.byte_size or stat.content_type != declaration.mime_type:
                raise DerivationError(
                    "DERIVATION_UPLOAD_MISMATCH", f"{declaration.purpose} 对象复核失败"
                )
            uploaded.append(self._artifact_result(artifact, object_path))

        core_manifest = {
            "schema_version": DERIVATION_RESULT_SCHEMA_VERSION,
            "job_id": claimed.job_id,
            "tenant_id": claimed.tenant_id,
            "design_asset_id": claimed.design_asset_id,
            "design_asset_version_id": claimed.design_asset_version_id,
            "source_content_hash": claimed.source_content_hash,
            "profile_version": claimed.profile_version,
            "profile_hash": claimed.profile_hash,
            "canonical_frame_version": manifest.canonical_frame_version,
            "canonical_forward_axis": manifest.canonical_forward_axis,
            "source_to_canonical_matrix": list(manifest.source_to_canonical_matrix),
            "canonical_bounds": manifest.canonical_bounds.model_dump(mode="json"),
            "toolchain": manifest.toolchain.model_dump(mode="json"),
            "artifacts": uploaded,
        }
        manifest_hash = _canonical_hash(core_manifest)
        manifest_path = f"{root}/manifests/{manifest_hash}.json"
        result = {
            **core_manifest,
            "manifest_hash": manifest_hash,
            "manifest_object_path": manifest_path,
        }
        stored_manifest = self.storage.put_json(manifest_path, result)
        if stored_manifest.path != manifest_path:
            raise DerivationError("DERIVATION_UPLOAD_MISMATCH", "派生 manifest 上传失败")
        return result

    def _finalize(
        self,
        claimed: _ClaimedJob,
        manifest: DerivationManifestV1,
        artifacts: tuple[ValidatedArtifact, ...],
        result_manifest: dict,
    ) -> None:
        job = self.db.scalar(
            select(DesignAssetDerivationJob)
            .where(DesignAssetDerivationJob.id == claimed.job_id)
            .with_for_update()
        )
        version = self.db.scalar(
            select(DesignAssetVersion)
            .where(DesignAssetVersion.id == claimed.design_asset_version_id)
            .with_for_update()
        )
        if job is None or version is None or job.status != "processing":
            self.db.rollback()
            raise DerivationError("DERIVATION_JOB_STATE_CONFLICT", "派生任务无法完成提交")
        if (
            job.profile_hash != claimed.profile_hash
            or job.source_content_hash != claimed.source_content_hash
        ):
            self.db.rollback()
            raise DerivationError("DERIVATION_JOB_STATE_CONFLICT", "派生任务身份已变化")
        existing = list(
            self.db.scalars(
                select(DesignAssetArtifact).where(
                    DesignAssetArtifact.derivation_job_id == job.id,
                    DesignAssetArtifact.deleted_at.is_(None),
                )
            ).all()
        )
        if existing:
            self.db.rollback()
            raise DerivationError("DERIVATION_ARTIFACT_CONFLICT", "派生任务已存在产物记录")

        result_by_identity = {
            (item["purpose"], item["variant"]): item for item in result_manifest["artifacts"]
        }
        for artifact in artifacts:
            declaration = artifact.declaration
            result = result_by_identity[(declaration.purpose, declaration.variant)]
            artifact_id = str(uuid4())
            self.db.add(
                DesignAssetArtifact(
                    id=artifact_id,
                    tenant_id=claimed.tenant_id,
                    design_asset_id=claimed.design_asset_id,
                    design_asset_version_id=claimed.design_asset_version_id,
                    derivation_job_id=claimed.job_id,
                    purpose=declaration.purpose,
                    variant=declaration.variant,
                    format=declaration.format,
                    object_path=result["object_path"],
                    mime_type=declaration.mime_type,
                    content_hash=artifact.content_hash,
                    byte_size=artifact.byte_size,
                    triangle_count=artifact.triangle_count,
                    vertex_count=artifact.vertex_count,
                    material_count=artifact.material_count,
                    draw_call_count=artifact.draw_call_count,
                    max_texture_edge_px=artifact.max_texture_edge_px,
                    max_image_edge_px=artifact.max_image_edge_px,
                    profile_version=claimed.profile_version,
                    profile_hash=claimed.profile_hash,
                    quality_status="passed",
                    created_by=DERIVATION_SYSTEM_ACTOR,
                    updated_by=DERIVATION_SYSTEM_ACTOR,
                )
            )
            report_metrics = {
                "byte_size": artifact.byte_size,
                "content_hash": artifact.content_hash,
                "triangle_count": artifact.triangle_count,
                "vertex_count": artifact.vertex_count,
                "material_count": artifact.material_count,
                "draw_call_count": artifact.draw_call_count,
                "max_texture_edge_px": artifact.max_texture_edge_px,
                "max_image_edge_px": artifact.max_image_edge_px,
            }
            report_document = {
                "scope": "artifact",
                "status": "passed",
                "purpose": declaration.purpose,
                "variant": declaration.variant,
                "profile_hash": claimed.profile_hash,
                "metrics": report_metrics,
                "issues": [],
            }
            self.db.add(
                DesignAssetValidationReport(
                    id=str(uuid4()),
                    tenant_id=claimed.tenant_id,
                    design_asset_id=claimed.design_asset_id,
                    design_asset_version_id=claimed.design_asset_version_id,
                    derivation_job_id=claimed.job_id,
                    artifact_id=artifact_id,
                    report_key=f"artifact:{declaration.purpose}:{declaration.variant}",
                    scope="artifact",
                    status="passed",
                    profile_version=claimed.profile_version,
                    profile_hash=claimed.profile_hash,
                    issues_json=[],
                    metrics_json=report_metrics,
                    report_hash=_canonical_hash(report_document),
                    created_by=DERIVATION_SYSTEM_ACTOR,
                    updated_by=DERIVATION_SYSTEM_ACTOR,
                )
            )

        bounds = manifest.canonical_bounds
        version.canonical_frame_version = manifest.canonical_frame_version
        version.canonical_forward_axis = manifest.canonical_forward_axis
        version.source_to_canonical_matrix_json = list(manifest.source_to_canonical_matrix)
        version.canonical_bounds_json = bounds.model_dump(mode="json")
        version.width_mm = (bounds.max_m[0] - bounds.min_m[0]) * 1000
        version.depth_mm = (bounds.max_m[2] - bounds.min_m[2]) * 1000
        version.height_mm = (bounds.max_m[1] - bounds.min_m[1]) * 1000
        version.updated_by = DERIVATION_SYSTEM_ACTOR

        job.status = DERIVATION_SUCCESS_STATUS
        job.current_stage = DERIVATION_SUCCESS_STATUS
        job.result_manifest_json = result_manifest
        job.error_code = None
        job.error_message = None
        job.finished_at = datetime.now(UTC)
        job.updated_by = DERIVATION_SYSTEM_ACTOR
        self._sync_catalog_lods(claimed, version, artifacts, result_manifest)
        self.db.commit()

    # 派生产物 purpose → catalog DesignAssetLod purpose（场景编译完整性闸认这两个）
    _CATALOG_LOD_SOURCES: tuple[tuple[str, str], ...] = (
        ("preview_lod1", "preview"),
        ("canonical", "render"),
        ("preview_lod2", "preview_lod2"),
        ("plan_2d", "plan_2d"),
    )

    def _sync_catalog_lods(
        self,
        claimed: _ClaimedJob,
        version: DesignAssetVersion,
        artifacts: tuple[ValidatedArtifact, ...],
        result_manifest: dict,
    ) -> None:
        """把派生产物同步为 catalog 认的 LOD（preview/render/preview_lod2/plan_2d）。

        一处写入同时满足管理端激活闸与场景编译完整性闸；资产暴露仍受
        review()+activate() 控制（catalog 要求 ACTIVE），派生置 passed 不会提前暴露。
        按 (tenant, asset, purpose, content_version) upsert，手工上传行被派生覆盖。
        """
        result_by_identity = {
            (item["purpose"], item["variant"]): item
            for item in result_manifest["artifacts"]
        }
        artifact_by_identity = {
            (a.declaration.purpose, a.declaration.variant): a for a in artifacts
        }
        for source_purpose, lod_purpose in self._CATALOG_LOD_SOURCES:
            key = (source_purpose, "default")
            artifact = artifact_by_identity.get(key)
            result = result_by_identity.get(key)
            if artifact is None or result is None:
                continue
            declaration = artifact.declaration
            object_path = result["object_path"]
            lod = self.db.scalar(
                select(DesignAssetLod).where(
                    DesignAssetLod.tenant_id == claimed.tenant_id,
                    DesignAssetLod.design_asset_id == claimed.design_asset_id,
                    DesignAssetLod.purpose == lod_purpose,
                    DesignAssetLod.content_version == version.content_version,
                )
            )
            if lod is None:
                lod = DesignAssetLod(
                    id=str(uuid4()),
                    tenant_id=claimed.tenant_id,
                    design_asset_id=claimed.design_asset_id,
                    design_asset_version_id=version.id,
                    purpose=lod_purpose,
                    format=declaration.format,
                    content_version=version.content_version,
                    uri=f"storage://{object_path}",
                    object_path=object_path,
                    mime_type=declaration.mime_type,
                    content_hash=artifact.content_hash,
                    byte_size=artifact.byte_size,
                    triangle_count=artifact.triangle_count,
                    vertex_count=artifact.vertex_count,
                    quality_status="passed",
                    created_by=DERIVATION_SYSTEM_ACTOR,
                    updated_by=DERIVATION_SYSTEM_ACTOR,
                )
                self.db.add(lod)
            else:
                lod.design_asset_version_id = version.id
                lod.format = declaration.format
                lod.uri = f"storage://{object_path}"
                lod.object_path = object_path
                lod.mime_type = declaration.mime_type
                lod.content_hash = artifact.content_hash
                lod.byte_size = artifact.byte_size
                lod.triangle_count = artifact.triangle_count
                lod.vertex_count = artifact.vertex_count
                lod.quality_status = "passed"
                lod.updated_by = DERIVATION_SYSTEM_ACTOR

    def resync_catalog_lods(self, job_id: str) -> int:
        """从 DB 重投影一个已完成派生任务的 catalog LOD（幂等 upsert）。

        用途：`_CATALOG_LOD_SOURCES` 扩展新 purpose 后，把存量派生产物补同步到
        `design_asset_lods`，无需重跑派生转换器、无需手工回填脚本。仅对终态
        （awaiting_review/completed）任务有效；返回写入/更新的 LOD 行数。
        """
        job = self.db.scalar(
            select(DesignAssetDerivationJob).where(
                DesignAssetDerivationJob.id == job_id,
                DesignAssetDerivationJob.deleted_at.is_(None),
            )
        )
        if job is None:
            raise DerivationJobNotFoundError(job_id)
        if job.status not in DERIVATION_TERMINAL_STATUSES:
            raise DerivationJobNotTerminalError(job_id, job.status)
        version = self.db.scalar(
            select(DesignAssetVersion).where(
                DesignAssetVersion.id == job.design_asset_version_id,
                DesignAssetVersion.deleted_at.is_(None),
            )
        )
        if version is None:
            raise DerivationJobNotFoundError(job_id)
        artifacts = list(
            self.db.scalars(
                select(DesignAssetArtifact).where(
                    DesignAssetArtifact.derivation_job_id == job.id,
                    DesignAssetArtifact.deleted_at.is_(None),
                )
            ).all()
        )
        artifact_by_identity = {(a.purpose, a.variant): a for a in artifacts}
        written = 0
        for source_purpose, lod_purpose in self._CATALOG_LOD_SOURCES:
            artifact = artifact_by_identity.get((source_purpose, "default"))
            if artifact is None:
                continue
            lod = self.db.scalar(
                select(DesignAssetLod).where(
                    DesignAssetLod.tenant_id == job.tenant_id,
                    DesignAssetLod.design_asset_id == job.design_asset_id,
                    DesignAssetLod.purpose == lod_purpose,
                    DesignAssetLod.content_version == version.content_version,
                )
            )
            if lod is None:
                lod = DesignAssetLod(
                    id=str(uuid4()),
                    tenant_id=job.tenant_id,
                    design_asset_id=job.design_asset_id,
                    purpose=lod_purpose,
                    content_version=version.content_version,
                    created_by=DERIVATION_SYSTEM_ACTOR,
                )
                self.db.add(lod)
            lod.design_asset_version_id = version.id
            lod.format = artifact.format
            lod.uri = f"storage://{artifact.object_path}"
            lod.object_path = artifact.object_path
            lod.mime_type = artifact.mime_type
            lod.content_hash = artifact.content_hash
            lod.byte_size = artifact.byte_size
            lod.triangle_count = artifact.triangle_count
            lod.vertex_count = artifact.vertex_count
            lod.quality_status = "passed"
            lod.updated_by = DERIVATION_SYSTEM_ACTOR
            written += 1
        self.db.commit()
        return written

    def _fail(self, job_id: str, code: str, message: str) -> DerivationRunResult:
        self.db.rollback()
        job = self.db.scalar(
            select(DesignAssetDerivationJob)
            .where(DesignAssetDerivationJob.id == job_id)
            .with_for_update()
        )
        if job is not None and job.status not in DERIVATION_TERMINAL_STATUSES:
            job.status = "failed"
            job.current_stage = "failed"
            job.error_code = code[:64]
            job.error_message = message[:2000]
            job.finished_at = datetime.now(UTC)
            job.updated_by = DERIVATION_SYSTEM_ACTOR
            self.db.commit()
        else:
            self.db.rollback()
        return DerivationRunResult(job_id=job_id, status="failed", error_code=code)

    def _workspace_parent(self) -> str | None:
        if self.workspace_root is None:
            return None
        if self.workspace_root.is_symlink():
            raise DerivationError("DERIVATION_WORKSPACE_UNSAFE", "模型临时目录不能是符号链接")
        root = self.workspace_root.resolve(strict=True)
        if not root.is_dir():
            raise DerivationError("DERIVATION_WORKSPACE_UNSAFE", "模型临时目录无效")
        return str(root)

    def _check_free_space(self, workspace: Path) -> None:
        if self.minimum_free_bytes and shutil.disk_usage(workspace).free < self.minimum_free_bytes:
            raise DerivationError("DERIVATION_DISK_SPACE_LOW", "模型转换临时磁盘空间不足")

    @staticmethod
    def _iter_download(opened: StorageDownload):
        body = opened.body
        if hasattr(body, "iter_chunks"):
            yield from body.iter_chunks(chunk_size=1024 * 1024)
            return
        if hasattr(body, "read"):
            while chunk := body.read(1024 * 1024):
                yield chunk
            return
        raise DerivationError("DERIVATION_SOURCE_UNREADABLE", "源对象不支持流式读取")

    @staticmethod
    def _close_body(opened: StorageDownload) -> None:
        close = getattr(opened.body, "close", None)
        if callable(close):
            close()

    @staticmethod
    def _artifact_result(artifact: ValidatedArtifact, object_path: str) -> dict:
        declaration = artifact.declaration
        return {
            "purpose": declaration.purpose,
            "variant": declaration.variant,
            "format": declaration.format,
            "mime_type": declaration.mime_type,
            "object_path": object_path,
            "content_hash": artifact.content_hash,
            "byte_size": artifact.byte_size,
            "triangle_count": artifact.triangle_count,
            "vertex_count": artifact.vertex_count,
            "material_count": artifact.material_count,
            "draw_call_count": artifact.draw_call_count,
            "max_texture_edge_px": artifact.max_texture_edge_px,
            "max_image_edge_px": artifact.max_image_edge_px,
            "quality_status": "passed",
        }


def _canonical_hash(document: dict) -> str:
    encoded = json.dumps(
        document,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
