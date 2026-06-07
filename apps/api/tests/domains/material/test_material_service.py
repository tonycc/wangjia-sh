"""
Comprehensive tests for MaterialService covering search, CRUD operations,
price-list lifecycle, and error handling.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.identity.models import (
    AppClient,
    IdentityUser,
    Tenant,
)
from app.domains.material.errors import (
    BrandNotFoundError,
    CategoryNotFoundError,
    CodeExistsError,
    MaterialInUseError,
    PriceListNotDraftError,
    PriceListNotFoundError,
    ProductNotFoundError,
    SkuNotFoundError,
)
from app.domains.material.models import (
    MaterialCategory,
)
from app.domains.material.schemas import (
    BrandCreate,
    BrandUpdate,
    CategoryCreate,
    CategoryUpdate,
    PriceListCreate,
    PriceListItemCreate,
    PriceListUpdate,
    ProductCreate,
    ProductUpdate,
    SkuCreate,
    SkuUpdate,
)
from app.domains.material.service import MaterialService

TENANT_ID = "test-tenant"


# ---------------------------------------------------------------------------
# Mock CurrentSubject
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class MockSubject:
    identity_user_id: str
    client_id: str = "supply-web"
    client_type: str = "web"
    tenant_id: str = TENANT_ID
    membership_id: str = "mock-membership-id"


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def db_session() -> Session:
    """SQLite in-memory database with all identity + material tables created."""
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as session:
        _seed_test_data(session)
        yield session


def _seed_test_data(session: Session) -> None:
    """Create a test tenant and identity records needed for audit."""
    # Ensure a tenant exists
    existing = session.get(Tenant, TENANT_ID)
    if existing is None:
        tenant = Tenant(
            id=TENANT_ID,
            code="test-tenant",
            name="Test Tenant",
            status="active",
        )
        session.add(tenant)

    # Ensure an app client exists
    existing_client = session.get(IdentityUser, "mock-user-id")
    if existing_client is None:
        # Create the supply-web client if not already seeded
        from sqlalchemy import select

        client = session.scalar(
            select(AppClient).where(AppClient.client_id == "supply-web")
        )
        if client is None:
            session.add(
                AppClient(
                    id=str(uuid4()),
                    client_id="supply-web",
                    client_type="web",
                    display_name="Supply Web",
                    description="Supply chain web app",
                    enabled=True,
                )
            )
        session.flush()

    session.commit()


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def _make_subject(tenant_id: str = TENANT_ID) -> MockSubject:
    return MockSubject(identity_user_id="mock-user-id", tenant_id=tenant_id)


def _cat(service: MaterialService, code: str, name: str = "", **kwargs) -> MaterialCategory:
    data = CategoryCreate(code=code, name=name or code, **kwargs)
    return service.create_category(TENANT_ID, data, _make_subject())


def _create_cat(
    service: MaterialService, code: str, name: str = ""
) -> str:
    """Create a category and return its ID."""
    data = CategoryCreate(code=code, name=name or code)
    result = service.create_category(TENANT_ID, data, _make_subject())
    return result.id


def _create_brand(
    service: MaterialService, code: str, name: str = ""
) -> str:
    """Create a brand and return its ID."""
    data = BrandCreate(code=code, name=name or code)
    result = service.create_brand(TENANT_ID, data, _make_subject())
    return result.id


def _create_product(
    service: MaterialService, code: str, name: str = ""
) -> str:
    """Create a product (with auto-created category+brand) and return its ID."""
    cat_id = _create_cat(service, f"cat-{code}", f"Category {code}")
    brand_id = _create_brand(service, f"br-{code}", f"Brand {code}")
    data = ProductCreate(
        code=code, name=name or code, category_id=cat_id, brand_id=brand_id
    )
    result = service.create_product(TENANT_ID, data, _make_subject())
    return result.id


def _create_sku(
    service: MaterialService, code: str, name: str = "", product_id: str | None = None
) -> str:
    """Create a SKU and return its ID."""
    if product_id is None:
        product_id = _create_product(service, f"prod-{code}", f"Product {code}")
    data = SkuCreate(code=code, name=name or code, product_id=product_id, unit="piece")
    result = service.create_sku(TENANT_ID, data, _make_subject())
    return result.id


# ===================================================================
# Category CRUD
# ===================================================================
class TestCategoryCRUD:
    def test_list_categories_empty(self, service: MaterialService):
        result = service.list_categories(TENANT_ID)
        assert isinstance(result, list)

    def test_create_category(self, service: MaterialService):
        data = CategoryCreate(code="CAT-A", name="Category A", sort_order=5)
        result = service.create_category(TENANT_ID, data, _make_subject())
        assert result.code == "CAT-A"
        assert result.name == "Category A"
        assert result.sort_order == 5
        assert result.id is not None

    def test_create_category_duplicate_code(self, service: MaterialService):
        data = CategoryCreate(code="DUP-CAT", name="First")
        service.create_category(TENANT_ID, data, _make_subject())
        with pytest.raises(CodeExistsError):
            service.create_category(TENANT_ID, data, _make_subject())

    def test_create_category_with_parent(self, service: MaterialService):
        parent_data = CategoryCreate(code="PARENT", name="Parent")
        parent = service.create_category(TENANT_ID, parent_data, _make_subject())
        child_data = CategoryCreate(code="CHILD", name="Child", parent_id=parent.id)
        child = service.create_category(TENANT_ID, child_data, _make_subject())
        assert child.parent_id == parent.id

    def test_create_category_invalid_parent(self, service: MaterialService):
        data = CategoryCreate(
            code="ORPHAN", name="Orphan", parent_id="nonexistent-id"
        )
        with pytest.raises(CategoryNotFoundError):
            service.create_category(TENANT_ID, data, _make_subject())

    def test_update_category(self, service: MaterialService):
        cat_id = _create_cat(service, "UPD-CAT", "Original")
        data = CategoryUpdate(name="Updated", sort_order=10)
        result = service.update_category(TENANT_ID, cat_id, data, _make_subject())
        assert result.name == "Updated"
        assert result.sort_order == 10
        assert result.code == "UPD-CAT"  # unchanged

    def test_update_category_empty_changes(self, service: MaterialService):
        cat_id = _create_cat(service, "NOCHG", "No Change")
        data = CategoryUpdate()
        result = service.update_category(TENANT_ID, cat_id, data, _make_subject())
        assert result.name == "No Change"

    def test_delete_category(self, service: MaterialService, db_session: Session):
        cat_id = _create_cat(service, "DEL-CAT", "Delete Me")
        service.delete_category(TENANT_ID, cat_id, _make_subject())
        db_session.flush()
        with pytest.raises(CategoryNotFoundError):
            service._get_category_or_raise(cat_id, TENANT_ID)

    def test_delete_category_with_children_fails(self, service: MaterialService):
        parent_data = CategoryCreate(code="PAR-DEL", name="Parent Delete")
        parent = service.create_category(TENANT_ID, parent_data, _make_subject())
        child_data = CategoryCreate(
            code="CHILD-DEL", name="Child Delete", parent_id=parent.id
        )
        service.create_category(TENANT_ID, child_data, _make_subject())
        with pytest.raises(MaterialInUseError):
            service.delete_category(TENANT_ID, parent.id, _make_subject())

    def test_get_category_tree(self, service: MaterialService):
        # Create: root -> child -> grandchild
        root = CategoryCreate(code="ROOT", name="Root")
        root_resp = service.create_category(TENANT_ID, root, _make_subject())
        child = CategoryCreate(
            code="CHILD-T", name="Child", parent_id=root_resp.id
        )
        child_resp = service.create_category(TENANT_ID, child, _make_subject())
        gc = CategoryCreate(
            code="GC", name="Grandchild", parent_id=child_resp.id
        )
        service.create_category(TENANT_ID, gc, _make_subject())

        tree = service.get_category_tree(TENANT_ID)
        assert len(tree.categories) >= 1
        root_item = tree.categories[0]
        assert root_item.code == "ROOT"
        assert len(root_item.children) >= 1
        child_item = root_item.children[0]
        assert child_item.code == "CHILD-T"
        assert len(child_item.children) >= 1
        assert child_item.children[0].code == "GC"


# ===================================================================
# Brand CRUD
# ===================================================================
class TestBrandCRUD:
    def test_list_brands_empty(self, service: MaterialService):
        assert service.list_brands(TENANT_ID) == []

    def test_create_brand(self, service: MaterialService):
        data = BrandCreate(code="B-A", name="Brand A", country="CN")
        result = service.create_brand(TENANT_ID, data, _make_subject())
        assert result.code == "B-A"
        assert result.name == "Brand A"
        assert result.country == "CN"
        assert result.status == "active"

    def test_create_brand_duplicate_code(self, service: MaterialService):
        data = BrandCreate(code="DUP-BR", name="First")
        service.create_brand(TENANT_ID, data, _make_subject())
        with pytest.raises(CodeExistsError):
            service.create_brand(TENANT_ID, data, _make_subject())

    def test_update_brand(self, service: MaterialService):
        brand_id = _create_brand(service, "UPD-BR", "Original")
        data = BrandUpdate(name="Updated Brand", country="US")
        result = service.update_brand(TENANT_ID, brand_id, data, _make_subject())
        assert result.name == "Updated Brand"
        assert result.country == "US"

    def test_delete_brand(self, service: MaterialService, db_session: Session):
        brand_id = _create_brand(service, "DEL-BR", "Delete Brand")
        service.delete_brand(TENANT_ID, brand_id, _make_subject())
        db_session.flush()
        with pytest.raises(BrandNotFoundError):
            service._get_brand_or_raise(brand_id, TENANT_ID)

    def test_delete_brand_with_products_fails(self, service: MaterialService):
        brand_id = _create_brand(service, "INUSE-BR", "In Use")
        cat_id = _create_cat(service, "CAT-BR", "Category")
        data = ProductCreate(
            code="PROD-BR", name="Product", category_id=cat_id, brand_id=brand_id
        )
        service.create_product(TENANT_ID, data, _make_subject())
        with pytest.raises(MaterialInUseError):
            service.delete_brand(TENANT_ID, brand_id, _make_subject())

    def test_brand_not_found(self, service: MaterialService):
        with pytest.raises(BrandNotFoundError):
            service._get_brand_or_raise("nonexistent", TENANT_ID)
        with pytest.raises(BrandNotFoundError):
            service.update_brand(
                TENANT_ID, "nonexistent", BrandUpdate(name="X"), _make_subject()
            )


# ===================================================================
# Product CRUD
# ===================================================================
class TestProductCRUD:
    def test_list_products(self, service: MaterialService):
        _create_product(service, "P1", "Product 1")
        _create_product(service, "P2", "Product 2")
        result = service.list_products(TENANT_ID)
        assert len(result) == 2

    def test_list_products_filter_category(self, service: MaterialService):
        cat_id = _create_cat(service, "FILTER-CAT", "Filter")
        brand_id = _create_brand(service, "FILTER-BR", "Filter")
        data = ProductCreate(
            code="P-CAT", name="P Cat", category_id=cat_id, brand_id=brand_id
        )
        service.create_product(TENANT_ID, data, _make_subject())
        result = service.list_products(TENANT_ID, category_id=cat_id)
        assert len(result) == 1
        assert result[0].code == "P-CAT"

    def test_list_products_filter_brand(self, service: MaterialService):
        cat_id = _create_cat(service, "CAT-BF", "")
        brand_id = _create_brand(service, "BF-BR", "Filter")
        data = ProductCreate(
            code="P-BR", name="P Brand", category_id=cat_id, brand_id=brand_id
        )
        service.create_product(TENANT_ID, data, _make_subject())
        result = service.list_products(TENANT_ID, brand_id=brand_id)
        assert len(result) == 1

    def test_list_products_filter_status(self, service: MaterialService):
        _create_product(service, "P-ACTIVE", "Active")
        products = service.list_products(TENANT_ID, status="active")
        assert all(p.status == "active" for p in products)

    def test_create_product(self, service: MaterialService):
        cat_id = _create_cat(service, "PROD-CAT", "Product Cat")
        brand_id = _create_brand(service, "PROD-BR", "Product Brand")
        data = ProductCreate(
            code="PROD-1", name="Product 1", category_id=cat_id, brand_id=brand_id
        )
        result = service.create_product(TENANT_ID, data, _make_subject())
        assert result.code == "PROD-1"
        assert result.category_id == cat_id
        assert result.brand_id == brand_id
        assert result.status == "active"

    def test_create_product_duplicate_code(self, service: MaterialService):
        cat_id = _create_cat(service, "CAT-DUP-P", "")
        brand_id = _create_brand(service, "BR-DUP-P", "")
        data = ProductCreate(
            code="DUP-PROD", name="P1", category_id=cat_id, brand_id=brand_id
        )
        service.create_product(TENANT_ID, data, _make_subject())
        with pytest.raises(CodeExistsError):
            service.create_product(TENANT_ID, data, _make_subject())

    def test_create_product_cross_tenant_category_fails(self, service: MaterialService):
        """Product creation fails when category belongs to a different tenant."""
        brand_id = _create_brand(service, "BR-XT", "")
        data = ProductCreate(
            code="XT-P1", name="Cross", category_id="nonexistent", brand_id=brand_id
        )
        with pytest.raises(CategoryNotFoundError):
            service.create_product(TENANT_ID, data, _make_subject())

    def test_create_product_cross_tenant_brand_fails(self, service: MaterialService):
        """Product creation fails when brand belongs to a different tenant."""
        cat_id = _create_cat(service, "CAT-XT2", "")
        data = ProductCreate(
            code="XT-P2", name="Cross", category_id=cat_id, brand_id="nonexistent"
        )
        with pytest.raises(BrandNotFoundError):
            service.create_product(TENANT_ID, data, _make_subject())

    def test_update_product(self, service: MaterialService):
        prod_id = _create_product(service, "UPD-PROD", "Original")
        data = ProductUpdate(name="Updated Product")
        result = service.update_product(TENANT_ID, prod_id, data, _make_subject())
        assert result.name == "Updated Product"

    def test_delete_product_no_skus(self, service: MaterialService, db_session: Session):
        prod_id = _create_product(service, "DEL-PROD", "Delete Me")
        service.delete_product(TENANT_ID, prod_id, _make_subject())
        db_session.flush()
        with pytest.raises(ProductNotFoundError):
            service._get_product_or_raise(prod_id, TENANT_ID)

    def test_delete_product_with_active_skus_fails(self, service: MaterialService):
        prod_id = _create_product(service, "INUSE-PROD", "In Use")
        _create_sku(service, "ACTIVE-SKU", "Active SKU", product_id=prod_id)
        with pytest.raises(MaterialInUseError):
            service.delete_product(TENANT_ID, prod_id, _make_subject())

    def test_product_not_found(self, service: MaterialService):
        with pytest.raises(ProductNotFoundError):
            service._get_product_or_raise("nonexistent", TENANT_ID)


# ===================================================================
# SKU CRUD
# ===================================================================
class TestSkuCRUD:
    def test_list_skus(self, service: MaterialService):
        _create_sku(service, "SKU-L1", "SKU 1")
        _create_sku(service, "SKU-L2", "SKU 2")
        result = service.list_skus(TENANT_ID)
        assert len(result) == 2

    def test_list_skus_filter_product(self, service: MaterialService):
        prod_id = _create_product(service, "PROD-SKU-F", "Filter")
        _create_sku(service, "SKU-F1", "SKU F", product_id=prod_id)
        result = service.list_skus(TENANT_ID, product_id=prod_id)
        assert len(result) == 1

    def test_list_skus_filter_status(self, service: MaterialService):
        _create_sku(service, "SKU-FS", "Filter Status")
        result = service.list_skus(TENANT_ID, status="active")
        assert all(s.status == "active" for s in result)

    def test_create_sku(self, service: MaterialService):
        prod_id = _create_product(service, "PROD-SKU1", "Product")
        data = SkuCreate(
            code="NEW-SKU", name="New SKU", product_id=prod_id, unit="m", spec="10x10"
        )
        result = service.create_sku(TENANT_ID, data, _make_subject())
        assert result.code == "NEW-SKU"
        assert result.product_id == prod_id
        assert result.unit == "m"
        assert result.spec == "10x10"
        assert result.status == "active"

    def test_create_sku_default_unit(self, service: MaterialService):
        prod_id = _create_product(service, "PROD-SKU2", "Product")
        data = SkuCreate(code="DEFAULT-UNIT", name="No Unit", product_id=prod_id)
        result = service.create_sku(TENANT_ID, data, _make_subject())
        assert result.unit == "piece"

    def test_create_sku_invalid_product(self, service: MaterialService):
        data = SkuCreate(
            code="BAD-SKU", name="Bad SKU", product_id="nonexistent", unit="piece"
        )
        with pytest.raises(ProductNotFoundError):
            service.create_sku(TENANT_ID, data, _make_subject())

    def test_create_sku_duplicate_code(self, service: MaterialService):
        prod_id = _create_product(service, "PROD-SKU-DUP", "")
        data = SkuCreate(code="DUP-SKU", name="First", product_id=prod_id, unit="piece")
        service.create_sku(TENANT_ID, data, _make_subject())
        with pytest.raises(CodeExistsError):
            service.create_sku(TENANT_ID, data, _make_subject())

    def test_update_sku(self, service: MaterialService):
        sku_id = _create_sku(service, "UPD-SKU", "Original")
        data = SkuUpdate(name="Updated SKU", spec="Updated Spec")
        result = service.update_sku(TENANT_ID, sku_id, data, _make_subject())
        assert result.name == "Updated SKU"
        assert result.spec == "Updated Spec"

    def test_delete_sku(self, service: MaterialService, db_session: Session):
        sku_id = _create_sku(service, "DEL-SKU", "Delete Me")
        service.delete_sku(TENANT_ID, sku_id, _make_subject())
        db_session.flush()
        with pytest.raises(SkuNotFoundError):
            service._get_sku_or_raise(sku_id, TENANT_ID)

    def test_sku_not_found(self, service: MaterialService):
        with pytest.raises(SkuNotFoundError):
            service._get_sku_or_raise("nonexistent", TENANT_ID)


# ===================================================================
# Price List Lifecycle
# ===================================================================
class TestPriceListLifecycle:
    def test_create_draft_price_list(self, service: MaterialService):
        data = PriceListCreate(
            code="PL-DRAFT",
            name="Draft Price List",
            effective_from=date.today(),
        )
        result = service.create_price_list(TENANT_ID, data, _make_subject())
        assert result.code == "PL-DRAFT"
        assert result.status == "draft"
        assert result.effective_from == date.today()

    def test_create_price_list_with_items(self, service: MaterialService):
        sku_id = _create_sku(service, "SKU-PL1", "SKU for PL")
        data = PriceListCreate(
            code="PL-WITH-ITEMS",
            name="With Items",
            effective_from=date.today(),
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("99.99"))],
        )
        result = service.create_price_list(TENANT_ID, data, _make_subject())
        assert len(result.items) == 1
        assert result.items[0].unit_price == Decimal("99.99")
        assert result.items[0].sku_id == sku_id

    def test_create_price_list_invalid_sku(self, service: MaterialService):
        data = PriceListCreate(
            code="PL-BAD-SKU",
            name="Bad SKU",
            effective_from=date.today(),
            items=[
                PriceListItemCreate(
                    sku_id="nonexistent", unit_price=Decimal("10.00")
                )
            ],
        )
        with pytest.raises(SkuNotFoundError):
            service.create_price_list(TENANT_ID, data, _make_subject())

    def test_create_price_list_duplicate_code(self, service: MaterialService):
        data = PriceListCreate(
            code="DUP-PL", name="First", effective_from=date.today()
        )
        service.create_price_list(TENANT_ID, data, _make_subject())
        with pytest.raises(CodeExistsError):
            service.create_price_list(TENANT_ID, data, _make_subject())

    def test_update_draft_price_list(self, service: MaterialService):
        data = PriceListCreate(
            code="PL-UPD", name="Original", effective_from=date.today()
        )
        pl = service.create_price_list(TENANT_ID, data, _make_subject())
        upd = PriceListUpdate(
            name="Updated PL", effective_to=date.today() + timedelta(days=30)
        )
        result = service.update_price_list(TENANT_ID, pl.id, upd, _make_subject())
        assert result.name == "Updated PL"
        assert result.effective_to == date.today() + timedelta(days=30)

    def test_update_non_draft_price_list_fails(self, service: MaterialService):
        data = PriceListCreate(
            code="PL-PUB-UPD", name="Published", effective_from=date.today()
        )
        pl = service.create_price_list(TENANT_ID, data, _make_subject())
        service.publish_price_list(TENANT_ID, pl.id, _make_subject())
        upd = PriceListUpdate(name="Try Update")
        with pytest.raises(PriceListNotDraftError):
            service.update_price_list(TENANT_ID, pl.id, upd, _make_subject())

    def test_publish_price_list(self, service: MaterialService):
        data = PriceListCreate(
            code="PL-PUB", name="To Publish", effective_from=date.today()
        )
        pl = service.create_price_list(TENANT_ID, data, _make_subject())
        result = service.publish_price_list(TENANT_ID, pl.id, _make_subject())
        assert result.status == "published"

    def test_publish_non_draft_price_list_fails(self, service: MaterialService):
        data = PriceListCreate(
            code="PL-PUB2", name="Publish Twice", effective_from=date.today()
        )
        pl = service.create_price_list(TENANT_ID, data, _make_subject())
        service.publish_price_list(TENANT_ID, pl.id, _make_subject())
        with pytest.raises(PriceListNotDraftError):
            service.publish_price_list(TENANT_ID, pl.id, _make_subject())

    def test_archive_price_list(self, service: MaterialService):
        data = PriceListCreate(
            code="PL-ARCH", name="To Archive", effective_from=date.today()
        )
        pl = service.create_price_list(TENANT_ID, data, _make_subject())
        service.publish_price_list(TENANT_ID, pl.id, _make_subject())
        result = service.archive_price_list(TENANT_ID, pl.id, _make_subject())
        assert result.status == "archived"

    def test_list_price_lists(self, service: MaterialService):
        data1 = PriceListCreate(
            code="PL-L1", name="List 1", effective_from=date.today()
        )
        data2 = PriceListCreate(
            code="PL-L2", name="List 2", effective_from=date.today()
        )
        service.create_price_list(TENANT_ID, data1, _make_subject())
        service.create_price_list(TENANT_ID, data2, _make_subject())
        result = service.list_price_lists(TENANT_ID)
        assert len(result) == 2

    def test_list_price_lists_filter_status(self, service: MaterialService):
        data = PriceListCreate(
            code="PL-STAT", name="Status Filter", effective_from=date.today()
        )
        service.create_price_list(TENANT_ID, data, _make_subject())
        result = service.list_price_lists(TENANT_ID, status="draft")
        assert all(pl.status == "draft" for pl in result)

    def test_get_price_list_with_items(self, service: MaterialService):
        data = PriceListCreate(
            code="PL-GET", name="Get", effective_from=date.today()
        )
        pl = service.create_price_list(TENANT_ID, data, _make_subject())
        result = service._get_price_list_with_items(pl.id, TENANT_ID)
        assert result.id == pl.id

    def test_price_list_not_found(self, service: MaterialService):
        with pytest.raises(PriceListNotFoundError):
            service._get_price_list_or_raise("nonexistent", TENANT_ID)


# ===================================================================
# Price List Items
# ===================================================================
class TestPriceListItems:
    def test_add_item_to_draft(self, service: MaterialService):
        pl_data = PriceListCreate(
            code="PL-ADD-ITEM", name="Add Item", effective_from=date.today()
        )
        pl = service.create_price_list(TENANT_ID, pl_data, _make_subject())
        sku_id = _create_sku(service, "SKU-ADD", "SKU Add")
        from app.domains.material.schemas import PriceListItemCreate
        result = service.add_price_item(
            TENANT_ID,
            pl.id,
            PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("50.00")),
            _make_subject(),
        )
        assert result.sku_id == sku_id
        assert result.unit_price == Decimal("50.00")

    def test_remove_item_from_draft(self, service: MaterialService, db_session: Session):
        sku_id = _create_sku(service, "SKU-REM", "SKU Remove")
        data = PriceListCreate(
            code="PL-REM-ITEM",
            name="Remove Item",
            effective_from=date.today(),
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("25.00"))],
        )
        pl = service.create_price_list(TENANT_ID, data, _make_subject())
        item_id = pl.items[0].id
        service.remove_price_item(TENANT_ID, pl.id, item_id, _make_subject())
        db_session.flush()

        pl_after = service._get_price_list_with_items(pl.id, TENANT_ID)
        assert len(pl_after.items) == 0

    def test_add_item_to_non_draft_fails(self, service: MaterialService):
        pl_data = PriceListCreate(
            code="PL-NOADD", name="No Add", effective_from=date.today()
        )
        pl = service.create_price_list(TENANT_ID, pl_data, _make_subject())
        service.publish_price_list(TENANT_ID, pl.id, _make_subject())
        sku_id = _create_sku(service, "SKU-NOADD", "SKU")
        from app.domains.material.schemas import PriceListItemCreate
        with pytest.raises(PriceListNotDraftError):
            service.add_price_item(
                TENANT_ID,
                pl.id,
                PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("1.00")),
                _make_subject(),
            )


# ===================================================================
# get_current_price
# ===================================================================
class TestGetCurrentPrice:
    def test_returns_none_when_no_price(self, service: MaterialService):
        sku_id = _create_sku(service, "SKU-NOPRICE", "No Price")
        result = service.get_current_price(sku_id, TENANT_ID)
        assert result is None

    def test_returns_none_when_not_published(self, service: MaterialService):
        sku_id = _create_sku(service, "SKU-DRAFT-PR", "Draft Price")
        data = PriceListCreate(
            code="PL-DRAFT-PR",
            name="Draft Prices",
            effective_from=date.today(),
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("88.00"))],
        )
        service.create_price_list(TENANT_ID, data, _make_subject())
        # Price list is still draft, so get_current_price returns None
        result = service.get_current_price(sku_id, TENANT_ID)
        assert result is None

    def test_returns_price_when_published(self, service: MaterialService):
        sku_id = _create_sku(service, "SKU-PUB-PR", "Published Price")
        data = PriceListCreate(
            code="PL-PUB-PR",
            name="Published Prices",
            effective_from=date.today(),
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("123.45"))],
        )
        pl = service.create_price_list(TENANT_ID, data, _make_subject())
        service.publish_price_list(TENANT_ID, pl.id, _make_subject())

        result = service.get_current_price(sku_id, TENANT_ID)
        assert result is not None
        assert result[0] == Decimal("123.45")  # unit_price
        assert result[1] == "CNY"  # currency
        assert result[3] == pl.id  # price_list_id

    def test_returns_none_when_expired(self, service: MaterialService):
        sku_id = _create_sku(service, "SKU-EXP", "Expired")
        data = PriceListCreate(
            code="PL-EXP",
            name="Expired List",
            effective_from=date.today() - timedelta(days=30),
            effective_to=date.today() - timedelta(days=1),
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("50.00"))],
        )
        pl = service.create_price_list(TENANT_ID, data, _make_subject())
        service.publish_price_list(TENANT_ID, pl.id, _make_subject())

        result = service.get_current_price(sku_id, TENANT_ID)
        assert result is None

    def test_returns_latest_when_multiple(self, service: MaterialService):
        sku_id = _create_sku(service, "SKU-MULTI", "Multiple Prices")
        # Create two price lists, publish both
        pl1_data = PriceListCreate(
            code="PL-OLDER",
            name="Older",
            effective_from=date.today() - timedelta(days=10),
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("10.00"))],
        )
        pl1 = service.create_price_list(TENANT_ID, pl1_data, _make_subject())
        service.publish_price_list(TENANT_ID, pl1.id, _make_subject())

        pl2_data = PriceListCreate(
            code="PL-NEWER",
            name="Newer",
            effective_from=date.today(),
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("20.00"))],
        )
        pl2 = service.create_price_list(TENANT_ID, pl2_data, _make_subject())
        service.publish_price_list(TENANT_ID, pl2.id, _make_subject())

        result = service.get_current_price(sku_id, TENANT_ID)
        assert result is not None
        # Should return the one from the newer (later effective_from) price list
        assert result[0] == Decimal("20.00")

    def test_same_effective_from_uses_created_at_tiebreaker(
        self, service: MaterialService,
    ):
        sku_id = _create_sku(service, "SKU-TIE", "Tiebreaker")
        today = date.today()
        # Create two price lists with the same effective_from
        pl1_data = PriceListCreate(
            code="PL-FIRST",
            name="First Created",
            effective_from=today,
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("15.00"))],
        )
        pl1 = service.create_price_list(TENANT_ID, pl1_data, _make_subject())
        service.publish_price_list(TENANT_ID, pl1.id, _make_subject())

        pl2_data = PriceListCreate(
            code="PL-SECOND",
            name="Second Created",
            effective_from=today,
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("25.00"))],
        )
        pl2 = service.create_price_list(TENANT_ID, pl2_data, _make_subject())
        service.publish_price_list(TENANT_ID, pl2.id, _make_subject())

        result = service.get_current_price(sku_id, TENANT_ID)
        assert result is not None
        # Same effective_from — should pick the one created later
        assert result[0] == Decimal("25.00")


# ===================================================================
# Search
# ===================================================================
class TestSearchMaterials:
    def _setup_search_data(self, service: MaterialService):
        """Create a full hierarchy: category -> brand -> product -> sku -> price."""
        cat_id = _create_cat(service, "SRCH-CAT", "Building Materials")
        brand_id = _create_brand(service, "SRCH-BR", "Acme Corp")
        prod_id = _create_product(service, "SRCH-PROD", "Cement")
        # Update product to use our explicit category and brand
        service.update_product(
            TENANT_ID,
            prod_id,
            ProductUpdate(category_id=cat_id, brand_id=brand_id),
            _make_subject(),
        )
        sku_id = _create_sku(service, "SRCH-SKU", "Cement 42.5", product_id=prod_id)
        return sku_id, cat_id, brand_id

    def test_search_returns_results(self, service: MaterialService):
        self._setup_search_data(service)
        result = service.search_materials(TENANT_ID)
        assert result.total >= 1
        assert result.page == 1
        assert result.page_size == 20
        assert len(result.items) >= 1

    def test_search_keyword_matches_sku_name(self, service: MaterialService):
        self._setup_search_data(service)
        result = service.search_materials(TENANT_ID, keyword="Cement 42.5")
        assert result.total >= 1

    def test_search_keyword_matches_product_name(self, service: MaterialService):
        self._setup_search_data(service)
        result = service.search_materials(TENANT_ID, keyword="Cement")
        assert result.total >= 1

    def test_search_keyword_matches_brand_name(self, service: MaterialService):
        self._setup_search_data(service)
        result = service.search_materials(TENANT_ID, keyword="Acme")
        assert result.total >= 1

    def test_search_keyword_no_match(self, service: MaterialService):
        self._setup_search_data(service)
        result = service.search_materials(TENANT_ID, keyword="zzz-no-match")
        assert result.total == 0

    def test_search_filter_by_category(self, service: MaterialService):
        sku_id, cat_id, _ = self._setup_search_data(service)
        result = service.search_materials(TENANT_ID, category_id=cat_id)
        assert result.total >= 1

    def test_search_filter_by_brand(self, service: MaterialService):
        sku_id, _, brand_id = self._setup_search_data(service)
        result = service.search_materials(TENANT_ID, brand_id=brand_id)
        assert result.total >= 1

    def test_search_filter_by_status(self, service: MaterialService):
        self._setup_search_data(service)
        result = service.search_materials(TENANT_ID, status="active")
        assert result.total >= 1

    def test_search_filter_by_price_range(self, service: MaterialService):
        sku_id, _, _ = self._setup_search_data(service)
        # Create a published price for the SKU
        pl_data = PriceListCreate(
            code="PL-SRCH-PRICE",
            name="Search Price",
            effective_from=date.today(),
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("150.00"))],
        )
        pl = service.create_price_list(TENANT_ID, pl_data, _make_subject())
        service.publish_price_list(TENANT_ID, pl.id, _make_subject())

        result = service.search_materials(TENANT_ID, min_price=100, max_price=200)
        assert result.total >= 1

    def test_search_price_range_no_match(self, service: MaterialService):
        sku_id, _, _ = self._setup_search_data(service)
        pl_data = PriceListCreate(
            code="PL-NO-MATCH",
            name="No Match",
            effective_from=date.today(),
            items=[PriceListItemCreate(sku_id=sku_id, unit_price=Decimal("10.00"))],
        )
        pl = service.create_price_list(TENANT_ID, pl_data, _make_subject())
        service.publish_price_list(TENANT_ID, pl.id, _make_subject())

        result = service.search_materials(TENANT_ID, min_price=500)
        assert result.total == 0

    def test_search_pagination(self, service: MaterialService):
        """Create 5 SKUs and test pagination with page_size=2."""
        for i in range(5):
            _create_sku(service, f"PAG-SKU-{i}", f"Paginated SKU {i}")

        page1 = service.search_materials(TENANT_ID, page=1, page_size=2)
        assert len(page1.items) == 2
        assert page1.page == 1
        assert page1.total == 5

        page2 = service.search_materials(TENANT_ID, page=2, page_size=2)
        assert len(page2.items) == 2

        page3 = service.search_materials(TENANT_ID, page=3, page_size=2)
        assert len(page3.items) == 1

    def test_search_result_has_category_path(self, service: MaterialService):
        sku_id, cat_id, _ = self._setup_search_data(service)
        result = service.search_materials(TENANT_ID)
        assert result.total >= 1
        item = result.items[0]
        assert len(item.category_path) >= 1
        assert item.category_path[0].id == cat_id

    def test_search_result_includes_product_and_brand(self, service: MaterialService):
        sku_id, _, _ = self._setup_search_data(service)
        result = service.search_materials(TENANT_ID)
        item = result.items[0]
        assert item.product is not None
        assert item.product.code == "SRCH-PROD"
        assert item.brand is not None
        assert item.brand.name == "Acme Corp"


# ===================================================================
# Material Detail
# ===================================================================
class TestMaterialDetail:
    def test_get_material_detail(self, service: MaterialService):
        cat_id = _create_cat(service, "DETAIL-CAT", "Detail Cat")
        brand_id = _create_brand(service, "DETAIL-BR", "Detail Brand")
        prod_data = ProductCreate(
            code="DETAIL-PROD", name="Detail Product",
            category_id=cat_id, brand_id=brand_id,
        )
        prod = service.create_product(TENANT_ID, prod_data, _make_subject())
        sku_data = SkuCreate(
            code="DETAIL-SKU", name="Detail SKU",
            product_id=prod.id, unit="bag", spec="50kg",
        )
        sku = service.create_sku(TENANT_ID, sku_data, _make_subject())

        detail = service.get_material_detail(TENANT_ID, sku.id)
        assert detail.sku_id == sku.id
        assert detail.code == "DETAIL-SKU"
        assert detail.product.id == prod.id
        assert detail.product.code == "DETAIL-PROD"
        assert detail.brand.id == brand_id
        assert detail.brand.name == "Detail Brand"
        assert len(detail.category_path) >= 1


# ===================================================================
# Error handling
# ===================================================================
class TestErrorMessages:
    def test_category_not_found_message(self):
        err = CategoryNotFoundError("cat-123")
        assert "cat-123" in str(err)
        assert err.category_id == "cat-123"

    def test_brand_not_found_message(self):
        err = BrandNotFoundError("brand-456")
        assert "brand-456" in str(err)

    def test_product_not_found_message(self):
        err = ProductNotFoundError("prod-789")
        assert "prod-789" in str(err)

    def test_sku_not_found_message(self):
        err = SkuNotFoundError("sku-abc")
        assert "sku-abc" in str(err)

    def test_price_list_not_found_message(self):
        err = PriceListNotFoundError("pl-xyz")
        assert "pl-xyz" in str(err)

    def test_code_exists_message(self):
        err = CodeExistsError("Category", "CAT001")
        assert "Category" in str(err)
        assert "CAT001" in str(err)

    def test_material_in_use_message(self):
        err = MaterialInUseError("prod-1")
        assert "prod-1" in str(err)

    def test_price_list_not_draft_message(self):
        err = PriceListNotDraftError("pl-1", "published")
        assert "pl-1" in str(err)
        assert "published" in str(err)


# ===================================================================
# MaterialService fixture
# ===================================================================
@pytest.fixture
def service(db_session: Session) -> MaterialService:
    return MaterialService(db_session=db_session)
