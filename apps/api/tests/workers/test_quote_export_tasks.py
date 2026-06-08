"""
Tests for quote export Celery task.

Uses SQLite in-memory database, calls the task via .apply() in eager mode,
and verifies status transitions.
"""

from dataclasses import dataclass
from decimal import Decimal
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.domains.identity.base import _AuditedBase
from app.domains.identity.models import AppClient, IdentityAuditEvent, Tenant
from app.domains.quote.models import (
    BomItem,
    QuoteExport,
    QuoteImport,
    QuoteProject,
    QuoteScene,
)
from app.workers import quote_export_tasks as task_module
from app.workers.celery_app import celery_app

TENANT_A = "test-tenant-a"
TENANT_B = "test-tenant-b"


# ---------------------------------------------------------------------------
# Mock Subject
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
    """Create test tenants and identity records."""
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


def _create_project(
    db_session: Session,
    code: str = "Q-001",
    tenant_id: str = TENANT_A,
) -> QuoteProject:
    subject = MockSubject(tenant_id=tenant_id)
    project = QuoteProject(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code=code,
        name="Test Project",
        client_name="Test Client",
        address="123 Test St",
        status="active",
        created_by=subject.identity_user_id,
        updated_by=subject.identity_user_id,
    )
    db_session.add(project)
    db_session.flush()
    return project


def _create_active_import(
    db_session: Session,
    quote_project_id: str,
    tenant_id: str = TENANT_A,
) -> QuoteImport:
    """Create an active import with scenes and bom items."""
    subject = MockSubject(tenant_id=tenant_id)
    imp = QuoteImport(
        id=str(uuid4()),
        tenant_id=tenant_id,
        quote_project_id=quote_project_id,
        idempotency_key=f"ik-{uuid4().hex[:8]}",
        status="active",
        protocol_version="1.0",
        plugin_version="1.2.3",
        su_version="2024",
        created_by=subject.identity_user_id,
        updated_by=subject.identity_user_id,
    )
    db_session.add(imp)

    # Create a scene
    scene = QuoteScene(
        id=str(uuid4()),
        tenant_id=tenant_id,
        import_id=imp.id,
        code="LIVING",
        name="客厅",
        area_m2=Decimal("35.2"),
        sort_order=1,
        created_by=subject.identity_user_id,
        updated_by=subject.identity_user_id,
    )
    db_session.add(scene)

    # Create a bom item
    bom = BomItem(
        id=str(uuid4()),
        tenant_id=tenant_id,
        scene_id=scene.id,
        import_id=imp.id,
        surface_type="地面",
        material_tag="瓷砖-A1",
        quantity=Decimal("35.2"),
        unit="m2",
        mapped_sku_id=str(uuid4()),
        sku_code_snapshot="SKU-001",
        sku_name_snapshot="800×800瓷砖",
        brand_name_snapshot="马可波罗",
        unit_price_snapshot=Decimal("88.00"),
        created_by=subject.identity_user_id,
        updated_by=subject.identity_user_id,
    )
    db_session.add(bom)

    db_session.flush()
    return imp


def _create_export(
    db_session: Session,
    quote_project_id: str,
    format: str = "excel",
    template: str = "detailed",
    status: str = "pending",
    tenant_id: str = TENANT_A,
) -> QuoteExport:
    subject = MockSubject(tenant_id=tenant_id)
    export = QuoteExport(
        id=str(uuid4()),
        tenant_id=tenant_id,
        quote_project_id=quote_project_id,
        format=format,
        template=template,
        status=status,
        created_by=subject.identity_user_id,
        updated_by=subject.identity_user_id,
    )
    db_session.add(export)
    db_session.flush()
    return export


class RecordingStorage:
    """Records put_bytes calls, similar to test_render_pipeline.py."""

    def __init__(self) -> None:
        self.put_calls: list[dict] = []

    def put_bytes(self, path: str, content_type: str, data: bytes) -> MagicMock:
        self.put_calls.append({"path": path, "content_type": content_type, "data": data})
        obj = MagicMock()
        obj.path = path
        obj.url = f"https://example.com/{path}"
        obj.content_type = content_type
        obj.size_bytes = len(data)
        return obj

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://signed.test/{path}?expires={expires_seconds}"


# ===================================================================
# Task Tests
# ===================================================================
class TestExportTask:
    def test_export_task_pending_to_processing_to_completed(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ):
        """Task updates export status: pending -> processing -> completed."""
        project = _create_project(db_session, "Q-TASK01")
        _create_active_import(db_session, project.id)
        export = _create_export(db_session, project.id, "excel", "detailed")

        # Verify initial state
        assert export.status == "pending"
        assert export.file_object_id is None

        # Create a new session factory bound to the same engine so
        # the task's db.close() does not close the test session.
        engine = db_session.get_bind()
        _TaskSession = sessionmaker(bind=engine)
        monkeypatch.setattr(task_module, "SessionLocal", _TaskSession)
        monkeypatch.setattr(task_module, "get_settings", Settings)
        monkeypatch.setattr(
            task_module, "build_storage", lambda settings: RecordingStorage()
        )
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True

        try:
            task_module.export_quote.apply(
                args=[export.id, TENANT_A, project.id]
            )
        finally:
            celery_app.conf.task_always_eager = False
            celery_app.conf.task_eager_propagates = False

        # Refresh from DB
        db_session.expire_all()
        updated = db_session.scalar(
            select(QuoteExport).where(QuoteExport.id == export.id)
        )
        assert updated is not None
        assert updated.status == "completed"
        assert updated.file_object_id is not None
        assert "exports/quotes" in updated.file_object_id
        assert updated.file_object_id.endswith(".xlsx")
        assert updated.completed_at is not None

        # Verify audit event was written
        audit_event = db_session.scalar(
            select(IdentityAuditEvent).where(
                IdentityAuditEvent.target_id == export.id,
                IdentityAuditEvent.action == "quote.export.complete",
            )
        )
        assert audit_event is not None, "quote.export.complete audit must exist"

    def test_export_task_storage_key_correct(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ):
        """Storage key format: tenants/{tenant_id}/exports/quotes/{export_id}.{format}"""
        project = _create_project(db_session, "Q-TASK02")
        _create_active_import(db_session, project.id)
        export = _create_export(db_session, project.id, "excel", "detailed")

        storage = RecordingStorage()
        engine = db_session.get_bind()
        _TaskSession = sessionmaker(bind=engine)
        monkeypatch.setattr(task_module, "SessionLocal", _TaskSession)
        monkeypatch.setattr(task_module, "get_settings", Settings)
        monkeypatch.setattr(task_module, "build_storage", lambda settings: storage)

        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True

        try:
            task_module.export_quote.apply(
                args=[export.id, TENANT_A, project.id]
            )
        finally:
            celery_app.conf.task_always_eager = False
            celery_app.conf.task_eager_propagates = False

        # Verify put_bytes was called with correct path
        assert len(storage.put_calls) == 1
        path = storage.put_calls[0]["path"]
        assert path.startswith(f"tenants/{TENANT_A}/exports/quotes/")
        assert path.endswith(".xlsx")
        assert export.id in path

    def test_export_task_render_error_status_failed(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ):
        """Render exception -> status='failed', error_message set."""
        project = _create_project(db_session, "Q-ERR01")
        _create_active_import(db_session, project.id)
        export = _create_export(db_session, project.id, "excel", "detailed")

        engine = db_session.get_bind()
        _TaskSession = sessionmaker(bind=engine)
        monkeypatch.setattr(task_module, "SessionLocal", _TaskSession)
        monkeypatch.setattr(task_module, "get_settings", Settings)
        monkeypatch.setattr(
            task_module,
            "render_excel",
            MagicMock(side_effect=RuntimeError("Simulated render failure")),
        )
        monkeypatch.setattr(
            task_module, "build_storage", lambda settings: RecordingStorage()
        )
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True

        try:
            # The task catches the error, updates status to failed, then
            # re-raises. With eager_propagates=True it propagates to us.
            with pytest.raises(RuntimeError, match="Simulated render failure"):
                task_module.export_quote.apply(
                    args=[export.id, TENANT_A, project.id]
                )
        finally:
            celery_app.conf.task_always_eager = False
            celery_app.conf.task_eager_propagates = False

        # Even though it re-raised, status should be updated to failed
        db_session.expire_all()
        updated = db_session.scalar(
            select(QuoteExport).where(QuoteExport.id == export.id)
        )
        assert updated is not None
        assert updated.status == "failed"
        assert "Simulated render failure" in updated.error_message
        assert updated.completed_at is not None

        # Verify audit event was written
        audit_event = db_session.scalar(
            select(IdentityAuditEvent).where(
                IdentityAuditEvent.target_id == export.id,
                IdentityAuditEvent.action == "quote.export.fail",
            )
        )
        assert audit_event is not None, "quote.export.fail audit must exist"
        assert audit_event.error_code == "RuntimeError"

    def test_export_task_handles_weasyprint_error(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ):
        """WeasyPrint errors are caught and reported in PDF export."""
        project = _create_project(db_session, "Q-WP-ERR")
        _create_active_import(db_session, project.id)
        export = _create_export(db_session, project.id, "pdf", "detailed")

        engine = db_session.get_bind()
        _TaskSession = sessionmaker(bind=engine)
        monkeypatch.setattr(task_module, "SessionLocal", _TaskSession)
        monkeypatch.setattr(task_module, "get_settings", Settings)
        monkeypatch.setattr(
            task_module,
            "render_pdf",
            MagicMock(side_effect=RuntimeError("WeasyPrint rendering error")),
        )
        monkeypatch.setattr(
            task_module, "build_storage", lambda settings: RecordingStorage()
        )
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True

        try:
            with pytest.raises(RuntimeError, match="WeasyPrint rendering error"):
                task_module.export_quote.apply(
                    args=[export.id, TENANT_A, project.id]
                )
        finally:
            celery_app.conf.task_always_eager = False
            celery_app.conf.task_eager_propagates = False

        db_session.expire_all()
        updated = db_session.scalar(
            select(QuoteExport).where(QuoteExport.id == export.id)
        )
        assert updated is not None
        assert updated.status == "failed"
        assert "WeasyPrint rendering error" in updated.error_message

    def test_pdf_export_task_completes(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ):
        """PDF export task completes successfully from pending to completed."""
        import weasyprint as _wp

        _ = _wp  # Verify import works

        project = _create_project(db_session, "Q-PDF-OK")
        _create_active_import(db_session, project.id)
        export = _create_export(db_session, project.id, "pdf", "detailed")

        engine = db_session.get_bind()
        _TaskSession = sessionmaker(bind=engine)
        monkeypatch.setattr(task_module, "SessionLocal", _TaskSession)
        monkeypatch.setattr(task_module, "get_settings", Settings)
        monkeypatch.setattr(
            task_module, "build_storage", lambda settings: RecordingStorage()
        )
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True

        try:
            task_module.export_quote.apply(
                args=[export.id, TENANT_A, project.id]
            )
        finally:
            celery_app.conf.task_always_eager = False
            celery_app.conf.task_eager_propagates = False

        db_session.expire_all()
        updated = db_session.scalar(
            select(QuoteExport).where(QuoteExport.id == export.id)
        )
        assert updated is not None
        assert updated.status == "completed"
        assert updated.file_object_id is not None
        assert updated.file_object_id.endswith(".pdf")

    def test_export_not_found_returns_early(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """Calling task with nonexistent export_id does not crash."""
        monkeypatch.setattr(task_module, "get_settings", Settings)
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True

        try:
            result = task_module.export_quote.apply(
                args=["nonexistent-id", TENANT_A, "nonexistent-quote"]
            )
            # Should return None without error
            assert result.get() is None
        finally:
            celery_app.conf.task_always_eager = False
            celery_app.conf.task_eager_propagates = False

    def test_export_error_message_truncated(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ):
        """Very long error messages are truncated to 500 chars."""
        project = _create_project(db_session, "Q-LONGERR")
        _create_active_import(db_session, project.id)
        export = _create_export(db_session, project.id, "excel", "detailed")

        long_message = "X" * 1000

        engine = db_session.get_bind()
        _TaskSession = sessionmaker(bind=engine)
        monkeypatch.setattr(task_module, "SessionLocal", _TaskSession)
        monkeypatch.setattr(task_module, "get_settings", Settings)
        monkeypatch.setattr(
            task_module,
            "render_excel",
            MagicMock(side_effect=RuntimeError(long_message)),
        )
        monkeypatch.setattr(
            task_module, "build_storage", lambda settings: RecordingStorage()
        )
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True

        try:
            with pytest.raises(RuntimeError):
                task_module.export_quote.apply(
                    args=[export.id, TENANT_A, project.id]
                )
        finally:
            celery_app.conf.task_always_eager = False
            celery_app.conf.task_eager_propagates = False

        db_session.expire_all()
        updated = db_session.scalar(
            select(QuoteExport).where(QuoteExport.id == export.id)
        )
        assert updated is not None
        assert updated.status == "failed"
        assert len(updated.error_message) <= 500
