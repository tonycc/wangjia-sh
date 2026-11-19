from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import IdentityUser, Role, Tenant, TenantModuleAccess
from app.main import app

TENANT_ID = "test-tenant"
OTHER_TENANT_ID = "other-tenant"
SUPPLIER_ID = "supplier-user"
ADMIN_ID = "ops-user"


def _subject(
    *,
    user_id: str,
    permissions: list[str],
    roles: list[str],
    tenant_id: str = TENANT_ID,
) -> CurrentSubject:
    return CurrentSubject(
        identity_user_id=user_id,
        tenant_id=tenant_id,
        membership_id="membership",
        session_id="session",
        client_id="supply-web",
        client_type="web",
        subject_scope="tenant",
        roles=roles,
        permissions=permissions,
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
    session_factory = sessionmaker(bind=engine)
    state = {
        "subject": _subject(user_id=SUPPLIER_ID, permissions=[], roles=["brand-party"]),
    }

    with session_factory() as session:
        session.add(
            Tenant(id=TENANT_ID, code=TENANT_ID, name="测试租户", status="active")
        )
        session.add(
            Tenant(id=OTHER_TENANT_ID, code=OTHER_TENANT_ID, name="其他租户", status="active")
        )
        session.add(
            TenantModuleAccess(
                id="support-mod-1",
                tenant_id=TENANT_ID,
                module_code="support",
                enabled=True,
            )
        )
        session.add(
            TenantModuleAccess(
                id="support-mod-2",
                tenant_id=OTHER_TENANT_ID,
                module_code="support",
                enabled=True,
            )
        )
        session.add(
            IdentityUser(
                id=SUPPLIER_ID,
                email="chen@example.com",
                password_hash="hashed",
                display_name="陈敏",
                status="active",
            )
        )
        session.add(
            IdentityUser(
                id=ADMIN_ID,
                email="zhou@example.com",
                password_hash="hashed",
                display_name="周宁",
                status="active",
            )
        )
        session.add(
            Role(
                id="role-supplier",
                tenant_id=None,
                code="brand-party",
                scope="tenant",
                name="供应商",
                is_system=True,
            )
        )
        session.add(
            Role(
                id="role-ops",
                tenant_id=None,
                code="project-ops",
                scope="tenant",
                name="项目运营",
                is_system=True,
            )
        )
        session.commit()

    def override_subject():
        return state["subject"]

    def override_db():
        session = session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = override_subject
    test_client = TestClient(app)
    test_client.state_box = state
    yield test_client
    app.dependency_overrides.clear()


def _as_supplier(client: TestClient) -> None:
    client.state_box["subject"] = _subject(
        user_id=SUPPLIER_ID,
        permissions=[],
        roles=["brand-party"],
    )


def _as_ops(client: TestClient, *, tenant_id: str = TENANT_ID) -> None:
    client.state_box["subject"] = _subject(
        user_id=ADMIN_ID,
        permissions=["support:reply"],
        roles=["project-ops"],
        tenant_id=tenant_id,
    )


def _create(client: TestClient, subject: str = "品牌资料保存后被清空") -> dict:
    response = client.post(
        "/api/v1/support/tickets",
        json={"subject": subject, "body": "联系人和电话刷新后都空了。"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_user_creates_ticket_and_only_sees_their_own(client: TestClient):
    created = _create(client)

    assert created["submitter_display_name"] == "陈敏"
    assert created["roles"] == [{"code": "brand-party", "name": "供应商"}]
    assert created["status"] == "pending"
    assert created["messages"][0]["author_kind"] == "user"
    assert created["messages"][0]["body"] == "联系人和电话刷新后都空了。"

    listed = client.get("/api/v1/support/tickets")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [created["id"]]

    _as_ops(client)
    hidden = client.get(f"/api/v1/support/tickets/{created['id']}")
    assert hidden.status_code == 404


def test_ops_without_permission_cannot_open_the_inbox(client: TestClient):
    response = client.get("/api/v1/admin/support/tickets")
    assert response.status_code == 403


def test_ops_filters_by_role_replies_and_user_follow_up_reopens(client: TestClient):
    supplier_ticket = _create(client, "品牌资料保存后被清空")
    _as_ops(client)
    ops_ticket = _create(client, "算量导出的价格列是空的")

    inbox = client.get("/api/v1/admin/support/tickets", params={"role_code": "brand-party"})
    assert inbox.status_code == 200
    assert [item["id"] for item in inbox.json()] == [supplier_ticket["id"]]

    reply = client.post(
        f"/api/v1/admin/support/tickets/{supplier_ticket['id']}/replies",
        json={"body": "请重新保存一次，我这边再看记录。"},
    )
    assert reply.status_code == 200, reply.text
    assert reply.json()["status"] == "replied"
    assert reply.json()["messages"][-1]["author_kind"] == "staff"
    assert reply.json()["messages"][-1]["author_display_name"] == "周宁"

    _as_supplier(client)
    follow_up = client.post(
        f"/api/v1/support/tickets/{supplier_ticket['id']}/messages",
        json={"body": "重新保存后还是空的。"},
    )
    assert follow_up.status_code == 200, follow_up.text
    assert follow_up.json()["status"] == "pending"

    _as_ops(client)
    closed = client.post(f"/api/v1/admin/support/tickets/{ops_ticket['id']}/close")
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    blocked = client.post(
        f"/api/v1/admin/support/tickets/{ops_ticket['id']}/replies",
        json={"body": "再补一句"},
    )
    assert blocked.status_code == 409

    _as_supplier(client)
    other = client.get(f"/api/v1/support/tickets/{ops_ticket['id']}")
    assert other.status_code == 404


def test_closed_ticket_rejects_another_user_message(client: TestClient):
    created = _create(client)
    _as_ops(client)
    assert client.post(f"/api/v1/admin/support/tickets/{created['id']}/close").status_code == 200

    _as_supplier(client)
    follow_up = client.post(
        f"/api/v1/support/tickets/{created['id']}/messages",
        json={"body": "我想再问一下。"},
    )
    assert follow_up.status_code == 409
    assert follow_up.json()["detail"]["message"] == "工单已关闭，不能再回复。"


def test_other_tenant_cannot_see_the_ticket(client: TestClient):
    created = _create(client)
    _as_ops(client, tenant_id=OTHER_TENANT_ID)
    listed = client.get("/api/v1/admin/support/tickets")
    assert listed.status_code == 200
    assert listed.json() == []
    detail = client.get(f"/api/v1/admin/support/tickets/{created['id']}")
    assert detail.status_code == 404
