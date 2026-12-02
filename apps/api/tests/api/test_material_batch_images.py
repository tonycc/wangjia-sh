"""Tests for product batch image upload endpoint."""

import io
import zipfile
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.material.models import MaterialCategory, MaterialProduct
from app.main import app

TENANT_ID = "test-tenant"


def _make_subject() -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="test-user-id",
        tenant_id=TENANT_ID,
        membership_id="test-membership-id",
        session_id="test-session-id",
        client_id="supply-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=["material:read", "material:write"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


@pytest.fixture
def client() -> TestClient:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as seed_session:
        from app.domains.identity.models import (
            AppClient,
            Tenant,
            TenantModuleAccess,
        )

        seed_session.add(
            Tenant(id=TENANT_ID, code="test-tenant", name="Test Tenant", status="active")
        )
        seed_session.add(
            TenantModuleAccess(
                id="test-supply-module",
                tenant_id=TENANT_ID,
                module_code="material",
                enabled=True,
            )
        )
        seed_session.add(
            AppClient(
                id=str(uuid4()),
                client_id="supply-web",
                client_type="web",
                display_name="Supply Web",
                description="Supply chain web app",
                enabled=True,
            )
        )
        cat = MaterialCategory(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="CAT01",
            name="石材",
        )
        seed_session.add(cat)
        p1 = MaterialProduct(
            approval_status="approved",
            id="prod-uuid-1",
            tenant_id=TENANT_ID,
            code="PROD-MARBLE01",
            name="雅士白大理石",
            model="YSB-800",
            category_id=cat.id,
            status="active",
        )
        p2 = MaterialProduct(
            approval_status="approved",
            id="prod-uuid-2",
            tenant_id=TENANT_ID,
            code="PROD-FAUCET02",
            name="面盆龙头",
            model="71120000",
            category_id=cat.id,
            status="active",
        )
        seed_session.add_all([p1, p2])
        seed_session.commit()

    def override_db():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = _make_subject

    yield TestClient(app)
    app.dependency_overrides.clear()


def _make_png_bytes(color=(255, 0, 0)) -> bytes:
    img = Image.new("RGBA", (100, 100), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_zip_with_images(images: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for filename, data in images:
            zf.writestr(filename, data)
    return buf.getvalue()


class TestProductBatchImages:
    def test_match_by_name(self, client: TestClient):
        png = _make_png_bytes()
        zip_bytes = _make_zip_with_images([("雅士白大理石.png", png)])

        resp = client.post(
            "/api/v1/supply/materials/products/batch-images",
            files={"file": ("images.zip", zip_bytes, "application/zip")},
            headers={"X-Client-ID": "supply-web"},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total_images"] == 1
        assert data["matched_count"] == 1
        assert data["unmatched_count"] == 0
        assert data["matched"][0]["product_id"] == "prod-uuid-1"
        assert data["matched"][0]["status"] == "updated"

    def test_match_by_model(self, client: TestClient):
        png = _make_png_bytes()
        zip_bytes = _make_zip_with_images([("71120000.png", png)])

        resp = client.post(
            "/api/v1/supply/materials/products/batch-images",
            files={"file": ("images.zip", zip_bytes, "application/zip")},
            headers={"X-Client-ID": "supply-web"},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["matched_count"] == 1
        assert data["matched"][0]["product_id"] == "prod-uuid-2"

    def test_match_by_code(self, client: TestClient):
        png = _make_png_bytes()
        zip_bytes = _make_zip_with_images([("PROD-MARBLE01.png", png)])

        resp = client.post(
            "/api/v1/supply/materials/products/batch-images",
            files={"file": ("images.zip", zip_bytes, "application/zip")},
            headers={"X-Client-ID": "supply-web"},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["matched_count"] == 1
        assert data["matched"][0]["product_id"] == "prod-uuid-1"

    def test_unmatched_and_matched_mixed(self, client: TestClient):
        png = _make_png_bytes()
        zip_bytes = _make_zip_with_images([
            ("雅士白大理石.png", png),
            ("unknown_product.png", png),
        ])

        resp = client.post(
            "/api/v1/supply/materials/products/batch-images",
            files={"file": ("images.zip", zip_bytes, "application/zip")},
            headers={"X-Client-ID": "supply-web"},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total_images"] == 2
        assert data["matched_count"] == 1
        assert data["unmatched_count"] == 1
        assert data["unmatched"][0]["filename"] == "unknown_product.png"

    def test_empty_zip_fails(self, client: TestClient):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("test.txt", "not an image")
        resp = client.post(
            "/api/v1/supply/materials/products/batch-images",
            files={"file": ("empty.zip", buf.getvalue(), "application/zip")},
            headers={"X-Client-ID": "supply-web"},
        )
        assert resp.status_code == 422

    def test_e2e_initial_import_then_batch_images_supplement(self, client: TestClient):
        # Step 1: 首次导入产品（无图片）
        import_payload = {
            "items": [
                {
                    "row_no": 2,
                    "name": "特种花岗岩地砖",
                    "model": "GRANITE-800",
                    "brand_name": "保利石业",
                    "spec": "800x800mm",
                    "unit": "piece",
                    "usage": "入户玄关",
                    "is_delivery_standard": True,
                    "is_centralized": True,
                    "temp_image_key": None,
                },
                {
                    "row_no": 3,
                    "name": "恒温淋浴花洒",
                    "model": "SHOWER-PRO",
                    "brand_name": "汉斯格雅",
                    "spec": "双出水",
                    "unit": "set",
                    "usage": "主卫",
                    "is_delivery_standard": True,
                    "is_centralized": False,
                    "temp_image_key": None,
                },
            ]
        }
        import_resp = client.post(
            "/api/v1/supply/materials/products/import",
            json=import_payload,
            headers={"X-Client-ID": "supply-web"},
        )
        assert import_resp.status_code == 200, import_resp.text
        import_data = import_resp.json()
        assert import_data["created"] == 2
        p1_id = import_data["results"][0]["product_id"]
        p2_id = import_data["results"][1]["product_id"]

        # Step 2: 验证产品刚导入后，详情中没有图片 (image_url 为 None)
        detail1 = client.get(
            f"/api/v1/supply/materials/products/{p1_id}",
            headers={"X-Client-ID": "supply-web"},
        ).json()
        assert detail1["image_url"] is None

        detail2 = client.get(
            f"/api/v1/supply/materials/products/{p2_id}",
            headers={"X-Client-ID": "supply-web"},
        ).json()
        assert detail2["image_url"] is None

        # Step 3: 用户拿到补充的图片，打包成 zip 进行批量补图
        # 一个按产品名称命名，一个按型号命名
        png1 = _make_png_bytes((10, 20, 30))
        png2 = _make_png_bytes((40, 50, 60))
        zip_bytes = _make_zip_with_images([
            ("特种花岗岩地砖.png", png1),  # 按名称匹配
            ("SHOWER-PRO.png", png2),     # 按型号匹配
        ])

        batch_resp = client.post(
            "/api/v1/supply/materials/products/batch-images",
            files={"file": ("supplement_images.zip", zip_bytes, "application/zip")},
            headers={"X-Client-ID": "supply-web"},
        )
        assert batch_resp.status_code == 200, batch_resp.text
        batch_data = batch_resp.json()
        assert batch_data["total_images"] == 2
        assert batch_data["matched_count"] == 2
        assert batch_data["unmatched_count"] == 0

        # Step 4: 再次查询详情，验证两个产品的主图已成功关联生效
        updated_detail1 = client.get(
            f"/api/v1/supply/materials/products/{p1_id}",
            headers={"X-Client-ID": "supply-web"},
        ).json()
        assert updated_detail1["image_url"] is not None

        updated_detail2 = client.get(
            f"/api/v1/supply/materials/products/{p2_id}",
            headers={"X-Client-ID": "supply-web"},
        ).json()
        assert updated_detail2["image_url"] is not None
