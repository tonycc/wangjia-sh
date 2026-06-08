"""
Tests for QuoteService export methods: create_export, get_export_status.

Covers:
- Creating export records with Excel and PDF formats
- Validation of format and template parameters
- Export belongs to correct quote project and tenant
- Cross-tenant access returns 404
- Getting export status (pending → no file_url)
- Export not found raising error
- Multiple exports per quote
"""

from dataclasses import dataclass
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.identity.models import (
    AppClient,
    Tenant,
)
from app.domains.quote.models import (
    QuoteExport,
    QuoteProject,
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


def _make_subject(tenant_id: str = TENANT_A) -> MockSubject:
    return MockSubject(tenant_id=tenant_id)


def _create_project(
    db_session: Session,
    code: str = "Q-001",
    name: str = "Test Project",
    client_name: str = "Test Client",
    address: str = "123 Test St",
    tenant_id: str = TENANT_A,
) -> QuoteProject:
    """Create a simple project for export testing."""
    subject = _make_subject(tenant_id)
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
    db_session.add(project)
    db_session.flush()
    return project


# ---------------------------------------------------------------------------
# Service fixture
# ---------------------------------------------------------------------------
@pytest.fixture
def service(db_session: Session):
    from app.domains.quote.service import QuoteService

    return QuoteService(db_session=db_session)


# ===================================================================
# Create export
# ===================================================================
class TestCreateExport:
    def test_create_export_excel(self, service, db_session: Session):
        """Create export record returns dict with id, status=pending."""
        project = _create_project(db_session, "Q-EX01")
        subject = _make_subject(TENANT_A)

        result = service.create_export(
            TENANT_A, project.id, "excel", "detailed", subject
        )

        assert "id" in result
        assert result["format"] == "excel"
        assert result["template"] == "detailed"
        assert result["status"] == "pending"
        assert result["quote_project_id"] == project.id
        assert result["file_url"] is None
        assert result["error_message"] is None
        assert result["created_at"] is not None

        # Verify record in DB
        export = db_session.scalar(
            select(QuoteExport).where(QuoteExport.id == result["id"])
        )
        assert export is not None
        assert export.format == "excel"
        assert export.status == "pending"

    def test_create_export_pdf(self, service, db_session: Session):
        """Creating a PDF export works."""
        project = _create_project(db_session, "Q-PDF")
        subject = _make_subject(TENANT_A)

        result = service.create_export(
            TENANT_A, project.id, "pdf", "summary", subject
        )

        assert result["format"] == "pdf"
        assert result["template"] == "summary"
        assert result["status"] == "pending"

    def test_default_template(self, service, db_session: Session):
        """Create with 'detailed' (default) template."""
        project = _create_project(db_session, "Q-DEF-TPL")
        subject = _make_subject(TENANT_A)

        result = service.create_export(
            TENANT_A, project.id, "excel", "detailed", subject
        )

        assert result["template"] == "detailed"

    def test_invalid_format_rejected(self, service, db_session: Session):
        """Format='csv' raises ValueError."""
        project = _create_project(db_session, "Q-FMT-CSV")
        subject = _make_subject(TENANT_A)

        with pytest.raises(ValueError, match="Invalid format"):
            service.create_export(
                TENANT_A, project.id, "csv", "detailed", subject
            )

    def test_invalid_template_rejected(self, service, db_session: Session):
        """Template='fancy' raises ValueError."""
        project = _create_project(db_session, "Q-TPL-BAD")
        subject = _make_subject(TENANT_A)

        with pytest.raises(ValueError, match="Invalid template"):
            service.create_export(
                TENANT_A, project.id, "excel", "fancy", subject
            )

    def test_export_belongs_to_correct_quote_and_tenant(
        self, service, db_session: Session
    ):
        """Export record references correct quote_project_id and tenant_id."""
        project = _create_project(db_session, "Q-OWNER")
        subject = _make_subject(TENANT_A)

        result = service.create_export(
            TENANT_A, project.id, "excel", "simple", subject
        )

        export = db_session.scalar(
            select(QuoteExport).where(QuoteExport.id == result["id"])
        )
        assert export is not None
        assert export.quote_project_id == project.id
        assert export.tenant_id == TENANT_A

    def test_cross_tenant_access_raises_not_found(
        self, service, db_session: Session
    ):
        """Creating export for a quote in another tenant raises error."""
        project = _create_project(db_session, "Q-TENANT-A", tenant_id=TENANT_A)
        subject_b = _make_subject(TENANT_B)

        from app.domains.quote.errors import QuoteNotFoundError

        with pytest.raises(QuoteNotFoundError):
            service.create_export(
                TENANT_B, project.id, "excel", "detailed", subject_b
            )

    def test_multiple_exports_per_quote(self, service, db_session: Session):
        """Can create multiple export records for the same quote."""
        project = _create_project(db_session, "Q-MULTI")
        subject = _make_subject(TENANT_A)

        result1 = service.create_export(
            TENANT_A, project.id, "excel", "detailed", subject
        )
        result2 = service.create_export(
            TENANT_A, project.id, "pdf", "summary", subject
        )

        assert result1["id"] != result2["id"]
        assert result1["format"] == "excel"
        assert result2["format"] == "pdf"

        # Both reference same project
        assert result1["quote_project_id"] == project.id
        assert result2["quote_project_id"] == project.id


# ===================================================================
# Get export status
# ===================================================================
class TestGetExportStatus:
    def test_get_status_pending(self, service, db_session: Session):
        """Get status for pending export: returns status, file_url=null."""
        project = _create_project(db_session, "Q-STAT-PEND")
        subject = _make_subject(TENANT_A)
        created = service.create_export(
            TENANT_A, project.id, "excel", "detailed", subject
        )

        result = service.get_export_status(
            TENANT_A, project.id, created["id"]
        )

        assert result["id"] == created["id"]
        assert result["status"] == "pending"
        assert result["file_url"] is None
        assert result["format"] == "excel"

    def test_export_not_found_raises_error(self, service, db_session: Session):
        """Querying non-existent export raises QuoteNotFoundError."""
        project = _create_project(db_session, "Q-NOEXPORT")

        from app.domains.quote.errors import QuoteNotFoundError

        with pytest.raises(QuoteNotFoundError, match="not found"):
            service.get_export_status(
                TENANT_A, project.id, "nonexistent-export-id"
            )

    def test_get_status_cross_tenant_not_found(
        self, service, db_session: Session
    ):
        """Query export from other tenant raises QuoteNotFoundError."""
        project = _create_project(db_session, "Q-CROSS-ST", tenant_id=TENANT_A)
        subject_a = _make_subject(TENANT_A)
        created = service.create_export(
            TENANT_A, project.id, "excel", "detailed", subject_a
        )

        from app.domains.quote.errors import QuoteNotFoundError

        with pytest.raises(QuoteNotFoundError, match="not found"):
            service.get_export_status(
                TENANT_B, project.id, created["id"]
            )

    def test_wrong_quote_id_not_found(self, service, db_session: Session):
        """Query export with wrong quote_id raises QuoteNotFoundError."""
        project = _create_project(db_session, "Q-WRONG-Q")
        other_project = _create_project(db_session, "Q-OTHER")
        subject = _make_subject(TENANT_A)
        created = service.create_export(
            TENANT_A, project.id, "pdf", "simple", subject
        )

        from app.domains.quote.errors import QuoteNotFoundError

        with pytest.raises(QuoteNotFoundError, match="not found"):
            service.get_export_status(
                TENANT_A, other_project.id, created["id"]
            )
