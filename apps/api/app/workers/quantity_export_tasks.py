"""Celery task for secure quantity exports."""

from datetime import UTC, datetime

from sqlalchemy import select

from app.core.config import get_settings
from app.core.storage import build_storage
from app.db.session import SessionLocal
from app.domains.quantity.export import render_excel, render_pdf
from app.domains.quantity.models import (
    QuantityComponent,
    QuantityExport,
    QuantityMaterialSnapshot,
    QuantityModelVersion,
    QuantityOperationVersion,
    QuantityPart,
    QuantitySheet,
)
from app.workers.celery_app import celery_app


@celery_app.task(name="quantity.export", queue="default", max_retries=3)
def export_quantity(export_id: str, tenant_id: str, operation_version_id: str) -> None:
    db = SessionLocal()
    export = db.scalar(
        select(QuantityExport).where(
            QuantityExport.id == export_id, QuantityExport.tenant_id == tenant_id
        )
    )
    if export is None:
        db.close()
        return
    try:
        export.status = "processing"
        db.commit()
        project_info, rows = _gather_data(db, tenant_id, operation_version_id)
        content = (
            render_excel(export.template, export.include_prices, project_info, rows)
            if export.format == "excel"
            else render_pdf(export.template, export.include_prices, project_info, rows)
        )
        content_type = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            if export.format == "excel"
            else "application/pdf"
        )
        extension = "xlsx" if export.format == "excel" else "pdf"
        obj = build_storage(get_settings()).put_bytes(
            f"tenants/{tenant_id}/exports/quantities/{export.id}.{extension}", content_type, content
        )
        export.status = "completed"
        export.file_object_id = obj.path
        export.completed_at = datetime.now(UTC)
        db.commit()
    except Exception as error:
        export.status = "failed"
        export.error_message = str(error)[:500]
        export.completed_at = datetime.now(UTC)
        db.commit()
        raise
    finally:
        db.close()


def _gather_data(db, tenant_id: str, operation_version_id: str) -> tuple[dict, list[dict]]:
    operation = db.scalar(
        select(QuantityOperationVersion).where(
            QuantityOperationVersion.id == operation_version_id,
            QuantityOperationVersion.tenant_id == tenant_id,
        )
    )
    if operation is None:
        raise ValueError("Operation version not found")
    model = db.get(QuantityModelVersion, operation.model_version_id)
    sheet = db.get(QuantitySheet, model.sheet_id) if model else None
    project_info = {
        "code": sheet.project_code if sheet else "",
        "name": sheet.name if sheet else "",
    }
    rows = []
    for part, component in db.execute(
        select(QuantityPart, QuantityComponent)
        .join(QuantityComponent, QuantityPart.component_id == QuantityComponent.id)
        .where(QuantityPart.model_version_id == operation.model_version_id)
    ):
        snapshot = db.scalar(
            select(QuantityMaterialSnapshot).where(
                QuantityMaterialSnapshot.operation_version_id == operation.id,
                QuantityMaterialSnapshot.part_id == part.id,
            )
        )
        rows.append(
            {
                "component": component.name,
                "part": part.name,
                "material_tag": part.material_tag,
                "quantity": snapshot.quantity if snapshot else part.quantity,
                "unit": part.unit,
                "sku_name": snapshot.sku_name if snapshot else None,
                "unit_price": snapshot.unit_price if snapshot else None,
                "subtotal": snapshot.subtotal if snapshot else None,
            }
        )
    return project_info, rows
