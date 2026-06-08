"""
Tests for SU ingestion flow: ingest_su_payload and mapping inheritance.
"""

from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.models import (
    AppClient,
    IdentityAuditEvent,
    Tenant,
)
from app.domains.outbox.models import OutboxEvent
from app.domains.quote.models import (
    BomItem,
    QuoteImport,
    QuoteProject,
    QuoteScene,
)
from app.domains.quote.su_schemas import (
    SuBomItem,
    SuIngestPayload,
    SuPluginMeta,
    SuProject,
    SuScene,
)

TENANT_A = "test-tenant-a"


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
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def db_session() -> Session:
    """SQLite in-memory database with all tables created."""
    from sqlalchemy import create_engine

    from app.domains.identity.base import _AuditedBase

    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as session:
        _seed_test_data(session)
        yield session


def _seed_test_data(session: Session) -> None:
    """Create test tenants and identity records."""
    for t_id in [TENANT_A]:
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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_subject(tenant_id: str = TENANT_A) -> MockSubject:
    return MockSubject(tenant_id=tenant_id)


def _make_su_payload(
    idempotency_key: str = "su-test-001",
    project_code: str = "PRJ-001",
) -> SuIngestPayload:
    """Build a standard SU ingest payload for tests."""
    return SuIngestPayload(
        idempotency_key=idempotency_key,
        protocol_version="v1",
        project=SuProject(
            code=project_code,
            name="测试项目",
            client_name="测试客户",
            address="上海市",
        ),
        plugin_meta=SuPluginMeta(
            su_version="2024",
            plugin_version="1.2.0",
        ),
        scenes=[
            SuScene(
                code="living-room",
                name="客厅",
                area_m2=Decimal("35.20"),
                sort_order=1,
                bom=[
                    SuBomItem(
                        surface="floor",
                        material_tag="瓷砖-800x800",
                        quantity=Decimal("35.2"),
                        unit="m2",
                    ),
                    SuBomItem(
                        surface="wall",
                        material_tag="乳胶漆-米白",
                        quantity=Decimal("78.5"),
                        unit="m2",
                    ),
                ],
            )
        ],
    )


# ---------------------------------------------------------------------------
# Fixture for service
# ---------------------------------------------------------------------------
@pytest.fixture
def service(db_session: Session):
    from app.domains.quote.service import QuoteService

    return QuoteService(db_session=db_session)


# ===================================================================
# First ingest creates project + import + scenes + bom
# ===================================================================
class TestFirstIngest:
    """Normal ingest flow: first push creates all records."""

    def test_first_ingest_creates_project(self, service):
        """A QuoteProject is created with correct fields and status='active'."""
        subject = _make_subject()
        payload = _make_su_payload()
        result = service.ingest_su_payload(TENANT_A, payload, subject)

        project = service.db_session.scalar(
            select(QuoteProject).where(
                QuoteProject.tenant_id == TENANT_A,
                QuoteProject.id == result["quote_id"],
            )
        )
        assert project is not None
        assert project.code == "PRJ-001"
        assert project.name == "测试项目"
        assert project.client_name == "测试客户"
        assert project.address == "上海市"
        assert project.status == "active"
        assert project.created_by == subject.identity_user_id

    def test_first_ingest_creates_import(self, service):
        """A QuoteImport is created, status='active', with correct versions."""
        subject = _make_subject()
        payload = _make_su_payload()
        result = service.ingest_su_payload(TENANT_A, payload, subject)

        imp = service.db_session.scalar(
            select(QuoteImport).where(
                QuoteImport.tenant_id == TENANT_A,
                QuoteImport.id == result["import_id"],
            )
        )
        assert imp is not None
        assert imp.status == "active"
        assert imp.idempotency_key == "su-test-001"
        assert imp.protocol_version == "v1"
        assert imp.plugin_version == "1.2.0"
        assert imp.su_version == "2024"
        assert imp.quote_project_id == result["quote_id"]

    def test_first_ingest_creates_scenes(self, service):
        """Scenes are created with correct code/name/area_m2/sort_order."""
        subject = _make_subject()
        payload = _make_su_payload()
        result = service.ingest_su_payload(TENANT_A, payload, subject)

        scenes = service.db_session.scalars(
            select(QuoteScene).where(
                QuoteScene.tenant_id == TENANT_A,
                QuoteScene.import_id == result["import_id"],
            ).order_by(QuoteScene.sort_order)
        ).all()
        assert len(scenes) == 1
        assert scenes[0].code == "living-room"
        assert scenes[0].name == "客厅"
        assert scenes[0].area_m2 == Decimal("35.20")
        assert scenes[0].sort_order == 1

    def test_first_ingest_creates_bom_items(self, service):
        """BomItems are created linked to correct scene and import."""
        subject = _make_subject()
        payload = _make_su_payload()
        result = service.ingest_su_payload(TENANT_A, payload, subject)

        scene = service.db_session.scalar(
            select(QuoteScene).where(
                QuoteScene.tenant_id == TENANT_A,
                QuoteScene.import_id == result["import_id"],
            )
        )
        items = service.db_session.scalars(
            select(BomItem).where(
                BomItem.tenant_id == TENANT_A,
                BomItem.scene_id == scene.id,
            ).order_by(BomItem.surface_type)
        ).all()
        assert len(items) == 2
        # First bom item: floor / 瓷砖-800x800
        assert items[0].surface_type == "floor"
        assert items[0].material_tag == "瓷砖-800x800"
        assert items[0].quantity == Decimal("35.2")
        assert items[0].unit == "m2"
        assert items[0].import_id == result["import_id"]
        # Second bom item: wall / 乳胶漆-米白
        assert items[1].surface_type == "wall"
        assert items[1].material_tag == "乳胶漆-米白"
        assert items[1].quantity == Decimal("78.5")

    def test_first_ingest_returns_quote_and_import_ids(self, service):
        """Return value includes quote_id, import_id, web_url."""
        subject = _make_subject()
        payload = _make_su_payload()
        result = service.ingest_su_payload(TENANT_A, payload, subject)

        assert "quote_id" in result
        assert "import_id" in result
        assert "web_url" in result
        assert result["web_url"] == f"/supply/quote/{result['quote_id']}"

    def test_first_ingest_writes_outbox_event(self, service):
        """An outbox event with event_type='quote.ingested' is written."""
        subject = _make_subject()
        payload = _make_su_payload()
        result = service.ingest_su_payload(TENANT_A, payload, subject)

        events = service.db_session.scalars(
            select(OutboxEvent).where(
                OutboxEvent.tenant_id == TENANT_A,
                OutboxEvent.event_type == "quote.ingested",
            )
        ).all()
        assert len(events) == 1
        event = events[0]
        assert event.payload["quote_id"] == result["quote_id"]
        assert event.payload["import_id"] == result["import_id"]
        assert event.payload["tenant_id"] == TENANT_A
        assert event.payload["scene_count"] == 1
        assert event.payload["bom_count"] == 2

    def test_first_ingest_writes_audit(self, service):
        """An audit event for the ingest is written."""
        subject = _make_subject()
        payload = _make_su_payload()
        result = service.ingest_su_payload(TENANT_A, payload, subject)

        events = service.db_session.scalars(
            select(IdentityAuditEvent).where(
                IdentityAuditEvent.target_id == result["import_id"],
                IdentityAuditEvent.action == "quote.ingest",
            )
        ).all()
        assert len(events) == 1
        assert events[0].tenant_id == TENANT_A
        assert events[0].identity_user_id == subject.identity_user_id

    def test_first_ingest_bom_items_unmapped(self, service):
        """Fresh ingest bom items have no SKU mappings."""
        subject = _make_subject()
        payload = _make_su_payload()
        result = service.ingest_su_payload(TENANT_A, payload, subject)

        scene = service.db_session.scalar(
            select(QuoteScene).where(
                QuoteScene.tenant_id == TENANT_A,
                QuoteScene.import_id == result["import_id"],
            )
        )
        items = service.db_session.scalars(
            select(BomItem).where(BomItem.scene_id == scene.id)
        ).all()
        for item in items:
            assert item.mapped_sku_id is None
            assert item.sku_code_snapshot is None
            assert item.unit_price_snapshot is None


# ===================================================================
# Idempotent replay
# ===================================================================
class TestIdempotentReplay:
    """Calling ingest again with same idempotency_key is safe."""

    def test_replay_returns_same_ids(self, service):
        """Second call with same idempotency_key returns same quote_id and import_id."""
        subject = _make_subject()
        payload = _make_su_payload(idempotency_key="idem-replay-001")

        result1 = service.ingest_su_payload(TENANT_A, payload, subject)
        result2 = service.ingest_su_payload(TENANT_A, payload, subject)

        assert result2["quote_id"] == result1["quote_id"]
        assert result2["import_id"] == result1["import_id"]

    def test_replay_no_duplicate_records(self, service):
        """No new project, import, scenes, or bom items are created."""
        subject = _make_subject()
        payload = _make_su_payload(idempotency_key="idem-nodup-001")

        service.ingest_su_payload(TENANT_A, payload, subject)
        project_count_before = service.db_session.scalar(
            select(func.count()).select_from(QuoteProject)
        )
        import_count_before = service.db_session.scalar(
            select(func.count()).select_from(QuoteImport)
        )
        scene_count_before = service.db_session.scalar(
            select(func.count()).select_from(QuoteScene)
        )
        bom_count_before = service.db_session.scalar(
            select(func.count()).select_from(BomItem)
        )

        # Replay
        service.ingest_su_payload(TENANT_A, payload, subject)

        project_count_after = service.db_session.scalar(
            select(func.count()).select_from(QuoteProject)
        )
        import_count_after = service.db_session.scalar(
            select(func.count()).select_from(QuoteImport)
        )
        scene_count_after = service.db_session.scalar(
            select(func.count()).select_from(QuoteScene)
        )
        bom_count_after = service.db_session.scalar(
            select(func.count()).select_from(BomItem)
        )

        assert project_count_after == project_count_before
        assert import_count_after == import_count_before
        assert scene_count_after == scene_count_before
        assert bom_count_after == bom_count_before

    def test_replay_different_payload_same_key_ignored(self, service):
        """Even if the payload content differs, same idempotency_key returns existing."""
        subject = _make_subject()
        payload_v1 = _make_su_payload(
            idempotency_key="idem-diff-001",
            project_code="PRJ-ORIG",
        )
        result1 = service.ingest_su_payload(TENANT_A, payload_v1, subject)

        # Payload with different content but same key
        payload_v2 = _make_su_payload(
            idempotency_key="idem-diff-001",
            project_code="PRJ-CHANGED",
        )
        result2 = service.ingest_su_payload(TENANT_A, payload_v2, subject)

        # Returns the original import, project info unchanged
        assert result2["import_id"] == result1["import_id"]
        project = service.db_session.scalar(
            select(QuoteProject).where(
                QuoteProject.tenant_id == TENANT_A,
                QuoteProject.id == result1["quote_id"],
            )
        )
        assert project.code == "PRJ-ORIG"


# ===================================================================
# Second push (new idempotency_key, same project code)
# ===================================================================
class TestSecondPush:
    """Subsequent pushes update the same project."""

    def test_old_import_superseded(self, service):
        """Old import status → 'superseded', new import created status='active'."""
        subject = _make_subject()

        # First push
        p1 = _make_su_payload(idempotency_key="push-v1", project_code="PRJ-002")
        r1 = service.ingest_su_payload(TENANT_A, p1, subject)

        # Second push with new key, same project code
        p2 = _make_su_payload(idempotency_key="push-v2", project_code="PRJ-002")
        r2 = service.ingest_su_payload(TENANT_A, p2, subject)

        # Same project
        assert r2["quote_id"] == r1["quote_id"]
        # Different import
        assert r2["import_id"] != r1["import_id"]

        # Old import is superseded
        old_import = service.db_session.scalar(
            select(QuoteImport).where(QuoteImport.id == r1["import_id"])
        )
        assert old_import.status == "superseded"

        # New import is active
        new_import = service.db_session.scalar(
            select(QuoteImport).where(QuoteImport.id == r2["import_id"])
        )
        assert new_import.status == "active"

    def test_both_imports_preserved(self, service):
        """Both old and new imports are physically preserved in DB."""
        subject = _make_subject()

        p1 = _make_su_payload(idempotency_key="preserve-v1", project_code="PRJ-003")
        r1 = service.ingest_su_payload(TENANT_A, p1, subject)

        p2 = _make_su_payload(idempotency_key="preserve-v2", project_code="PRJ-003")
        service.ingest_su_payload(TENANT_A, p2, subject)

        imports = service.db_session.scalars(
            select(QuoteImport).where(
                QuoteImport.quote_project_id == r1["quote_id"],
                QuoteImport.tenant_id == TENANT_A,
            )
        ).all()
        assert len(imports) == 2
        statuses = {imp.status for imp in imports}
        assert "active" in statuses
        assert "superseded" in statuses

    def test_new_import_has_new_scenes_and_bom(self, service):
        """Second push creates fresh scenes and bom items for the new import."""
        subject = _make_subject()

        p1 = _make_su_payload(idempotency_key="fresh-v1", project_code="PRJ-004")
        service.ingest_su_payload(TENANT_A, p1, subject)

        # Second push with more scenes
        payload2 = _make_su_payload(idempotency_key="fresh-v2", project_code="PRJ-004")
        r2 = service.ingest_su_payload(TENANT_A, payload2, subject)

        # New import has its own scenes
        new_scenes = service.db_session.scalars(
            select(QuoteScene).where(QuoteScene.import_id == r2["import_id"])
        ).all()
        assert len(new_scenes) == 1

        # New import has its own bom items
        new_bom = service.db_session.scalars(
            select(BomItem).where(BomItem.import_id == r2["import_id"])
        ).all()
        assert len(new_bom) == 2


# ===================================================================
# Second push updates project info
# ===================================================================
class TestProjectInfoUpdate:
    """When a new push has different project name/client_name, fields update."""

    def test_project_name_updated(self, service):
        subject = _make_subject()

        p1 = _make_su_payload(idempotency_key="info-v1", project_code="PRJ-005")
        r1 = service.ingest_su_payload(TENANT_A, p1, subject)

        # Verify original name
        proj1 = service.db_session.scalar(
            select(QuoteProject).where(QuoteProject.id == r1["quote_id"])
        )
        assert proj1.name == "测试项目"

        # Second push with changed name
        payload2 = _make_su_payload(idempotency_key="info-v2", project_code="PRJ-005")
        payload2.project.name = "更新的项目名称"
        payload2.project.client_name = "新客户名称"
        payload2.project.address = "北京市"
        r2 = service.ingest_su_payload(TENANT_A, payload2, subject)

        assert r2["quote_id"] == r1["quote_id"]

        proj2 = service.db_session.scalar(
            select(QuoteProject).where(QuoteProject.id == r2["quote_id"])
        )
        assert proj2.name == "更新的项目名称"
        assert proj2.client_name == "新客户名称"
        assert proj2.address == "北京市"


# ===================================================================
# Mapping inheritance - Step 5
# ===================================================================
class TestMappingInheritance:
    """Tests for mapping inheritance from previous import to new import."""

    def _map_bom_item(self, service, bom_id: str, subject, **kwargs):
        """Directly set mapping fields on a bom item (helper for tests)."""
        bom = service.db_session.scalar(
            select(BomItem).where(BomItem.id == bom_id)
        )
        defaults = {
            "mapped_sku_id": "sku-mapped-001",
            "sku_code_snapshot": "SKU-001",
            "sku_name_snapshot": "Test SKU",
            "brand_name_snapshot": "Test Brand",
            "unit_price_snapshot": Decimal("99.99"),
            "price_list_id_snapshot": "pl-test",
        }
        for k, v in {**defaults, **kwargs}.items():
            setattr(bom, k, v)
        bom.updated_by = subject.identity_user_id
        service.db_session.flush()

    def test_inherit_same_tag_mapping(self, service):
        """Same material_tag inherits mapping from previous batch."""
        subject = _make_subject()

        # First ingest with tag-A
        p1 = _make_su_payload(idempotency_key="inherit-v1", project_code="PRJ-010")
        r1 = service.ingest_su_payload(TENANT_A, p1, subject)

        # Manually map the tag "瓷砖-800x800" in first import
        bom_items_v1 = service.db_session.scalars(
            select(BomItem).where(BomItem.import_id == r1["import_id"])
        ).all()
        tag_item = [b for b in bom_items_v1 if b.material_tag == "瓷砖-800x800"][0]
        self._map_bom_item(service, tag_item.id, subject)

        # Second ingest with same tags
        p2 = _make_su_payload(idempotency_key="inherit-v2", project_code="PRJ-010")
        r2 = service.ingest_su_payload(TENANT_A, p2, subject)

        # The "瓷砖-800x800" items in the new import should inherit mapping
        bom_items_v2 = service.db_session.scalars(
            select(BomItem).where(BomItem.import_id == r2["import_id"])
        ).all()
        inherited = [b for b in bom_items_v2 if b.material_tag == "瓷砖-800x800"]
        for item in inherited:
            assert item.mapped_sku_id == "sku-mapped-001"
            assert item.sku_code_snapshot == "SKU-001"
            assert item.sku_name_snapshot == "Test SKU"
            assert item.brand_name_snapshot == "Test Brand"
            assert item.unit_price_snapshot == Decimal("99.99")
            assert item.price_list_id_snapshot == "pl-test"

    def test_inherit_different_tag_stays_unmapped(self, service):
        """New material_tag not in previous batch stays unmapped."""
        subject = _make_subject()

        # First ingest
        p1 = _make_su_payload(idempotency_key="unmapped-v1", project_code="PRJ-011")
        r1 = service.ingest_su_payload(TENANT_A, p1, subject)

        # Map only one tag
        bom_v1 = service.db_session.scalars(
            select(BomItem).where(BomItem.import_id == r1["import_id"])
        ).all()
        tag_800 = [b for b in bom_v1 if b.material_tag == "瓷砖-800x800"][0]
        self._map_bom_item(service, tag_800.id, subject)

        # Second ingest: "乳胶漆-米白" was NOT mapped in v1 → should stay unmapped
        p2 = _make_su_payload(idempotency_key="unmapped-v2", project_code="PRJ-011")
        r2 = service.ingest_su_payload(TENANT_A, p2, subject)

        bom_v2 = service.db_session.scalars(
            select(BomItem).where(BomItem.import_id == r2["import_id"])
        ).all()
        latex_items = [b for b in bom_v2 if b.material_tag == "乳胶漆-米白"]
        for item in latex_items:
            assert item.mapped_sku_id is None

        # But "瓷砖-800x800" is inherited
        tile_items = [b for b in bom_v2 if b.material_tag == "瓷砖-800x800"]
        for item in tile_items:
            assert item.mapped_sku_id == "sku-mapped-001"

    def test_no_inheritance_when_no_previous_active_import(self, service):
        """First ingest: no previous active import, all bom items unmapped."""
        subject = _make_subject()

        p1 = _make_su_payload(idempotency_key="first-ever", project_code="PRJ-012")
        r1 = service.ingest_su_payload(TENANT_A, p1, subject)

        bom_v1 = service.db_session.scalars(
            select(BomItem).where(BomItem.import_id == r1["import_id"])
        ).all()
        for item in bom_v1:
            assert item.mapped_sku_id is None

    def test_conflict_tag_mapped_to_different_skus(self, service):
        """When same material_tag maps to different SKUs in previous batch,
        the tag stays unmapped in the new import and conflicts are reported."""
        subject = _make_subject()

        # First ingest with a payload that has the same tag appearing twice
        payload_with_dup_tag = SuIngestPayload(
            idempotency_key="conflict-v1",
            protocol_version="v1",
            project=SuProject(
                code="PRJ-013",
                name="冲突测试",
                client_name="测试客户",
                address="上海市",
            ),
            plugin_meta=SuPluginMeta(
                su_version="2024",
                plugin_version="1.2.0",
            ),
            scenes=[
                SuScene(
                    code="scene-1",
                    name="场景1",
                    area_m2=Decimal("10"),
                    sort_order=1,
                    bom=[
                        SuBomItem(
                            surface="floor",
                            material_tag="tag-X",
                            quantity=Decimal("10"),
                            unit="m2",
                        ),
                    ],
                ),
                SuScene(
                    code="scene-2",
                    name="场景2",
                    area_m2=Decimal("20"),
                    sort_order=2,
                    bom=[
                        SuBomItem(
                            surface="wall",
                            material_tag="tag-X",
                            quantity=Decimal("20"),
                            unit="m2",
                        ),
                    ],
                ),
            ],
        )
        r1 = service.ingest_su_payload(TENANT_A, payload_with_dup_tag, subject)

        # Manually map the tag-X items to DIFFERENT SKUs in the first import
        bom_v1 = service.db_session.scalars(
            select(BomItem).where(BomItem.import_id == r1["import_id"])
        ).all()
        tag_x_items = [b for b in bom_v1 if b.material_tag == "tag-X"]
        assert len(tag_x_items) == 2
        self._map_bom_item(
            service, tag_x_items[0].id, subject,
            mapped_sku_id="sku-conflict-A",
            sku_code_snapshot="SKU-A",
        )
        self._map_bom_item(
            service, tag_x_items[1].id, subject,
            mapped_sku_id="sku-conflict-B",
            sku_code_snapshot="SKU-B",
        )

        # Second ingest with same tag-X
        payload2 = SuIngestPayload(
            idempotency_key="conflict-v2",
            protocol_version="v1",
            project=SuProject(
                code="PRJ-013",
                name="冲突测试",
                client_name="测试客户",
                address="上海市",
            ),
            plugin_meta=SuPluginMeta(
                su_version="2024",
                plugin_version="1.2.0",
            ),
            scenes=[
                SuScene(
                    code="scene-3",
                    name="场景3",
                    area_m2=Decimal("15"),
                    sort_order=1,
                    bom=[
                        SuBomItem(
                            surface="floor",
                            material_tag="tag-X",
                            quantity=Decimal("15"),
                            unit="m2",
                        ),
                    ],
                ),
            ],
        )
        r2 = service.ingest_su_payload(TENANT_A, payload2, subject)

        # tag-X items in new import should stay unmapped (conflict)
        bom_v2 = service.db_session.scalars(
            select(BomItem).where(BomItem.import_id == r2["import_id"])
        ).all()
        for item in bom_v2:
            assert item.mapped_sku_id is None, (
                f"tag {item.material_tag} should be unmapped due to conflict"
            )

        # The audit/outbox payload should include conflicts
        events = service.db_session.scalars(
            select(OutboxEvent).where(
                OutboxEvent.tenant_id == TENANT_A,
                OutboxEvent.event_type == "quote.ingested",
                OutboxEvent.aggregate_id == r2["import_id"],
            )
        ).all()
        assert len(events) == 1
        conflicts = events[0].payload.get("mapping_inherit_conflicts", [])
        assert "tag-X" in conflicts

    def test_new_material_tag_stays_unmapped(self, service):
        """A tag that is new (not in previous batch) stays unmapped."""
        subject = _make_subject()

        # First ingest with only floor tags
        p1 = _make_su_payload(idempotency_key="newtag-v1", project_code="PRJ-014")
        r1 = service.ingest_su_payload(TENANT_A, p1, subject)

        # Map all items in first import
        bom_v1 = service.db_session.scalars(
            select(BomItem).where(BomItem.import_id == r1["import_id"])
        ).all()
        for b in bom_v1:
            self._map_bom_item(service, b.id, subject)

        # Second ingest adds a completely new tag
        payload2 = SuIngestPayload(
            idempotency_key="newtag-v2",
            protocol_version="v1",
            project=SuProject(
                code="PRJ-014",
                name="新标签测试",
                client_name="测试客户",
                address="上海市",
            ),
            plugin_meta=SuPluginMeta(
                su_version="2024",
                plugin_version="1.2.0",
            ),
            scenes=[
                SuScene(
                    code="scene-new",
                    name="新场景",
                    area_m2=Decimal("30"),
                    sort_order=1,
                    bom=[
                        SuBomItem(
                            surface="ceiling",
                            material_tag="全新材料-未映射",
                            quantity=Decimal("30"),
                            unit="m2",
                        ),
                    ],
                ),
            ],
        )
        r2 = service.ingest_su_payload(TENANT_A, payload2, subject)

        bom_v2 = service.db_session.scalars(
            select(BomItem).where(BomItem.import_id == r2["import_id"])
        ).all()
        for item in bom_v2:
            assert item.mapped_sku_id is None, (
                f"New tag {item.material_tag} should be unmapped"
            )


# ===================================================================
# Error flows
# ===================================================================
class TestErrorFlows:
    """Invalid payloads raise appropriate errors."""

    def test_missing_idempotency_key(self, service):
        """Payload without idempotency_key should fail validation (Pydantic)."""
        _make_subject()
        with pytest.raises(ValidationError):
            SuIngestPayload(
                # missing idempotency_key
                protocol_version="v1",
                project=SuProject(
                    code="PRJ-ERR",
                    name="Error",
                    client_name="Client",
                    address="Addr",
                ),
                plugin_meta=SuPluginMeta(
                    su_version="2024",
                    plugin_version="1.2.0",
                ),
                scenes=[],
            )

    def test_missing_project(self, service):
        """Payload without project should fail validation."""
        _make_subject()
        with pytest.raises(ValidationError):
            SuIngestPayload(
                idempotency_key="err-no-proj",
                protocol_version="v1",
                # missing project
                plugin_meta=SuPluginMeta(
                    su_version="2024",
                    plugin_version="1.2.0",
                ),
                scenes=[],
            )

    def test_missing_project_code(self, service):
        """Payload with project but no code should fail validation."""
        _make_subject()
        with pytest.raises(ValidationError):
            SuIngestPayload(
                idempotency_key="err-no-code",
                protocol_version="v1",
                project=SuProject(
                    code="",  # empty string
                    name="Test",
                    client_name="Client",
                    address="Addr",
                ),
                plugin_meta=SuPluginMeta(
                    su_version="2024",
                    plugin_version="1.2.0",
                ),
                scenes=[],
            )

    def test_missing_scene_code(self, service):
        """Payload with scene but no code should fail validation."""
        _make_subject()
        with pytest.raises(ValidationError):
            SuIngestPayload(
                idempotency_key="err-no-scene-code",
                protocol_version="v1",
                project=SuProject(
                    code="PRJ-OK",
                    name="Test",
                    client_name="Client",
                    address="Addr",
                ),
                plugin_meta=SuPluginMeta(
                    su_version="2024",
                    plugin_version="1.2.0",
                ),
                scenes=[
                    SuScene(
                        code="",  # empty
                        name="Bad Scene",
                        area_m2=Decimal("10"),
                    ),
                ],
            )


# ===================================================================
# Multiple scenes ingest
# ===================================================================
class TestMultiScene:
    """Ingest with multiple scenes."""

    def test_multi_scene_creates_all_scenes(self, service):
        subject = _make_subject()
        payload = SuIngestPayload(
            idempotency_key="multi-scene-001",
            protocol_version="v1",
            project=SuProject(
                code="PRJ-MULTI",
                name="多场景项目",
                client_name="测试客户",
                address="上海市",
            ),
            plugin_meta=SuPluginMeta(
                su_version="2024",
                plugin_version="1.2.0",
            ),
            scenes=[
                SuScene(
                    code="living-room",
                    name="客厅",
                    area_m2=Decimal("35.20"),
                    sort_order=1,
                    bom=[
                        SuBomItem(
                            surface="floor",
                            material_tag="瓷砖-800x800",
                            quantity=Decimal("35.2"),
                            unit="m2",
                        ),
                    ],
                ),
                SuScene(
                    code="kitchen",
                    name="厨房",
                    area_m2=Decimal("15.00"),
                    sort_order=2,
                    bom=[
                        SuBomItem(
                            surface="floor",
                            material_tag="防滑砖-600x600",
                            quantity=Decimal("15.0"),
                            unit="m2",
                        ),
                        SuBomItem(
                            surface="wall",
                            material_tag="墙砖-300x600",
                            quantity=Decimal("40.0"),
                            unit="m2",
                        ),
                    ],
                ),
                SuScene(
                    code="bathroom",
                    name="卫生间",
                    area_m2=Decimal("8.50"),
                    sort_order=3,
                    bom=[],
                ),
            ],
        )
        result = service.ingest_su_payload(TENANT_A, payload, subject)

        scenes = service.db_session.scalars(
            select(QuoteScene).where(
                QuoteScene.import_id == result["import_id"],
            ).order_by(QuoteScene.sort_order)
        ).all()
        assert len(scenes) == 3
        assert scenes[0].code == "living-room"
        assert scenes[1].code == "kitchen"
        assert scenes[2].code == "bathroom"

        # Verify bom counts per scene
        for s in scenes:
            item_count = service.db_session.scalar(
                select(func.count()).select_from(BomItem).where(
                    BomItem.scene_id == s.id,
                )
            )
            if s.code == "living-room":
                assert item_count == 1
            elif s.code == "kitchen":
                assert item_count == 2
            elif s.code == "bathroom":
                assert item_count == 0

    def test_multi_scene_outbox_counts(self, service):
        subject = _make_subject()
        payload = SuIngestPayload(
            idempotency_key="multi-outbox-001",
            protocol_version="v1",
            project=SuProject(
                code="PRJ-OBX",
                name="Outbox Counts",
                client_name="测试客户",
                address="上海市",
            ),
            plugin_meta=SuPluginMeta(
                su_version="2024",
                plugin_version="1.2.0",
            ),
            scenes=[
                SuScene(
                    code="s1",
                    name="S1",
                    area_m2=Decimal("10"),
                    sort_order=1,
                    bom=[
                        SuBomItem(
                            surface="floor",
                            material_tag="tag-a",
                            quantity=Decimal("10"),
                            unit="m2",
                        ),
                    ],
                ),
                SuScene(
                    code="s2",
                    name="S2",
                    area_m2=Decimal("20"),
                    sort_order=2,
                    bom=[
                        SuBomItem(
                            surface="wall",
                            material_tag="tag-b",
                            quantity=Decimal("20"),
                            unit="m2",
                        ),
                        SuBomItem(
                            surface="ceiling",
                            material_tag="tag-c",
                            quantity=Decimal("20"),
                            unit="m2",
                        ),
                    ],
                ),
            ],
        )
        result = service.ingest_su_payload(TENANT_A, payload, subject)

        events = service.db_session.scalars(
            select(OutboxEvent).where(
                OutboxEvent.aggregate_id == result["import_id"],
                OutboxEvent.event_type == "quote.ingested",
            )
        ).all()
        assert len(events) == 1
        assert events[0].payload["scene_count"] == 2
        assert events[0].payload["bom_count"] == 3
