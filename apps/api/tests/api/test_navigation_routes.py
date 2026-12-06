"""本企业左侧导航管理（显示名称与一级菜单顺序）。"""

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
from app.domains.identity.navigation import (
    normalize_navigation_group_order,
    normalize_navigation_labels,
)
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

    nav_item = _entry(response.json(), "item:/supply/settings/navigation")
    assert nav_item["default_label"] == "菜单管理"
    assert nav_item["label"] == "菜单管理"

    payload = response.json()
    group_keys_from_entries = [e["key"] for e in payload["entries"] if e["kind"] == "group"]
    assert payload["group_order"] == group_keys_from_entries
    assert payload["group_order"] == [
        "group:overview",
        "group:business",
        "group:project",
        "group:supplier",
        "group:material",
        "group:review",
        "group:support",
        "group:system",
    ]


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

    put_response = client.put(
        "/api/v1/identity/tenants/other-tenant/navigation",
        json={"labels": {}, "group_order": ["group:material", "group:overview"]},
    )
    assert put_response.status_code == 404


def test_navigation_group_order_is_saved_and_preserved_and_restored(client: TestClient):
    initial = client.get(f"/api/v1/identity/tenants/{TENANT_ID}/navigation").json()
    default_order = initial["group_order"]
    custom_order = ["group:material", "group:project", "group:overview"]

    saved = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {}, "group_order": custom_order},
    )
    assert saved.status_code == 200
    saved_payload = saved.json()
    assert saved_payload["group_order"][:3] == custom_order
    assert len(saved_payload["group_order"]) == len(default_order)

    # entries 中一级菜单与下属二级菜单整体随 group_order 重排
    entry_groups = [e["key"] for e in saved_payload["entries"] if e["kind"] == "group"]
    assert entry_groups == saved_payload["group_order"]
    assert saved_payload["entries"][0]["key"] == "group:material"
    assert saved_payload["entries"][1]["parent_key"] == "group:material"

    loaded = client.get(f"/api/v1/identity/tenants/{TENANT_ID}/navigation")
    assert loaded.json() == saved_payload

    # 仅传 labels（省略 group_order）时保留既有排序
    renamed = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {"group:material": "商品库"}},
    )
    assert renamed.status_code == 200
    assert renamed.json()["group_order"] == saved_payload["group_order"]
    assert _entry(renamed.json(), "group:material")["label"] == "商品库"

    # 传 group_order=[] 恢复默认一级菜单顺序
    restored = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {}, "group_order": []},
    )
    assert restored.status_code == 200
    assert restored.json()["group_order"] == default_order


def test_navigation_rejects_invalid_group_order(client: TestClient):
    unknown_group = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {}, "group_order": ["group:missing"]},
    )
    assert unknown_group.status_code == 400
    assert unknown_group.json()["detail"]["code"] == "UNKNOWN_NAVIGATION_GROUP"

    item_key_as_group = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {}, "group_order": ["item:/supply/admin"]},
    )
    assert item_key_as_group.status_code == 400
    assert item_key_as_group.json()["detail"]["code"] == "UNKNOWN_NAVIGATION_GROUP"

    duplicate_group = client.put(
        f"/api/v1/identity/tenants/{TENANT_ID}/navigation",
        json={"labels": {}, "group_order": ["group:overview", "group:overview"]},
    )
    assert duplicate_group.status_code == 400
    assert duplicate_group.json()["detail"]["code"] == "INVALID_NAVIGATION_GROUP_ORDER"


def test_normalize_drops_labels_that_match_the_default():
    labels = {"group:material": "物料中心", "item:/supply/admin": "首页"}
    assert normalize_navigation_labels(labels) == {"item:/supply/admin": "首页"}


def test_normalize_group_order_drops_default_and_appends_missing():
    default_order = [
        "group:overview",
        "group:business",
        "group:project",
        "group:supplier",
        "group:material",
        "group:review",
        "group:support",
        "group:system",
    ]
    assert normalize_navigation_group_order(default_order) == []
    assert normalize_navigation_group_order([]) == []
    assert normalize_navigation_group_order(None) == []

    partial = normalize_navigation_group_order(["group:system", "group:overview"])
    assert partial[:2] == ["group:system", "group:overview"]
    assert partial[2:] == [
        "group:business",
        "group:project",
        "group:supplier",
        "group:material",
        "group:review",
        "group:support",
    ]
