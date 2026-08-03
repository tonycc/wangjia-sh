from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.storage import StorageObject
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.design_assets import router as design_asset_router
from app.domains.design_assets.operations import DesignAssetOperationsService
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import TenantModuleAccess
from app.main import app


class MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_bytes(
        self, path: str, content_type: str, data: bytes, *, public_read: bool = False
    ) -> StorageObject:
        del public_read
        self.objects[path] = data
        return StorageObject(path, f"memory://{path}", content_type, len(data))

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.test/{path}?expires={expires_seconds}"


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
            "/api/v1/admin/design-assets",
            json={
                "code": "sofa-ops-01",
                "name": "运营沙发",
                "semantic_category": "sofa",
                "width_mm": 2000,
                "depth_mm": 900,
                "height_mm": 800,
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

        for purpose, filename, content_type, content in (
            ("plan_2d", "sofa.webp", "image/webp", b"RIFFWEBP"),
            ("preview", "sofa.glb", "model/gltf-binary", b"glTFpreview"),
            ("render", "sofa.glb", "model/gltf-binary", b"glTFrender"),
        ):
            response = client.post(
                f"/api/v1/admin/design-assets/{asset_id}/versions/{version_id}/lods/{purpose}",
                content=content,
                headers={"content-type": content_type, "x-file-name": filename},
            )
            assert response.status_code == 200

        legacy_review = client.post(
            f"/api/v1/admin/design-assets/{asset_id}/versions/{version_id}/license-reviews",
            json={"decision": "verified"},
        )
        assert legacy_review.status_code == 404

        reviewed = client.post(
            f"/api/v1/admin/design-assets/{asset_id}/versions/{version_id}/quality-reviews",
            json={"decision": "passed"},
        )
        assert reviewed.status_code == 200
        assert reviewed.json()["status"] == "active"
        assert reviewed.json()["layout_ready"] is True

        active_delete = client.delete(f"/api/v1/admin/design-assets/{asset_id}")
        assert active_delete.status_code == 409

        draft = client.post(
            "/api/v1/admin/design-assets",
            json={"code": "sofa-ops-draft", "name": "待删除沙发", "semantic_category": "sofa"},
        )
        assert draft.status_code == 201
        draft_id = draft.json()["id"]
        deleted = client.delete(f"/api/v1/admin/design-assets/{draft_id}")
        assert deleted.status_code == 204
        assert client.get(f"/api/v1/admin/design-assets/{draft_id}").status_code == 404
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
