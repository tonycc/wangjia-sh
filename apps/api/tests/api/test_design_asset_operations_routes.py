import re
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.storage import StorageDownload, StorageObject, StorageObjectStat
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.design_assets import router as design_asset_router
from app.domains.design_assets.artifact_profiles import (
    DERIVATION_PROFILE_VERSION,
    derivation_profile_hash,
)
from app.domains.design_assets.models import (
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetValidationReport,
)
from app.domains.design_assets.operations import DesignAssetOperationsService
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import TenantModuleAccess
from app.main import app


class MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}
        self.metadata: dict[str, dict[str, str]] = {}

    def put_bytes(
        self, path: str, content_type: str, data: bytes, *, public_read: bool = False
    ) -> StorageObject:
        del public_read
        self.objects[path] = data
        self.content_types[path] = content_type
        return StorageObject(path, f"memory://{path}", content_type, len(data))

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.test/{path}?expires={expires_seconds}"

    def presigned_put_url(
        self,
        path: str,
        content_type: str,
        expires_seconds: int,
        *,
        metadata: dict[str, str] | None = None,
    ) -> str:
        self.content_types[path] = content_type
        self.metadata[path] = metadata or {}
        return f"https://uploads.test/{path}?expires={expires_seconds}"

    def stat_object(self, path: str) -> StorageObjectStat:
        return StorageObjectStat(
            path=path,
            content_type=self.content_types[path],
            size_bytes=len(self.objects[path]),
            metadata=self.metadata.get(path, {}),
        )

    def open_object(self, path: str) -> StorageDownload:
        return StorageDownload(
            body=MemoryBody(self.objects[path]),
            content_type=self.content_types[path],
            content_length=len(self.objects[path]),
        )

    def copy_object(
        self,
        source_path: str,
        destination_path: str,
        content_type: str,
        *,
        metadata: dict[str, str] | None = None,
    ) -> StorageObject:
        self.objects[destination_path] = self.objects[source_path]
        self.content_types[destination_path] = content_type
        self.metadata[destination_path] = metadata or {}
        return StorageObject(
            destination_path,
            f"memory://{destination_path}",
            content_type,
            len(self.objects[destination_path]),
        )

    def delete_object(self, path: str) -> None:
        self.objects.pop(path, None)
        self.content_types.pop(path, None)
        self.metadata.pop(path, None)


class MemoryBody:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def iter_chunks(self, chunk_size: int = 1024 * 1024):
        del chunk_size
        yield self.data

    def close(self) -> None:
        pass


class MemoryDerivationQueue:
    def __init__(self) -> None:
        self.job_ids: list[str] = []

    def enqueue_design_asset_derivation(self, job_id: str) -> None:
        self.job_ids.append(job_id)


def _subject() -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="operator",
        tenant_id=DEFAULT_TENANT_ID,
        membership_id="membership",
        session_id="session",
        client_id="admin-web",
        client_type="web",
        subject_scope="tenant",
        roles=["ops-admin"],
        permissions=[
            "design_asset:read",
            "design_asset:write",
            "design_asset:review",
            "design_asset:publish",
        ],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def test_design_asset_operations_create_upload_review_and_publish() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with sessions() as session:
        from app.domains.design_assets.semantic_categories import seed_global_categories
        from app.domains.styles.seed import seed_default_style_templates

        seed_global_categories(session)
        seed_default_style_templates(session)
        session.add(
            TenantModuleAccess(
                id="module-render",
                tenant_id=DEFAULT_TENANT_ID,
                module_code="render",
                enabled=True,
            )
        )
        session.commit()

    storage = MemoryStorage()
    derivation_queue = MemoryDerivationQueue()

    def override_db() -> Generator[Session, None, None]:
        session = sessions()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    def override_service(
        db: Annotated[Session, Depends(get_db_session)],
    ) -> DesignAssetOperationsService:
        return DesignAssetOperationsService(db, storage, derivation_queue)

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = _subject
    app.dependency_overrides[design_asset_router._service] = override_service
    try:
        client = TestClient(app)
        profile_response = client.get("/api/v1/admin/design-assets/derivation-profile")
        assert profile_response.status_code == 200
        profile = profile_response.json()
        assert profile["profile_version"] == "design-model-derivation-v2"
        assert profile["source"]["accepted_extensions"] == ["fbx", "obj", "zip"]
        assert profile["source"]["zip_model_file_count"] == 1
        assert profile["source"]["zip_fbx_file_count"] == 1
        assert [item["purpose"] for item in profile["artifacts"]] == [
            "canonical",
            "preview_lod1",
            "preview_lod2",
            "ai_control",
            "appearance_ref",
        ]

        category_response = client.get("/api/v1/admin/design-assets/semantic-categories")
        assert category_response.status_code == 200
        category_catalog = category_response.json()
        assert category_catalog["schema_version"] == ("design-asset-semantic-categories-v2")
        assert {item["code"] for item in category_catalog["categories"]} >= {
            "chair",
            "coffee_table",
            "sofa",
            "wardrobe",
        }
        assert {item["code"] for item in category_catalog["room_types"]} >= {
            "living",
            "bedroom",
            "dining",
        }

        invalid_category = client.post(
            "/api/v1/admin/design-assets",
            json={"name": "未知资产", "semantic_category": "custom-category"},
        )
        assert invalid_category.status_code == 422
        assert invalid_category.json()["detail"]["code"] == (
            "DESIGN_ASSET_SEMANTIC_CATEGORY_INVALID"
        )

        invalid_room = client.post(
            "/api/v1/admin/design-assets",
            json={
                "name": "未知空间资产",
                "semantic_category": "chair",
                "applicable_room_type_codes": ["unsupported-room"],
            },
        )
        assert invalid_room.status_code == 422
        assert invalid_room.json()["detail"]["code"] == "DESIGN_ASSET_ROOM_TYPE_INVALID"

        manual_derived_fields = client.post(
            "/api/v1/admin/design-assets",
            json={
                "code": "manual-code",
                "name": "手工字段资产",
                "semantic_category": "chair",
                "width_mm": 500,
            },
        )
        assert manual_derived_fields.status_code == 422

        source_created = client.post(
            "/api/v1/admin/design-assets",
            json={
                "name": "FBX 源模型椅子",
                "semantic_category": "chair",
                "applicable_room_type_codes": ["dining", "study", "dining"],
                "canonical_frame_version": 1,
                "source_to_canonical_matrix_json": [1, 0, 0, 0] * 4,
                "canonical_bounds_json": {"min_m": [0, 0, 0], "max_m": [0.5, 0.5, 0.9]},
                "canonical_forward_axis": "+X",
            },
        )
        assert source_created.status_code == 201
        source_asset = source_created.json()
        assert re.fullmatch(r"DA-[0-9A-F]{8}", source_asset["code"])
        assert source_asset["version"]["width_mm"] is None
        assert source_asset["version"]["depth_mm"] is None
        assert source_asset["version"]["height_mm"] is None
        assert source_asset["applicable_room_type_codes"] == ["dining", "study"]
        assert source_asset["classification_editable"] is True
        assert source_asset["room_scope_editable"] is True
        source_asset_id = source_asset["id"]
        source_version_id = source_asset["version"]["id"]

        classification_updated = client.patch(
            f"/api/v1/admin/design-assets/{source_asset_id}",
            json={"semantic_category": "chair", "applicable_room_type_codes": ["living"]},
        )
        assert classification_updated.status_code == 200
        assert classification_updated.json()["applicable_room_type_codes"] == ["living"]

        # 风格绑定：PATCH 适用风格（主记录元数据，不触发派生）。
        from app.domains.styles.seed import DEFAULT_STYLE_TEMPLATE_ORDER

        with sessions() as session:
            from app.db import models as db_models

            templates = {
                row.code: row.id
                for row in session.scalars(
                    select(db_models.StyleTemplate).where(
                        db_models.StyleTemplate.code.in_(DEFAULT_STYLE_TEMPLATE_ORDER)
                    )
                )
            }
        modern_id = templates["modern_minimal"]
        wood_id = templates["warm_wood"]

        style_updated = client.patch(
            f"/api/v1/admin/design-assets/{source_asset_id}",
            json={"style_template_ids": [modern_id, wood_id]},
        )
        assert style_updated.status_code == 200
        assert style_updated.json()["style_template_ids"] == [modern_id, wood_id]

        # 通用资产（清空绑定）：所有风格兜底。
        style_cleared = client.patch(
            f"/api/v1/admin/design-assets/{source_asset_id}",
            json={"style_template_ids": []},
        )
        assert style_cleared.status_code == 200
        assert style_cleared.json()["style_template_ids"] == []

        # 不存在的风格模板 → 422。
        style_bad = client.patch(
            f"/api/v1/admin/design-assets/{source_asset_id}",
            json={"style_template_ids": ["missing-template-id"]},
        )
        assert style_bad.status_code == 422

        # 恢复绑定，供后续匹配使用。
        client.patch(
            f"/api/v1/admin/design-assets/{source_asset_id}",
            json={"style_template_ids": [modern_id]},
        )

        fbx_bytes = b"Kaydara FBX Binary  \x00\x1a\x00" + b"model"
        intent_response = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/"
            f"{source_version_id}/source-upload-intents",
            json={
                "file_name": "chair.fbx",
                "mime_type": "application/octet-stream",
                "byte_size": len(fbx_bytes),
                "idempotency_key": "source-upload-0001",
            },
        )
        assert intent_response.status_code == 201
        intent = intent_response.json()
        assert intent["status"] == "pending"
        assert intent["upload_url"].startswith("https://uploads.test/")
        assert intent["required_headers"]["x-amz-meta-upload-intent-id"] == intent["id"]

        same_file_retry = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/"
            f"{source_version_id}/source-upload-intents",
            json={
                "file_name": "chair.fbx",
                "mime_type": "application/octet-stream",
                "byte_size": len(fbx_bytes),
                "idempotency_key": "source-upload-0002",
            },
        )
        assert same_file_retry.status_code == 201
        assert same_file_retry.json()["id"] == intent["id"]

        replaced_intent_response = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/"
            f"{source_version_id}/source-upload-intents",
            json={
                "file_name": "chair-v2.fbx",
                "mime_type": "application/octet-stream",
                "byte_size": len(fbx_bytes),
                "idempotency_key": "source-upload-0003",
            },
        )
        assert replaced_intent_response.status_code == 201
        replaced_intent = replaced_intent_response.json()
        assert replaced_intent["id"] != intent["id"]
        expired_completion = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/"
            f"{source_version_id}/source-upload-completions",
            json={"upload_intent_id": intent["id"]},
        )
        assert expired_completion.status_code == 409
        intent = replaced_intent

        storage.objects[intent["object_path"]] = fbx_bytes
        storage.metadata[intent["object_path"]] = {}
        metadata_mismatch = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/"
            f"{source_version_id}/source-upload-completions",
            json={"upload_intent_id": intent["id"]},
        )
        assert metadata_mismatch.status_code == 422
        assert metadata_mismatch.json()["detail"]["code"] == "UPLOAD_OBJECT_MISMATCH"
        storage.metadata[intent["object_path"]] = {"upload-intent-id": intent["id"]}
        completed = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/"
            f"{source_version_id}/source-upload-completions",
            json={"upload_intent_id": intent["id"]},
        )
        assert completed.status_code == 200
        completed_payload = completed.json()
        assert completed_payload["source_ready"] is True
        assert completed_payload["derivation_status"] == "queued"
        assert completed_payload["catalog_ready"] is False
        assert completed_payload["mobile_ready"] is False
        assert completed_payload["ai_ready"] is False
        assert completed_payload["classification_editable"] is False
        assert completed_payload["room_scope_editable"] is True
        assert completed_payload["version"]["source"]["file_name"] == "chair-v2.fbx"
        assert len(completed_payload["version"]["source"]["content_hash"]) == 64
        assert len(completed_payload["version"]["derivation_jobs"]) == 1
        assert derivation_queue.job_ids == [
            completed_payload["version"]["derivation_jobs"][0]["id"]
        ]
        assert intent["object_path"] not in storage.objects

        room_scope_updated = client.patch(
            f"/api/v1/admin/design-assets/{source_asset_id}",
            json={"applicable_room_type_codes": ["bedroom"]},
        )
        assert room_scope_updated.status_code == 200
        assert room_scope_updated.json()["applicable_room_type_codes"] == ["bedroom"]

        classification_locked = client.patch(
            f"/api/v1/admin/design-assets/{source_asset_id}",
            json={"semantic_category": "sofa"},
        )
        assert classification_locked.status_code == 409
        assert classification_locked.json()["detail"]["code"] == (
            "DESIGN_ASSET_CLASSIFICATION_LOCKED"
        )

        # 风格和适用空间都是独立的匹配元数据，分类锁定后仍可调整且不触发重新派生。
        style_after_source = client.patch(
            f"/api/v1/admin/design-assets/{source_asset_id}",
            json={"style_template_ids": []},
        )
        assert style_after_source.status_code == 200
        assert style_after_source.json()["style_template_ids"] == []

        premature_review = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/"
            f"{source_version_id}/quality-reviews",
            json={"decision": "passed"},
        )
        assert premature_review.status_code == 422
        assert "自动派生" in premature_review.json()["detail"]["message"]
        source_detail = client.get(f"/api/v1/admin/design-assets/{source_asset_id}").json()
        assert source_detail["status"] == "draft"
        assert source_detail["quality_status"] == "pending"

        repeated_completion = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/"
            f"{source_version_id}/source-upload-completions",
            json={"upload_intent_id": intent["id"]},
        )
        assert repeated_completion.status_code == 200
        jobs = client.get(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/"
            f"{source_version_id}/derivation-jobs"
        )
        assert jobs.status_code == 200
        assert len(jobs.json()) == 1
        assert jobs.json()[0]["status"] == "queued"
        derivation_job_id = jobs.json()[0]["id"]
        with sessions() as session:
            failed_job = session.get(DesignAssetDerivationJob, derivation_job_id)
            assert failed_job is not None
            failed_job.status = "failed"
            failed_job.current_stage = "failed"
            failed_job.attempt_count = 1
            failed_job.error_code = "DERIVATION_TIMEOUT"
            failed_job.error_message = "模型转换超时"
            failed_job.finished_at = datetime.now(UTC)
            session.commit()

        retried = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/{source_version_id}/"
            f"derivation-jobs/{derivation_job_id}/retry"
        )
        assert retried.status_code == 200
        assert retried.json()["status"] == "queued"
        assert retried.json()["attempt_count"] == 1
        assert retried.json()["max_attempts"] == 3
        assert retried.json()["retryable"] is False
        assert retried.json()["error_code"] is None
        assert derivation_queue.job_ids == [derivation_job_id, derivation_job_id]
        with sessions() as session:
            retry_evidence = session.scalar(
                select(DesignAssetValidationReport).where(
                    DesignAssetValidationReport.derivation_job_id == derivation_job_id,
                    DesignAssetValidationReport.report_key == "retry-evidence:1",
                )
            )
            assert retry_evidence is not None
            assert retry_evidence.status == "failed"
            assert retry_evidence.issues_json == [
                {"code": "DERIVATION_TIMEOUT", "message": "模型转换超时"}
            ]

        duplicate_retry = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/{source_version_id}/"
            f"derivation-jobs/{derivation_job_id}/retry"
        )
        assert duplicate_retry.status_code == 409
        assert duplicate_retry.json()["detail"]["code"] == "DERIVATION_JOB_NOT_FAILED"

        with sessions() as session:
            exhausted_job = session.get(DesignAssetDerivationJob, derivation_job_id)
            assert exhausted_job is not None
            exhausted_job.status = "failed"
            exhausted_job.current_stage = "failed"
            exhausted_job.attempt_count = 3
            exhausted_job.error_code = "DERIVATION_TIMEOUT"
            exhausted_job.error_message = "模型转换超时"
            session.commit()
        exhausted_retry = client.post(
            f"/api/v1/admin/design-assets/{source_asset_id}/versions/{source_version_id}/"
            f"derivation-jobs/{derivation_job_id}/retry"
        )
        assert exhausted_retry.status_code == 409
        assert exhausted_retry.json()["detail"]["code"] == "DERIVATION_ATTEMPTS_EXHAUSTED"

        created = client.post(
            "/api/v1/admin/design-assets",
            json={
                "name": "运营沙发",
                "semantic_category": "sofa",
                "source_uri": "internal://design-assets/sofa-ops-01.glb",
                "canonical_frame_version": 1,
                "source_to_canonical_matrix_json": [1, 0, 0, 0] * 4,
                "canonical_bounds_json": {"min_m": [0, 0, 0], "max_m": [2, 0.9, 0.8]},
                "canonical_forward_axis": "+X",
            },
        )
        assert created.status_code == 201
        payload = created.json()
        asset_id = payload["id"]
        version_id = payload["version"]["id"]
        assert payload["code"] != source_asset["code"]
        version_updated = client.patch(
            f"/api/v1/admin/design-assets/{asset_id}/versions/{version_id}",
            json={"width_mm": 2000, "depth_mm": 900, "height_mm": 800},
        )
        assert version_updated.status_code == 200

        legacy_review = client.post(
            f"/api/v1/admin/design-assets/{asset_id}/versions/{version_id}/license-reviews",
            json={"decision": "verified"},
        )
        assert legacy_review.status_code == 404

        # ASSET-ROOT-001：手工上传 LOD 路径已废弃。为让激活闸（读 artifacts）通过，
        # 直接为该版本 seed 派生产物（canonical/preview_lod1/preview_lod2）。
        with sessions() as session:
            profile_hash = derivation_profile_hash()
            job_id = f"job-{asset_id}"
            session.add(
                DesignAssetDerivationJob(
                    id=job_id,
                    tenant_id=DEFAULT_TENANT_ID,
                    design_asset_id=asset_id,
                    design_asset_version_id=version_id,
                    status="awaiting_review",
                    current_stage="awaiting_review",
                    source_object_path="sources/sofa.fbx",
                    source_content_hash="c" * 64,
                    profile_version=DERIVATION_PROFILE_VERSION,
                    profile_hash=profile_hash,
                    idempotency_key=f"idem-{asset_id}",
                    attempt_count=1,
                )
            )
            for purpose, fmt, size in (
                ("canonical", "glb", 5_000_000),
                ("preview_lod1", "glb", 2_000_000),
                ("preview_lod2", "glb", 800_000),
            ):
                session.add(
                    DesignAssetArtifact(
                        id=f"artifact-{asset_id}-{purpose}",
                        tenant_id=DEFAULT_TENANT_ID,
                        design_asset_id=asset_id,
                        design_asset_version_id=version_id,
                        derivation_job_id=job_id,
                        purpose=purpose,
                        variant="default",
                        format=fmt,
                        object_path=f"assets/{asset_id}/{purpose}.{fmt}",
                        mime_type="model/gltf-binary" if fmt == "glb" else "image/webp",
                        content_hash="a" * 64,
                        byte_size=size,
                        profile_version=DERIVATION_PROFILE_VERSION,
                        profile_hash=profile_hash,
                        quality_status="passed",
                    )
                )
            session.commit()

        reviewed = client.post(
            f"/api/v1/admin/design-assets/{asset_id}/versions/{version_id}/quality-reviews",
            json={"decision": "passed"},
        )
        assert reviewed.status_code == 200
        assert reviewed.json()["status"] == "active"
        assert reviewed.json()["layout_ready"] is True

        active_delete = client.delete(f"/api/v1/admin/design-assets/{asset_id}")
        assert active_delete.status_code == 409

        room_scope_on_active = client.patch(
            f"/api/v1/admin/design-assets/{asset_id}",
            json={"applicable_room_type_codes": ["dining", "study"]},
        )
        assert room_scope_on_active.status_code == 200

        retired = client.post(
            f"/api/v1/admin/design-assets/{asset_id}/retire",
            json={"reason": "验证退役后的适用空间锁定"},
        )
        assert retired.status_code == 200
        assert retired.json()["room_scope_editable"] is False

        reordered_scope = client.patch(
            f"/api/v1/admin/design-assets/{asset_id}",
            json={"applicable_room_type_codes": ["study", "dining"]},
        )
        assert reordered_scope.status_code == 200

        room_scope_locked = client.patch(
            f"/api/v1/admin/design-assets/{asset_id}",
            json={"applicable_room_type_codes": ["bedroom"]},
        )
        assert room_scope_locked.status_code == 409
        assert room_scope_locked.json()["detail"]["code"] == "DESIGN_ASSET_ROOM_SCOPE_LOCKED"

        renamed_retired = client.patch(
            f"/api/v1/admin/design-assets/{asset_id}",
            json={"name": "退役沙发"},
        )
        assert renamed_retired.status_code == 200

        draft = client.post(
            "/api/v1/admin/design-assets",
            json={"name": "待删除沙发", "semantic_category": "sofa"},
        )
        assert draft.status_code == 201
        draft_id = draft.json()["id"]
        deleted = client.delete(f"/api/v1/admin/design-assets/{draft_id}")
        assert deleted.status_code == 204
        assert client.get(f"/api/v1/admin/design-assets/{draft_id}").status_code == 404
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_semantic_category_crud_routes() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with sessions() as session:
        from app.domains.design_assets.semantic_categories import seed_global_categories

        seed_global_categories(session)
        session.add(
            TenantModuleAccess(
                id="module-render",
                tenant_id=DEFAULT_TENANT_ID,
                module_code="render",
                enabled=True,
            )
        )
        session.commit()

    storage = MemoryStorage()

    def override_db() -> Generator[Session, None, None]:
        session = sessions()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    def override_service(
        db: Annotated[Session, Depends(get_db_session)],
    ) -> DesignAssetOperationsService:
        return DesignAssetOperationsService(db, storage)

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = _subject
    app.dependency_overrides[design_asset_router._service] = override_service
    try:
        client = TestClient(app)

        created = client.post(
            "/api/v1/admin/design-assets/semantic-categories",
            json={
                "code": "custom_bookshelf",
                "label": "书架",
                "layout_category": "sideboard",
                "aliases": ["bookcase", "置物架"],
            },
        )
        assert created.status_code == 201
        assert created.json()["custom"] is True
        assert created.json()["layout_category"] == "sideboard"

        auto_code = client.post(
            "/api/v1/admin/design-assets/semantic-categories",
            json={"label": "花架"},
        )
        assert auto_code.status_code == 201
        assert re.fullmatch(r"c[0-9a-f]{8}", auto_code.json()["code"])
        assert auto_code.json()["custom"] is True

        duplicate = client.post(
            "/api/v1/admin/design-assets/semantic-categories",
            json={"code": "custom_bookshelf", "label": "书架"},
        )
        assert duplicate.status_code == 409

        bad_code = client.post(
            "/api/v1/admin/design-assets/semantic-categories",
            json={"code": "书架", "label": "书架"},
        )
        assert bad_code.status_code == 422

        bad_layout = client.post(
            "/api/v1/admin/design-assets/semantic-categories",
            json={"code": "rack", "label": "架子", "layout_category": "unknown"},
        )
        assert bad_layout.status_code == 422

        catalog = client.get("/api/v1/admin/design-assets/semantic-categories").json()
        custom = next(item for item in catalog["categories"] if item["code"] == "custom_bookshelf")
        assert custom["aliases"] == ["bookcase", "置物架"]

        # 自定义类别可用于创建资产；别名同样可用
        asset = client.post(
            "/api/v1/admin/design-assets",
            json={"name": "三层书架", "semantic_category": "bookcase"},
        )
        assert asset.status_code == 201
        assert asset.json()["semantic_category"] == "custom_bookshelf"

        updated = client.patch(
            "/api/v1/admin/design-assets/semantic-categories/custom_bookshelf",
            json={"label": "组合书架", "aliases": ["bookcase"]},
        )
        assert updated.status_code == 200
        assert updated.json()["label"] == "组合书架"
        assert updated.json()["aliases"] == ["bookcase"]

        # 全局类别不可编辑
        global_edit = client.patch(
            "/api/v1/admin/design-assets/semantic-categories/sofa",
            json={"label": "沙发改"},
        )
        assert global_edit.status_code == 404

        # 使用中的类别不可删除
        in_use_delete = client.delete(
            "/api/v1/admin/design-assets/semantic-categories/custom_bookshelf"
        )
        assert in_use_delete.status_code == 409

        unused = client.post(
            "/api/v1/admin/design-assets/semantic-categories",
            json={"code": "shoe_rack", "label": "鞋柜", "layout_category": "sideboard"},
        )
        assert unused.status_code == 201
        disabled = client.patch(
            "/api/v1/admin/design-assets/semantic-categories/shoe_rack",
            json={"enabled": False},
        )
        assert disabled.status_code == 200
        assert disabled.json()["enabled"] is False
        removed = client.delete("/api/v1/admin/design-assets/semantic-categories/shoe_rack")
        assert removed.status_code == 204

        # 软删除后重建同 code：唯一约束仍占用，应返回 409 而非未处理的 IntegrityError(500)
        recreate = client.post(
            "/api/v1/admin/design-assets/semantic-categories",
            json={"code": "shoe_rack", "label": "鞋柜重建"},
        )
        assert recreate.status_code == 409
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
