from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.quantity.models import (
    QuantityComponent,
    QuantityExport,
    QuantityMaterialSnapshot,
    QuantityModelVersion,
    QuantityOperationVersion,
    QuantityPart,
    QuantitySheet,
)
from app.workers import quantity_export_tasks as task_module


def test_missing_quantity_export_is_ignored(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(task_module, "SessionLocal", Session)
    task_module.export_quantity("missing", "tenant", "operation")
    with Session() as db:
        assert db.query(QuantityExport).count() == 0


def test_quantity_export_is_rendered_uploaded_and_completed(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        sheet = QuantitySheet(
            id="sheet", tenant_id="tenant", project_code="XM-WORKER", name="导出项目"
        )
        model = QuantityModelVersion(
            id="model",
            tenant_id="tenant",
            sheet_id="sheet",
            version_no=1,
            model_key="model",
            source_version="v1",
            idempotency_key="worker-model",
        )
        component = QuantityComponent(
            id="component",
            tenant_id="tenant",
            model_version_id="model",
            code="component",
            name="橱柜",
            component_type="cabinet",
        )
        operation = QuantityOperationVersion(
            id="operation", tenant_id="tenant", model_version_id="model", version_no=1
        )
        part = QuantityPart(
            id="part",
            tenant_id="tenant",
            model_version_id="model",
            component_id="component",
            code="part",
            name="地柜",
            quantity=Decimal("2"),
            unit="套",
            material_tag="wood",
        )
        export = QuantityExport(
            id="export",
            tenant_id="tenant",
            operation_version_id="operation",
            format="excel",
            template="detailed",
            include_prices=False,
        )
        snapshot = QuantityMaterialSnapshot(
            id="snapshot",
            tenant_id="tenant",
            operation_version_id="operation",
            part_id="part",
            sku_name="胡桃木地柜",
            quantity=Decimal("2"),
            unit_price=Decimal("99"),
            subtotal=Decimal("198"),
        )
        db.add_all([sheet, model, component, operation, part, export, snapshot])
        db.commit()

    class Storage:
        def __init__(self):
            self.calls = []

        def put_bytes(self, path, content_type, data, *, public_read: bool = False):
            self.calls.append((path, content_type, data))
            return type("Object", (), {"path": path})()

    storage = Storage()
    monkeypatch.setattr(task_module, "SessionLocal", Session)
    monkeypatch.setattr(task_module, "get_settings", lambda: object())
    monkeypatch.setattr(task_module, "build_storage", lambda _: storage)

    task_module.export_quantity("export", "tenant", "operation")

    with Session() as db:
        completed = db.get(QuantityExport, "export")
        assert completed.status == "completed"
        assert completed.file_object_id.endswith("export.xlsx")
        assert completed.completed_at is not None
    assert storage.calls[0][0] == "tenants/tenant/exports/quantities/export.xlsx"
