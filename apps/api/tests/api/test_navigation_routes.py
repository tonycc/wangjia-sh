"""本企业左侧导航名称。"""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import Tenant
from app.domains.identity.navigation import normalize_navigation_labels
from app.domains.identity.seed import seed_identity
from app.main import app

TENANT_ID = "nav-tenant"


def _subject(**overrides) -> CurrentSubject:
    values = {
        "identity_user_id": "nav-admin",
        "tenant_id": TENANT_ID,
        "membership_id": "nav-membership",
        "session_id": "nav-session",
        "client_id": "supply-web",
        "client_type": "web",
        "subject_scope": "tenant",
        "roles": ["tenant-admin"],
        "permissions": ["tenant:navigation:manage"],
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
        db.add(Tenant(id=TENANT_ID, code="nav-tenant", name="望家装饰", status="active"))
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
    yield test_client
    app.dependency_overrides.clear()


def _entry(payload: dict, key: str) -> dict:
    return next(entry for entry in payload["entries"] if entry["key"] == key)


def test_navigation_starts_with_default_names(client: TestClient):
    response = client.get(f"/api/v1/identity/tenants/{TENANT_ID}/navigation")

    assert response.status_code == 200
    products = _entry(response.json(), "item:/supply/materials/products")
    assert products["default_label"] == "产品管理"
    assert products["label"] == "产品管理"
    assert products["parent_key"] == "group:material"

    review_group = _entry(response.json(), "group:review")
    assert review_group["default_label"] == "审核中心"
    review_item = _entry(response.json(), "item:/supply/materials/reviews")
    assert review_item["default_label"] == "产品审核"
    assert review_item["parent_key"] == "group:review"


def test_navigation_rename_is_saved_for_the_tenant(client: TestClient):
    saved = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {"item:/supply/materials/products": "商品", "group:material": "物料中心"}},
    )
    assert saved.status_code == 200
    products = _entry(saved.json(), "item:/supply/materials/products")
    material = _entry(saved.json(), "group:material")
    assert products["label"] == "商品"
    assert material["label"] == "物料中心"

    loaded = client.get(f"/api/v1/identity/tenants/{TENANT_ID}/navigation")
    assert loaded.json()["entries"] == saved.json()["entries"]


def test_navigation_blank_label_restores_the_default(client: TestClient):
    client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {"item:/supply/materials/products": "商品"}},
    )
    restored = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {"item:/supply/materials/products": "  "}},
    )
    products = _entry(restored.json(), "item:/supply/materials/products")
    assert products["label"] == "产品管理"


def test_navigation_rejects_unknown_keys_and_long_names(client: TestClient):
    unknown = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {"item:missing": "商品"}},
    )
    assert unknown.status_code == 400
    assert unknown.json()["detail"]["code"] == "UNKNOWN_NAVIGATION_KEY"

    long_name = "这是一个明显超过十六个字的菜单显示名称"
    too_long = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {"item:/supply/materials/products": long_name}},
    )
    assert too_long.status_code == 400
    assert too_long.json()["detail"]["code"] == "INVALID_NAVIGATION_LABEL"


def test_navigation_write_requires_the_menu_permission(client: TestClient):
    client.current["value"] = _subject(permissions=["project:read"])
    response = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {}},
    )
    assert response.status_code == 403


def test_navigation_is_hidden_from_another_tenant(client: TestClient):
    response = client.get("/api/v1/identity/tenants/other-tenant/navigation")
    assert response.status_code == 404


def test_normalize_drops_labels_that_match_the_default():
    labels = {"group:material": "物料中心", "item:/supply/admin": "首页"}
    assert normalize_navigation_labels(labels) == {"item:/supply/admin": "首页"}
