import hashlib
import io
import json
import re
import struct
import zipfile
from pathlib import Path

from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.storage import StorageDownload, StorageObject, StorageObjectStat
from app.db.base import Base
from app.domains.design_assets.artifact_profiles import (
    DERIVATION_PROFILE_VERSION,
    derivation_profile_hash,
)
from app.domains.design_assets.derivation import (
    DERIVATION_MANIFEST_FILE_NAME,
    DerivationError,
    load_derivation_manifest,
)
from app.domains.design_assets.derivation_service import (
    DesignAssetDerivationService,
)
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetValidationReport,
    DesignAssetVersion,
)
from app.domains.design_assets.operations import DesignAssetOperationsService
from app.domains.scene_compiler.catalog import load_ready_design_assets
from tests.domains.rendering.test_glb_rasterizer import _minimal_glb

VALID_BINARY_FBX = b"Kaydara FBX Binary  \x00\x1a\x00" + b"\x01\x02\x03\x04"
VALID_OBJ = b"""# license-free triangle
v 0.0 0.0 0.0
v 1.0 0.0 0.0
v 0.0 1.0 0.0
f 1 2 3
"""


class MemoryBody:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.closed = False

    def iter_chunks(self, chunk_size: int = 1024 * 1024):
        for offset in range(0, len(self.data), chunk_size):
            yield self.data[offset : offset + chunk_size]

    def close(self) -> None:
        self.closed = True


class MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}
        self.bodies: list[MemoryBody] = []

    def open_object(self, path: str) -> StorageDownload:
        body = MemoryBody(self.objects[path])
        self.bodies.append(body)
        return StorageDownload(
            body=body,
            content_type=self.content_types[path],
            content_length=len(self.objects[path]),
        )

    def put_bytes(
        self, path: str, content_type: str, data: bytes, *, public_read: bool = False
    ) -> StorageObject:
        assert public_read is False
        self.objects[path] = data
        self.content_types[path] = content_type
        return StorageObject(path, f"memory://{path}", content_type, len(data))

    def put_json(self, path: str, data) -> StorageObject:
        encoded = json.dumps(data, separators=(",", ":"), sort_keys=True).encode()
        return self.put_bytes(path, "application/json", encoded)

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.test/{path}?expires={expires_seconds}"

    def stat_object(self, path: str) -> StorageObjectStat:
        return StorageObjectStat(
            path=path,
            content_type=self.content_types[path],
            size_bytes=len(self.objects[path]),
            metadata={},
        )


def _glb() -> bytes:
    document = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": 0}],
        "accessors": [{"count": 3}, {"count": 3}],
        "materials": [{"name": "material"}],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0},
                        "indices": 1,
                        "mode": 4,
                        "material": 0,
                    }
                ]
            }
        ],
    }
    payload = json.dumps(document, separators=(",", ":")).encode()
    payload += b" " * (-len(payload) % 4)
    chunk = struct.pack("<II", len(payload), 0x4E4F534A) + payload
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunk)) + chunk


def _webp() -> bytes:
    output = io.BytesIO()
    image = Image.new("RGBA", (32, 16), (0, 0, 0, 0))
    image.paste((200, 100, 50, 255), (8, 4, 24, 12))
    image.save(output, "WEBP", lossless=True)
    return output.getvalue()


class FixtureConverter:
    def __init__(self, *, failure: DerivationError | None = None) -> None:
        self.failure = failure
        self.calls = 0
        self.requests = []

    def convert(self, *, request_path: Path, request, workspace: Path):
        del request_path, workspace
        self.calls += 1
        self.requests.append(request)
        if self.failure:
            raise self.failure
        output = Path(request.output_directory)
        artifacts = []
        for purpose in ("canonical", "preview_lod1", "preview_lod2", "ai_control"):
            relative_path = f"{purpose}.glb"
            payload = _minimal_glb() if purpose == "ai_control" else _glb()
            (output / relative_path).write_bytes(payload)
            artifacts.append(
                {
                    "purpose": purpose,
                    "variant": "default",
                    "relative_path": relative_path,
                    "format": "glb",
                    "mime_type": "model/gltf-binary",
                    "triangle_count": 1,
                    "vertex_count": 3,
                    "material_count": 0 if purpose == "ai_control" else 1,
                    "draw_call_count": 1,
                    "max_texture_edge_px": 0,
                }
            )
        for purpose, variant, relative_path in (
            ("appearance_ref", "front", "appearance/front.webp"),
        ):
            path = output / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(_webp())
            artifacts.append(
                {
                    "purpose": purpose,
                    "variant": variant,
                    "relative_path": relative_path,
                    "format": "webp",
                    "mime_type": "image/webp",
                    "pixel_width": 32,
                    "pixel_height": 16,
                }
            )
        manifest = {
            "schema_version": "derivation-manifest-v1",
            "profile_version": request.profile_version,
            "profile_hash": request.profile_hash,
            "source_content_hash": request.source_content_hash,
            "canonical_frame_version": 1,
            "canonical_forward_axis": "+Z",
            "source_to_canonical_matrix": [
                1,
                0,
                0,
                0,
                0,
                1,
                0,
                0,
                0,
                0,
                1,
                0,
                0,
                0,
                0,
                1,
            ],
            "canonical_bounds": {
                "min_m": [-0.5, 0, -0.4],
                "max_m": [0.5, 1.2, 0.4],
            },
            "toolchain": {
                "runtime": "fixture",
                "runtime_version": "1",
                "converter_version": "1",
                "optimizer_version": "1",
            },
            "artifacts": artifacts,
        }
        (output / DERIVATION_MANIFEST_FILE_NAME).write_text(json.dumps(manifest))
        return load_derivation_manifest(
            output,
            expected_profile_hash=request.profile_hash,
            expected_source_hash=request.source_content_hash,
        )


class OnceFailingConverter(FixtureConverter):
    """第一次转换失败并留下临时文件，第二次走正常 fixture 产物。"""

    def convert(self, *, request_path: Path, request, workspace: Path):
        if self.calls == 0:
            self.calls += 1
            self.requests.append(request)
            (workspace / "leftover.bin").write_bytes(b"catalog-sample-scratch")
            raise DerivationError(
                "DERIVATION_STATIC_MESH_REQUIRED",
                "animated-chair-fbx must be rejected",
            )
        return super().convert(
            request_path=request_path, request=request, workspace=workspace
        )


class RecordingDerivationQueue:
    def __init__(self) -> None:
        self.job_ids: list[str] = []

    def enqueue_design_asset_derivation(self, job_id: str) -> None:
        self.job_ids.append(job_id)


def _session_and_job(
    tmp_path: Path,
    *,
    source_data: bytes = VALID_BINARY_FBX,
    source_format: str = "fbx",
):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    source_hash = hashlib.sha256(source_data).hexdigest()
    source_path = f"sources/{source_hash}.{source_format}"
    with Session() as db:
        db.add(
            DesignAsset(
                id="asset",
                tenant_id="tenant",
                code="CHAIR",
                name="Chair",
                semantic_category="chair",
                asset_kind="model",
                content_version="v1",
                status="draft",
                license_status="verified",
                quality_status="pending",
                source_uri="https://assets.test/sources/chair.fbx",
            )
        )
        db.add(
            DesignAssetVersion(
                id="version",
                tenant_id="tenant",
                design_asset_id="asset",
                content_version="v1",
                status="draft",
                license_status="verified",
                quality_status="pending",
                source_uri="https://assets.test/sources/chair.fbx",
                source_object_path=source_path,
                source_content_hash=source_hash,
                source_byte_size=len(source_data),
                source_file_name=f"chair.{source_format}",
                source_format=source_format,
                source_mime_type=(
                    "application/zip"
                    if source_format == "zip"
                    else "model/obj"
                    if source_format == "obj"
                    else "application/octet-stream"
                ),
            )
        )
        db.add(
            DesignAssetDerivationJob(
                id="job",
                tenant_id="tenant",
                design_asset_id="asset",
                design_asset_version_id="version",
                status="queued",
                current_stage="queued",
                source_object_path=source_path,
                source_content_hash=source_hash,
                profile_version=DERIVATION_PROFILE_VERSION,
                profile_hash=derivation_profile_hash(),
                idempotency_key="job-key",
                attempt_count=0,
            )
        )
        db.commit()
    return Session, source_path


def _zip_source() -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("chair/model.fbx", VALID_BINARY_FBX)
        archive.writestr("chair/textures/base-color.png", b"png")
    return output.getvalue()


def _obj_zip_source() -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("chair/model.obj", VALID_OBJ)
    return output.getvalue()


def test_run_derives_uploads_and_atomically_records_artifacts(tmp_path: Path) -> None:
    Session, source_path = _session_and_job(tmp_path)
    storage = MemoryStorage()
    storage.objects[source_path] = VALID_BINARY_FBX
    storage.content_types[source_path] = "application/octet-stream"
    converter = FixtureConverter()
    workspaces = tmp_path / "workspaces"
    workspaces.mkdir()

    with Session() as db:
        result = DesignAssetDerivationService(
            db,
            storage,
            converter,
            workspace_root=workspaces,
        ).run("job")

        job = db.get(DesignAssetDerivationJob, "job")
        version = db.get(DesignAssetVersion, "version")
        artifacts = list(db.scalars(select(DesignAssetArtifact)).all())
        reports = list(db.scalars(select(DesignAssetValidationReport)).all())

        assert result.status == "awaiting_review"
        assert job.status == "awaiting_review"
        assert job.current_stage == "awaiting_review"
        assert job.attempt_count == 1
        assert job.result_manifest_json["schema_version"] == (
            "design-asset-derivation-result-v1"
        )
        assert version.width_mm == 1000
        assert version.depth_mm == 800
        assert version.height_mm == 1200
        assert version.canonical_forward_axis == "+Z"
        assert version.canonical_bounds_json == {
            "min_m": [-0.5, 0.0, -0.4],
            "max_m": [0.5, 1.2, 0.4],
        }
        assert DesignAssetOperationsService._canonical_metadata_ready(version)
        assert {item.purpose for item in artifacts} == {
            "canonical",
            "preview_lod1",
            "preview_lod2",
            "ai_control",
            "appearance_ref",
        }
        assert len(reports) == 5
        assert all(item.quality_status == "passed" for item in artifacts)
        assert all(item.object_path in storage.objects for item in artifacts)
        assert job.result_manifest_json["manifest_object_path"] in storage.objects
        detail = DesignAssetOperationsService(db, storage).get_asset(
            tenant_id="tenant", asset_id="asset"
        )
        assert detail.version is not None
        assert len(detail.version.artifacts) == 5
        assert len(detail.version.validation_reports) == 5
        assert {item.purpose for item in detail.version.artifacts} == {
            "canonical",
            "preview_lod1",
            "preview_lod2",
            "ai_control",
            "appearance_ref",
        }
        assert all(
            item.preview_url
            == f"https://assets.test/{item.object_path}?expires=600"
            for item in detail.version.artifacts
        )
        assert all(report.status == "passed" for report in detail.version.validation_reports)

    assert converter.calls == 1
    assert all(body.closed for body in storage.bodies)
    assert list(workspaces.iterdir()) == []

    with Session() as db:
        second = DesignAssetDerivationService(
            db, storage, converter, workspace_root=workspaces
        ).run("job")
        assert second.status == "awaiting_review"
        assert db.scalar(select(DesignAssetArtifact).where(DesignAssetArtifact.id.is_not(None)))
    assert converter.calls == 1


def test_run_writes_artifacts_without_catalog_lod_projection(tmp_path: Path) -> None:
    """ASSET-ROOT-001 P2：派生成功只写 artifacts，不再投影 catalog LOD。"""
    Session, source_path = _session_and_job(tmp_path)
    storage = MemoryStorage()
    storage.objects[source_path] = VALID_BINARY_FBX
    storage.content_types[source_path] = "application/octet-stream"
    converter = FixtureConverter()
    workspaces = tmp_path / "workspaces"
    workspaces.mkdir()

    with Session() as db:
        DesignAssetDerivationService(
            db, storage, converter, workspace_root=workspaces
        ).run("job")

        artifact_purposes = {
            a.purpose
            for a in db.scalars(
                select(DesignAssetArtifact).where(
                    DesignAssetArtifact.design_asset_id == "asset"
                )
            ).all()
        }
        assert {"canonical", "preview_lod1", "preview_lod2"}.issubset(
            artifact_purposes
        )
        # ASSET-ROOT-001 P2/P3：派生不再投影 catalog LOD，design_asset_lods 模型已移除。
        assert "design_asset_lods" not in Base.metadata.tables

        version = db.get(DesignAssetVersion, "version")
        assert version is not None


def test_zip_source_keeps_package_hash_separate_from_extracted_fbx_hash(
    tmp_path: Path,
) -> None:
    source_data = _zip_source()
    Session, source_path = _session_and_job(
        tmp_path,
        source_data=source_data,
        source_format="zip",
    )
    storage = MemoryStorage()
    storage.objects[source_path] = source_data
    storage.content_types[source_path] = "application/zip"
    converter = FixtureConverter()
    workspaces = tmp_path / "zip-workspaces"
    workspaces.mkdir()

    with Session() as db:
        result = DesignAssetDerivationService(
            db, storage, converter, workspace_root=workspaces
        ).run("job")

    assert result.status == "awaiting_review"
    assert len(converter.requests) == 1
    request = converter.requests[0]
    assert request.source_content_hash == hashlib.sha256(source_data).hexdigest()
    assert request.conversion_input_hash == hashlib.sha256(VALID_BINARY_FBX).hexdigest()
    assert request.source_content_hash != request.conversion_input_hash
    assert all(body.closed for body in storage.bodies)
    assert list(workspaces.iterdir()) == []


def test_obj_source_is_admitted_and_sent_to_the_converter(tmp_path: Path) -> None:
    Session, source_path = _session_and_job(
        tmp_path,
        source_data=VALID_OBJ,
        source_format="obj",
    )
    storage = MemoryStorage()
    storage.objects[source_path] = VALID_OBJ
    storage.content_types[source_path] = "model/obj"
    converter = FixtureConverter()
    workspaces = tmp_path / "obj-workspaces"
    workspaces.mkdir()

    with Session() as db:
        result = DesignAssetDerivationService(
            db, storage, converter, workspace_root=workspaces
        ).run("job")

    assert result.status == "awaiting_review"
    assert len(converter.requests) == 1
    assert converter.requests[0].conversion_input_hash == hashlib.sha256(VALID_OBJ).hexdigest()
    assert list(workspaces.iterdir()) == []


def test_obj_zip_keeps_package_hash_separate_from_extracted_obj_hash(
    tmp_path: Path,
) -> None:
    source_data = _obj_zip_source()
    Session, source_path = _session_and_job(
        tmp_path,
        source_data=source_data,
        source_format="zip",
    )
    storage = MemoryStorage()
    storage.objects[source_path] = source_data
    storage.content_types[source_path] = "application/zip"
    converter = FixtureConverter()
    workspaces = tmp_path / "obj-zip-workspaces"
    workspaces.mkdir()

    with Session() as db:
        result = DesignAssetDerivationService(
            db, storage, converter, workspace_root=workspaces
        ).run("job")

    assert result.status == "awaiting_review"
    request = converter.requests[0]
    assert request.source_content_hash == hashlib.sha256(source_data).hexdigest()
    assert request.conversion_input_hash == hashlib.sha256(VALID_OBJ).hexdigest()
    assert request.source_content_hash != request.conversion_input_hash
    assert list(workspaces.iterdir()) == []


def test_run_records_converter_failure_and_removes_workspace(tmp_path: Path) -> None:
    Session, source_path = _session_and_job(tmp_path)
    storage = MemoryStorage()
    storage.objects[source_path] = VALID_BINARY_FBX
    storage.content_types[source_path] = "application/octet-stream"
    converter = FixtureConverter(
        failure=DerivationError("DERIVATION_CONVERTER_FAILED", "fixture failed")
    )
    workspaces = tmp_path / "workspaces"
    workspaces.mkdir()

    with Session() as db:
        result = DesignAssetDerivationService(
            db, storage, converter, workspace_root=workspaces
        ).run("job")
        job = db.get(DesignAssetDerivationJob, "job")
        assert result.status == "failed"
        assert result.error_code == "DERIVATION_CONVERTER_FAILED"
        assert job.status == "failed"
        assert job.error_message == "fixture failed"
        assert db.scalar(select(DesignAssetArtifact)) is None

    assert list(workspaces.iterdir()) == []


def test_run_rechecks_source_hash_before_converter(tmp_path: Path) -> None:
    Session, source_path = _session_and_job(tmp_path)
    storage = MemoryStorage()
    storage.objects[source_path] = VALID_BINARY_FBX[:-1] + b"x"
    storage.content_types[source_path] = "application/octet-stream"
    converter = FixtureConverter()

    with Session() as db:
        result = DesignAssetDerivationService(db, storage, converter).run("job")
        job = db.get(DesignAssetDerivationJob, "job")
        assert result.error_code == "DERIVATION_SOURCE_HASH_MISMATCH"
        assert job.status == "failed"

    assert converter.calls == 0


def test_run_rejects_symlink_workspace_root(tmp_path: Path) -> None:
    Session, source_path = _session_and_job(tmp_path)
    storage = MemoryStorage()
    storage.objects[source_path] = VALID_BINARY_FBX
    storage.content_types[source_path] = "application/octet-stream"
    converter = FixtureConverter()
    actual_workspace = tmp_path / "actual-workspace"
    actual_workspace.mkdir()
    workspace_link = tmp_path / "workspace-link"
    workspace_link.symlink_to(actual_workspace, target_is_directory=True)

    with Session() as db:
        result = DesignAssetDerivationService(
            db,
            storage,
            converter,
            workspace_root=workspace_link,
        ).run("job")
        job = db.get(DesignAssetDerivationJob, "job")

        assert result.error_code == "DERIVATION_WORKSPACE_UNSAFE"
        assert job.status == "failed"

    assert converter.calls == 0
    assert list(actual_workspace.iterdir()) == []


def test_derived_asset_enters_scene_compiler_catalog_after_activation(
    tmp_path: Path,
) -> None:
    """端到端：派生 → review(passed) → activate → 场景编译 catalog 收录该资产。

    验证路线 B 的核心闭环：派生产物（artifacts）直接作为编译读侧来源，资产能通过
    场景编译完整性闸（load_ready_design_assets），preview_lod.uri 为
    storage:// 句柄（编译进 manifest 后由 SceneCompilerService 翻译成签名 URL）。
    """
    Session, source_path = _session_and_job(tmp_path)
    storage = MemoryStorage()
    storage.objects[source_path] = VALID_BINARY_FBX
    storage.content_types[source_path] = "application/octet-stream"
    converter = FixtureConverter()
    workspaces = tmp_path / "workspaces"
    workspaces.mkdir()

    with Session() as db:
        DesignAssetDerivationService(db, storage, converter, workspace_root=workspaces).run(
            "job"
        )

        ops = DesignAssetOperationsService(db, storage)
        ops.review(
            tenant_id="tenant",
            asset_id="asset",
            version_id="version",
            review_type="quality",
            decision="passed",
            note=None,
            policy_version=None,
            actor_id="reviewer",
        )

        ready = load_ready_design_assets(db, tenant_id="tenant")
        by_id = {asset.id: asset for asset in ready}
        assert "asset" in by_id, (
            "派生资产激活后应进入场景编译 catalog；"
            f"实际收录: {sorted(by_id)}"
        )
        bound = by_id["asset"]
        assert bound.preview_lod.uri.startswith("storage://")
        assert bound.render_lod.uri == bound.preview_lod.uri
        assert bound.preview_lod.format == "glb"
        assert bound.render_lod.format == "glb"
        assert "/canonical/" not in bound.render_lod.uri


def test_catalog_sample_job_retry_records_attempt_and_clears_workspace(
    tmp_path: Path,
) -> None:
    """固定样本 sofa-fbx 走 DerivationJob：失败 → 显式重试证据 → 再跑成功，目录清空。

    对应 ASSET-MODEL-003 未覆盖项：验收 runner 只直接调转换器，不覆盖任务层重试链路。
    源身份对齐 sample_catalog.sofa-fbx；首次失败码对齐负样本 animated-chair-fbx。
    """
    Session, source_path = _session_and_job(tmp_path)
    storage = MemoryStorage()
    storage.objects[source_path] = VALID_BINARY_FBX
    storage.content_types[source_path] = "application/octet-stream"
    converter = OnceFailingConverter()
    workspaces = tmp_path / "workspaces"
    workspaces.mkdir()
    queue = RecordingDerivationQueue()

    with Session() as db:
        first = DesignAssetDerivationService(
            db, storage, converter, workspace_root=workspaces
        ).run("job")
        job = db.get(DesignAssetDerivationJob, "job")
        assert first.status == "failed"
        assert first.error_code == "DERIVATION_STATIC_MESH_REQUIRED"
        assert job is not None
        assert job.status == "failed"
        assert job.attempt_count == 1
        assert job.error_message == "animated-chair-fbx must be rejected"
        assert db.scalar(select(DesignAssetArtifact)) is None
        assert list(workspaces.iterdir()) == []

        retried = DesignAssetOperationsService(
            db,
            storage,
            derivation_queue=queue,
            derivation_max_attempts=3,
        ).retry_derivation_job(
            tenant_id="tenant",
            asset_id="asset",
            version_id="version",
            job_id="job",
            actor_id="operator",
        )
        assert retried.status == "queued"
        assert retried.attempt_count == 1
        assert retried.error_code is None
        assert queue.job_ids == ["job"]
        evidence = db.scalar(
            select(DesignAssetValidationReport).where(
                DesignAssetValidationReport.derivation_job_id == "job",
                DesignAssetValidationReport.report_key == "retry-evidence:1",
            )
        )
        assert evidence is not None
        assert evidence.status == "failed"
        assert evidence.metrics_json == {"attempt_count": 1}
        assert evidence.issues_json == [
            {
                "code": "DERIVATION_STATIC_MESH_REQUIRED",
                "message": "animated-chair-fbx must be rejected",
            }
        ]

        second = DesignAssetDerivationService(
            db, storage, converter, workspace_root=workspaces
        ).run("job")
        job = db.get(DesignAssetDerivationJob, "job")
        assert second.status == "awaiting_review"
        assert job is not None
        assert job.status == "awaiting_review"
        assert job.attempt_count == 2
        artifacts = list(db.scalars(select(DesignAssetArtifact)).all())
        assert {item.purpose for item in artifacts} == {
            "canonical",
            "preview_lod1",
            "preview_lod2",
            "ai_control",
            "appearance_ref",
        }
        keys = {
            report.report_key
            for report in db.scalars(select(DesignAssetValidationReport)).all()
        }
        assert "retry-evidence:1" in keys

    assert converter.calls == 2
    assert list(workspaces.iterdir()) == []


def _code_session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'codes.db'}")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def test_generated_asset_code_uses_short_hex_format(tmp_path: Path) -> None:
    Session = _code_session(tmp_path)
    with Session() as db:
        ops = DesignAssetOperationsService(db, MemoryStorage())
        for _ in range(20):
            code = ops._generate_asset_code("tenant")
            assert re.fullmatch(r"DA-[0-9A-F]{8}", code)


def test_generated_asset_code_retries_on_tenant_collision(tmp_path: Path) -> None:
    Session = _code_session(tmp_path)
    with Session() as db:
        db.add(
            DesignAsset(
                id="existing",
                tenant_id="tenant",
                code="DA-A1B2C3D4",
                name="已有资产",
                semantic_category="chair",
                asset_kind="model",
                content_version="v1",
                status="draft",
                license_status="unverified",
                quality_status="pending",
                created_by="test",
                updated_by="test",
            )
        )
        db.commit()

        ops = DesignAssetOperationsService(db, MemoryStorage())
        for _ in range(20):
            assert ops._generate_asset_code("tenant") != "DA-A1B2C3D4"
        # 其他租户的相同编码不视为冲突
        codes = {ops._generate_asset_code("other-tenant") for _ in range(20)}
        assert all(re.fullmatch(r"DA-[0-9A-F]{8}", code) for code in codes)
