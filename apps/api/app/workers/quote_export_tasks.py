"""Celery task for quote export rendering and upload."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select

from app.core.config import get_settings
from app.core.storage import build_storage
from app.db.session import SessionLocal
from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.models import IdentityAuditEvent
from app.domains.quote.export import render_excel, render_pdf
from app.domains.quote.models import BomItem, QuoteExport, QuoteImport, QuoteProject, QuoteScene
from app.workers.celery_app import celery_app


@celery_app.task(name="quote.export", queue="default", max_retries=3)
def export_quote(
    export_id: str,
    tenant_id: str,
    quote_id: str,
    client_id: str = "supply-web",
    client_type: str = "web",
) -> None:
    """Celery task to render and upload a quote export.

    Lifecycle: pending -> processing -> completed | failed.

    Args:
        export_id: UUID of the QuoteExport record.
        tenant_id: Tenant UUID.
        quote_id: UUID of the QuoteProject.
        client_id: Original client id from the subject who requested the export.
        client_type: Original client type from the subject.
    """
    settings = get_settings()
    db = SessionLocal()

    export = db.scalar(
        select(QuoteExport).where(QuoteExport.id == export_id)
    )
    if export is None:
        db.close()
        return

    created_by = export.created_by

    try:
        # Update status -> processing
        export.status = "processing"
        db.commit()

        # Gather bom data and project info
        project_info = _gather_project_info(db, quote_id, tenant_id)
        bom_data = _gather_bom_data(db, quote_id, tenant_id)

        # Render
        if export.format == "excel":
            content = render_excel(export.template, bom_data, project_info)
            content_type = (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            ext = "xlsx"
        else:
            content = render_pdf(export.template, bom_data, project_info)
            content_type = "application/pdf"
            ext = "pdf"

        # Upload to object storage
        storage = build_storage(settings)
        path = f"tenants/{tenant_id}/exports/quotes/{export_id}.{ext}"
        obj = storage.put_bytes(path, content_type, content)

        # Update -> completed
        now = datetime.now(UTC)
        export.status = "completed"
        export.file_object_id = obj.path
        export.completed_at = now
        export.updated_at = now

        # Audit: quote.export.complete
        _write_export_audit(
            db, tenant_id, created_by, "quote.export.complete", export_id,
            client_id=client_id, client_type=client_type,
        )
        db.commit()

    except Exception as exc:
        now = datetime.now(UTC)
        export.status = "failed"
        export.error_message = str(exc)[:500]
        export.completed_at = now
        export.updated_at = now

        # Audit: quote.export.fail
        _write_export_audit(
            db, tenant_id, created_by, "quote.export.fail", export_id,
            error_code=exc.__class__.__name__,
            client_id=client_id, client_type=client_type,
        )
        db.commit()
        raise  # Celery will retry based on max_retries
    finally:
        db.close()


def _write_export_audit(
    db,
    tenant_id: str,
    created_by: str | None,
    action: str,
    export_id: str,
    error_code: str | None = None,
    client_id: str = "supply-web",
    client_type: str = "web",
) -> None:
    """Write an identity audit event for the export lifecycle."""
    event = IdentityAuditEvent(
        id=str(uuid4()),
        subject_scope=SubjectScope.TENANT.value,
        identity_user_id=created_by,
        client_id=client_id,
        client_type=client_type,
        tenant_id=tenant_id,
        action=action,
        target_type="quote_export",
        target_id=export_id,
        result="success" if error_code is None else "failed",
        error_code=error_code,
        trace_id="",
    )
    db.add(event)
    db.flush()


# ---------------------------------------------------------------------------
# Data gathering helpers
# ---------------------------------------------------------------------------
def _gather_project_info(db, quote_id: str, tenant_id: str) -> dict:
    """Collect project metadata for the export."""
    project = db.scalar(
        select(QuoteProject).where(
            QuoteProject.id == quote_id,
            QuoteProject.tenant_id == tenant_id,
        )
    )
    if project is None:
        return {
            "code": "",
            "name": "",
            "client_name": "",
            "address": "",
            "total_amount": "",
        }

    # Compute total amount from bom items
    total = _compute_quote_total(db, quote_id, tenant_id)

    return {
        "code": project.code,
        "name": project.name,
        "client_name": project.client_name,
        "address": project.address,
        "total_amount": str(total) if total is not None else "",
    }


def _gather_bom_data(db, quote_id: str, tenant_id: str) -> list[dict]:
    """Collect all bom items with scene names for the latest active import."""
    # Find active import for this quote
    active_import = db.scalar(
        select(QuoteImport).where(
            QuoteImport.quote_project_id == quote_id,
            QuoteImport.tenant_id == tenant_id,
            QuoteImport.status == "active",
        )
    )
    if active_import is None:
        return []

    # Get all scenes for this import
    scenes = db.scalars(
        select(QuoteScene).where(
            QuoteScene.import_id == active_import.id,
            QuoteScene.tenant_id == tenant_id,
            QuoteScene.deleted_at.is_(None),
        ).order_by(QuoteScene.sort_order)
    ).all()

    scene_map = {s.id: s.name for s in scenes}

    # Get all bom items
    bom_items = db.scalars(
        select(BomItem).where(
            BomItem.import_id == active_import.id,
            BomItem.tenant_id == tenant_id,
            BomItem.deleted_at.is_(None),
        )
    ).all()

    result = []
    for item in bom_items:
        subtotal = _compute_item_subtotal(item)
        result.append({
            "scene": scene_map.get(item.scene_id, ""),
            "surface": item.surface_type,
            "material_tag": item.material_tag,
            "quantity": str(item.quantity),
            "unit": item.unit,
            "sku_code": item.sku_code_snapshot,
            "sku_name": item.sku_name_snapshot,
            "brand": item.brand_name_snapshot,
            "unit_price": (
                str(item.unit_price_snapshot)
                if item.unit_price_snapshot is not None
                else None
            ),
            "subtotal": str(subtotal) if subtotal is not None else None,
            "notes": item.notes,
        })

    return result


def _compute_item_subtotal(item: BomItem) -> float | None:
    """Compute subtotal from quantity * unit_price."""
    if item.quantity is not None and item.unit_price_snapshot is not None:
        return float(item.quantity * item.unit_price_snapshot)
    return None


def _compute_quote_total(db, quote_id: str, tenant_id: str) -> float | None:
    """Sum up all bom item subtotals for a quote."""
    active_import = db.scalar(
        select(QuoteImport).where(
            QuoteImport.quote_project_id == quote_id,
            QuoteImport.tenant_id == tenant_id,
            QuoteImport.status == "active",
        )
    )
    if active_import is None:
        return None

    bom_items = db.scalars(
        select(BomItem).where(
            BomItem.import_id == active_import.id,
            BomItem.tenant_id == tenant_id,
            BomItem.deleted_at.is_(None),
            BomItem.mapped_sku_id.isnot(None),
        )
    ).all()

    total = 0.0
    for item in bom_items:
        sub = _compute_item_subtotal(item)
        if sub is not None:
            total += sub

    return total if bom_items else None
