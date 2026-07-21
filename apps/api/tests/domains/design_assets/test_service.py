"""DesignAssetCatalogService activation gates and tenant isolation."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.domains.design_assets.constants import (
    ASSET_STATUS_ACTIVE,
    LICENSE_STATUS_VERIFIED,
    LOD_PURPOSE_PREVIEW,
    LOD_PURPOSE_RENDER,
    QUALITY_STATUS_PASSED,
)
from app.domains.design_assets.schemas import (
    DesignAssetCreate,
    DesignAssetLodCreate,
    MaterialAssetBindingCreate,
    PbrMaterialAssetCreate,
)
from app.domains.design_assets.service import (
    DesignAssetActivationError,
    DesignAssetCatalogService,
    DesignAssetNotFoundError,
    MaterialBindingError,
    PbrMaterialAssetNotFoundError,
)
from app.domains.identity.base import _AuditedBase
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialSku,
)

TENANT_A = "tenant-a"
TENANT_B = "tenant-b"


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")

    def _fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    event.listen(engine, "connect", _fk)
    _AuditedBase.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _svc(db: Session) -> DesignAssetCatalogService:
    return DesignAssetCatalogService(db)


def _make_sku(db: Session, *, tenant_id: str) -> MaterialSku:
    category = MaterialCategory(
        id=str(uuid4()), tenant_id=tenant_id, code="c", name="c"
    )
    brand = MaterialBrand(id=str(uuid4()), tenant_id=tenant_id, code="b", name="b")
    product = MaterialProduct(
        id=str(uuid4()),
        tenant_id=tenant_id,
        category_id=category.id,
        brand_id=brand.id,
        code="p",
        name="p",
    )
    sku = MaterialSku(
        id=str(uuid4()),
        tenant_id=tenant_id,
        product_id=product.id,
        code="sku",
        name="sku",
        unit="m2",
    )
    db.add_all([category, brand, product, sku])
    db.flush()
    return sku


def _ready_design_asset(
    svc: DesignAssetCatalogService,
    db: Session,
    tenant_id: str,
    *,
    code: str = "sofa",
):
    asset = svc.create_design_asset(
        tenant_id=tenant_id,
        data=DesignAssetCreate(
            code=code,
            name="沙发",
            semantic_category="sofa",
            asset_kind="furniture",
            content_version="v1",
            source_uri="https://example.com/sofa.glb",
            source_registry="test",
            width_mm=2200,
            depth_mm=900,
            height_mm=800,
            canonical_frame_version=1,
            source_to_canonical_matrix_json=[
                1.0,
                0.0,
                0.0,
                0.0,
                0.0,
                1.0,
                0.0,
                0.0,
                0.0,
                0.0,
                1.0,
                0.0,
                0.0,
                0.0,
                0.0,
                1.0,
            ],
            canonical_bounds_json={
                "min_m": {"x": -1.1, "y": 0.0, "z": -0.45},
                "max_m": {"x": 1.1, "y": 0.8, "z": 0.45},
            },
            canonical_forward_axis="+Z",
            license_status=LICENSE_STATUS_VERIFIED,
            license_name="CC0",
            quality_status=QUALITY_STATUS_PASSED,
        ),
    )
    for purpose in (LOD_PURPOSE_PREVIEW, LOD_PURPOSE_RENDER):
        svc.add_design_asset_lod(
            tenant_id=tenant_id,
            design_asset_id=asset.id,
            data=DesignAssetLodCreate(
                purpose=purpose,
                content_version="v1",
                uri=f"https://example.com/sofa-{purpose}.glb",
                content_hash="a" * 64,
                byte_size=128,
                quality_status=QUALITY_STATUS_PASSED,
            ),
        )
    db.flush()
    return asset


def test_draft_not_visible_to_active_resolver(db_session: Session) -> None:
    svc = _svc(db_session)
    asset = svc.create_design_asset(
        tenant_id=TENANT_A,
        data=DesignAssetCreate(
            code="sofa",
            name="沙发",
            semantic_category="sofa",
            asset_kind="furniture",
            content_version="v1",
        ),
    )
    db_session.commit()
    with pytest.raises(DesignAssetNotFoundError):
        svc.get_design_asset(tenant_id=TENANT_A, asset_id=asset.id)
    assert svc.list_active_design_assets(tenant_id=TENANT_A) == []
    # 管理读取仍可用
    loaded = svc.get_design_asset(
        tenant_id=TENANT_A, asset_id=asset.id, include_non_active=True
    )
    assert loaded.id == asset.id


def test_cross_tenant_lookup_is_not_found(db_session: Session) -> None:
    svc = _svc(db_session)
    asset = _ready_design_asset(svc, db_session, TENANT_A)
    svc.activate_design_asset(tenant_id=TENANT_A, asset_id=asset.id)
    db_session.commit()
    with pytest.raises(DesignAssetNotFoundError):
        svc.get_design_asset(tenant_id=TENANT_B, asset_id=asset.id)


def test_activate_design_asset_requires_full_gate(db_session: Session) -> None:
    from sqlalchemy import select

    from app.domains.design_assets.models import DesignAssetLod

    svc = _svc(db_session)
    incomplete = svc.create_design_asset(
        tenant_id=TENANT_A,
        data=DesignAssetCreate(
            code="incomplete",
            name="未齐备",
            semantic_category="sofa",
            asset_kind="furniture",
            content_version="v1",
            source_uri="https://example.com/incomplete.glb",
        ),
    )
    with pytest.raises(DesignAssetActivationError) as exc:
        svc.activate_design_asset(tenant_id=TENANT_A, asset_id=incomplete.id)
    assert exc.value.code == "license_not_verified"

    ready = _ready_design_asset(svc, db_session, TENANT_A)
    lod = db_session.scalar(
        select(DesignAssetLod).where(
            DesignAssetLod.design_asset_id == ready.id,
            DesignAssetLod.purpose == LOD_PURPOSE_RENDER,
        )
    )
    assert lod is not None
    lod.content_hash = "not-a-sha256"
    db_session.flush()
    with pytest.raises(DesignAssetActivationError) as exc2:
        svc.activate_design_asset(tenant_id=TENANT_A, asset_id=ready.id)
    assert exc2.value.code == "lod_hash_invalid"


def test_activate_design_asset_success(db_session: Session) -> None:
    svc = _svc(db_session)
    asset = _ready_design_asset(svc, db_session, TENANT_A)
    activated = svc.activate_design_asset(tenant_id=TENANT_A, asset_id=asset.id)
    assert activated.status == ASSET_STATUS_ACTIVE
    assert svc.get_design_asset(tenant_id=TENANT_A, asset_id=asset.id).id == asset.id


def test_pbr_activation_and_sku_resolve(db_session: Session) -> None:
    svc = _svc(db_session)
    sku = _make_sku(db_session, tenant_id=TENANT_A)
    pbr = svc.create_pbr_material_asset(
        tenant_id=TENANT_A,
        data=PbrMaterialAssetCreate(
            code="oak-floor",
            name="橡木地板",
            semantic_category="flooring",
            content_version="v1",
            semantic_tags=["浅木", "哑光"],
            base_color_uri="https://example.com/base.png",
            texture_set_hash="b" * 64,
            physical_width_mm=600,
            physical_height_mm=120,
            license_status=LICENSE_STATUS_VERIFIED,
            license_name="internal",
            quality_status=QUALITY_STATUS_PASSED,
            render_params_json={
                "roughness": 0.4,
                "texture_files": {
                    "base_color": {
                        "sha256": "a" * 64,
                        "byte_size": 1024,
                        "license_id": "internal",
                        "quality_version": "v1",
                    }
                },
            },
        ),
    )
    assert pbr.semantic_category == "flooring"
    assert pbr.semantic_tags_json == ["浅木", "哑光"]
    svc.activate_pbr_material_asset(tenant_id=TENANT_A, asset_id=pbr.id)
    svc.bind_sku_to_pbr(
        tenant_id=TENANT_A,
        data=MaterialAssetBindingCreate(
            material_sku_id=sku.id,
            pbr_material_asset_id=pbr.id,
            is_primary=True,
        ),
    )
    db_session.commit()
    resolved = svc.resolve_pbr_for_sku(tenant_id=TENANT_A, material_sku_id=sku.id)
    assert resolved is not None
    assert resolved.id == pbr.id
    assert svc.resolve_pbr_for_sku(tenant_id=TENANT_B, material_sku_id=sku.id) is None


def test_cannot_bind_cross_tenant_sku(db_session: Session) -> None:
    svc = _svc(db_session)
    sku_b = _make_sku(db_session, tenant_id=TENANT_B)
    pbr = svc.create_pbr_material_asset(
        tenant_id=TENANT_A,
        data=PbrMaterialAssetCreate(
            code="oak",
            name="oak",
            semantic_category="floor",
            content_version="v1",
        ),
    )
    with pytest.raises(MaterialBindingError) as exc:
        svc.bind_sku_to_pbr(
            tenant_id=TENANT_A,
            data=MaterialAssetBindingCreate(
                material_sku_id=sku_b.id,
                pbr_material_asset_id=pbr.id,
                is_primary=True,
            ),
        )
    assert exc.value.code == "sku_not_found"


def test_duplicate_primary_binding_rejected(db_session: Session) -> None:
    svc = _svc(db_session)
    sku = _make_sku(db_session, tenant_id=TENANT_A)
    pbr1 = svc.create_pbr_material_asset(
        tenant_id=TENANT_A,
        data=PbrMaterialAssetCreate(
            code="a", name="a", semantic_category="floor", content_version="v1"
        ),
    )
    pbr2 = svc.create_pbr_material_asset(
        tenant_id=TENANT_A,
        data=PbrMaterialAssetCreate(
            code="b", name="b", semantic_category="floor", content_version="v1"
        ),
    )
    svc.bind_sku_to_pbr(
        tenant_id=TENANT_A,
        data=MaterialAssetBindingCreate(
            material_sku_id=sku.id,
            pbr_material_asset_id=pbr1.id,
            is_primary=True,
        ),
    )
    with pytest.raises(MaterialBindingError) as exc:
        svc.bind_sku_to_pbr(
            tenant_id=TENANT_A,
            data=MaterialAssetBindingCreate(
                material_sku_id=sku.id,
                pbr_material_asset_id=pbr2.id,
                is_primary=True,
            ),
        )
    assert exc.value.code == "primary_binding_exists"


def test_cannot_activate_blocked_or_retired(db_session: Session) -> None:
    from app.domains.design_assets.constants import (
        ASSET_STATUS_BLOCKED,
        ASSET_STATUS_RETIRED,
    )

    svc = _svc(db_session)
    for status in (ASSET_STATUS_BLOCKED, ASSET_STATUS_RETIRED):
        asset = _ready_design_asset(svc, db_session, TENANT_A, code=f"sofa-{status}")
        asset.status = status
        db_session.flush()
        with pytest.raises(DesignAssetActivationError) as exc:
            svc.activate_design_asset(tenant_id=TENANT_A, asset_id=asset.id)
        assert exc.value.code == "status_not_activatable"


def test_empty_lod_uri_rejected_on_activate(db_session: Session) -> None:
    from sqlalchemy import select

    from app.domains.design_assets.models import DesignAssetLod

    svc = _svc(db_session)
    asset = _ready_design_asset(svc, db_session, TENANT_A)
    lod = db_session.scalar(
        select(DesignAssetLod).where(
            DesignAssetLod.design_asset_id == asset.id,
            DesignAssetLod.purpose == LOD_PURPOSE_PREVIEW,
        )
    )
    assert lod is not None
    lod.uri = "   "
    db_session.flush()
    with pytest.raises(DesignAssetActivationError) as exc:
        svc.activate_design_asset(tenant_id=TENANT_A, asset_id=asset.id)
    assert exc.value.code == "lod_uri_invalid"


def test_pbr_empty_content_version_cannot_activate(db_session: Session) -> None:
    svc = _svc(db_session)
    pbr = svc.create_pbr_material_asset(
        tenant_id=TENANT_A,
        data=PbrMaterialAssetCreate(
            code="blank-version",
            name="无版本",
            semantic_category="floor",
            content_version="v1",
            base_color_uri="https://example.com/base.png",
            texture_set_hash="e" * 64,
            physical_width_mm=600,
            physical_height_mm=120,
            license_status=LICENSE_STATUS_VERIFIED,
            license_name="internal",
            quality_status=QUALITY_STATUS_PASSED,
        ),
    )
    pbr.content_version = ""
    db_session.flush()
    with pytest.raises(DesignAssetActivationError) as exc:
        svc.activate_pbr_material_asset(tenant_id=TENANT_A, asset_id=pbr.id)
    assert exc.value.code == "content_version_missing"


def test_resolver_shares_activation_integrity_checks(db_session: Session) -> None:
    svc = _svc(db_session)
    asset = _ready_design_asset(svc, db_session, TENANT_A)
    svc.activate_design_asset(tenant_id=TENANT_A, asset_id=asset.id)
    db_session.commit()
    assert svc.get_design_asset(tenant_id=TENANT_A, asset_id=asset.id).id == asset.id

    asset.width_mm = None
    db_session.commit()
    with pytest.raises(DesignAssetNotFoundError):
        svc.get_design_asset(tenant_id=TENANT_A, asset_id=asset.id)
    assert svc.list_active_design_assets(tenant_id=TENANT_A) == []

    sku = _make_sku(db_session, tenant_id=TENANT_A)
    pbr = svc.create_pbr_material_asset(
        tenant_id=TENANT_A,
        data=PbrMaterialAssetCreate(
            code="oak-floor-2",
            name="橡木地板",
            semantic_category="floor",
            content_version="v1",
            base_color_uri="https://example.com/base.png",
            texture_set_hash="d" * 64,
            physical_width_mm=600,
            physical_height_mm=120,
            license_status=LICENSE_STATUS_VERIFIED,
            license_name="internal",
            quality_status=QUALITY_STATUS_PASSED,
            render_params_json={
                "texture_files": {
                    "base_color": {
                        "sha256": "c" * 64,
                        "byte_size": 2048,
                        "license_id": "internal",
                        "quality_version": "v1",
                    }
                },
            },
        ),
    )
    svc.activate_pbr_material_asset(tenant_id=TENANT_A, asset_id=pbr.id)
    svc.bind_sku_to_pbr(
        tenant_id=TENANT_A,
        data=MaterialAssetBindingCreate(
            material_sku_id=sku.id,
            pbr_material_asset_id=pbr.id,
            is_primary=True,
        ),
    )
    db_session.commit()
    assert svc.resolve_pbr_for_sku(tenant_id=TENANT_A, material_sku_id=sku.id) is not None

    pbr.physical_width_mm = None
    db_session.commit()
    assert svc.resolve_pbr_for_sku(tenant_id=TENANT_A, material_sku_id=sku.id) is None
    with pytest.raises(PbrMaterialAssetNotFoundError):
        svc.get_pbr_material_asset(tenant_id=TENANT_A, asset_id=pbr.id)


def test_resolver_requires_current_valid_lods(db_session: Session) -> None:
    from sqlalchemy import select

    from app.domains.design_assets.constants import QUALITY_STATUS_FAILED
    from app.domains.design_assets.models import DesignAssetLod
    from app.domains.identity.base import now_utc

    svc = _svc(db_session)
    asset = _ready_design_asset(svc, db_session, TENANT_A)
    svc.activate_design_asset(tenant_id=TENANT_A, asset_id=asset.id)
    db_session.commit()
    assert svc.get_design_asset(tenant_id=TENANT_A, asset_id=asset.id).id == asset.id

    render_lod = db_session.scalar(
        select(DesignAssetLod).where(
            DesignAssetLod.design_asset_id == asset.id,
            DesignAssetLod.purpose == LOD_PURPOSE_RENDER,
        )
    )
    assert render_lod is not None
    render_lod.quality_status = QUALITY_STATUS_FAILED
    db_session.commit()
    with pytest.raises(DesignAssetNotFoundError):
        svc.get_design_asset(tenant_id=TENANT_A, asset_id=asset.id)
    assert svc.list_active_design_assets(tenant_id=TENANT_A) == []

    render_lod.quality_status = QUALITY_STATUS_PASSED
    render_lod.deleted_at = now_utc()
    db_session.commit()
    with pytest.raises(DesignAssetNotFoundError):
        svc.get_design_asset(tenant_id=TENANT_A, asset_id=asset.id)


def test_inactive_pbr_not_resolved(db_session: Session) -> None:
    svc = _svc(db_session)
    sku = _make_sku(db_session, tenant_id=TENANT_A)
    pbr = svc.create_pbr_material_asset(
        tenant_id=TENANT_A,
        data=PbrMaterialAssetCreate(
            code="oak",
            name="oak",
            semantic_category="floor",
            content_version="v1",
            base_color_uri="https://example.com/base.png",
            texture_set_hash="c" * 64,
            physical_width_mm=100,
            physical_height_mm=100,
            license_status=LICENSE_STATUS_VERIFIED,
            license_name="x",
            quality_status=QUALITY_STATUS_PASSED,
        ),
    )
    # 未激活即绑定
    svc.bind_sku_to_pbr(
        tenant_id=TENANT_A,
        data=MaterialAssetBindingCreate(
            material_sku_id=sku.id,
            pbr_material_asset_id=pbr.id,
            is_primary=True,
        ),
    )
    assert svc.resolve_pbr_for_sku(tenant_id=TENANT_A, material_sku_id=sku.id) is None
    with pytest.raises(PbrMaterialAssetNotFoundError):
        svc.get_pbr_material_asset(tenant_id=TENANT_A, asset_id=pbr.id)
