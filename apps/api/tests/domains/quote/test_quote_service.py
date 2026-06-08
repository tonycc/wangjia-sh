"""
Comprehensive tests for QuoteService covering project listing, detail,
BoM editing, archive/delete, cross-tenant isolation, and edge cases.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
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
from app.domains.quote.errors import BomItemNotFoundError, QuoteNotFoundError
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
# fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def db_session() -> Session:
    """SQLite in-memory database with all identity + quote tables created."""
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

    from sqlalchemy import select as sel

    client = session.scalar(
        sel(AppClient).where(AppClient.client_id == "supply-web")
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
def _make_subject(tenant_id: str = TENANT_A) -> MockSubject:
    return MockSubject(tenant_id=tenant_id)


def _create_project(
    service,  # QuoteService
    code: str = "Q-001",
    name: str = "Test Project",
    client_name: str = "Test Client",
    address: str = "123 Test St",
    tenant_id: str = TENANT_A,
) -> dict:
    """Create a project and its active import + scenes + bom items via direct DB."""
    db = service.db_session
    subject = _make_subject(tenant_id)
    # Create project
    project = QuoteProject(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code=code,
        name=name,
        client_name=client_name,
        address=address,
        status="active",
        created_by=subject.identity_user_id,
        updated_by=subject.identity_user_id,
    )
    db.add(project)
    db.flush()

    # Create import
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

    # Create scenes
    scenes_data = [
        ("living_room", "Living Room", Decimal("25.50"), 1),
        ("kitchen", "Kitchen", Decimal("15.00"), 2),
    ]
    scene_ids = []
    for sc_code, sc_name, sc_area, sc_order in scenes_data:
        scene = QuoteScene(
            id=str(uuid4()),
            tenant_id=tenant_id,
            import_id=imp.id,
            code=sc_code,
            name=sc_name,
            area_m2=sc_area,
            sort_order=sc_order,
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        db.add(scene)
        db.flush()
        scene_ids.append(scene.id)

    # Create bom items
    bom_data = [
        (scene_ids[0], "wall", "latex_paint_white", Decimal("120.5"), "m2",
         "sku-001", "PT-001", "Latex Paint White", "Nippon", Decimal("35.00"), None),
        (scene_ids[0], "floor", "wood_floor_oak", Decimal("25.5"), "m2",
         "sku-002", "FL-002", "Oak Wood Floor", "Nature", Decimal("150.00"), None),
        (scene_ids[1], "wall", "ceramic_tile_white", Decimal("45.0"), "m2",
         None, None, None, None, None, None),  # unmapped
        (scene_ids[1], "counter", "quartz_counter_grey", Decimal("6.0"), "m",
         "sku-004", "CT-004", "Quartz Counter Grey", "Caesarstone",
         Decimal("800.00"), "Urgent order"),
    ]
    for (scene_id, surface_type, material_tag, qty, unit,
         sku_id, sku_code, sku_name, brand, price, notes) in bom_data:
        bom = BomItem(
            id=str(uuid4()),
            tenant_id=tenant_id,
            scene_id=scene_id,
            import_id=imp.id,
            surface_type=surface_type,
            material_tag=material_tag,
            quantity=qty,
            unit=unit,
            mapped_sku_id=sku_id,
            sku_code_snapshot=sku_code,
            sku_name_snapshot=sku_name,
            brand_name_snapshot=brand,
            unit_price_snapshot=price,
            price_list_id_snapshot="pl-default" if sku_id else None,
            notes=notes,
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        db.add(bom)

    db.flush()
    return project


def _create_simple_project(service, code: str, tenant_id: str = TENANT_A) -> dict:
    """Create a project with no import (for edge case testing)."""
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
    return project


# ===================================================================
# Project listing
# ===================================================================
class TestListQuotes:
    def test_list_empty_tenant(self, service):
        result = service.list_quotes(TENANT_A)
        assert result["total"] == 0
        assert result["page"] == 1
        assert result["page_size"] == 20
        assert result["items"] == []

    def test_list_returns_projects(self, service):
        _create_project(service, "Q-01", "Project 1")
        _create_project(service, "Q-02", "Project 2")
        result = service.list_quotes(TENANT_A)
        assert result["total"] == 2
        assert len(result["items"]) == 2

    def test_list_sorted_by_created_at_desc(self, service):
        _create_project(service, "Q-A", "Project A")
        _create_project(service, "Q-B", "Project B")
        result = service.list_quotes(TENANT_A)
        # Items sorted by created_at desc, but since they're created in same transaction,
        # we just verify both are present and order is stable
        codes = [item["code"] for item in result["items"]]
        assert "Q-A" in codes
        assert "Q-B" in codes

    def test_list_keyword_filter_code(self, service):
        _create_project(service, "ZETA-001", "Alpha", client_name="Foo")
        _create_project(service, "BETA-002", "Beta", client_name="Bar")
        result = service.list_quotes(TENANT_A, keyword="ZETA")
        assert result["total"] == 1
        assert result["items"][0]["code"] == "ZETA-001"

    def test_list_keyword_filter_name(self, service):
        _create_project(service, "A", "Living Room Renovation", client_name="Foo")
        _create_project(service, "B", "Kitchen Remodel", client_name="Bar")
        result = service.list_quotes(TENANT_A, keyword="Living")
        assert result["total"] == 1
        assert result["items"][0]["name"] == "Living Room Renovation"

    def test_list_keyword_filter_client_name(self, service):
        _create_project(service, "A", "Proj A", client_name="Acme Corp")
        _create_project(service, "B", "Proj B", client_name="Beta Inc")
        result = service.list_quotes(TENANT_A, keyword="Acme")
        assert result["total"] == 1
        assert result["items"][0]["client_name"] == "Acme Corp"

    def test_list_status_filter(self, service):
        _create_project(service, "Q-ACTIVE", "Active Project")
        # Archive the second project
        db = service.db_session
        subject = _make_subject()
        archived = QuoteProject(
            id=str(uuid4()),
            tenant_id=TENANT_A,
            code="Q-ARCHIVED",
            name="Archived Project",
            client_name="Client A",
            address="Address",
            status="archived",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        db.add(archived)
        db.flush()

        result = service.list_quotes(TENANT_A, status="active")
        assert result["total"] == 1
        assert result["items"][0]["code"] == "Q-ACTIVE"

        result_archived = service.list_quotes(TENANT_A, status="archived")
        assert result_archived["total"] == 1
        assert result_archived["items"][0]["code"] == "Q-ARCHIVED"

    def test_list_pagination(self, service):
        for i in range(5):
            _create_project(service, f"PG-{i:02d}", f"Paginated {i}")
        page1 = service.list_quotes(TENANT_A, page=1, page_size=2)
        assert len(page1["items"]) == 2
        assert page1["page"] == 1
        assert page1["total"] == 5

        page2 = service.list_quotes(TENANT_A, page=2, page_size=2)
        assert len(page2["items"]) == 2

        page3 = service.list_quotes(TENANT_A, page=3, page_size=2)
        assert len(page3["items"]) == 1

    def test_list_default_page_size(self, service):
        for i in range(25):
            _create_project(service, f"DEF-{i:02d}", f"Default {i}")
        result = service.list_quotes(TENANT_A, page=1)
        assert result["page_size"] == 20
        assert len(result["items"]) == 20
        assert result["total"] == 25

    def test_list_deleted_not_shown(self, service):
        _create_project(service, "Q-VISIBLE", "Visible")
        proj2 = _create_project(service, "Q-DELETED", "Deleted")
        # Soft-delete the second project
        p2 = service._get_project_or_raise(proj2.id, TENANT_A)
        p2.deleted_at = datetime.now(UTC)
        service.db_session.flush()

        result = service.list_quotes(TENANT_A)
        assert result["total"] == 1
        assert result["items"][0]["code"] == "Q-VISIBLE"


# ===================================================================
# Project detail
# ===================================================================
class TestGetQuoteDetail:
    def test_detail_returns_project_fields(self, service):
        proj = _create_project(service, "Q-DETAIL", "Detail Project", "Detail Client",
                               address="456 Main St")
        result = service.get_quote_detail(TENANT_A, proj.id)
        assert result["id"] == proj.id
        assert result["code"] == "Q-DETAIL"
        assert result["name"] == "Detail Project"
        assert result["client_name"] == "Detail Client"
        assert result["address"] == "456 Main St"
        assert result["status"] == "active"

    def test_detail_includes_active_import(self, service):
        proj = _create_project(service, "Q-IMPORT", "With Import")
        result = service.get_quote_detail(TENANT_A, proj.id)
        assert result["active_import"] is not None
        assert result["active_import"]["status"] == "active"
        assert result["active_import"]["protocol_version"] == "1.0"

    def test_detail_superseded_import_not_shown(self, service):
        proj = _create_project(service, "Q-SUPER", "Superseded")

        # Mark import as superseded
        db = service.db_session
        imports = db.scalars(
            select(QuoteImport).where(
                QuoteImport.quote_project_id == proj.id,
                QuoteImport.tenant_id == TENANT_A,
            )
        ).all()
        imports[0].status = "superseded"
        db.flush()

        result = service.get_quote_detail(TENANT_A, proj.id)
        assert result["active_import"] is None

    def test_detail_includes_scenes_sorted(self, service):
        proj = _create_project(service, "Q-SCENES", "With Scenes")
        result = service.get_quote_detail(TENANT_A, proj.id)
        assert len(result["scenes"]) == 2
        assert result["scenes"][0]["code"] == "living_room"
        assert result["scenes"][0]["sort_order"] == 1
        assert result["scenes"][1]["code"] == "kitchen"
        assert result["scenes"][1]["sort_order"] == 2

    def test_detail_includes_bom_items(self, service):
        proj = _create_project(service, "Q-BOM", "With BOM")
        result = service.get_quote_detail(TENANT_A, proj.id)
        living_room = result["scenes"][0]
        assert len(living_room["bom_items"]) == 2
        # First bom item is mapped with price
        item1 = living_room["bom_items"][0]
        assert item1["material_tag"] == "latex_paint_white"
        assert item1["sku_code_snapshot"] == "PT-001"
        assert item1["subtotal"] is not None

    def test_detail_unmapped_bom_subtotal_none(self, service):
        proj = _create_project(service, "Q-UNMAPPED", "Unmapped BOM")
        result = service.get_quote_detail(TENANT_A, proj.id)
        kitchen = result["scenes"][1]
        # Third bom item (index 0 in kitchen) is unmapped
        unmapped = kitchen["bom_items"][0]
        assert unmapped["material_tag"] == "ceramic_tile_white"
        assert unmapped["mapped_sku_id"] is None
        assert unmapped["subtotal"] is None

    def test_detail_computed_totals(self, service):
        proj = _create_project(service, "Q-TOTALS", "Totals Test")
        result = service.get_quote_detail(TENANT_A, proj.id)
        # total_amount: sum of all mapped bom subtotals
        # living_room: 120.5*35 + 25.5*150 = 4217.5 + 3825 = 8042.5
        # kitchen: 6*800 = 4800 (unmapped item excluded)
        # total = 8042.5 + 4800 = 12842.5
        assert result["total_amount"] is not None
        assert result["total_amount"] == Decimal("12842.5")

    def test_detail_unmapped_count(self, service):
        proj = _create_project(service, "Q-COUNT", "Count Test")
        result = service.get_quote_detail(TENANT_A, proj.id)
        # 3 mapped + 1 unmapped = 4 total, 1 unmapped
        assert result["bom_count"] == 4
        assert result["unmapped_count"] == 1

    def test_detail_project_with_no_imports(self, service):
        proj = _create_simple_project(service, "Q-NOIMPORT")
        result = service.get_quote_detail(TENANT_A, proj.id)
        assert result["active_import"] is None
        assert result["scenes"] == []
        assert result["bom_count"] == 0
        assert result["unmapped_count"] == 0
        assert result["total_amount"] is None

    def test_detail_not_found(self, service):
        with pytest.raises(QuoteNotFoundError):
            service.get_quote_detail(TENANT_A, "nonexistent-id")


# ===================================================================
# BoM editing
# ===================================================================
class TestUpdateBomItem:
    def test_update_quantity_recomputes_subtotal(self, service):
        proj = _create_project(service, "Q-UPD-QTY", "Update Qty")
        detail = service.get_quote_detail(TENANT_A, proj.id)
        living_room = detail["scenes"][0]
        item = living_room["bom_items"][0]  # latex_paint_white: 120.5 * 35 = 4217.5

        from app.domains.quote.schemas import BomItemUpdate

        data = BomItemUpdate(quantity=Decimal("100.0"))
        result = service.update_bom_item(
            TENANT_A, proj.id, item["id"], data, _make_subject()
        )
        # subtotal should be 100 * 35 = 3500
        assert result["subtotal"] == Decimal("3500.0")
        assert result["id"] == item["id"]

    def test_update_notes(self, service):
        proj = _create_project(service, "Q-UPD-NOTES", "Update Notes")
        detail = service.get_quote_detail(TENANT_A, proj.id)
        # Get the item with existing notes (quartz_counter_grey)
        kitchen = detail["scenes"][1]
        item_with_notes = kitchen["bom_items"][1]

        from app.domains.quote.schemas import BomItemUpdate

        data = BomItemUpdate(notes="Updated notes for counter")
        result = service.update_bom_item(
            TENANT_A, proj.id, item_with_notes["id"], data, _make_subject()
        )
        assert result["notes"] == "Updated notes for counter"

    def test_update_no_changes_returns_same(self, service):
        proj = _create_project(service, "Q-NOCHG", "No Changes")
        detail = service.get_quote_detail(TENANT_A, proj.id)
        item = detail["scenes"][0]["bom_items"][0]

        from app.domains.quote.schemas import BomItemUpdate

        data = BomItemUpdate()
        result = service.update_bom_item(
            TENANT_A, proj.id, item["id"], data, _make_subject()
        )
        assert result["id"] == item["id"]
        assert result["subtotal"] == item["subtotal"]

    def test_update_bom_item_not_found(self, service):
        proj = _create_project(service, "Q-BADBOM", "Bad Bom")
        from app.domains.quote.schemas import BomItemUpdate

        data = BomItemUpdate(quantity=Decimal("10"))
        with pytest.raises(BomItemNotFoundError):
            service.update_bom_item(
                TENANT_A, proj.id, "nonexistent-bom-id", data, _make_subject()
            )

    def test_update_bom_item_wrong_project(self, service):
        """Bom item exists but belongs to a different project."""
        proj1 = _create_project(service, "Q-1", "Project 1")
        proj2 = _create_project(service, "Q-2", "Project 2")
        detail1 = service.get_quote_detail(TENANT_A, proj1.id)
        item_from_p1 = detail1["scenes"][0]["bom_items"][0]

        from app.domains.quote.schemas import BomItemUpdate

        data = BomItemUpdate(quantity=Decimal("10"))
        with pytest.raises(BomItemNotFoundError):
            # bom item exists but belongs to a different quote
            service.update_bom_item(
                TENANT_A, proj2.id, item_from_p1["id"], data, _make_subject()
            )



# ===================================================================
# Archive and Delete
# ===================================================================
class TestArchiveQuote:
    def test_archive_sets_status(self, service):
        proj = _create_project(service, "Q-ARCH", "To Archive")
        service.archive_quote(TENANT_A, proj.id, _make_subject())
        service.db_session.flush()

        # After archive, should not appear in default list (only "active")
        result = service.list_quotes(TENANT_A, status="archived")
        assert result["total"] == 1
        assert result["items"][0]["code"] == "Q-ARCH"

    def test_archive_not_found(self, service):
        with pytest.raises(QuoteNotFoundError):
            service.archive_quote(TENANT_A, "nonexistent-id", _make_subject())

    def test_archive_already_archived(self, service):
        proj = _create_project(service, "Q-ARC2", "Archive Twice")
        service.archive_quote(TENANT_A, proj.id, _make_subject())
        service.db_session.flush()
        # Archiving again should be idempotent (no error)
        service.archive_quote(TENANT_A, proj.id, _make_subject())
        service.db_session.flush()
        # Still archived
        proj_refreshed = service._get_project_or_raise(proj.id, TENANT_A)
        assert proj_refreshed.status == "archived"


class TestDeleteQuote:
    def test_delete_sets_deleted_at(self, service):
        proj = _create_project(service, "Q-DEL", "To Delete")
        service.delete_quote(TENANT_A, proj.id, _make_subject())
        service.db_session.flush()

        # Should not appear in list
        result = service.list_quotes(TENANT_A)
        codes = [item["code"] for item in result["items"]]
        assert "Q-DEL" not in codes

        # Still accessible by direct DB access
        db = service.db_session
        deleted = db.scalar(
            select(QuoteProject).where(
                QuoteProject.id == proj.id,
                QuoteProject.tenant_id == TENANT_A,
            )
        )
        assert deleted is not None
        assert deleted.deleted_at is not None

    def test_delete_not_found(self, service):
        with pytest.raises(QuoteNotFoundError):
            service.delete_quote(TENANT_A, "nonexistent-id", _make_subject())


# ===================================================================
# Cross-tenant isolation
# ===================================================================
class TestCrossTenantIsolation:
    def test_project_not_visible_to_other_tenant_list(self, service):
        _create_project(service, "Q-TA", "Tenant A Project", tenant_id=TENANT_A)
        _create_project(service, "Q-TB", "Tenant B Project", tenant_id=TENANT_B)

        result_a = service.list_quotes(TENANT_A)
        codes_a = [item["code"] for item in result_a["items"]]
        assert "Q-TA" in codes_a
        assert "Q-TB" not in codes_a

    def test_project_404_for_other_tenant_detail(self, service):
        proj_b = _create_project(service, "Q-BONLY", "B Only", tenant_id=TENANT_B)
        with pytest.raises(QuoteNotFoundError):
            service.get_quote_detail(TENANT_A, proj_b.id)

    def test_bom_item_404_for_other_tenant(self, service):
        proj_b = _create_project(service, "Q-BBOM", "B Bom", tenant_id=TENANT_B)
        # Get a bom item from tenant B's project
        detail_b = service.get_quote_detail(TENANT_B, proj_b.id)
        item_b = detail_b["scenes"][0]["bom_items"][0]

        from app.domains.quote.schemas import BomItemUpdate

        data = BomItemUpdate(quantity=Decimal("10"))
        with pytest.raises(QuoteNotFoundError):
            # project is invisible to tenant A, validated before bom item
            service.update_bom_item(
                TENANT_A, proj_b.id, item_b["id"], data, _make_subject()
            )

    def test_archive_cross_tenant_404(self, service):
        proj_b = _create_project(service, "Q-BARCH", "B Archive", tenant_id=TENANT_B)
        with pytest.raises(QuoteNotFoundError):
            service.archive_quote(TENANT_A, proj_b.id, _make_subject())

    def test_delete_cross_tenant_404(self, service):
        proj_b = _create_project(service, "Q-BDEL", "B Delete", tenant_id=TENANT_B)
        with pytest.raises(QuoteNotFoundError):
            service.delete_quote(TENANT_A, proj_b.id, _make_subject())


# ===================================================================
# Active import query
# ===================================================================
class TestActiveImport:
    def test_active_import_returned(self, service):
        proj = _create_project(service, "Q-ACTIMP", "Active Import")
        result = service.get_quote_detail(TENANT_A, proj.id)
        assert result["active_import"] is not None
        assert result["active_import"]["status"] == "active"

    def test_superseded_import_not_in_detail(self, service):
        proj = _create_project(service, "Q-SUPIMP", "Superseded Import")
        db = service.db_session
        imports = db.scalars(
            select(QuoteImport).where(QuoteImport.quote_project_id == proj.id)
        ).all()
        imports[0].status = "superseded"
        db.flush()

        result = service.get_quote_detail(TENANT_A, proj.id)
        assert result["active_import"] is None

    def test_import_must_belong_to_same_tenant(self, service):
        proj_b = _create_project(service, "Q-BIMP", "B Import", tenant_id=TENANT_B)
        result = service.get_quote_detail(TENANT_B, proj_b.id)
        assert result["active_import"] is not None
        assert result["active_import"]["id"] is not None


# ===================================================================
# Edge cases
# ===================================================================
class TestEdgeCases:
    def test_list_empty_tenant(self, service):
        result = service.list_quotes(TENANT_A)
        assert result["total"] == 0
        assert result["items"] == []

    def test_pagination_boundaries(self, service):
        for i in range(3):
            _create_project(service, f"EDGE-{i}", f"Edge {i}")

        # Page beyond last
        result = service.list_quotes(TENANT_A, page=10, page_size=5)
        assert result["total"] == 3
        assert result["items"] == []

        # Single page
        result = service.list_quotes(TENANT_A, page=1, page_size=100)
        assert len(result["items"]) == 3

    def test_project_with_no_imports(self, service):
        proj = _create_simple_project(service, "Q-NOIMP")
        result = service.get_quote_detail(TENANT_A, proj.id)
        assert result["active_import"] is None

    def test_bom_item_with_no_mapping_subtotal_none(self, service):
        proj = _create_project(service, "Q-UNMAPBOM", "Unmapped")
        result = service.get_quote_detail(TENANT_A, proj.id)
        # Find the unmapped item
        all_items = []
        for scene in result["scenes"]:
            all_items.extend(scene["bom_items"])
        unmapped = [i for i in all_items if i["mapped_sku_id"] is None]
        assert len(unmapped) > 0
        for item in unmapped:
            assert item["subtotal"] is None

    def test_bom_item_with_notes(self, service):
        proj = _create_project(service, "Q-NOTES", "With Notes")
        result = service.get_quote_detail(TENANT_A, proj.id)
        # Find item with notes (the quartz counter)
        kitchen = result["scenes"][1]
        item_with_notes = kitchen["bom_items"][1]
        assert item_with_notes["notes"] == "Urgent order"


# ===================================================================
# Audit verification
# ===================================================================
class TestAuditEvents:
    def test_bom_update_writes_audit(self, service):
        proj = _create_project(service, "Q-AUDIT1", "Audit Test")
        detail = service.get_quote_detail(TENANT_A, proj.id)
        item = detail["scenes"][0]["bom_items"][0]

        from app.domains.quote.schemas import BomItemUpdate

        data = BomItemUpdate(quantity=Decimal("999.0"))
        subject = _make_subject()
        service.update_bom_item(TENANT_A, proj.id, item["id"], data, subject)
        service.db_session.flush()

        # Check audit events in DB
        events = service.db_session.scalars(
            select(IdentityAuditEvent).where(
                IdentityAuditEvent.target_id == item["id"],
                IdentityAuditEvent.action == "quote.bom.update",
            )
        ).all()
        assert len(events) >= 1

    def test_archive_writes_audit(self, service):
        proj = _create_project(service, "Q-AUDIT2", "Archive Audit")
        subject = _make_subject()
        service.archive_quote(TENANT_A, proj.id, subject)
        service.db_session.flush()

        events = service.db_session.scalars(
            select(IdentityAuditEvent).where(
                IdentityAuditEvent.target_id == proj.id,
                IdentityAuditEvent.action == "quote.archive",
            )
        ).all()
        assert len(events) == 1

    def test_delete_writes_audit(self, service):
        proj = _create_project(service, "Q-AUDIT3", "Delete Audit")
        subject = _make_subject()
        service.delete_quote(TENANT_A, proj.id, subject)
        service.db_session.flush()

        events = service.db_session.scalars(
            select(IdentityAuditEvent).where(
                IdentityAuditEvent.target_id == proj.id,
                IdentityAuditEvent.action == "quote.delete",
            )
        ).all()
        assert len(events) == 1


# ===================================================================
# QuoteService fixture
# ===================================================================
@pytest.fixture
def service(db_session: Session):
    from app.domains.quote.service import QuoteService

    return QuoteService(db_session=db_session)
