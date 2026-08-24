import base64
import io
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.storage import StorageDownload, StorageObject
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.admin.router import _get_style_reference_service
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import TenantModuleAccess
from app.domains.styles.reference_service import StyleReferenceAssetService
from app.domains.styles.seed import seed_default_style_templates
from app.main import app


class _MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, bytes]] = {}

    def put_bytes(
        self, path: str, content_type: str, data: bytes, *, public_read: bool = False
    ) -> StorageObject:
        del public_read
        self.objects[path] = (content_type, data)
        return StorageObject(
            path=path,
            url=f"memory://{path}",
            content_type=content_type,
            size_bytes=len(data),
        )

    def open_object(self, path: str) -> StorageDownload:
        content_type, data = self.objects[path]
        return StorageDownload(
            body=io.BytesIO(data), content_type=content_type, content_length=len(data)
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.example/{path}?expires={expires_seconds}"

    def delete_object(self, path: str) -> None:
        self.objects.pop(path, None)


def _valid_png_base64() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (320, 256), (210, 190, 160)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _make_admin_subject() -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="admin-user-id",
        tenant_id=DEFAULT_TENANT_ID,
        membership_id="admin-membership-id",
        session_id="admin-session-id",
        client_id="admin-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=["admin:read", "admin:config:write"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db_session() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    with session_factory() as seed_session:
        seed_default_style_templates(seed_session)
        for code in ("render", "ops"):
            seed_session.add(
                TenantModuleAccess(
                    id=f"mod-{code}",
                    tenant_id=DEFAULT_TENANT_ID,
                    module_code=code,
                    enabled=True,
                )
            )
        seed_session.commit()

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[require_subject] = _make_admin_subject
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_local_username="local-admin",
        admin_local_password="local-admin-password"
    )
    storage = _MemoryStorage()

    def override_reference_service() -> Generator[StyleReferenceAssetService, None, None]:
        gen = override_db_session()
        session = next(gen)
        try:
            yield StyleReferenceAssetService(db_session=session, storage=storage)
        finally:
            gen.close()

    app.dependency_overrides[_get_style_reference_service] = override_reference_service
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_list_style_templates_returns_enabled_templates(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/style-templates")

    assert response.status_code == 200
    payload = response.json()
    assert [template["code"] for template in payload] == [
        "modern_minimal",
        "warm_wood",
        "light_luxury",
    ]
    assert payload[0]["id"] == "style-modern-minimal"
    assert payload[0]["name"] == "现代简约"


def test_public_list_excludes_prompt_config_and_disabled_templates(
    client: TestClient,
) -> None:
    # P0 后 HTTP 写已 fail-closed，直接经 DB 停用以验证公开读过滤逻辑
    session_factory = app.dependency_overrides[get_db_session]
    gen = session_factory()
    session = next(gen)
    try:
        template = session.get(db_models.StyleTemplate, "style-warm-wood")
        template.enabled = False
        session.commit()
    finally:
        gen.close()

    response = client.get("/api/v1/style-templates")

    assert response.status_code == 200
    payload = response.json()
    assert [template["code"] for template in payload] == [
        "modern_minimal",
        "light_luxury",
    ]
    for template in payload:
        assert "prompt_config" not in template
        assert "enabled" not in template


def test_public_patch_endpoint_removed(client: TestClient) -> None:
    response = client.patch(
        "/api/v1/style-templates/style-modern-minimal",
        json={"name": "x"},
    )

    # 公开 PATCH 已删除：FastAPI 路由不存在时返回 404
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# STYLE-COVER-001-P0：全局风格写权限止血
# ---------------------------------------------------------------------------


def _template_snapshot(session: Session, template_id: str) -> tuple:
    t = session.get(db_models.StyleTemplate, template_id)
    return (t.name, t.description, t.enabled, t.active_cover_asset_id)


def test_p0_tenant_cannot_create_style_template(client: TestClient) -> None:
    response = client.post(
        "/api/v1/admin/style-templates",
        json={
            "code": "p0_new_style",
            "name": "P0 越权模板",
            "category": "modern",
            "description": "x",
        },
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "GLOBAL_STYLE_WRITE_REQUIRES_PLATFORM"


def test_p0_other_tenant_also_denied(client: TestClient) -> None:
    # 换成另一个 tenant subject，验证 deny 与具体租户无关（fail-closed 与身份无关）
    original = app.dependency_overrides[require_subject]

    def other_tenant() -> CurrentSubject:
        s = _make_admin_subject()
        return CurrentSubject(
            identity_user_id=s.identity_user_id,
            tenant_id="tenant-b",
            membership_id="mb-b",
            session_id=s.session_id,
            client_id=s.client_id,
            client_type=s.client_type,
            subject_scope="tenant",
            roles=s.roles,
            permissions=s.permissions,
            permission_version=s.permission_version,
            session_expires_at=s.session_expires_at,
        )

    app.dependency_overrides[require_subject] = other_tenant
    try:
        response = client.patch(
            "/api/v1/admin/style-templates/style-modern-minimal",
            json={"enabled": False},
        )
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "GLOBAL_STYLE_WRITE_REQUIRES_PLATFORM"
    finally:
        app.dependency_overrides[require_subject] = original


def test_p0_tenant_cannot_update_style_template(client: TestClient) -> None:
    session_factory = app.dependency_overrides[get_db_session]
    gen = session_factory()
    session = next(gen)
    before = _template_snapshot(session, "style-modern-minimal")
    gen.close()

    response = client.patch(
        "/api/v1/admin/style-templates/style-modern-minimal",
        json={"name": "越权改名", "enabled": False},
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "GLOBAL_STYLE_WRITE_REQUIRES_PLATFORM"

    gen = session_factory()
    session = next(gen)
    assert _template_snapshot(session, "style-modern-minimal") == before
    gen.close()


def test_p0_tenant_reference_asset_crud_still_available(client: TestClient) -> None:
    # 完整 CRUD：上传(201)->列表(200)->启停(200)->删除(204)，均不应触发全局封面 403
    created = client.post(
        "/api/v1/admin/style-templates/style-modern-minimal/style-reference-assets",
        json={
            "room_family": "bedroom",
            "image_base64": _valid_png_base64(),
            "mime_type": "image/png",
            "source_name": "内测图",
        },
    )
    assert created.status_code == 201, created.text
    asset = created.json()
    asset_id = asset["id"]
    assert asset["status"] == "draft"

    listed = client.get(
        "/api/v1/admin/style-templates/style-modern-minimal/style-reference-assets"
    )
    assert listed.status_code == 200
    assert any(a["id"] == asset_id for a in listed.json())

    # 启用：license_name 通过 PATCH 一并设置
    updated = client.patch(
        f"/api/v1/admin/style-reference-assets/{asset_id}",
        json={"status": "active", "license_name": "内部授权"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["status"] == "active"

    # 停用后可删除
    deactivated = client.patch(
        f"/api/v1/admin/style-reference-assets/{asset_id}", json={"status": "inactive"}
    )
    assert deactivated.status_code == 200, deactivated.text

    deleted = client.delete(f"/api/v1/admin/style-reference-assets/{asset_id}")
    assert deleted.status_code == 204


def test_p0_invalid_image_rejected_with_422(client: TestClient) -> None:
    response = client.post(
        "/api/v1/admin/style-templates/style-modern-minimal/style-reference-assets",
        json={
            "room_family": "bedroom",
            "image_base64": "aGVsbG8=",
            "mime_type": "image/png",
            "source_name": "x",
        },
    )
    assert response.status_code == 422


def _db_session() -> Session:
    gen = app.dependency_overrides[get_db_session]()
    return next(gen)

