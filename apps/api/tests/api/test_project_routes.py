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
            approval_status="approved",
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
    ]

    created = client.post(
        "/api/v1/supply/projects",
        json={"name": "关联设计供应商", "design_supplier_id": "design-active"},
    )
    assert created.status_code == 201
    project = created.json()
    assert project["design_supplier_id"] == "design-active"
    assert project["design_supplier_name"] == "优美设计室"

    disabled_create = client.post(
        "/api/v1/supply/projects",
        json={"name": "新建选停用供应商", "design_supplier_id": "design-disabled"},
    )
    assert disabled_create.status_code == 422
    assert disabled_create.json()["detail"]["message"] == "设计供应商已停用"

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

    disabled_change = client.patch(
        f"/api/v1/supply/projects/{project['id']}",
        json={"design_supplier_id": "design-disabled"},
    )
    assert disabled_change.status_code == 422
    assert disabled_change.json()["detail"]["message"] == "设计供应商已停用"

    # 原有关联的设计供应商停用后，编辑其他字段并保持该关联不变仍允许保存
    with client.session_factory() as session:
        party = session.get(BrandParty, "design-active")
        assert party is not None
        party.status = "disabled"
        session.commit()

    kept = client.patch(
        f"/api/v1/supply/projects/{project['id']}",
        json={"name": "保留原停用供应商", "design_supplier_id": "design-active"},
    )
    assert kept.status_code == 200
    assert kept.json()["name"] == "保留原停用供应商"
    assert kept.json()["design_supplier_id"] == "design-active"
    assert kept.json()["design_supplier_name"] == "优美设计室"

    listed = client.get("/api/v1/supply/projects", params={"keyword": "优美设计室"})
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [project["id"]]

    cleared = client.patch(
        f"/api/v1/supply/projects/{project['id']}",
        json={"design_supplier_id": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["design_supplier_id"] is None
    assert cleared.json()["design_supplier_name"] is None


def test_project_edit_keeps_disabled_company_but_rejects_switching_to_disabled(
    client: TestClient,
):
    from app.domains.identity.models import Organization

    with client.session_factory() as session:
        session.add_all(
            [
                Organization(
                    id="org-active",
                    tenant_id=TENANT_ID,
                    kind="branch",
                    name="正常分公司",
                    status="active",
                ),
                Organization(
                    id="org-disabled",
                    tenant_id=TENANT_ID,
                    kind="branch",
                    name="已停用分公司",
                    status="disabled",
                ),
            ]
        )
        session.commit()

    created = client.post(
        "/api/v1/supply/projects",
        json={"name": "分公司项目", "headquarters": False, "organization_id": "org-active"},
    )
    assert created.status_code == 201
    project = created.json()

    switch_disabled = client.patch(
        f"/api/v1/supply/projects/{project['id']}",
        json={"headquarters": False, "organization_id": "org-disabled"},
    )
    assert switch_disabled.status_code == 422
    assert switch_disabled.json()["detail"]["message"] == "所属公司已停用"

    with client.session_factory() as session:
        org = session.get(Organization, "org-active")
        assert org is not None
        org.status = "disabled"
        session.commit()

    kept = client.patch(
        f"/api/v1/supply/projects/{project['id']}",
        json={
            "name": "停用公司下更新名称",
            "headquarters": False,
            "organization_id": "org-active",
        },
    )
    assert kept.status_code == 200
    assert kept.json()["name"] == "停用公司下更新名称"
    assert kept.json()["organization_id"] == "org-active"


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
            approval_status="approved",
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


def _su_payload(project_code: str, project_name: str, idempotency_key: str) -> dict:
    return {
        "protocol_version": 2,
        "idempotency_key": idempotency_key,
        "model_key": f"model-{project_code}",
        "source_version": "su-2026",
        "project": {"code": project_code, "name": project_name},
        "components": [
            {
                "code": "COMP-001",
                "name": "地面铺装",
                "component_type": "surface",
                "faces": [
                    {"code": "FACE-001", "material_tag": "木地板", "area_m2": "12.5"},
                ],
                "parts": [
                    {
                        "code": "PART-001",
                        "name": "实木地板",
                        "quantity": "12.5",
                        "unit": "㎡",
                        "material_tag": "木地板",
                    }
                ],
            }
        ],
    }


def test_design_supplier_employees_only_see_and_sync_assigned_projects(client: TestClient):
    from app.domains.brand_party.models import BrandPartyAccount
    from app.domains.identity.models import IdentityUser

    with client.session_factory() as session:
        session.add_all(
            [
                BrandParty(
                    id="design-a",
                    tenant_id=TENANT_ID,
                    name="甲设计院",
                    supplier_category="design",
                    status="active",
                ),
                BrandParty(
                    id="design-b",
                    tenant_id=TENANT_ID,
                    name="乙设计院",
                    supplier_category="design",
                    status="active",
                ),
                IdentityUser(
                    id="emp-a1",
                    email="a1@example.com",
                    display_name="甲员工1",
                    password_hash="x",
                    status="active",
                ),
                IdentityUser(
                    id="emp-a2",
                    email="a2@example.com",
                    display_name="甲员工2",
                    password_hash="x",
                    status="active",
                ),
                BrandPartyAccount(
                    id="bpa-a1",
                    tenant_id=TENANT_ID,
                    brand_party_id="design-a",
                    identity_user_id="emp-a1",
                    status="active",
                ),
                BrandPartyAccount(
                    id="bpa-a2",
                    tenant_id=TENANT_ID,
                    brand_party_id="design-a",
                    identity_user_id="emp-a2",
                    status="active",
                ),
            ]
        )
        session.commit()

    project_a = client.post(
        "/api/v1/supply/projects",
        json={"code": "XM-DS-A", "name": "甲项目", "design_supplier_id": "design-a"},
    ).json()
    project_b = client.post(
        "/api/v1/supply/projects",
        json={"code": "XM-DS-B", "name": "乙项目", "design_supplier_id": "design-b"},
    ).json()
    project_unassigned = client.post(
        "/api/v1/supply/projects",
        json={"code": "XM-DS-C", "name": "未关联项目"},
    ).json()

    def supplier_subject(user_id: str, *, client_id: str = "supply-web") -> CurrentSubject:
        return CurrentSubject(
            identity_user_id=user_id,
            tenant_id=TENANT_ID,
            membership_id=f"mem-{user_id}",
            session_id=f"sess-{user_id}",
            client_id=client_id,
            client_type="web" if client_id == "supply-web" else "desktop",
            subject_scope="tenant",
            roles=["design-supplier"],
            permissions=[
                "project:read",
                "quantity:read",
                "quantity:sync:read",
                "quantity:ingest",
            ],
            permission_version=1,
            session_expires_at=datetime.now(UTC) + timedelta(days=1),
        )

    try:
        # 两位同属甲设计院的员工都能且只能看到甲项目，且均为只读
        for emp_id in ("emp-a1", "emp-a2"):
            app.dependency_overrides[require_subject] = lambda uid=emp_id: supplier_subject(uid)
            listed = client.get("/api/v1/supply/projects")
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()] == [project_a["id"]]

            assert client.get(f"/api/v1/supply/projects/{project_a['id']}").status_code == 200
            assert client.get(f"/api/v1/supply/projects/{project_b['id']}").status_code == 404
            assert (
                client.get(f"/api/v1/supply/projects/{project_unassigned['id']}").status_code == 404
            )
            assert (
                client.post("/api/v1/supply/projects", json={"name": "越权新建"}).status_code == 403
            )
            assert (
                client.patch(
                    f"/api/v1/supply/projects/{project_a['id']}", json={"name": "越权编辑"}
                ).status_code
                == 403
            )

        # 通过 SU 插件推送算量：允许推到甲项目，禁止推到乙项目或未关联项目
        app.dependency_overrides[require_subject] = lambda: supplier_subject(
            "emp-a1", client_id="su-plugin"
        )
        ok_sync = client.post(
            "/api/v1/su/quantities",
            json=_su_payload("XM-DS-A", "甲项目", "idem-ds-a-1"),
        )
        assert ok_sync.status_code == 200

        denied_sync = client.post(
            "/api/v1/su/quantities",
            json=_su_payload("XM-DS-B", "乙项目", "idem-ds-b-1"),
        )
        assert denied_sync.status_code == 403
        assert denied_sync.json()["detail"]["code"] == "PROJECT_SCOPE_DENIED"

        # 管理员先给乙项目也推一条算量，确保甲员工查看算量时看不到乙项目
        app.dependency_overrides[require_subject] = lambda: CurrentSubject(
            identity_user_id="admin-user",
            tenant_id=TENANT_ID,
            membership_id="admin-mem",
            session_id="admin-sess",
            client_id="su-plugin",
            client_type="desktop",
            subject_scope="tenant",
            roles=["tenant-admin"],
            permissions=["quantity:ingest", "quantity:read"],
            permission_version=1,
            session_expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        assert (
            client.post(
                "/api/v1/su/quantities",
                json=_su_payload("XM-DS-B", "乙项目", "idem-ds-b-admin"),
            ).status_code
            == 200
        )

        # 甲员工2查看算量列表和同步记录，只能看到甲项目
        app.dependency_overrides[require_subject] = lambda: supplier_subject("emp-a2")
        sheets = client.get("/api/v1/supply/quantities")
        assert sheets.status_code == 200
        assert [item["project_code"] for item in sheets.json()["items"]] == ["XM-DS-A"]

        sync_records = client.get("/api/v1/supply/quantities/sync-records")
        assert sync_records.status_code == 200
        assert [item["project_code"] for item in sync_records.json()["items"]] == ["XM-DS-A"]

        # 停用甲设计院后，甲员工看不到任何项目也无法再推算量
        with client.session_factory() as session:
            party = session.get(BrandParty, "design-a")
            assert party is not None
            party.status = "disabled"
            session.commit()

        assert client.get("/api/v1/supply/projects").json() == []
        app.dependency_overrides[require_subject] = lambda: supplier_subject(
            "emp-a1", client_id="su-plugin"
        )
        assert (
            client.post(
                "/api/v1/su/quantities",
                json=_su_payload("XM-DS-A", "甲项目", "idem-ds-a-after-disable"),
            ).status_code
            == 403
        )
    finally:
        app.dependency_overrides[require_subject] = lambda: _make_subject()


def test_custom_role_account_linked_to_design_supplier_is_scoped_by_link(
    client: TestClient,
):
    """只配自定义角色、未配 design-supplier 预设角色的设计师账号，也按账号关联限制范围。"""
    from app.domains.brand_party.models import BrandPartyAccount
    from app.domains.identity.models import IdentityUser

    with client.session_factory() as session:
        session.add_all(
            [
                BrandParty(
                    id="design-x",
                    tenant_id=TENANT_ID,
                    name="丙设计院",
                    supplier_category="design",
                    status="active",
                ),
                IdentityUser(
                    id="designer-x",
                    email="designer-x@example.com",
                    display_name="丙设计师",
                    password_hash="x",
                    status="active",
                ),
                BrandPartyAccount(
                    id="bpa-x",
                    tenant_id=TENANT_ID,
                    brand_party_id="design-x",
                    identity_user_id="designer-x",
                    status="active",
                ),
            ]
        )
        session.commit()

    assigned = client.post(
        "/api/v1/supply/projects",
        json={"code": "XM-CR-A", "name": "丙项目", "design_supplier_id": "design-x"},
    ).json()
    client.post("/api/v1/supply/projects", json={"code": "XM-CR-B", "name": "其他项目"})

    def designer(roles: list[str], *, client_id: str = "supply-web") -> CurrentSubject:
        return CurrentSubject(
            identity_user_id="designer-x",
            tenant_id=TENANT_ID,
            membership_id="mem-designer-x",
            session_id="sess-designer-x",
            client_id=client_id,
            client_type="web" if client_id == "supply-web" else "desktop",
            subject_scope="tenant",
            roles=roles,
            permissions=[
                "project:read",
                "quantity:read",
                "quantity:sync:read",
                "quantity:ingest",
            ],
            permission_version=1,
            session_expires_at=datetime.now(UTC) + timedelta(days=1),
        )

    def listed_codes(roles: list[str]) -> list[str]:
        app.dependency_overrides[require_subject] = lambda: designer(roles)
        response = client.get("/api/v1/supply/projects")
        assert response.status_code == 200
        return sorted(item["code"] for item in response.json())

    def sync(roles: list[str], code: str, key: str) -> int:
        app.dependency_overrides[require_subject] = lambda: designer(roles, client_id="su-plugin")
        return client.post(
            "/api/v1/su/quantities", json=_su_payload(code, "项目", key)
        ).status_code

    try:
        assert listed_codes(["role-sjs"]) == [assigned["code"]]
        assert sync(["role-sjs"], "XM-CR-A", "idem-cr-a") == 200
        assert sync(["role-sjs"], "XM-CR-B", "idem-cr-b") == 403

        # 管理员角色仍不受限，即使账号挂在设计供应商下
        assert listed_codes(["role-sjs", "tenant-admin"]) == ["XM-CR-A", "XM-CR-B"]

        # 账号停用：不能因为取不到有效供应商就退回到不受限
        with client.session_factory() as session:
            session.get(BrandPartyAccount, "bpa-x").status = "disabled"
            session.commit()
        assert listed_codes(["role-sjs"]) == []
        assert sync(["role-sjs"], "XM-CR-B", "idem-cr-b-2") == 403

        # 供应商停用：同上
        with client.session_factory() as session:
            session.get(BrandPartyAccount, "bpa-x").status = "active"
            session.get(BrandParty, "design-x").status = "disabled"
            session.commit()
        assert listed_codes(["role-sjs"]) == []
    finally:
        app.dependency_overrides[require_subject] = lambda: _make_subject()


def test_project_exposes_all_active_platform_products_and_su_accepts_platform_product_id(
    client: TestClient,
):
    with client.session_factory() as session:
        session.add(
            MaterialProduct(
                id="product-disabled",
                tenant_id=TENANT_ID,
                category_id="category-floor",
                brand_id="brand-floor",
                code="MAT-DISABLED-001",
                name="已停用产品",
                status="disabled",
            )
        )
        session.commit()

    project = client.post(
        "/api/v1/supply/projects",
        json={"code": "XM-ALL-PROD", "name": "全量平台产品项目"},
    ).json()

    products = client.get(f"/api/v1/supply/projects/{project['id']}/products")
    assert products.status_code == 200
    product_ids = {item["product_id"] for item in products.json()}
    assert {"product-floor", "product-wall"} <= product_ids
    assert "product-disabled" not in product_ids

    app.dependency_overrides[require_subject] = lambda: CurrentSubject(
        identity_user_id="su-user",
        tenant_id=TENANT_ID,
        membership_id="su-mem",
        session_id="su-sess",
        client_id="su-plugin",
        client_type="desktop",
        subject_scope="tenant",
        roles=["tenant-admin"],
        permissions=["quantity:ingest", "quantity:read"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    try:
        payload = _su_payload("XM-ALL-PROD", "全量平台产品项目", "idem-platform-prod-1")
        payload["components"][0]["project_product_id"] = "product-floor"
        synced = client.post("/api/v1/su/quantities", json=payload)
        assert synced.status_code == 200
    finally:
        app.dependency_overrides[require_subject] = lambda: _make_subject()


def test_su_project_routes_and_duplicate_subcategory_disambiguation(client: TestClient):
    with client.session_factory() as session:
        p_floor = MaterialCategory(
            id="cat-p-tile-floor",
            tenant_id=TENANT_ID,
            code="CAT-P-TF",
            name="地面大类",
        )
        p_wall = MaterialCategory(
            id="cat-p-tile-wall",
            tenant_id=TENANT_ID,
            code="CAT-P-TW",
            name="墙面大类",
        )
        c_floor_tile = MaterialCategory(
            id="cat-tile-floor",
            tenant_id=TENANT_ID,
            code="CAT-TF",
            name="瓷砖",
            parent_id=p_floor.id,
        )
        c_wall_tile = MaterialCategory(
            id="cat-tile-wall",
            tenant_id=TENANT_ID,
            code="CAT-TW",
            name="瓷砖",
            parent_id=p_wall.id,
        )
        prod_floor_tile = MaterialProduct(
            approval_status="approved",
            id="prod-tile-floor",
            tenant_id=TENANT_ID,
            category_id=c_floor_tile.id,
            brand_id="brand-floor",
            code="MAT-TILE-F1",
            name="地砖产品",
            status="active",
        )
        prod_wall_tile = MaterialProduct(
            approval_status="approved",
            id="prod-tile-wall",
            tenant_id=TENANT_ID,
            category_id=c_wall_tile.id,
            brand_id="brand-wall",
            code="MAT-TILE-W1",
            name="墙砖产品",
            status="active",
        )
        session.add_all(
            [p_floor, p_wall, c_floor_tile, c_wall_tile, prod_floor_tile, prod_wall_tile]
        )
        session.commit()

    project = client.post(
        "/api/v1/supply/projects",
        json={"code": "XM-SU-CAT", "name": "同名二级目录测试"},
    ).json()

    # 非 su-plugin 客户端不可调用 /api/v1/su/projects*
    wrong_client = client.get("/api/v1/su/projects")
    assert wrong_client.status_code == 403
    assert wrong_client.json()["detail"]["code"] == "WRONG_CLIENT"

    su_subject = CurrentSubject(
        identity_user_id="su-reader",
        tenant_id=TENANT_ID,
        membership_id="su-reader-mem",
        session_id="su-reader-sess",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=["tenant-admin"],
        permissions=["project:read"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    app.dependency_overrides[require_subject] = lambda: su_subject
    try:
        listed = client.get("/api/v1/su/projects")
        assert listed.status_code == 200
        assert any(item["id"] == project["id"] for item in listed.json())

        detail = client.get(f"/api/v1/su/projects/{project['id']}")
        assert detail.status_code == 200
        assert detail.json()["code"] == "XM-SU-CAT"

        products = client.get(f"/api/v1/su/projects/{project['id']}/products")
        assert products.status_code == 200
        by_product = {item["product_id"]: item for item in products.json()}

        floor_item = by_product["prod-tile-floor"]
        wall_item = by_product["prod-tile-wall"]
        assert floor_item["category_name"] == "瓷砖"
        assert wall_item["category_name"] == "瓷砖"
        assert floor_item["category_id"] == "cat-tile-floor"
        assert wall_item["category_id"] == "cat-tile-wall"
        assert floor_item["category_parent_id"] == "cat-p-tile-floor"
        assert wall_item["category_parent_id"] == "cat-p-tile-wall"
        assert floor_item["category_parent_name"] == "地面大类"
        assert wall_item["category_parent_name"] == "墙面大类"
    finally:
        app.dependency_overrides[require_subject] = lambda: _make_subject()


def test_unlinked_custom_role_cannot_see_all_projects_or_ingest_quantities(client: TestClient):
    from app.domains.identity.models import Organization, TenantMembership

    with client.session_factory() as session:
        branch = Organization(
            id="org-custom-branch",
            tenant_id=TENANT_ID,
            kind="branch",
            name="自定义角色分公司",
            status="active",
        )
        session.add(branch)
        session.add_all(
            [
                TenantMembership(
                    id="mem-custom-unbound",
                    tenant_id=TENANT_ID,
                    identity_user_id="user-custom-unbound",
                    status="active",
                    headquarters=False,
                    organization_id=None,
                ),
                TenantMembership(
                    id="mem-custom-branch",
                    tenant_id=TENANT_ID,
                    identity_user_id="user-custom-branch",
                    status="active",
                    headquarters=False,
                    organization_id=branch.id,
                ),
                TenantMembership(
                    id="mem-custom-hq",
                    tenant_id=TENANT_ID,
                    identity_user_id="user-custom-hq",
                    status="active",
                    headquarters=True,
                    organization_id=None,
                ),
            ]
        )
        session.commit()

    client.post(
        "/api/v1/supply/projects",
        json={"code": "XM-CR-BRANCH", "name": "分公司项目", "organization_id": "org-custom-branch"},
    )
    client.post(
        "/api/v1/supply/projects",
        json={"code": "XM-CR-OTHER", "name": "未分配项目"},
    )

    def make_custom_subject(
        *, user_id: str, membership_id: str, client_id: str = "su-plugin"
    ) -> CurrentSubject:
        return CurrentSubject(
            identity_user_id=user_id,
            tenant_id=TENANT_ID,
            membership_id=membership_id,
            session_id=f"sess-{user_id}",
            client_id=client_id,
            client_type="plugin" if client_id == "su-plugin" else "web",
            subject_scope="tenant",
            roles=["custom-designer-role"],
            permissions=["project:read", "quantity:ingest", "quantity:read"],
            permission_version=1,
            session_expires_at=datetime.now(UTC) + timedelta(days=1),
        )

    try:
        # 既未关联设计供应商，也未归属总公司/组织 -> 看不到任何项目、推送返回 403
        app.dependency_overrides[require_subject] = lambda: make_custom_subject(
            user_id="user-custom-unbound", membership_id="mem-custom-unbound"
        )
        assert client.get("/api/v1/su/projects").json() == []
        assert client.get("/api/v1/supply/projects").json() == []
        blocked = client.post(
            "/api/v1/su/quantities",
            json=_su_payload("XM-CR-OTHER", "未分配项目", "idem-unbound-1"),
        )
        assert blocked.status_code == 403
        assert blocked.json()["detail"]["code"] == "PROJECT_SCOPE_DENIED"

        # 归属分公司的自定义角色 -> 仅可见分公司项目
        app.dependency_overrides[require_subject] = lambda: make_custom_subject(
            user_id="user-custom-branch", membership_id="mem-custom-branch"
        )
        branch_codes = [item["code"] for item in client.get("/api/v1/su/projects").json()]
        assert branch_codes == ["XM-CR-BRANCH"]

        # 归属总公司的自定义角色 -> 可见全部项目
        app.dependency_overrides[require_subject] = lambda: make_custom_subject(
            user_id="user-custom-hq", membership_id="mem-custom-hq"
        )
        hq_codes = {item["code"] for item in client.get("/api/v1/su/projects").json()}
        assert {"XM-CR-BRANCH", "XM-CR-OTHER"} <= hq_codes
    finally:
        app.dependency_overrides[require_subject] = lambda: _make_subject()
