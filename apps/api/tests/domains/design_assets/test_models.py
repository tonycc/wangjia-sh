"""Design asset catalog model/schema constraints (ASSET-001)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.domains.design_assets.constants import (
    ASSET_STATUS_DRAFT,
    LICENSE_STATUS_UNVERIFIED,
    LOD_PURPOSE_PREVIEW,
    QUALITY_STATUS_PENDING,
)
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetLod,
    MaterialAssetBinding,
    PbrMaterialAsset,
)
from app.domains.identity.base import _AuditedBase
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialSku,
)

TENANT = "tenant-a"


@pytest.fixture
def engine():
    eng = create_engine("sqlite:///:memory:")

    def _fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    event.listen(eng, "connect", _fk)
    _AuditedBase.metadata.create_all(eng)
    return eng


@pytest.fixture
def db_session(engine) -> Session:
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _design_asset(**overrides) -> DesignAsset:
    data = {
        "id": str(uuid4()),
        "tenant_id": TENANT,
        "code": "sofa",
        "name": "沙发",
        "semantic_category": "sofa",
        "asset_kind": "furniture",
        "content_version": "v1",
        "status": ASSET_STATUS_DRAFT,
        "license_status": LICENSE_STATUS_UNVERIFIED,
        "quality_status": QUALITY_STATUS_PENDING,
        "default_orientation_deg": 90.0,
    }
    data.update(overrides)
    return DesignAsset(**data)


class TestTableExistence:
    TABLES = {
        "design_assets",
        "design_asset_lods",
        "pbr_material_assets",
        "material_asset_bindings",
    }

    def test_tables_exist(self, engine):
        names = set(inspect(engine).get_table_names())
        assert self.TABLES <= names

    def test_design_assets_key_columns(self, engine):
        cols = {c["name"] for c in inspect(engine).get_columns("design_assets")}
        assert {
            "code",
            "content_version",
            "status",
            "license_status",
            "quality_status",
            "width_mm",
            "tenant_id",
            "version",
        } <= cols

    def test_lod_fk_and_unique(self, engine):
        fks = inspect(engine).get_foreign_keys("design_asset_lods")
        assert any(fk["referred_table"] == "design_assets" for fk in fks)
        uniques = inspect(engine).get_unique_constraints("design_asset_lods")
        cols = {tuple(u["column_names"]) for u in uniques}
        assert (
            "tenant_id",
            "design_asset_id",
            "purpose",
            "content_version",
        ) in cols

    def test_binding_fk_to_sku_and_pbr(self, engine):
        fks = inspect(engine).get_foreign_keys("material_asset_bindings")
        referred = {fk["referred_table"] for fk in fks}
        assert "materials_skus" in referred
        assert "pbr_material_assets" in referred


def test_design_asset_code_unique_per_tenant(db_session: Session) -> None:
    db_session.add(_design_asset(code="sofa"))
    db_session.commit()
    db_session.add(_design_asset(code="sofa"))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_design_asset_same_code_other_tenant_ok(db_session: Session) -> None:
    db_session.add(_design_asset(code="sofa", tenant_id="tenant-a"))
    db_session.add(_design_asset(code="sofa", tenant_id="tenant-b"))
    db_session.commit()


def test_lod_unique_purpose_version(db_session: Session) -> None:
    asset = _design_asset()
    db_session.add(asset)
    db_session.flush()
    db_session.add(
        DesignAssetLod(
            id=str(uuid4()),
            tenant_id=TENANT,
            design_asset_id=asset.id,
            purpose=LOD_PURPOSE_PREVIEW,
            format="glb",
            content_version="v1",
            uri="https://example.com/a.glb",
            quality_status=QUALITY_STATUS_PENDING,
        )
    )
    db_session.commit()
    db_session.add(
        DesignAssetLod(
            id=str(uuid4()),
            tenant_id=TENANT,
            design_asset_id=asset.id,
            purpose=LOD_PURPOSE_PREVIEW,
            format="glb",
            content_version="v1",
            uri="https://example.com/b.glb",
            quality_status=QUALITY_STATUS_PENDING,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()


def _seed_sku(db_session: Session, *, tenant_id: str = TENANT) -> MaterialSku:
    category = MaterialCategory(
        id=str(uuid4()), tenant_id=tenant_id, code="cat", name="分类"
    )
    brand = MaterialBrand(
        id=str(uuid4()), tenant_id=tenant_id, code="br", name="品牌"
    )
    product = MaterialProduct(
        id=str(uuid4()),
        tenant_id=tenant_id,
        category_id=category.id,
        brand_id=brand.id,
        code="prod",
        name="产品",
    )
    sku = MaterialSku(
        id=str(uuid4()),
        tenant_id=tenant_id,
        product_id=product.id,
        code="sku-1",
        name="SKU",
        unit="m2",
    )
    db_session.add_all([category, brand, product, sku])
    db_session.flush()
    return sku


def test_only_one_active_primary_binding(db_session: Session) -> None:
    sku = _seed_sku(db_session)
    pbr_a = PbrMaterialAsset(
        id=str(uuid4()),
        tenant_id=TENANT,
        code="pbr-a",
        name="A",
        semantic_category="floor",
        content_version="v1",
        status="draft",
        license_status="unverified",
        quality_status="pending",
    )
    pbr_b = PbrMaterialAsset(
        id=str(uuid4()),
        tenant_id=TENANT,
        code="pbr-b",
        name="B",
        semantic_category="floor",
        content_version="v1",
        status="draft",
        license_status="unverified",
        quality_status="pending",
    )
    db_session.add_all([pbr_a, pbr_b])
    db_session.flush()
    db_session.add(
        MaterialAssetBinding(
            id=str(uuid4()),
            tenant_id=TENANT,
            material_sku_id=sku.id,
            pbr_material_asset_id=pbr_a.id,
            status="active",
            is_primary=True,
        )
    )
    db_session.commit()
    db_session.add(
        MaterialAssetBinding(
            id=str(uuid4()),
            tenant_id=TENANT,
            material_sku_id=sku.id,
            pbr_material_asset_id=pbr_b.id,
            status="active",
            is_primary=True,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
