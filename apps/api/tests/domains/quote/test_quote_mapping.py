"""
Tests for QuoteService.map_bom_item_to_sku with price snapshot.

Covers: happy-path mapping, error cases (SKU not found, no price,
cross-tenant), snapshot immutability, and audit event verification.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.identity.models import (
    AppClient,
    IdentityAuditEvent,
    Tenant,
)
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialPriceList,
    MaterialPriceListItem,
    MaterialProduct,
    MaterialSku,
)
from app.domains.quote.models import (
    BomItem,
    QuoteImport,
    QuoteProject,
    QuoteScene,
)

TENANT_A = "test-tenant-a"
TENANT_B = "test-tenant-b"


# ---------------------------------------------------------------------------
# Mock CurrentSubject
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class MockSubject:
    identity_user_id: str = "mock-user-id"
    client_id: str = "supply-web"
    client_type: str = "web"
    tenant_id: str = TENANT_A
    membership_id: str = "mock-membership-id"


# ---------------------------------------------------------------------------
# Helpers for creating material test data directly in DB
# ---------------------------------------------------------------------------
def _create_material_data(
    session: Session,
    tenant_id: str = TENANT_A,
    sku_code: str = "SKU-MAP-001",
    sku_name: str = "Test Paint White",
    brand_name: str = "Nippon",
    unit_price: Decimal = Decimal("35.00"),
    with_price: bool = True,
) -> dict:
    """Create a full material hierarchy with optional price list item.

    Returns dict with sku_id, product_id, brand_id, category_id, price_list_id.
    """
    # Category
    cat = MaterialCategory(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code="CAT-MAP",
        name="Building Materials",
        sort_order=1,
    )
    session.add(cat)

    # Brand
    brand = MaterialBrand(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code="BR-MAP",
        name=brand_name,
        status="active",
    )
    session.add(brand)

    # Product
    product = MaterialProduct(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code="PROD-MAP",
        name="Interior Paint",
        category_id=cat.id,
        brand_id=brand.id,
        status="active",
    )
    session.add(product)

    # SKU
    sku = MaterialSku(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code=sku_code,
        name=sku_name,
        product_id=product.id,
        unit="piece",
        status="active",
    )
    session.add(sku)

    price_list_id = None
    if with_price:
        today = date.today()
        # Price list
        pl = MaterialPriceList(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code="PL-MAP",
            name="Default Price List",
            effective_from=today,
            effective_to=None,
            status="published",
        )
        session.add(pl)

        # Price list item
        pli = MaterialPriceListItem(
            id=str(uuid4()),
            tenant_id=tenant_id,
            price_list_id=pl.id,
            sku_id=sku.id,
            unit_price=unit_price,
            currency="CNY",
        )
        session.add(pli)
        price_list_id = pl.id

    session.flush()
    return {
        "sku_id": sku.id,
        "product_id": product.id,
        "brand_id": brand.id,
        "category_id": cat.id,
        "price_list_id": price_list_id,
    }


# ---------------------------------------------------------------------------
# Helpers for creating quote test data
# ---------------------------------------------------------------------------
def _make_subject(tenant_id: str = TENANT_A) -> MockSubject:
    return MockSubject(tenant_id=tenant_id)


def _create_project_with_bom(
    service,  # QuoteService
    code: str = "Q-MAP",
    mapped: bool = False,
    tenant_id: str = TENANT_A,
) -> dict:
    """Create a project + active import + scene + a single unmapped (or mapped) bom item.

    Returns dict with project_id, import_id, scene_id, bom_id.
    """
    db = service.db_session
    subject = _make_subject(tenant_id)

    project = QuoteProject(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code=code,
        name=f"Project {code}",
        client_name=f"Client {code}",
        address="Address",
        status="active",
        created_by=subject.identity_user_id,
        updated_by=subject.identity_user_id,
    )
    db.add(project)
    db.flush()

    imp = QuoteImport(
        id=str(uuid4()),
        tenant_id=tenant_id,
        quote_project_id=project.id,
        idempotency_key=f"idem-{code}-v1",
        status="active",
        protocol_version="1.0",
        plugin_version="2.0",
        su_version="2025.1",
        created_by=subject.identity_user_id,
        updated_by=subject.identity_user_id,
    )
    db.add(imp)
    db.flush()

    scene = QuoteScene(
        id=str(uuid4()),
        tenant_id=tenant_id,
        import_id=imp.id,
        code="test_scene",
        name="Test Scene",
        area_m2=Decimal("10.00"),
        sort_order=1,
        created_by=subject.identity_user_id,
        updated_by=subject.identity_user_id,
    )
    db.add(scene)
    db.flush()

    # Create a bom item: mapped or unmapped
    bom = BomItem(
        id=str(uuid4()),
        tenant_id=tenant_id,
        scene_id=scene.id,
        import_id=imp.id,
        surface_type="wall",
        material_tag="test_material",
        quantity=Decimal("100.0"),
        unit="m2",
        mapped_sku_id="sku-preexisting" if mapped else None,
        sku_code_snapshot="PT-OLD" if mapped else None,
        sku_name_snapshot="Old Paint" if mapped else None,
        brand_name_snapshot="Old Brand" if mapped else None,
        unit_price_snapshot=Decimal("20.00") if mapped else None,
        price_list_id_snapshot="pl-old" if mapped else None,
        created_by=subject.identity_user_id,
        updated_by=subject.identity_user_id,
    )
    db.add(bom)
    db.flush()

    return {
        "project_id": project.id,
        "import_id": imp.id,
        "scene_id": scene.id,
        "bom_id": bom.id,
    }


# ===================================================================
# Fixtures
# ===================================================================
@pytest.fixture
def db_session() -> Session:
    """SQLite in-memory database with all identity + quote + material tables."""
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as session:
        _seed_test_data(session)
        yield session


def _seed_test_data(session: Session) -> None:
    """Create test tenants and identity records needed for audit."""
    for t_id in [TENANT_A, TENANT_B]:
        existing = session.get(Tenant, t_id)
        if existing is None:
            session.add(
                Tenant(
                    id=t_id,
                    code=t_id,
                    name=f"Test Tenant {t_id}",
                    status="active",
                )
            )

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


@pytest.fixture
def service(db_session: Session):
    from app.domains.quote.service import QuoteService

    return QuoteService(db_session=db_session)


# ===================================================================
# Map SKU - Happy Path
# ===================================================================
class TestMapBomItemToSku:
    def test_map_sku_writes_snapshot_fields(self, service):
        """Verify snapshot fields are written on successful SKU mapping."""
        # Create material data with price
        mat = _create_material_data(service.db_session, TENANT_A)
        # Create quote data with unmapped bom
        quote = _create_project_with_bom(service, "Q-MAP-OK", mapped=False)

        result = service.map_bom_item_to_sku(
            TENANT_A, quote["project_id"], quote["bom_id"], mat["sku_id"],
            _make_subject(),
        )

        # Verify response
        assert result["mapped_sku_id"] == mat["sku_id"]
        assert result["sku_code_snapshot"] == "SKU-MAP-001"
        assert result["sku_name_snapshot"] == "Test Paint White"
        assert result["brand_name_snapshot"] == "Nippon"
        assert result["unit_price_snapshot"] == Decimal("35.00")
        assert result["subtotal"] == Decimal("3500.00")  # 100 * 35

        # Verify DB state
        db = service.db_session
        bom = db.scalar(select(BomItem).where(BomItem.id == quote["bom_id"]))
        assert bom.mapped_sku_id == mat["sku_id"]
        assert bom.sku_code_snapshot == "SKU-MAP-001"
        assert bom.sku_name_snapshot == "Test Paint White"
        assert bom.brand_name_snapshot == "Nippon"
        assert bom.unit_price_snapshot == Decimal("35.00")
        assert bom.price_list_id_snapshot == mat["price_list_id"]
        assert bom.updated_by == "mock-user-id"

    def test_map_sku_overwrites_existing_mapping(self, service):
        """Mapping a SKU overwrites any pre-existing snapshot fields."""
        mat = _create_material_data(service.db_session, TENANT_A,
                                     sku_code="SKU-NEW", sku_name="New Paint",
                                     brand_name="New Brand")
        quote = _create_project_with_bom(service, "Q-OVERWRITE", mapped=True)

        result = service.map_bom_item_to_sku(
            TENANT_A, quote["project_id"], quote["bom_id"], mat["sku_id"],
            _make_subject(),
        )

        assert result["mapped_sku_id"] == mat["sku_id"]
        assert result["sku_code_snapshot"] == "SKU-NEW"
        assert result["sku_name_snapshot"] == "New Paint"
        assert result["brand_name_snapshot"] == "New Brand"


# ===================================================================
# Error Cases
# ===================================================================
class TestMapBomItemToSkuErrors:
    def test_sku_not_found(self, service):
        """Non-existent SKU raises SkuNotFoundError."""
        quote = _create_project_with_bom(service, "Q-NOSKU")

        from app.domains.material.errors import SkuNotFoundError

        with pytest.raises(SkuNotFoundError):
            service.map_bom_item_to_sku(
                TENANT_A, quote["project_id"], quote["bom_id"],
                "nonexistent-sku-id", _make_subject(),
            )

    def test_sku_no_current_price(self, service):
        """SKU exists but has no published price list item."""
        # Create SKU without price
        mat = _create_material_data(service.db_session, TENANT_A, with_price=False)
        quote = _create_project_with_bom(service, "Q-NOPRICE")

        from app.domains.quote.errors import PriceNotAvailableError

        with pytest.raises(PriceNotAvailableError) as exc_info:
            service.map_bom_item_to_sku(
                TENANT_A, quote["project_id"], quote["bom_id"], mat["sku_id"],
                _make_subject(),
            )
        assert mat["sku_id"] in str(exc_info.value)

    def test_cross_tenant_sku_not_found(self, service):
        """SKU in tenant B should not be found when querying as tenant A."""
        mat = _create_material_data(service.db_session, TENANT_B)
        quote = _create_project_with_bom(service, "Q-XTENANT", tenant_id=TENANT_A)

        from app.domains.material.errors import SkuNotFoundError

        with pytest.raises(SkuNotFoundError):
            service.map_bom_item_to_sku(
                TENANT_A, quote["project_id"], quote["bom_id"], mat["sku_id"],
                _make_subject(),
            )

    def test_bom_item_not_found(self, service):
        """Non-existent BoM item raises BomItemNotFoundError."""
        from app.domains.quote.errors import BomItemNotFoundError

        with pytest.raises(BomItemNotFoundError):
            service.map_bom_item_to_sku(
                TENANT_A, "some-quote-id", "nonexistent-bom-id",
                "some-sku-id", _make_subject(),
            )

    def test_quote_not_found(self, service):
        """Non-existent quote project raises QuoteNotFoundError."""
        # Create a valid bom item first
        quote = _create_project_with_bom(service, "Q-NOQUOTE")
        mat = _create_material_data(service.db_session, TENANT_A)

        from app.domains.quote.errors import QuoteNotFoundError

        with pytest.raises(QuoteNotFoundError):
            service.map_bom_item_to_sku(
                TENANT_A, "nonexistent-quote-id", quote["bom_id"], mat["sku_id"],
                _make_subject(),
            )

    def test_bom_item_wrong_quote(self, service):
        """BoM item from project A should not be mappable via project B."""
        quote_a = _create_project_with_bom(service, "Q-A", mapped=False, tenant_id=TENANT_A)
        quote_b = _create_project_with_bom(service, "Q-B", mapped=False, tenant_id=TENANT_A)
        mat = _create_material_data(service.db_session, TENANT_A)

        from app.domains.quote.errors import BomItemNotFoundError

        # Try to map bom from project A through project B's quote_id
        with pytest.raises(BomItemNotFoundError):
            service.map_bom_item_to_sku(
                TENANT_A, quote_b["project_id"], quote_a["bom_id"], mat["sku_id"],
                _make_subject(),
            )


# ===================================================================
# Snapshot Immutability
# ===================================================================
class TestSnapshotImmutability:
    def test_price_snapshot_unchanged_after_price_update(self, service):
        """After mapping, changing the SKU's price should not affect the snapshot."""
        # Create material with initial price
        mat = _create_material_data(service.db_session, TENANT_A,
                                     unit_price=Decimal("35.00"))
        quote = _create_project_with_bom(service, "Q-IMMUT")

        # Map SKU
        service.map_bom_item_to_sku(
            TENANT_A, quote["project_id"], quote["bom_id"], mat["sku_id"],
            _make_subject(),
        )

        # Change the SKU's price in the price list item
        db = service.db_session
        pli = db.scalar(
            select(MaterialPriceListItem).where(
                MaterialPriceListItem.sku_id == mat["sku_id"],
                MaterialPriceListItem.tenant_id == TENANT_A,
            )
        )
        pli.unit_price = Decimal("999.00")
        db.flush()

        # Also add a newer price list item to simulate price change
        today = date.today()
        new_pl = MaterialPriceList(
            id=str(uuid4()),
            tenant_id=TENANT_A,
            code="PL-NEWER",
            name="Newer Price List",
            effective_from=today,
            effective_to=None,
            status="published",
        )
        db.add(new_pl)
        db.flush()
        new_pli = MaterialPriceListItem(
            id=str(uuid4()),
            tenant_id=TENANT_A,
            price_list_id=new_pl.id,
            sku_id=mat["sku_id"],
            unit_price=Decimal("888.00"),
            currency="CNY",
        )
        db.add(new_pli)
        db.flush()

        # Verify snapshot unchanged
        bom = db.scalar(select(BomItem).where(BomItem.id == quote["bom_id"]))
        assert bom.unit_price_snapshot == Decimal("35.00")
        assert bom.price_list_id_snapshot == mat["price_list_id"]

        # Verify get_current_price now returns the new price, confirming
        # the snapshot is truly immutable
        from app.domains.material.service import MaterialService

        mat_svc = MaterialService(db)
        new_price = mat_svc.get_current_price(mat["sku_id"], TENANT_A)
        assert new_price is not None
        assert new_price[0] == Decimal("888.00")  # newer price


# ===================================================================
# Audit
# ===================================================================
class TestMapSkuAudit:
    def test_map_sku_writes_audit_event(self, service):
        """Verify quote.bom.map_sku audit event is recorded."""
        mat = _create_material_data(service.db_session, TENANT_A)
        quote = _create_project_with_bom(service, "Q-AUDIT-MAP")

        service.map_bom_item_to_sku(
            TENANT_A, quote["project_id"], quote["bom_id"], mat["sku_id"],
            _make_subject(),
        )
        service.db_session.flush()

        events = service.db_session.scalars(
            select(IdentityAuditEvent).where(
                IdentityAuditEvent.target_id == quote["bom_id"],
                IdentityAuditEvent.action == "quote.bom.map_sku",
            )
        ).all()
        assert len(events) == 1
        event = events[0]
        assert event.target_type == "quote_bom_item"
        assert event.tenant_id == TENANT_A
        assert event.identity_user_id == "mock-user-id"


# ===================================================================
# Cross-tenant bom access
# ===================================================================
class TestMapCrossTenantBom:
    def test_bom_in_other_tenant_not_accessible(self, service):
        """BoM item in tenant B should not be found by tenant A."""
        from app.domains.quote.errors import BomItemNotFoundError

        quote_b = _create_project_with_bom(service, "Q-BBOM", tenant_id=TENANT_B)
        mat = _create_material_data(service.db_session, TENANT_A)

        with pytest.raises(BomItemNotFoundError):
            service.map_bom_item_to_sku(
                TENANT_A, quote_b["project_id"], quote_b["bom_id"],
                mat["sku_id"], _make_subject(),
            )
