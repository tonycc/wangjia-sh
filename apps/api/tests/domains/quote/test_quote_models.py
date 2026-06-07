"""
Test Quote domain models: table existence, constraints, defaults, and relationships.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.quote.models import (
    BomItem,
    QuoteExport,
    QuoteImport,
    QuoteProject,
    QuoteScene,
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
        "quotes_projects",
        "quotes_imports",
        "quotes_scenes",
        "quotes_bom_items",
        "quotes_exports",
    }

    def test_all_quote_tables_exist(self, engine):
        inspector = inspect(engine)
        actual = set(inspector.get_table_names())
        assert self.ALL_TABLES <= actual, (
            f"Missing tables: {self.ALL_TABLES - actual}"
        )

    def test_quotes_projects_schema(self, engine):
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("quotes_projects")}
        assert bool(cols["id"]["primary_key"]) is True
        assert cols["code"]["nullable"] is False
        assert cols["name"]["nullable"] is False
        assert cols["client_name"]["nullable"] is False
        assert "address" in cols
        assert "status" in cols

    def test_quotes_imports_schema(self, engine):
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("quotes_imports")}
        assert bool(cols["id"]["primary_key"]) is True
        assert "quote_project_id" in cols
        assert cols["idempotency_key"]["nullable"] is False
        assert cols["status"]["nullable"] is False
        assert "protocol_version" in cols
        assert "plugin_version" in cols
        assert "su_version" in cols

    def test_quotes_scenes_schema(self, engine):
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("quotes_scenes")}
        assert bool(cols["id"]["primary_key"]) is True
        assert "import_id" in cols
        assert cols["code"]["nullable"] is False
        assert cols["name"]["nullable"] is False
        assert "area_m2" in cols
        assert "sort_order" in cols

    def test_quotes_bom_items_schema(self, engine):
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("quotes_bom_items")}
        assert bool(cols["id"]["primary_key"]) is True
        assert "scene_id" in cols
        assert "import_id" in cols
        assert cols["surface_type"]["nullable"] is False
        assert cols["material_tag"]["nullable"] is False
        assert cols["quantity"]["nullable"] is False
        assert cols["unit"]["nullable"] is False
        # nullable fields
        assert "mapped_sku_id" in cols
        assert "sku_code_snapshot" in cols
        assert "sku_name_snapshot" in cols
        assert "brand_name_snapshot" in cols
        assert "unit_price_snapshot" in cols
        assert "price_list_id_snapshot" in cols
        assert "notes" in cols

    def test_quotes_exports_schema(self, engine):
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("quotes_exports")}
        assert bool(cols["id"]["primary_key"]) is True
        assert "quote_project_id" in cols
        assert "format" in cols
        assert "template" in cols
        assert "status" in cols
        assert "file_object_id" in cols
        assert "error_message" in cols
        assert "celery_task_id" in cols


# ===================================================================
# Unique constraints
# ===================================================================
class TestUniqueConstraints:
    def test_project_code_unique_per_tenant(self, db_session: Session):
        p1 = _create_project(db_session, code="PROJ001")
        db_session.flush()

        p2 = QuoteProject(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="PROJ001",
            name="Project 2",
            client_name="Client 2",
            address="Address 2",
        )
        db_session.add(p2)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_project_same_code_different_tenant_allowed(self, db_session: Session):
        p1 = _create_project(db_session, code="PROJ001")
        db_session.flush()

        p2 = QuoteProject(
            id=str(uuid4()),
            tenant_id="other-tenant",
            code="PROJ001",
            name="Project B",
            client_name="Client B",
            address="Address B",
        )
        db_session.add(p2)
        db_session.flush()  # should not raise

    def test_import_idempotency_key_unique_per_tenant(self, db_session: Session):
        project = _create_project(db_session)
        imp1 = _create_import(db_session, project, idempotency_key="KEY001")
        db_session.flush()

        imp2 = QuoteImport(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            quote_project_id=project.id,
            idempotency_key="KEY001",
            protocol_version="1.0",
            plugin_version="1.0.0",
            su_version="2.0.0",
        )
        db_session.add(imp2)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_import_same_idempotency_key_different_tenant_allowed(self, db_session: Session):
        project = _create_project(db_session)
        imp1 = _create_import(db_session, project, idempotency_key="KEY001")
        db_session.flush()

        project2 = QuoteProject(
            id=str(uuid4()),
            tenant_id="other-tenant",
            code="PROJ-OTHER",
            name="Other Project",
            client_name="Other Client",
            address="Other Address",
        )
        db_session.add(project2)
        db_session.flush()

        imp2 = QuoteImport(
            id=str(uuid4()),
            tenant_id="other-tenant",
            quote_project_id=project2.id,
            idempotency_key="KEY001",
            protocol_version="1.0",
            plugin_version="1.0.0",
            su_version="2.0.0",
        )
        db_session.add(imp2)
        db_session.flush()  # should not raise


# ===================================================================
# Default values
# ===================================================================
class TestDefaultValues:
    def test_project_status_default_active(self, db_session: Session):
        p = _create_project(db_session)
        db_session.flush()
        assert p.status == "active"

    def test_import_status_default_active(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        db_session.flush()
        assert imp.status == "active"

    def test_scene_sort_order_default_zero(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        db_session.flush()
        assert scene.sort_order is not None
        assert scene.sort_order == 0

    def test_export_status_default_pending(self, db_session: Session):
        project = _create_project(db_session)
        export = _create_export(db_session, project)
        db_session.flush()
        assert export.status == "pending"

    def test_inherited_base_defaults(self, db_session: Session):
        """All TenantScopedBase models get defaults from _AuditedBase."""
        p = _create_project(db_session)
        db_session.flush()
        assert p.version is not None
        assert p.version == 1
        assert p.created_at is not None
        assert p.updated_at is not None
        assert p.tenant_id == TENANT_ID


# ===================================================================
# Foreign key relationships
# ===================================================================
class TestForeignKeyRelationships:
    def test_import_refs_valid_project(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        db_session.flush()
        found = db_session.get(QuoteProject, imp.quote_project_id)
        assert found is not None
        assert found.id == project.id

    def test_import_fails_with_invalid_project(self, db_session: Session):
        imp = QuoteImport(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            quote_project_id="nonexistent-project-id",
            idempotency_key="KEY-BAD",
            protocol_version="1.0",
            plugin_version="1.0.0",
            su_version="2.0.0",
        )
        db_session.add(imp)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_scene_refs_valid_import(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        db_session.flush()
        found = db_session.get(QuoteImport, scene.import_id)
        assert found is not None
        assert found.id == imp.id

    def test_scene_fails_with_invalid_import(self, db_session: Session):
        scene = QuoteScene(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            import_id="nonexistent-import-id",
            code="SCENE-BAD",
            name="Bad Scene",
            area_m2=Decimal("50.00"),
        )
        db_session.add(scene)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_bom_item_refs_valid_scene(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        bom = _create_bom_item(db_session, scene, imp)
        db_session.flush()
        found = db_session.get(QuoteScene, bom.scene_id)
        assert found is not None
        assert found.id == scene.id

    def test_bom_item_refs_valid_import(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        bom = _create_bom_item(db_session, scene, imp)
        db_session.flush()
        found = db_session.get(QuoteImport, bom.import_id)
        assert found is not None
        assert found.id == imp.id

    def test_bom_item_fails_with_invalid_scene(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        bom = BomItem(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            scene_id="nonexistent-scene-id",
            import_id=imp.id,
            surface_type="wall",
            material_tag="paint-white",
            quantity=Decimal("10.0000"),
            unit="m2",
        )
        db_session.add(bom)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_export_refs_valid_project(self, db_session: Session):
        project = _create_project(db_session)
        export = _create_export(db_session, project)
        db_session.flush()
        found = db_session.get(QuoteProject, export.quote_project_id)
        assert found is not None
        assert found.id == project.id

    def test_export_fails_with_invalid_project(self, db_session: Session):
        export = QuoteExport(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            quote_project_id="nonexistent-project-id",
            format="xlsx",
            template="standard",
        )
        db_session.add(export)
        with pytest.raises(IntegrityError):
            db_session.flush()


# ===================================================================
# Decimal field types
# ===================================================================
class TestDecimalFields:
    def test_scene_area_m2_is_decimal(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp, area_m2=Decimal("75.50"))
        db_session.flush()
        assert isinstance(scene.area_m2, Decimal)
        # ensure precision/scale is preserved with trailing zeros
        scene2 = _create_scene(db_session, imp, code="S002", area_m2=Decimal("100.00"))
        db_session.flush()
        assert scene2.area_m2 == Decimal("100.00")

    def test_bom_quantity_is_decimal(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        bom = _create_bom_item(db_session, scene, imp, quantity=Decimal("25.5000"))
        db_session.flush()
        assert isinstance(bom.quantity, Decimal)
        assert bom.quantity == Decimal("25.5000")

    def test_bom_unit_price_snapshot_is_decimal(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        bom = _create_bom_item(
            db_session,
            scene,
            imp,
            unit_price_snapshot=Decimal("299.99"),
        )
        db_session.flush()
        assert isinstance(bom.unit_price_snapshot, Decimal)
        assert bom.unit_price_snapshot == Decimal("299.99")


# ===================================================================
# Nullable fields
# ===================================================================
class TestNullableFields:
    def test_bom_item_nullable_fields_are_null_on_create(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        bom = _create_bom_item(db_session, scene, imp)
        db_session.flush()
        assert bom.mapped_sku_id is None
        assert bom.sku_code_snapshot is None
        assert bom.sku_name_snapshot is None
        assert bom.brand_name_snapshot is None
        assert bom.unit_price_snapshot is None
        assert bom.price_list_id_snapshot is None
        assert bom.notes is None

    def test_bom_item_nullable_fields_can_be_set(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        sku_id = str(uuid4())
        bom = _create_bom_item(
            db_session,
            scene,
            imp,
            mapped_sku_id=sku_id,
            sku_code_snapshot="SKU-001",
            sku_name_snapshot="White Paint",
            brand_name_snapshot="BrandX",
            unit_price_snapshot=Decimal("150.00"),
            price_list_id_snapshot="pl-uuid-001",
            notes="Special order",
        )
        db_session.flush()
        assert bom.mapped_sku_id == sku_id
        assert bom.sku_code_snapshot == "SKU-001"
        assert bom.sku_name_snapshot == "White Paint"
        assert bom.brand_name_snapshot == "BrandX"
        assert bom.unit_price_snapshot == Decimal("150.00")
        assert bom.price_list_id_snapshot == "pl-uuid-001"
        assert bom.notes == "Special order"

    def test_export_nullable_fields_are_null_on_create(self, db_session: Session):
        project = _create_project(db_session)
        export = _create_export(db_session, project)
        db_session.flush()
        assert export.file_object_id is None
        assert export.error_message is None
        assert export.celery_task_id is None


# ===================================================================
# Soft-delete fields
# ===================================================================
class TestSoftDelete:
    def test_deleted_at_is_null_on_create(self, db_session: Session):
        p = _create_project(db_session)
        db_session.flush()
        assert p.deleted_at is None

    def test_soft_delete_persists(self, db_session: Session):
        p = _create_project(db_session)
        db_session.flush()
        p.deleted_at = datetime.now(UTC)
        db_session.flush()

        found = db_session.get(QuoteProject, p.id)
        assert found is not None
        assert found.deleted_at is not None

    def test_soft_delete_on_import(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        db_session.flush()
        assert imp.deleted_at is None
        imp.deleted_at = datetime.now(UTC)
        db_session.flush()
        found = db_session.get(QuoteImport, imp.id)
        assert found.deleted_at is not None

    def test_soft_delete_on_scene(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        db_session.flush()
        assert scene.deleted_at is None
        scene.deleted_at = datetime.now(UTC)
        db_session.flush()
        found = db_session.get(QuoteScene, scene.id)
        assert found.deleted_at is not None

    def test_soft_delete_on_bom_item(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        bom = _create_bom_item(db_session, scene, imp)
        db_session.flush()
        assert bom.deleted_at is None
        bom.deleted_at = datetime.now(UTC)
        db_session.flush()
        found = db_session.get(BomItem, bom.id)
        assert found.deleted_at is not None

    def test_soft_delete_on_export(self, db_session: Session):
        project = _create_project(db_session)
        export = _create_export(db_session, project)
        db_session.flush()
        assert export.deleted_at is None
        export.deleted_at = datetime.now(UTC)
        db_session.flush()
        found = db_session.get(QuoteExport, export.id)
        assert found.deleted_at is not None


# ===================================================================
# Roundtrip
# ===================================================================
class TestRoundtrip:
    def test_project_scalar_roundtrip(self, db_session: Session):
        p = _create_project(db_session, code="RTRIP", name="Roundtrip Project")
        db_session.flush()

        result = db_session.scalar(
            select(QuoteProject).where(QuoteProject.id == p.id)
        )
        assert result is not None
        assert result.code == "RTRIP"
        assert result.name == "Roundtrip Project"
        assert result.tenant_id == TENANT_ID
        assert result.status == "active"

    def test_import_scalar_roundtrip(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(
            db_session, project, idempotency_key="RTRIP-KEY", protocol_version="2.0"
        )
        db_session.flush()

        result = db_session.scalar(
            select(QuoteImport).where(QuoteImport.id == imp.id)
        )
        assert result is not None
        assert result.idempotency_key == "RTRIP-KEY"
        assert result.protocol_version == "2.0"
        assert result.tenant_id == TENANT_ID

    def test_bom_item_scalar_roundtrip(self, db_session: Session):
        project = _create_project(db_session)
        imp = _create_import(db_session, project)
        scene = _create_scene(db_session, imp)
        bom = _create_bom_item(
            db_session, scene, imp, surface_type="ceiling", material_tag="gypsum"
        )
        db_session.flush()

        result = db_session.scalar(
            select(BomItem).where(BomItem.id == bom.id)
        )
        assert result is not None
        assert result.surface_type == "ceiling"
        assert result.material_tag == "gypsum"
        assert result.tenant_id == TENANT_ID


# ===================================================================
# helpers
# ===================================================================
def _create_project(
    db_session: Session,
    code: str = "PROJ001",
    name: str = "Test Project",
) -> QuoteProject:
    p = QuoteProject(
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        code=code,
        name=name,
        client_name="Test Client",
        address="123 Test St",
    )
    db_session.add(p)
    db_session.flush()
    return p


def _create_import(
    db_session: Session,
    project: QuoteProject,
    idempotency_key: str = "KEY001",
    protocol_version: str = "1.0",
) -> QuoteImport:
    imp = QuoteImport(
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        quote_project_id=project.id,
        idempotency_key=idempotency_key,
        protocol_version=protocol_version,
        plugin_version="1.0.0",
        su_version="2.0.0",
    )
    db_session.add(imp)
    db_session.flush()
    return imp


def _create_scene(
    db_session: Session,
    import_: QuoteImport,
    code: str = "SCENE001",
    name: str = "Test Scene",
    area_m2: Decimal = Decimal("100.00"),
) -> QuoteScene:
    scene = QuoteScene(
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        import_id=import_.id,
        code=code,
        name=name,
        area_m2=area_m2,
    )
    db_session.add(scene)
    db_session.flush()
    return scene


def _create_bom_item(
    db_session: Session,
    scene: QuoteScene,
    import_: QuoteImport,
    surface_type: str = "wall",
    material_tag: str = "paint-white",
    quantity: Decimal = Decimal("10.0000"),
    unit: str = "m2",
    mapped_sku_id: str | None = None,
    sku_code_snapshot: str | None = None,
    sku_name_snapshot: str | None = None,
    brand_name_snapshot: str | None = None,
    unit_price_snapshot: Decimal | None = None,
    price_list_id_snapshot: str | None = None,
    notes: str | None = None,
) -> BomItem:
    bom = BomItem(
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        scene_id=scene.id,
        import_id=import_.id,
        surface_type=surface_type,
        material_tag=material_tag,
        quantity=quantity,
        unit=unit,
        mapped_sku_id=mapped_sku_id,
        sku_code_snapshot=sku_code_snapshot,
        sku_name_snapshot=sku_name_snapshot,
        brand_name_snapshot=brand_name_snapshot,
        unit_price_snapshot=unit_price_snapshot,
        price_list_id_snapshot=price_list_id_snapshot,
        notes=notes,
    )
    db_session.add(bom)
    db_session.flush()
    return bom


def _create_export(
    db_session: Session,
    project: QuoteProject,
    format: str = "xlsx",
    template: str = "standard",
) -> QuoteExport:
    export = QuoteExport(
        id=str(uuid4()),
        tenant_id=TENANT_ID,
        quote_project_id=project.id,
        format=format,
        template=template,
    )
    db_session.add(export)
    db_session.flush()
    return export
