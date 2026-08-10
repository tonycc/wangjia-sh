from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialProductTag,
    MaterialTag,
    MaterialTagGroup,
)
from app.main import app

TENANT_ID = "project-test-tenant"


def _make_subject(*, permissions: list[str] | None = None) -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="project-test-user",
        tenant_id=TENANT_ID,
        membership_id="project-test-membership",
        session_id="project-test-session",
        client_id="supply-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=permissions
        if permissions is not None
        else ["project:read", "project:write", "material:read", "material:write"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


def _override_db_session(session_factory):
    def override():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    return override


def _seed_catalog(session):
    categories = []
    brands = []
    tags = []
    for suffix, category_name, brand_name, tag_name in (
        ("floor", "地面材料", "木作优选", "木地板"),
        ("wall", "墙面材料", "净享家", "环保"),
    ):
        parent = MaterialCategory(
            id=f"category-parent-{suffix}",
            tenant_id=TENANT_ID,
            code=f"CAT-P-{suffix}",
            name=f"{category_name}根类目",
        )
        category = MaterialCategory(
            id=f"category-{suffix}",
            tenant_id=TENANT_ID,
            code=f"CAT-{suffix}",
            name=category_name,
            parent_id=parent.id,
        )
        brand = MaterialBrand(
            id=f"brand-{suffix}",
            tenant_id=TENANT_ID,
            code=f"BRAND-{suffix}",
            name=brand_name,
        )
        group = MaterialTagGroup(
            id=f"tag-group-{suffix}",
            tenant_id=TENANT_ID,
            code=f"TAG-GROUP-{suffix}",
            name=f"{tag_name}标签组",
        )
        tag = MaterialTag(
            id=f"tag-{suffix}",
            tenant_id=TENANT_ID,
            group_id=group.id,
            code=f"TAG-{suffix}",
            name=tag_name,
        )
        product = MaterialProduct(
            id=f"product-{suffix}",
            tenant_id=TENANT_ID,
            category_id=category.id,
            brand_id=brand.id,
            code=f"MAT-{suffix.upper()}-001",
            name=f"{category_name}产品",
        )
        categories.extend((parent, category))
        brands.append(brand)
        tags.extend((group, tag))
        session.add_all((parent, category, brand, group, tag, product))
        session.flush()
        session.add(
            MaterialProductTag(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                product_id=product.id,
                tag_id=tag.id,
            )
        )
    session.add_all(categories + brands + tags)


@pytest.fixture
def client() -> TestClient:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _AuditedBase.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    with session_factory() as session:
        from app.domains.identity.models import AppClient, Tenant, TenantModuleAccess

        session.add(
            Tenant(
                id=TENANT_ID,
                code=TENANT_ID,
                name="Project Test Tenant",
                status="active",
            )
        )
        session.add(
            TenantModuleAccess(
                id="project-test-module",
                tenant_id=TENANT_ID,
                module_code="supply",
                enabled=True,
            )
        )
        session.add(
            AppClient(
                id="project-test-client",
                client_id="supply-web",
                client_type="web",
                display_name="Supply Web",
                enabled=True,
            )
        )
        _seed_catalog(session)
        session.commit()

    app.dependency_overrides[get_db_session] = _override_db_session(session_factory)
    app.dependency_overrides[require_subject] = lambda: _make_subject()
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_project_crud_and_generated_code(client: TestClient):
    preview = client.get("/api/v1/supply/projects/next-code")
    assert preview.status_code == 200
    assert preview.json()["code"].startswith("XM-")

    created = client.post(
        "/api/v1/supply/projects",
        json={"code": "PROJECT-001", "name": "云栖样板间", "address": "西湖区"},
    )
    assert created.status_code == 201
    project = created.json()
    assert project["code"] == "PROJECT-001"

    listed = client.get("/api/v1/supply/projects", params={"keyword": "西湖区"})
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [project["id"]]

    updated = client.patch(
        f"/api/v1/supply/projects/{project['id']}",
        json={"name": "更新后的样板间", "address": "上城区"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "更新后的样板间"
    assert updated.json()["code"] == "PROJECT-001"


def test_quantity_permissions_do_not_grant_project_access(client: TestClient):
    app.dependency_overrides[require_subject] = lambda: _make_subject(
        permissions=["quantity:read", "quantity:write"]
    )
    try:
        listed = client.get("/api/v1/supply/projects")
        created = client.post(
            "/api/v1/supply/projects",
            json={"name": "不应创建的项目"},
        )
    finally:
        app.dependency_overrides[require_subject] = lambda: _make_subject()

    assert listed.status_code == 403
    assert created.status_code == 403


def test_project_product_filters_batch_edit_and_remove(client: TestClient):
    project = client.post(
        "/api/v1/supply/projects",
        json={"name": "产品库项目"},
    ).json()
    project_id = project["id"]

    options = client.get(
        f"/api/v1/supply/projects/{project_id}/products/filter-options"
    )
    assert options.status_code == 200
    assert "地面材料" in options.json()["categories"]
    assert {
        "name": "地面材料根类目",
        "children": ["地面材料"],
    } in options.json()["category_groups"]
    assert "木作优选" in options.json()["brands"]
    assert "环保" in options.json()["tags"]

    available = client.get(
        f"/api/v1/supply/projects/{project_id}/products/available",
        params={
            "category_parent_name": "地面材料根类目",
            "category_name": "地面材料",
            "brand_name": "木作优选",
            "tag_name": "木地板",
        },
    )
    assert available.status_code == 200
    assert [item["code"] for item in available.json()] == ["MAT-FLOOR-001"]
    assert available.json()[0]["category_parent_name"] == "地面材料根类目"

    batch = client.post(
        f"/api/v1/supply/projects/{project_id}/products/batch",
        json={
            "items": [
                {"product_id": "product-floor", "project_product_code": "P-FL-001"},
                {"product_id": "product-wall", "project_product_code": "P-WL-001"},
            ]
        },
    )
    assert batch.status_code == 201
    assert [item["project_product_code"] for item in batch.json()] == [
        "P-FL-001",
        "P-WL-001",
    ]

    listed = client.get(f"/api/v1/supply/projects/{project_id}/products")
    assert listed.status_code == 200
    assert len(listed.json()) == 2

    mapping_id = batch.json()[0]["id"]
    updated = client.patch(
        f"/api/v1/supply/projects/{project_id}/products/{mapping_id}",
        json={"project_product_code": "P-FL-UPDATED"},
    )
    assert updated.status_code == 200
    assert updated.json()["project_product_code"] == "P-FL-UPDATED"

    removed = client.delete(
        f"/api/v1/supply/projects/{project_id}/products/{mapping_id}"
    )
    assert removed.status_code == 204
    available_again = client.get(
        f"/api/v1/supply/projects/{project_id}/products/available"
    )
    assert any(item["id"] == "product-floor" for item in available_again.json())


def test_project_product_code_is_unique_per_project(client: TestClient):
    project = client.post(
        "/api/v1/supply/projects",
        json={"name": "编码校验项目"},
    ).json()
    project_id = project["id"]

    first = client.post(
        f"/api/v1/supply/projects/{project_id}/products",
        json={"product_id": "product-floor", "project_product_code": "DUP-001"},
    )
    assert first.status_code == 201
    duplicate = client.post(
        f"/api/v1/supply/projects/{project_id}/products",
        json={"product_id": "product-wall", "project_product_code": "DUP-001"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "PROJECT_PRODUCT_CODE_EXISTS"
