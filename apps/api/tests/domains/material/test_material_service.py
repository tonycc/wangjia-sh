"""
Comprehensive tests for MaterialService covering search, CRUD operations,
price-list lifecycle, and error handling.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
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
    CategoryHierarchyError,
    CategoryNotFoundError,
    CodeExistsError,
    MaterialInUseError,
    ProductNotFoundError,
    SkuNotFoundError,
)
from app.domains.material.models import (
    MaterialCategory,
    MaterialPriceList,
    MaterialPriceListItem,
    MaterialSku,
)
from app.domains.material.schemas import (
    BrandCreate,
    BrandUpdate,
    CategoryCreate,
    CategoryUpdate,
    InitialSkuCreate,
    ProductCreate,
    ProductUpdate,
    SkuCreate,
    SkuUpdate,
    TagCreate,
    TagGroupCreate,
    TagGroupUpdate,
    TagUpdate,
)
from app.domains.material.service import MaterialService
from tests.helpers.material import mark_products_listed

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
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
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

        client = session.scalar(select(AppClient).where(AppClient.client_id == "supply-web"))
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
    data = CategoryCreate(name=name or code, **kwargs)
    return service.create_category(TENANT_ID, data, _make_subject())


def _create_cat(service: MaterialService, code: str, name: str = "") -> str:
    """Create a two-level category path and return the leaf ID."""
    parent = service.create_category(
        TENANT_ID,
        CategoryCreate(name=f"{name or code} Root"),
        _make_subject(),
    )
    data = CategoryCreate(
        name=name or code,
        parent_id=parent.id,
    )
    result = service.create_category(TENANT_ID, data, _make_subject())
    return result.id


def _create_brand(service: MaterialService, code: str, name: str = "") -> str:
    """Create a brand and return its ID."""
    data = BrandCreate(name=name or code)
    result = service.create_brand(TENANT_ID, data, _make_subject())
    return result.id


def _create_product(service: MaterialService, code: str, name: str = "") -> str:
    """Create a product (with auto-created category+brand) and return its ID."""
    cat_id = _create_cat(service, f"cat-{code}", f"Category {code}")
    brand_id = _create_brand(service, f"br-{code}", f"Brand {code}")
    data = ProductCreate(
        name=name or code,
        category_id=cat_id,
        brand_id=brand_id,
        initial_sku=InitialSkuCreate(name=name or code, unit="piece"),
    )
    result = service.create_product(TENANT_ID, data, _make_subject())
    return result.id


def _create_sku(
    service: MaterialService, code: str, name: str = "", product_id: str | None = None
) -> str:
    """Create a SKU and return its ID."""
    if product_id is None:
        product_id = _create_product(service, f"prod-{code}", f"Product {code}")
        return service.list_skus(TENANT_ID, product_id=product_id)[0].id
    data = SkuCreate(name=name or code, product_id=product_id, unit="piece")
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
        data = CategoryCreate(name="Category A", sort_order=5)
        result = service.create_category(TENANT_ID, data, _make_subject())
        assert result.code.startswith("cat_")
        assert len(result.code) == 20
        assert result.name == "Category A"
        assert result.sort_order == 5
        assert result.id is not None

    def test_create_categories_generate_distinct_codes(self, service: MaterialService):
        first = service.create_category(TENANT_ID, CategoryCreate(name="Same"), _make_subject())
        second = service.create_category(TENANT_ID, CategoryCreate(name="Same"), _make_subject())
        assert first.code != second.code

    def test_create_category_with_parent(self, service: MaterialService):
        parent_data = CategoryCreate(name="Parent")
        parent = service.create_category(TENANT_ID, parent_data, _make_subject())
        child_data = CategoryCreate(name="Child", parent_id=parent.id)
        child = service.create_category(TENANT_ID, child_data, _make_subject())
        assert child.parent_id == parent.id

    def test_create_category_invalid_parent(self, service: MaterialService):
        data = CategoryCreate(name="Orphan", parent_id="nonexistent-id")
        with pytest.raises(CategoryNotFoundError):
            service.create_category(TENANT_ID, data, _make_subject())

    def test_update_category(self, service: MaterialService):
        cat_id = _create_cat(service, "UPD-CAT", "Original")
        original_code = service._get_category_or_raise(cat_id, TENANT_ID).code
        data = CategoryUpdate(name="Updated", sort_order=10)
        result = service.update_category(TENANT_ID, cat_id, data, _make_subject())
        assert result.name == "Updated"
        assert result.sort_order == 10
        assert result.code == original_code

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
        parent_data = CategoryCreate(name="Parent Delete")
        parent = service.create_category(TENANT_ID, parent_data, _make_subject())
        child_data = CategoryCreate(name="Child Delete", parent_id=parent.id)
        service.create_category(TENANT_ID, child_data, _make_subject())
        with pytest.raises(MaterialInUseError):
            service.delete_category(TENANT_ID, parent.id, _make_subject())

    def test_get_category_tree_rejects_third_level(self, service: MaterialService):
        root = CategoryCreate(name="Root")
        root_resp = service.create_category(TENANT_ID, root, _make_subject())
        child = CategoryCreate(name="Child", parent_id=root_resp.id)
        child_resp = service.create_category(TENANT_ID, child, _make_subject())
        gc = CategoryCreate(name="Grandchild", parent_id=child_resp.id)
        with pytest.raises(CategoryHierarchyError):
            service.create_category(TENANT_ID, gc, _make_subject())


# ===================================================================
# Custom tag CRUD and product binding
# ===================================================================
class TestTagCRUD:
    def test_tag_group_and_tag_crud(self, service: MaterialService):
        group = service.create_tag_group(
            TENANT_ID,
            TagGroupCreate(code="STYLE", name="风格", sort_order=1),
            _make_subject(),
        )
        tag = service.create_tag(
            TENANT_ID,
            TagCreate(
                group_id=group.id,
                name="现代",
                sort_order=2,
            ),
            _make_subject(),
        )
        assert tag.code.startswith("tag_")
        assert len(tag.code) == 20

        groups = service.list_tag_groups(TENANT_ID)
        assert groups[0].tags[0].id == tag.id

        updated = service.update_tag(
            TENANT_ID,
            tag.id,
            TagUpdate(name="现代简约"),
            _make_subject(),
        )
        assert updated.name == "现代简约"

        updated_group = service.update_tag_group(
            TENANT_ID,
            group.id,
            TagGroupUpdate(name="设计风格"),
            _make_subject(),
        )
        assert updated_group.name == "设计风格"

    def test_product_can_bind_and_replace_tags(self, service: MaterialService):
        group = service.create_tag_group(
            TENANT_ID,
            TagGroupCreate(code="SOURCE", name="来源"),
            _make_subject(),
        )
        domestic = service.create_tag(
            TENANT_ID,
            TagCreate(
                group_id=group.id,
                name="国产",
            ),
            _make_subject(),
        )
        imported = service.create_tag(
            TENANT_ID,
            TagCreate(
                group_id=group.id,
                name="进口",
            ),
            _make_subject(),
        )
        category_id = _create_cat(service, "TAG-CAT")
        brand_id = _create_brand(service, "TAG-BRAND")
        product = service.create_product(
            TENANT_ID,
            ProductCreate(
                name="标签产品",
                category_id=category_id,
                brand_id=brand_id,
                tag_ids=[domestic.id],
                initial_sku=InitialSkuCreate(unit="piece"),
            ),
            _make_subject(),
        )
        assert [tag.id for tag in product.tags] == [domestic.id]

        updated = service.update_product(
            TENANT_ID,
            product.id,
            ProductUpdate(tag_ids=[imported.id]),
            _make_subject(),
        )
        assert [tag.id for tag in updated.tags] == [imported.id]

    def test_tag_in_use_cannot_be_deleted(self, service: MaterialService):
        group = service.create_tag_group(
            TENANT_ID,
            TagGroupCreate(code="FEATURE", name="特性"),
            _make_subject(),
        )
        tag = service.create_tag(
            TENANT_ID,
            TagCreate(
                group_id=group.id,
                name="防水",
            ),
            _make_subject(),
        )
        category_id = _create_cat(service, "FEATURE-CAT")
        brand_id = _create_brand(service, "FEATURE-BRAND")
        service.create_product(
            TENANT_ID,
            ProductCreate(
                name="特性产品",
                category_id=category_id,
                brand_id=brand_id,
                tag_ids=[tag.id],
                initial_sku=InitialSkuCreate(unit="piece"),
            ),
            _make_subject(),
        )
        with pytest.raises(MaterialInUseError):
            service.delete_tag(TENANT_ID, tag.id, _make_subject())


# ===================================================================
# Brand CRUD
# ===================================================================
class TestBrandCRUD:
    def test_list_brands_empty(self, service: MaterialService):
        assert service.list_brands(TENANT_ID) == []

    def test_create_brand(self, service: MaterialService):
        data = BrandCreate(name="Brand A", country="CN")
        result = service.create_brand(TENANT_ID, data, _make_subject())
        assert result.code.startswith("brand_")
        assert len(result.code) == 16
        assert result.name == "Brand A"
        assert result.country == "CN"
        assert result.status == "active"

    def test_create_brands_generate_distinct_codes(self, service: MaterialService):
        first = service.create_brand(TENANT_ID, BrandCreate(name="Same"), _make_subject())
        second = service.create_brand(TENANT_ID, BrandCreate(name="Same"), _make_subject())
        assert first.code != second.code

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
            name="Product",
            category_id=cat_id,
            brand_id=brand_id,
            initial_sku=InitialSkuCreate(unit="piece"),
        )
        service.create_product(TENANT_ID, data, _make_subject())
        with pytest.raises(MaterialInUseError):
            service.delete_brand(TENANT_ID, brand_id, _make_subject())

    def test_brand_not_found(self, service: MaterialService):
        with pytest.raises(BrandNotFoundError):
            service._get_brand_or_raise("nonexistent", TENANT_ID)
        with pytest.raises(BrandNotFoundError):
            service.update_brand(TENANT_ID, "nonexistent", BrandUpdate(name="X"), _make_subject())


# ===================================================================
# Product CRUD
# ===================================================================
class TestProductCRUD:
    def test_list_products(self, service: MaterialService):
        first_id = _create_product(service, "P1", "Product 1")
        second_id = _create_product(service, "P2", "Product 2")
        service._get_product_or_raise(first_id, TENANT_ID).created_at = datetime(
            2026, 8, 1, 10, tzinfo=UTC
        )
        service._get_product_or_raise(second_id, TENANT_ID).created_at = datetime(
            2026, 8, 2, 10, tzinfo=UTC
        )
        service.db_session.flush()

        result = service.list_products(TENANT_ID)

        assert len(result) == 2
        assert [product.id for product in result] == [second_id, first_id]

    def test_list_products_includes_current_price(self, service: MaterialService):
        product_id = _create_product(service, "PRICE", "Priced Product")
        sku_id = service.list_skus(TENANT_ID, product_id=product_id)[0].id
        service.db_session.add(
            MaterialPriceList(
                id="price-list-product",
                tenant_id=TENANT_ID,
                code="price-list-product",
                name="运营价目表",
                effective_from=date.today(),
                status="published",
            )
        )
        service.db_session.add(
            MaterialPriceListItem(
                id="price-item-product",
                tenant_id=TENANT_ID,
                price_list_id="price-list-product",
                sku_id=sku_id,
                unit_price=Decimal("128.00"),
            )
        )
        service.db_session.flush()

        result = service.list_products(TENANT_ID)

        priced_product = next(product for product in result if product.id == product_id)
        assert priced_product.price == "¥128.00"

    def test_list_products_includes_aggregated_specs(self, service: MaterialService):
        cat_id = _create_cat(service, "SPEC-CAT", "Spec Cat")
        with_specs = service.create_product(
            TENANT_ID,
            ProductCreate(
                name="多规格产品",
                category_id=cat_id,
                initial_sku=InitialSkuCreate(name="A款", spec=" 600mm ", unit="piece"),
            ),
            _make_subject(),
        )
        service.create_sku(
            TENANT_ID,
            SkuCreate(name="B款", product_id=with_specs.id, spec="800mm", unit="piece"),
            _make_subject(),
        )
        service.create_sku(
            TENANT_ID,
            SkuCreate(name="C款重复", product_id=with_specs.id, spec="600mm", unit="piece"),
            _make_subject(),
        )
        service.create_sku(
            TENANT_ID,
            SkuCreate(name="D款空规格", product_id=with_specs.id, spec="   ", unit="piece"),
            _make_subject(),
        )
        deleted_sku = service.create_sku(
            TENANT_ID,
            SkuCreate(name="E款已删", product_id=with_specs.id, spec="1200mm", unit="piece"),
            _make_subject(),
        )
        service.delete_sku(TENANT_ID, deleted_sku.id, _make_subject())

        without_specs = service.create_product(
            TENANT_ID,
            ProductCreate(
                name="无规格产品",
                category_id=cat_id,
                initial_sku=InitialSkuCreate(name="默认款", spec=None, unit="piece"),
            ),
            _make_subject(),
        )

        result = {product.id: product for product in service.list_products(TENANT_ID)}
        assert result[with_specs.id].specs == "600mm；800mm"
        assert result[without_specs.id].specs is None

    def test_list_products_filter_category(self, service: MaterialService):
        cat_id = _create_cat(service, "FILTER-CAT", "Filter")
        brand_id = _create_brand(service, "FILTER-BR", "Filter")
        data = ProductCreate(
            name="P Cat",
            category_id=cat_id,
            brand_id=brand_id,
            initial_sku=InitialSkuCreate(unit="piece"),
        )
        service.create_product(TENANT_ID, data, _make_subject())
        result = service.list_products(TENANT_ID, category_id=cat_id)
        assert len(result) == 1
        assert result[0].code.startswith("prod_")

    def test_list_products_filter_brand(self, service: MaterialService):
        cat_id = _create_cat(service, "CAT-BF", "")
        brand_id = _create_brand(service, "BF-BR", "Filter")
        data = ProductCreate(
            name="P Brand",
            category_id=cat_id,
            brand_id=brand_id,
            initial_sku=InitialSkuCreate(unit="piece"),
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
            name="Product 1",
            category_id=cat_id,
            brand_id=brand_id,
            price=Decimal("128.00"),
            initial_sku=InitialSkuCreate(
                name="Product 1 Default",
                spec="default",
                unit="set",
            ),
        )
        result = service.create_product(TENANT_ID, data, _make_subject())
        assert result.code.startswith("prod_")
        assert len(result.code) == 15
        assert result.code[5:].isalnum()
        assert result.code[5:] == result.code[5:].upper()
        assert result.category_id == cat_id
        assert result.brand_id == brand_id
        # 新建产品先存草稿，审核通过后才上架
        assert result.status == "discontinued"
        assert result.approval_status == "draft"
        skus = service.list_skus(TENANT_ID, product_id=result.id)
        assert len(skus) == 1
        assert skus[0].code.startswith("sku_")
        assert len(skus[0].code) == 14
        assert skus[0].code[4:] == skus[0].code[4:].upper()
        assert skus[0].name == "Product 1 Default"
        assert skus[0].spec == "default"
        assert skus[0].unit == "set"
        assert result.price == "¥128.00"

    def test_create_products_generate_distinct_codes(self, service: MaterialService):
        cat_id = _create_cat(service, "CAT-DUP-P", "")
        brand_id = _create_brand(service, "BR-DUP-P", "")
        data = ProductCreate(
            name="P1",
            category_id=cat_id,
            brand_id=brand_id,
            initial_sku=InitialSkuCreate(unit="piece"),
        )
        first = service.create_product(TENANT_ID, data, _make_subject())
        second = service.create_product(TENANT_ID, data, _make_subject())
        assert first.code != second.code

    def test_create_product_cross_tenant_category_fails(self, service: MaterialService):
        """Product creation fails when category belongs to a different tenant."""
        brand_id = _create_brand(service, "BR-XT", "")
        data = ProductCreate(
            name="Cross",
            category_id="nonexistent",
            brand_id=brand_id,
            initial_sku=InitialSkuCreate(unit="piece"),
        )
        with pytest.raises(CategoryNotFoundError):
            service.create_product(TENANT_ID, data, _make_subject())

    def test_create_product_cross_tenant_brand_fails(self, service: MaterialService):
        """Product creation fails when brand belongs to a different tenant."""
        cat_id = _create_cat(service, "CAT-XT2", "")
        data = ProductCreate(
            name="Cross",
            category_id=cat_id,
            brand_id="nonexistent",
            initial_sku=InitialSkuCreate(unit="piece"),
        )
        with pytest.raises(BrandNotFoundError):
            service.create_product(TENANT_ID, data, _make_subject())

    def test_create_product_without_brand(self, service: MaterialService):
        cat_id = _create_cat(service, "NO-BRAND-CAT")
        result = service.create_product(
            TENANT_ID,
            ProductCreate(
                name="No Brand",
                category_id=cat_id,
                initial_sku=InitialSkuCreate(unit="piece"),
            ),
            _make_subject(),
        )
        assert result.brand_id is None
        assert len(service.list_skus(TENANT_ID, product_id=result.id)) == 1

    def test_update_product(self, service: MaterialService):
        prod_id = _create_product(service, "UPD-PROD", "Original")
        data = ProductUpdate(name="Updated Product", brand_id=None)
        result = service.update_product(TENANT_ID, prod_id, data, _make_subject())
        assert result.name == "Updated Product"
        assert result.brand_id is None

    def test_delete_product_no_skus(self, service: MaterialService, db_session: Session):
        prod_id = _create_product(service, "DEL-PROD", "Delete Me")
        for sku in service.list_skus(TENANT_ID, product_id=prod_id):
            service.delete_sku(TENANT_ID, sku.id, _make_subject())
        service.delete_product(TENANT_ID, prod_id, _make_subject())
        db_session.flush()
        with pytest.raises(ProductNotFoundError):
            service._get_product_or_raise(prod_id, TENANT_ID)

    def test_delete_product_soft_deletes_all_live_skus(
        self, service: MaterialService, db_session: Session
    ):
        prod_id = _create_product(service, "INUSE-PROD", "In Use")
        second_sku_id = _create_sku(service, "ACTIVE-SKU", "Active SKU", product_id=prod_id)
        sku_ids = [sku.id for sku in service.list_skus(TENANT_ID, product_id=prod_id)]

        service.delete_product(TENANT_ID, prod_id, _make_subject())

        assert service.list_skus(TENANT_ID, product_id=prod_id) == []
        assert all(db_session.get(MaterialSku, sku_id).deleted_at is not None for sku_id in sku_ids)
        assert db_session.get(MaterialSku, second_sku_id).updated_by == "mock-user-id"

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
        result = service.list_skus(TENANT_ID, product_id=prod_id)
        assert len(result) == 1

    def test_list_skus_filter_status(self, service: MaterialService):
        _create_sku(service, "SKU-FS", "Filter Status")
        result = service.list_skus(TENANT_ID, status="active")
        assert all(s.status == "active" for s in result)

    def test_create_sku(self, service: MaterialService):
        prod_id = _create_product(service, "PROD-SKU1", "Product")
        data = SkuCreate(name="New SKU", product_id=prod_id, unit="m", spec="10x10")
        result = service.create_sku(TENANT_ID, data, _make_subject())
        assert result.code.startswith("sku_")
        assert len(result.code) == 14
        assert result.code[4:] == result.code[4:].upper()
        assert result.product_id == prod_id
        assert result.unit == "m"
        assert result.spec == "10x10"
        assert result.status == "active"

    def test_create_sku_default_unit(self, service: MaterialService):
        prod_id = _create_product(service, "PROD-SKU2", "Product")
        data = SkuCreate(name="No Unit", product_id=prod_id)
        result = service.create_sku(TENANT_ID, data, _make_subject())
        assert result.unit == "piece"

    def test_create_sku_invalid_product(self, service: MaterialService):
        data = SkuCreate(name="Bad SKU", product_id="nonexistent", unit="piece")
        with pytest.raises(ProductNotFoundError):
            service.create_sku(TENANT_ID, data, _make_subject())

    def test_create_skus_generate_distinct_codes(self, service: MaterialService):
        prod_id = _create_product(service, "PROD-SKU-DUP", "")
        data = SkuCreate(name="First", product_id=prod_id, unit="piece")
        first = service.create_sku(TENANT_ID, data, _make_subject())
        second = service.create_sku(TENANT_ID, data, _make_subject())
        assert first.code != second.code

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


class TestSearchMaterials:
    def _setup_search_data(self, service: MaterialService):
        """Create a full hierarchy: category -> brand -> product -> sku."""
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
        mark_products_listed(service.db_session)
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

    def test_search_pagination(self, service: MaterialService):
        """Create 5 SKUs and test pagination with page_size=2."""
        for i in range(5):
            _create_sku(service, f"PAG-SKU-{i}", f"Paginated SKU {i}")
        mark_products_listed(service.db_session)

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
        assert item.category_path[-1].id == cat_id

    def test_search_result_includes_product_and_brand(self, service: MaterialService):
        sku_id, _, _ = self._setup_search_data(service)
        result = service.search_materials(TENANT_ID)
        item = result.items[0]
        assert item.product is not None
        assert item.product.code.startswith("prod_")
        assert item.brand is not None
        assert item.brand.name == "Acme Corp"

    def test_search_includes_product_without_brand(self, service: MaterialService):
        cat_id = _create_cat(service, "SEARCH-NO-BRAND")
        product = service.create_product(
            TENANT_ID,
            ProductCreate(
                name="Unbranded Product",
                category_id=cat_id,
                initial_sku=InitialSkuCreate(name="Unbranded SKU", unit="piece"),
            ),
            _make_subject(),
        )
        mark_products_listed(service.db_session, product.id)
        result = service.search_materials(TENANT_ID, keyword="Unbranded SKU")
        assert result.total == 1
        assert result.items[0].product.id == product.id
        assert result.items[0].brand is None


# ===================================================================
# Material Detail
# ===================================================================
class TestMaterialDetail:
    def test_get_material_detail(self, service: MaterialService):
        cat_id = _create_cat(service, "DETAIL-CAT", "Detail Cat")
        brand_id = _create_brand(service, "DETAIL-BR", "Detail Brand")
        prod_data = ProductCreate(
            name="Detail Product",
            category_id=cat_id,
            brand_id=brand_id,
            initial_sku=InitialSkuCreate(unit="piece"),
        )
        prod = service.create_product(TENANT_ID, prod_data, _make_subject())
        sku_data = SkuCreate(
            name="Detail SKU",
            product_id=prod.id,
            unit="bag",
            spec="50kg",
        )
        sku = service.create_sku(TENANT_ID, sku_data, _make_subject())
        mark_products_listed(service.db_session, prod.id)

        detail = service.get_material_detail(TENANT_ID, sku.id)
        assert detail.sku_id == sku.id
        assert detail.code.startswith("sku_")
        assert detail.product.id == prod.id
        assert detail.product.code.startswith("prod_")
        assert detail.brand is not None
        assert detail.brand.id == brand_id
        assert detail.brand.name == "Detail Brand"
        assert len(detail.category_path) >= 1

    def test_get_material_detail_without_brand(self, service: MaterialService):
        cat_id = _create_cat(service, "DETAIL-NO-BRAND")
        product = service.create_product(
            TENANT_ID,
            ProductCreate(
                name="No Brand Detail",
                category_id=cat_id,
                initial_sku=InitialSkuCreate(unit="piece"),
            ),
            _make_subject(),
        )
        sku = service.list_skus(TENANT_ID, product_id=product.id)[0]
        mark_products_listed(service.db_session, product.id)
        detail = service.get_material_detail(TENANT_ID, sku.id)
        assert detail.brand is None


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

    def test_code_exists_message(self):
        err = CodeExistsError("Category", "CAT001")
        assert "Category" in str(err)
        assert "CAT001" in str(err)

    def test_material_in_use_message(self):
        err = MaterialInUseError("product", "prod-1", "active SKUs reference it")
        assert "prod-1" in str(err)


# ===================================================================
# MaterialService fixture
# ===================================================================
@pytest.fixture
def service(db_session: Session) -> MaterialService:
    return MaterialService(db_session=db_session)
