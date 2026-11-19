"""组织架构、项目运营所属公司，以及项目和算量的公司范围。"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import Role
from app.domains.identity.seed import seed_identity
from app.domains.projects.models import Project
from app.domains.quantity.models import QuantitySheet
from app.main import app

TENANT_ID = "org-tenant"


def _subject(**overrides) -> CurrentSubject:
    values = {
        "identity_user_id": "org-admin",
        "tenant_id": TENANT_ID,
        "membership_id": "org-admin-membership",
        "session_id": "org-session",
        "client_id": "supply-web",
        "client_type": "web",
        "subject_scope": "tenant",
        "roles": ["tenant-admin"],
        "permissions": ["tenant:member:manage", "tenant:invite", "project:read", "project:write"],
        "permission_version": 1,
        "session_expires_at": datetime.now(UTC) + timedelta(days=1),
    }
    values.update(overrides)
    return CurrentSubject(**values)


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    session_factory = sessionmaker(bind=engine)
    _AuditedBase.metadata.create_all(engine)
    with session_factory() as db:
        seed_identity(db, environment="test")
        from app.domains.identity.models import Tenant, TenantModuleAccess
        from app.domains.identity.modules import DEFAULT_TENANT_MODULES

        db.add(Tenant(id=TENANT_ID, code="org-tenant", name="望家装饰", status="active"))
        for mod in DEFAULT_TENANT_MODULES:
            db.add(
                TenantModuleAccess(
                    id=str(uuid4()),
                    tenant_id=TENANT_ID,
                    module_code=mod,
                    enabled=True,
                )
            )
        db.commit()
    current = {"value": _subject()}

    def override_session():
        with session_factory() as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[require_subject] = lambda: current["value"]
    test_client = TestClient(app)
    test_client.current = current
    test_client.session_factory = session_factory
    yield test_client
    app.dependency_overrides.clear()


def _system_role_id(client: TestClient, code: str) -> str:
    with client.session_factory() as db:
        role_id = db.scalar(select(Role.id).where(Role.code == code, Role.tenant_id.is_(None)))
    assert role_id is not None
    return role_id


def test_only_tenant_admins_default_to_headquarters(client: TestClient):
    admin_role_id = _system_role_id(client, "tenant-admin")
    supplier_role_id = _system_role_id(client, "brand-party")
    created = client.post(
        f"/api/v1/identity/tenants/{TENANT_ID}/users",
        json={
            "email": "root.admin@example.com",
            "password": "password1",
            "display_name": "总公司管理员",
            "role_ids": [admin_role_id],
        },
    )
    assert created.status_code == 201
    assert created.json()["organization_id"] is None
    assert created.json()["organization_name"] == "望家装饰"

    supplier = client.post(
        f"/api/v1/identity/tenants/{TENANT_ID}/users",
        json={
            "email": "supplier@example.com",
            "password": "password1",
            "display_name": "供应商用户",
            "role_ids": [supplier_role_id],
        },
    )
    assert supplier.status_code == 201
    assert supplier.json()["organization_name"] is None

    tree = client.get(f"/api/v1/identity/tenants/{TENANT_ID}/organizations")
    headquarters = next(node for node in tree.json()["nodes"] if node["kind"] == "headquarters")
    assert headquarters["direct_member_count"] == 1


def test_profile_organization_and_company_scope(client: TestClient):
    profile = client.patch(
        f"/api/v1/identity/tenants/{TENANT_ID}/profile",
        json={
            "name": "望家装饰",
            "contact_name": "林可",
            "phone": "13800001111",
            "address": "上海市黄浦区人民广场 100 号",
            "description": "总公司",
        },
    )
    assert profile.status_code == 200
    assert profile.json()["code"] == "org-tenant"
    assert profile.json()["name"] == "望家装饰"

    bad_phone = client.patch(
        f"/api/v1/identity/tenants/{TENANT_ID}/profile",
        json={"name": "望家装饰", "phone": "123"},
    )
    assert bad_phone.status_code == 422

    branch = client.post(
        f"/api/v1/identity/tenants/{TENANT_ID}/organizations",
        json={"kind": "branch", "name": "上海分公司"},
    )
    assert branch.status_code == 201
    branch_id = branch.json()["id"]

    nested_branch = client.post(
        f"/api/v1/identity/tenants/{TENANT_ID}/organizations",
        json={"kind": "branch", "name": "下级分公司", "parent_id": branch_id},
    )
    assert nested_branch.status_code == 400

    missing_parent = client.post(
        f"/api/v1/identity/tenants/{TENANT_ID}/organizations",
        json={"kind": "project", "name": "没有上级的项目公司"},
    )
    assert missing_parent.status_code == 400

    project_company = client.post(
        f"/api/v1/identity/tenants/{TENANT_ID}/organizations",
        json={"kind": "project", "name": "静安项目公司", "parent_id": branch_id},
    )
    assert project_company.status_code == 201
    project_company_id = project_company.json()["id"]

    deeper = client.post(
        f"/api/v1/identity/tenants/{TENANT_ID}/organizations",
        json={"kind": "project", "name": "静安下级公司", "parent_id": project_company_id},
    )
    assert deeper.status_code == 201
    assert deeper.json()["parent_id"] == project_company_id

    hangzhou = client.post(
        f"/api/v1/identity/tenants/{TENANT_ID}/organizations",
        json={"kind": "branch", "name": "杭州分公司"},
    )
    hangzhou_id = hangzhou.json()["id"]

    tree = client.get(f"/api/v1/identity/tenants/{TENANT_ID}/organizations")
    assert tree.status_code == 200
    names = {node["name"] for node in tree.json()["nodes"]}
    assert names == {"望家装饰", "上海分公司", "静安项目公司", "静安下级公司", "杭州分公司"}
    assert tree.json()["can_select_headquarters"] is True

    with client.session_factory() as db:
        role_id = db.scalar(
            select(Role.id).where(Role.code == "project-ops", Role.tenant_id.is_(None))
        )
    assert role_id is not None

    missing_company = client.post(
        f"/api/v1/identity/tenants/{TENANT_ID}/users",
        json={
            "email": "missing@example.com",
            "password": "password1",
            "display_name": "未选公司",
            "role_ids": [role_id],
        },
    )
    assert missing_company.status_code == 400
    assert "所属公司" in missing_company.json()["detail"]["message"]

    created_user = client.post(
        f"/api/v1/identity/tenants/{TENANT_ID}/users",
        json={
            "email": "zhou.min@example.com",
            "password": "password1",
            "display_name": "周敏",
            "role_ids": [role_id],
            "organization_id": branch_id,
        },
    )
    assert created_user.status_code == 201
    member = created_user.json()
    assert member["organization_id"] == branch_id
    assert member["organization_name"] == "上海分公司"
    assert member["headquarters"] is False

    client.current["value"] = _subject(
        identity_user_id=member["identity_user_id"],
        membership_id=member["membership_id"],
        roles=["project-ops"],
        permissions=["project:read", "project:write", "quantity:read"],
    )

    denied = client.post(
        "/api/v1/supply/projects",
        json={"name": "总公司项目", "headquarters": True},
    )
    assert denied.status_code == 422

    own = client.post(
        "/api/v1/supply/projects",
        json={"name": "上海门店", "code": "XM-SH", "organization_id": branch_id},
    )
    assert own.status_code == 201
    assert own.json()["organization_name"] == "上海分公司"

    child = client.post(
        "/api/v1/supply/projects",
        json={"name": "静安别墅", "code": "XM-JA", "organization_id": project_company_id},
    )
    assert child.status_code == 201

    outside = client.post(
        "/api/v1/supply/projects",
        json={"name": "杭州门店", "code": "XM-HZ", "organization_id": hangzhou_id},
    )
    assert outside.status_code == 422

    with client.session_factory() as db:
        db.add(
            Project(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                code="XM-HZ",
                name="杭州门店",
                organization_id=hangzhou_id,
            )
        )
        db.add(
            Project(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                code="XM-HQ",
                name="总部展厅",
                headquarters=True,
            )
        )
        db.add(
            QuantitySheet(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                project_code="XM-SH",
                name="上海算量",
            )
        )
        db.add(
            QuantitySheet(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                project_code="XM-HZ",
                name="杭州算量",
            )
        )
        db.commit()

    listed = client.get("/api/v1/supply/projects")
    assert listed.status_code == 200
    assert {item["code"] for item in listed.json()} == {"XM-SH", "XM-JA"}

    with client.session_factory() as db:
        hangzhou_project = db.scalar(select(Project).where(Project.code == "XM-HZ"))
    hidden = client.get(f"/api/v1/supply/projects/{hangzhou_project.id}")
    assert hidden.status_code == 404

    sheets = client.get("/api/v1/supply/quantities")
    assert sheets.status_code == 200
    assert [item["project_code"] for item in sheets.json()["items"]] == ["XM-SH"]

    scoped_tree = client.get(f"/api/v1/identity/tenants/{TENANT_ID}/organizations")
    assert {node["name"] for node in scoped_tree.json()["nodes"]} == {
        "上海分公司",
        "静安项目公司",
        "静安下级公司",
    }
    assert scoped_tree.json()["can_select_headquarters"] is False

    client.current["value"] = _subject()
    disabled = client.patch(
        f"/api/v1/identity/tenants/{TENANT_ID}/organizations/{hangzhou_id}",
        json={"status": "disabled"},
    )
    assert disabled.status_code == 200
    assert disabled.json()["status"] == "disabled"
