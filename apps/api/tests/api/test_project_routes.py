from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.brand_party.models import BrandParty
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialProductTag,
    MaterialSku,
    MaterialTag,
    MaterialTagGroup,
)
from app.domains.projects.models import ProjectProduct
from app.domains.projects.service import ProjectService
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
        for module_code in ("project", "supplier", "material"):
            session.add(
                TenantModuleAccess(
                    id=f"project-test-module-{module_code}",
                    tenant_id=TENANT_ID,
                    module_code=module_code,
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
    test_client = TestClient(app)
    test_client.session_factory = session_factory
    yield test_client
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
    assert updated.json()["design_supplier_id"] is None


def test_project_links_only_a_design_supplier(client: TestClient):
    with client.session_factory() as session:
        session.add_all(
            [
                BrandParty(
                    id="design-active",
                    tenant_id=TENANT_ID,
                    name="优美设计室",
                    supplier_category="design",
                    status="active",
                ),
                BrandParty(
                    id="design-disabled",
                    tenant_id=TENANT_ID,
                    name="辉煌设计院",
                    supplier_category="design",
                    status="disabled",
                ),
                BrandParty(
                    id="product-party",
                    tenant_id=TENANT_ID,
                    name="东鹏集团",
                    supplier_category="product",
                    status="active",
                ),
                BrandParty(
                    id="other-design",
                    tenant_id="other-tenant",
                    name="外租户设计",
                    supplier_category="design",
                    status="active",
                ),
            ]
        )
        session.commit()

    options = client.get("/api/v1/supply/projects/design-suppliers")
    assert options.status_code == 200
    assert [(item["id"], item["status"]) for item in options.json()] == [
        ("design-active", "active"),
        ("design-disabled", "disabled"),
    ]

    created = client.post(
        "/api/v1/supply/projects",
        json={"name": "关联设计供应商", "design_supplier_id": "design-active"},
    )
    assert created.status_code == 201
    project = created.json()
    assert project["design_supplier_id"] == "design-active"
    assert project["design_supplier_name"] == "优美设计室"

    rejected = client.post(
        "/api/v1/supply/projects",
        json={"name": "误选产品供应商", "design_supplier_id": "product-party"},
    )
    assert rejected.status_code == 422
    assert rejected.json()["detail"]["message"] == "只能关联设计供应商"

    missing = client.post(
        "/api/v1/supply/projects",
        json={"name": "外租户供应商", "design_supplier_id": "other-design"},
    )
    assert missing.status_code == 422
    assert missing.json()["detail"]["message"] == "设计供应商不存在"

    changed = client.patch(
        f"/api/v1/supply/projects/{project['id']}",
        json={"design_supplier_id": "design-disabled"},
    )
    assert changed.status_code == 200
    assert changed.json()["design_supplier_name"] == "辉煌设计院"

    listed = client.get("/api/v1/supply/projects", params={"keyword": "辉煌设计院"})
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [project["id"]]

    cleared = client.patch(
        f"/api/v1/supply/projects/{project['id']}",
        json={"design_supplier_id": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["design_supplier_id"] is None
    assert cleared.json()["design_supplier_name"] is None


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


@pytest.fixture
def project_db(client: TestClient):
    sessions = app.dependency_overrides[get_db_session]()
    try:
        yield next(sessions)
    finally:
        sessions.close()


def _project_with_products(client: TestClient) -> tuple[str, list[dict]]:
    project = client.post("/api/v1/supply/projects", json={"name": "展示资料项目"}).json()
    response = client.post(
        f"/api/v1/supply/projects/{project['id']}/products/batch",
        json={"items": [
            {"product_id": "product-floor", "project_product_code": "ST-01"},
            {"product_id": "product-wall", "project_product_code": "ST-02"},
        ]},
    )
    assert response.status_code == 201
    return project["id"], response.json()


def _add_sku(session, code: str, spec: str | None, unit: str, **overrides):
    values = {
        "id": str(uuid4()), "tenant_id": TENANT_ID, "product_id": "product-floor",
        "code": code, "name": code, "spec": spec, "unit": unit, "status": "active",
    }
    values.update(overrides)
    session.add(MaterialSku(**values))


def test_project_product_display_aggregates_active_skus_without_changing_identity(
    client: TestClient, project_db,
):
    _add_sku(project_db, "SKU-01", " 1200 × 180 mm ", " box ")
    _add_sku(project_db, "SKU-02", "1200 × 180 mm", "box")
    _add_sku(project_db, "SKU-03", "900 × 150 mm", "m2")
    _add_sku(project_db, "SKU-04", " ", " ")
    project_db.commit()
    project_id, mappings = _project_with_products(client)
    floor = next(item for item in mappings if item["product_id"] == "product-floor")
    assert floor["spec"] == "1200 × 180 mm / 900 × 150 mm"
    assert floor["unit"] == "box / m2"
    app.dependency_overrides[require_subject] = lambda: _make_subject(
        permissions=["project:read"],
    )
    response = client.get(f"/api/v1/supply/projects/{project_id}/products")
    assert response.status_code == 200
    by_product = {item["product_id"]: item for item in response.json()}
    assert by_product["product-floor"]["id"] == floor["id"]
    assert by_product["product-floor"]["project_product_code"] == "ST-01"
    assert by_product["product-floor"]["spec"] == floor["spec"]
    assert by_product["product-floor"]["unit"] == floor["unit"]
    assert by_product["product-floor"]["tag_names"] == ["木地板"]
    assert by_product["product-wall"]["spec"] is None
    assert by_product["product-wall"]["unit"] is None


@pytest.mark.parametrize("keyword", ["1200", "m2", "木地板"])
def test_project_product_search_includes_display_spec_unit_and_tags(
    client: TestClient, project_db, keyword: str,
):
    _add_sku(project_db, "SKU-SEARCH", "1200 × 180 mm", "m2")
    project_db.commit()
    project_id, _ = _project_with_products(client)
    response = client.get(
        f"/api/v1/supply/projects/{project_id}/products", params={"keyword": keyword},
    )
    assert response.status_code == 200
    assert [item["product_id"] for item in response.json()] == ["product-floor"]


def test_project_product_display_and_search_exclude_unavailable_and_foreign_sku_data(
    client: TestClient, project_db,
):
    _add_sku(project_db, "SKU-FOREIGN", "foreign-sku", "foreign-unit", tenant_id="other-tenant")
    _add_sku(project_db, "SKU-INACTIVE", "inactive-sku", "inactive-unit", status="inactive")
    _add_sku(project_db, "SKU-DELETED", "deleted-sku", "deleted-unit", deleted_at=datetime.now(UTC))
    project_db.add(MaterialTag(
        id="foreign-tag", tenant_id="other-tenant", group_id="tag-group-floor",
        code="FOREIGN-TAG", name="foreign-tag-name",
    ))
    project_db.add(MaterialProductTag(
        id=str(uuid4()), tenant_id=TENANT_ID, product_id="product-floor", tag_id="foreign-tag",
    ))
    project_db.commit()
    project_id, mappings = _project_with_products(client)
    floor = next(item for item in mappings if item["product_id"] == "product-floor")
    assert floor["spec"] is None
    assert floor["unit"] is None
    assert floor["tag_names"] == ["木地板"]
    for keyword in (
        "foreign-sku", "foreign-unit", "inactive-sku", "inactive-unit",
        "deleted-sku", "deleted-unit", "foreign-tag-name",
    ):
        response = client.get(
            f"/api/v1/supply/projects/{project_id}/products", params={"keyword": keyword},
        )
        assert response.status_code == 200
        assert response.json() == [], keyword


def test_project_product_display_uses_one_sku_and_one_tag_query_for_the_list(
    client: TestClient, project_db,
):
    project_id, _ = _project_with_products(client)
    for index in range(8):
        product_id = f"display-product-{index}"
        project_db.add(MaterialProduct(
            id=product_id, tenant_id=TENANT_ID, category_id="category-floor",
            code=f"DISPLAY-{index}", name=f"展示产品 {index}",
        ))
        project_db.add(ProjectProduct(
            id=f"display-mapping-{index}", tenant_id=TENANT_ID, project_id=project_id,
            product_id=product_id,
        ))
        _add_sku(project_db, f"DISPLAY-SKU-{index}", "100 mm", "piece", product_id=product_id)
    project_db.commit()
    statements = []

    def record_query(_connection, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    engine = project_db.get_bind()
    event.listen(engine, "before_cursor_execute", record_query)
    try:
        result = ProjectService(project_db).list_project_products(TENANT_ID, project_id)
    finally:
        event.remove(engine, "before_cursor_execute", record_query)
    assert len(result) == 10
    assert sum("FROM materials_skus" in statement for statement in statements) == 1
    assert sum("FROM materials_product_tags" in statement for statement in statements) == 1
