from dataclasses import replace
from datetime import UTC, datetime
from io import BytesIO

import pytest
from PIL import Image

from app.domains.identity.dependencies import require_subject
from app.domains.material import image_storage
from app.domains.material.image_normalization import MAX_PRODUCT_IMAGE_BYTES
from app.domains.material.models import MaterialProduct
from app.main import app
from tests.api.test_project_routes import (
    TENANT_ID,
    _add_sku,
    _make_subject,
    _project_with_products,
)
from tests.api.test_project_routes import client as client
from tests.api.test_project_routes import project_db as project_db


class FakeImageStorage:
    def __init__(self):
        self.puts = []
        self.signs = []
        self.builds = 0
        self.fail_put = False
        self.fail_sign = False

    def put_bytes(self, path, content_type, data, *, public_read=False):
        if self.fail_put:
            raise RuntimeError("simulated storage error")
        self.puts.append((path, content_type, data, public_read))

    def signed_url(self, path, _expires_seconds):
        if self.fail_sign:
            raise RuntimeError("simulated signing error")
        self.signs.append(path)
        return f"https://images.example.test/{path}?signature=fixture"

    def delete_object(self, _path):
        pytest.fail("Replacing a product image must not delete objects")


@pytest.fixture
def storage(monkeypatch):
    fake = FakeImageStorage()

    def build(_settings):
        fake.builds += 1
        return fake

    monkeypatch.setattr(image_storage, "build_storage", build)
    return fake


def _png(color="red"):
    data = BytesIO()
    Image.new("RGBA", (18, 12), color).save(data, format="PNG")
    return data.getvalue()


def _upload(client, data=None, *, product_id="product-floor", mime_type="image/png"):
    return client.post(
        f"/api/v1/supply/materials/products/{product_id}/image",
        files={"file": ("product.png", _png() if data is None else data, mime_type)},
    )


def test_uploaded_and_replaced_image_is_shared_by_product_project_and_su_search(
    client,
    project_db,
    storage,
):
    _add_sku(project_db, "IMAGE-SKU", "1200 mm", "piece")
    project_db.commit()
    project_id, mappings = _project_with_products(client)
    original_id = next(row["id"] for row in mappings if row["product_id"] == "product-floor")

    first = _upload(client)
    assert first.status_code == 200
    first_url = first.json()["image_url"]
    prefix = f"tenants/{TENANT_ID}/materials/products/product-floor/images/"
    key, content_type, data, public_read = storage.puts[0]
    assert key.startswith(prefix)
    assert key.endswith(".png")
    assert content_type == "image/png"
    assert public_read is False
    assert Image.open(BytesIO(data)).mode == "RGBA"
    assert "primary_image_key" not in first.json()

    second = _upload(client, _png("blue"))
    assert second.status_code == 200
    assert second.json()["image_url"] != first_url
    assert len(storage.puts) == 2
    product = client.get("/api/v1/supply/materials/products/product-floor").json()
    assert product["image_url"] == second.json()["image_url"]
    products = client.get("/api/v1/supply/materials/products").json()
    assert (
        next(row for row in products if row["id"] == "product-floor")["image_url"]
        == product["image_url"]
    )

    app.dependency_overrides[require_subject] = lambda: _make_subject(permissions=["project:read"])
    rows = client.get(f"/api/v1/supply/projects/{project_id}/products").json()
    linked = next(row for row in rows if row["product_id"] == "product-floor")
    assert linked["id"] == original_id
    assert linked["primary_image_url"] == product["image_url"]
    assert linked["spec"] == "1200 mm"

    app.dependency_overrides[require_subject] = lambda: replace(
        _make_subject(permissions=["material:read"]),
        client_id="su-plugin",
    )
    result = client.get("/api/v1/su/materials")
    assert result.status_code == 200
    assert result.json()["items"][0]["primary_image_url"] == product["image_url"]


def test_products_without_images_do_not_construct_storage(client, storage):
    project_id, _ = _project_with_products(client)
    assert client.get("/api/v1/supply/materials/products/product-floor").json()["image_url"] is None
    assert all(
        row["image_url"] is None for row in client.get("/api/v1/supply/materials/products").json()
    )
    rows = client.get(f"/api/v1/supply/projects/{project_id}/products").json()
    assert all(row["primary_image_url"] is None for row in rows)
    assert storage.builds == 0


@pytest.mark.parametrize(
    "mime_type,data",
    [
        ("image/png", b"not-an-image"),
        ("image/jpeg", _png()),
        ("image/svg+xml", b"<svg></svg>"),
    ],
)
def test_invalid_images_leave_existing_reference_unchanged(
    client, project_db, storage, mime_type, data
):
    old_key = f"tenants/{TENANT_ID}/materials/products/product-floor/images/original.png"
    project_db.get(MaterialProduct, "product-floor").primary_image_key = old_key
    project_db.commit()
    response = _upload(client, data, mime_type=mime_type)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "INVALID_PRODUCT_IMAGE"
    project_db.expire_all()
    assert project_db.get(MaterialProduct, "product-floor").primary_image_key == old_key
    assert storage.builds == 0


def test_upload_size_limit_is_enforced_before_storage(client, storage):
    response = _upload(client, b"x" * (MAX_PRODUCT_IMAGE_BYTES + 1))
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "IMAGE_TOO_LARGE"
    assert storage.builds == 0


def test_upload_requires_material_write_and_rejects_other_tenant_or_deleted_product(
    client,
    project_db,
    storage,
):
    app.dependency_overrides[require_subject] = lambda: _make_subject(permissions=["material:read"])
    assert _upload(client).status_code == 403
    app.dependency_overrides[require_subject] = lambda: _make_subject()
    project_db.add(
        MaterialProduct(
            approval_status="approved",
            id="other-product",
            tenant_id="other-tenant",
            code="OTHER",
            name="Other product",
        )
    )
    project_db.add(
        MaterialProduct(
            approval_status="approved",
            id="deleted-product",
            tenant_id=TENANT_ID,
            code="DELETED",
            name="Deleted product",
            deleted_at=datetime.now(UTC),
        )
    )
    project_db.commit()
    assert _upload(client, product_id="other-product").status_code == 404
    assert _upload(client, product_id="deleted-product").status_code == 404
    assert _upload(client, product_id="missing-product").status_code == 404
    assert storage.builds == 0


@pytest.mark.parametrize("failure", ["fail_put", "fail_sign"])
def test_storage_failure_keeps_old_product_image(client, project_db, storage, failure):
    old_key = f"tenants/{TENANT_ID}/materials/products/product-floor/images/original.png"
    project_db.get(MaterialProduct, "product-floor").primary_image_key = old_key
    project_db.commit()
    setattr(storage, failure, True)
    response = _upload(client)
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "IMAGE_STORAGE_FAILED"
    project_db.expire_all()
    assert project_db.get(MaterialProduct, "product-floor").primary_image_key == old_key


def test_image_urls_do_not_sign_another_products_or_tenants_object(client, project_db, storage):
    project_db.get(
        MaterialProduct, "product-floor"
    ).primary_image_key = "tenants/other-tenant/materials/products/other-product/images/private.png"
    project_db.commit()
    assert client.get("/api/v1/supply/materials/products/product-floor").json()["image_url"] is None
    assert storage.builds == 0


def test_read_signing_failure_preserves_product_listing(client, project_db, storage):
    project_db.get(
        MaterialProduct, "product-floor"
    ).primary_image_key = (
        f"tenants/{TENANT_ID}/materials/products/product-floor/images/original.png"
    )
    project_db.commit()
    storage.fail_sign = True
    response = client.get("/api/v1/supply/materials/products")
    assert response.status_code == 200
    assert next(row for row in response.json() if row["id"] == "product-floor")["image_url"] is None
