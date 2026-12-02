"""
Test Material domain models: table existence, constraints, defaults, and relationships.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialProductTag,
    MaterialSku,
    MaterialTag,
    MaterialTagGroup,
)

TENANT_ID = "test-tenant"


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def engine():
    eng = create_engine("sqlite:///:memory:")
    event.listen(eng, "connect", _set_sqlite_pragma)
    _AuditedBase.metadata.create_all(eng)
    return eng


def _set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.close()


@pytest.fixture
def db_session(engine):
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as session:
        yield session


# ===================================================================
# Table existence & metadata
# ===================================================================
class TestTableExistence:
    ALL_TABLES = {
        "materials_categories",
        "materials_brands",
        "materials_products",
        "materials_skus",
        "materials_tag_groups",
        "materials_tags",
        "materials_product_tags",
    }

    def test_all_material_tables_exist(self, engine):
        inspector = inspect(engine)
        actual = set(inspector.get_table_names())
        assert self.ALL_TABLES <= actual, f"Missing tables: {self.ALL_TABLES - actual}"

    def test_materials_categories_schema(self, engine):
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("materials_categories")}
        assert bool(cols["id"]["primary_key"]) is True
        assert bool(cols["code"]["nullable"]) is False
        assert bool(cols["name"]["nullable"]) is False
        assert "parent_id" in cols
        assert "sort_order" in cols
        assert "description" in cols

    def test_materials_brands_schema(self, engine):
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("materials_brands")}
        assert bool(cols["id"]["primary_key"]) is True
        assert cols["code"]["nullable"] is False
        assert cols["name"]["nullable"] is False
        assert cols["status"]["nullable"] is False

    def test_materials_products_schema(self, engine):
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("materials_products")}
        assert bool(cols["id"]["primary_key"]) is True
        assert "category_id" in cols
        assert "brand_id" in cols
        assert cols["brand_id"]["nullable"] is True
        assert cols["primary_image_key"]["nullable"] is True
        assert cols["primary_image_key"]["type"].length == 512
        assert cols["code"]["nullable"] is False

    def test_materials_skus_schema(self, engine):
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("materials_skus")}
        assert bool(cols["id"]["primary_key"]) is True
        assert "product_id" in cols
        assert cols["code"]["nullable"] is False
        assert cols["unit"]["nullable"] is False

    def test_material_tag_tables_schema(self, engine):
        inspector = inspect(engine)
        tag_columns = {column["name"] for column in inspector.get_columns("materials_tags")}
        mapping_columns = {
            column["name"] for column in inspector.get_columns("materials_product_tags")
        }
        assert {"group_id", "code", "name", "sort_order", "status"} <= tag_columns
        assert {"product_id", "tag_id", "tenant_id"} <= mapping_columns


# ===================================================================
# Unique constraints
# ===================================================================
class TestUniqueConstraints:
    def test_category_code_unique_per_tenant(self, db_session: Session):
        cat1 = MaterialCategory(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="CAT001",
            name="Category 1",
        )
        db_session.add(cat1)
        db_session.flush()

        cat2 = MaterialCategory(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="CAT001",  # same code
            name="Category 2",
        )
        db_session.add(cat2)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_category_same_code_different_tenant_allowed(self, db_session: Session):
        cat1 = MaterialCategory(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="CAT001",
            name="Category A",
        )
        db_session.add(cat1)
        db_session.flush()

        cat2 = MaterialCategory(
            id=str(uuid4()),
            tenant_id="other-tenant",
            code="CAT001",  # same code, different tenant
            name="Category B",
        )
        db_session.add(cat2)
        db_session.flush()  # should not raise

    def test_brand_code_unique_per_tenant(self, db_session: Session):
        b1 = MaterialBrand(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="BRAND001",
            name="Brand 1",
        )
        db_session.add(b1)
        db_session.flush()

        b2 = MaterialBrand(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="BRAND001",
            name="Brand 2",
        )
        db_session.add(b2)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_product_code_unique_per_tenant(self, db_session: Session):
        cat = _create_category(db_session)
        brand = _create_brand(db_session)

        p1 = MaterialProduct(
            approval_status="approved",
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="PROD001",
            name="Product 1",
            category_id=cat.id,
            brand_id=brand.id,
        )
        db_session.add(p1)
        db_session.flush()

        p2 = MaterialProduct(
            approval_status="approved",
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="PROD001",
            name="Product 2",
            category_id=cat.id,
            brand_id=brand.id,
        )
        db_session.add(p2)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_sku_code_unique_per_tenant(self, db_session: Session):
        product = _create_product(db_session)

        s1 = MaterialSku(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="SKU001",
            name="SKU 1",
            product_id=product.id,
            unit="piece",
        )
        db_session.add(s1)
        db_session.flush()

        s2 = MaterialSku(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="SKU001",
            name="SKU 2",
            product_id=product.id,
            unit="piece",
        )
        db_session.add(s2)
        with pytest.raises(IntegrityError):
            db_session.flush()


# ===================================================================
# Default values
# ===================================================================
class TestDefaultValues:
    def test_category_sort_order_default_zero(self, db_session: Session):
        cat = _create_category(db_session)
        db_session.flush()
        assert cat.sort_order is not None
        assert cat.sort_order == 0

    def test_brand_status_default_active(self, db_session: Session):
        brand = _create_brand(db_session)
        db_session.flush()
        assert brand.status == "active"

    def test_product_status_default_active(self, db_session: Session):
        product = _create_product(db_session)
        db_session.flush()
        assert product.status == "active"

    def test_product_primary_image_key_roundtrip(self, db_session: Session):
        product = _create_product(db_session)
        assert product.primary_image_key is None
        key = f"material-products/{TENANT_ID}/{product.id}/image.png"
        product.primary_image_key = key
        db_session.flush()
        db_session.expire(product)
        assert product.primary_image_key == key
        product.primary_image_key = None
        db_session.flush()
        db_session.expire(product)
        assert product.primary_image_key is None

    def test_sku_status_default_active(self, db_session: Session):
        sku = _create_sku(db_session)
        db_session.flush()
        assert sku.status == "active"

    def test_inherited_base_defaults(self, db_session: Session):
        """All TenantScopedBase models get defaults from _AuditedBase."""
        cat = _create_category(db_session)
        db_session.flush()
        assert cat.version is not None
        assert cat.version == 1
        assert cat.created_at is not None
        assert cat.updated_at is not None


# ===================================================================
# Foreign key relationships
# ===================================================================
class TestForeignKeyRelationships:
    def test_product_tag_refs_product_and_tag(self, db_session: Session):
        product = _create_product(db_session)
        group = MaterialTagGroup(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="STYLE",
            name="Style",
        )
        db_session.add(group)
        db_session.flush()
        tag = MaterialTag(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            group_id=group.id,
            code="MODERN",
            name="Modern",
        )
        db_session.add(tag)
        db_session.flush()
        mapping = MaterialProductTag(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            product_id=product.id,
            tag_id=tag.id,
        )
        db_session.add(mapping)
        db_session.flush()
        assert mapping.product_id == product.id
        assert mapping.tag_id == tag.id

    def test_product_refs_valid_category(self, db_session: Session):
        product = _create_product(db_session)
        db_session.flush()
        found_cat = db_session.get(MaterialCategory, product.category_id)
        assert found_cat is not None
        assert found_cat.id == product.category_id

    def test_product_refs_valid_brand(self, db_session: Session):
        product = _create_product(db_session)
        db_session.flush()
        found_brand = db_session.get(MaterialBrand, product.brand_id)
        assert found_brand is not None
        assert found_brand.id == product.brand_id

    def test_product_allows_missing_brand(self, db_session: Session):
        category = _create_category(db_session)
        product = MaterialProduct(
            approval_status="approved",
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="PROD-NO-BRAND",
            name="No Brand Product",
            category_id=category.id,
            brand_id=None,
        )
        db_session.add(product)
        db_session.flush()
        assert product.brand_id is None

    def test_product_fails_with_invalid_category(self, db_session: Session):
        brand = _create_brand(db_session)
        p = MaterialProduct(
            approval_status="approved",
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="PROD-BAD",
            name="Bad Product",
            category_id="nonexistent-cat-id",
            brand_id=brand.id,
        )
        db_session.add(p)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_product_fails_with_invalid_brand(self, db_session: Session):
        cat = _create_category(db_session)
        p = MaterialProduct(
            approval_status="approved",
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="PROD-BAD2",
            name="Bad Product",
            category_id=cat.id,
            brand_id="nonexistent-brand-id",
        )
        db_session.add(p)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_sku_refs_valid_product(self, db_session: Session):
        sku = _create_sku(db_session)
        db_session.flush()
        found_product = db_session.get(MaterialProduct, sku.product_id)
        assert found_product is not None
        assert found_product.id == sku.product_id

    def test_sku_fails_with_invalid_product(self, db_session: Session):
        s = MaterialSku(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="SKU-BAD",
            name="Bad SKU",
            product_id="nonexistent-product-id",
            unit="piece",
        )
        db_session.add(s)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_category_self_reference_parent_id(self, db_session: Session):
        parent = _create_category(db_session, code="PARENT", name="Parent")
        child = MaterialCategory(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="CHILD",
            name="Child",
            parent_id=parent.id,
        )
        db_session.add(child)
        db_session.flush()

        found_parent = db_session.get(MaterialCategory, child.parent_id)
        assert found_parent is not None
        assert found_parent.id == parent.id

    def test_db_session_scalar_roundtrip(self, db_session: Session):
        """Smoke-test that creating and retrieving entities works end-to-end."""
        cat = _create_category(db_session, code="ROUNDTRIP", name="Roundtrip")
        db_session.flush()

        result = db_session.scalar(select(MaterialCategory).where(MaterialCategory.id == cat.id))
        assert result is not None
        assert result.code == "ROUNDTRIP"
        assert result.name == "Roundtrip"
        assert result.tenant_id == TENANT_ID


# ===================================================================
# Soft-delete fields
# ===================================================================
class TestSoftDelete:
    def test_deleted_at_is_null_on_create(self, db_session: Session):
        cat = _create_category(db_session)
        db_session.flush()
        assert cat.deleted_at is None

    def test_soft_delete_persists(self, db_session: Session):
        cat = _create_category(db_session)
        db_session.flush()
        cat.deleted_at = datetime.now(UTC)
        db_session.flush()

        found = db_session.get(MaterialCategory, cat.id)
        assert found is not None
        assert found.deleted_at is not None


# ===================================================================
# helpers
# ===================================================================
def _create_category(
    db_session: Session,
    code: str = "CAT001",
    name: str = "Test Category",
) -> MaterialCategory:
    cat = MaterialCategory(
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        code=code,
        name=name,
    )
    db_session.add(cat)
    db_session.flush()
    return cat


def _create_brand(
    db_session: Session,
    code: str = "BRAND001",
    name: str = "Test Brand",
) -> MaterialBrand:
    brand = MaterialBrand(
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        code=code,
        name=name,
    )
    db_session.add(brand)
    db_session.flush()
    return brand


def _create_product(
    db_session: Session,
    code: str = "PROD001",
    name: str = "Test Product",
) -> MaterialProduct:
    cat = _create_category(db_session)
    brand = _create_brand(db_session)
    product = MaterialProduct(
        approval_status="approved",
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        code=code,
        name=name,
        category_id=cat.id,
        brand_id=brand.id,
    )
    db_session.add(product)
    db_session.flush()
    return product


def _create_sku(
    db_session: Session,
    code: str = "SKU001",
    name: str = "Test SKU",
) -> MaterialSku:
    product = _create_product(db_session)
    sku = MaterialSku(
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        code=code,
        name=name,
        product_id=product.id,
        unit="piece",
    )
    db_session.add(sku)
    db_session.flush()
    return sku
