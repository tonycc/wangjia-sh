from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.material.models import MaterialBrand, MaterialProduct, MaterialSku
from app.domains.material.service import MaterialService
from app.domains.outbox.service import OutboxService
from app.domains.quantity.models import (
    QuantityComponent,
    QuantityExport,
    QuantityFace,
    QuantityMaterialSnapshot,
    QuantityModelVersion,
    QuantityOperationVersion,
    QuantityPart,
    QuantitySheet,
    QuantitySyncFailure,
)
from app.domains.quantity.su_schemas import SuQuantityPayload


class QuantityService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session
        self._audit = IdentityAuditService(db_session)
        self._outbox = OutboxService(db_session)

    def ingest(self, tenant_id: str, payload: SuQuantityPayload) -> dict:
        if payload.protocol_version != 2:
            raise ValueError("Unsupported protocol version")
        existing = self.db_session.scalar(
            select(QuantityModelVersion).where(
                QuantityModelVersion.tenant_id == tenant_id,
                QuantityModelVersion.idempotency_key == payload.idempotency_key,
            )
        )
        if existing:
            return {"sheet_id": existing.sheet_id, "model_version_id": existing.id}
        sheet = self.db_session.scalar(
            select(QuantitySheet).where(
                QuantitySheet.tenant_id == tenant_id,
                QuantitySheet.project_code == payload.project.code,
            )
        )
        if sheet is None:
            sheet = QuantitySheet(
                id=str(uuid4()),
                tenant_id=tenant_id,
                project_code=payload.project.code,
                name=payload.project.name,
            )
            self.db_session.add(sheet)
            self.db_session.flush()
        version_no = (
            self.db_session.scalar(
                select(QuantityModelVersion.version_no)
                .where(QuantityModelVersion.sheet_id == sheet.id)
                .order_by(QuantityModelVersion.version_no.desc())
            )
            or 0
        ) + 1
        model = QuantityModelVersion(
            id=str(uuid4()),
            tenant_id=tenant_id,
            sheet_id=sheet.id,
            version_no=version_no,
            model_key=payload.model_key,
            source_version=payload.source_version,
            idempotency_key=payload.idempotency_key,
        )
        self.db_session.add(model)
        self.db_session.flush()
        for component_data in payload.components:
            component = QuantityComponent(
                id=str(uuid4()),
                tenant_id=tenant_id,
                model_version_id=model.id,
                code=component_data.code,
                name=component_data.name,
                component_type=component_data.component_type,
            )
            self.db_session.add(component)
            self.db_session.flush()
            for face_data in component_data.faces:
                self.db_session.add(
                    QuantityFace(
                        id=str(uuid4()),
                        tenant_id=tenant_id,
                        model_version_id=model.id,
                        component_id=component.id,
                        code=face_data.code,
                        material_tag=face_data.material_tag,
                        area_m2=face_data.area_m2,
                    )
                )
            for part_data in component_data.parts:
                self.db_session.add(
                    QuantityPart(
                        id=str(uuid4()),
                        tenant_id=tenant_id,
                        model_version_id=model.id,
                        component_id=component.id,
                        code=part_data.code,
                        name=part_data.name,
                        quantity=part_data.quantity,
                        unit=part_data.unit,
                        material_tag=part_data.material_tag,
                    )
                )
        operation = QuantityOperationVersion(
            id=str(uuid4()),
            tenant_id=tenant_id,
            model_version_id=model.id,
            version_no=1,
            status="draft",
        )
        self.db_session.add(operation)
        self.db_session.flush()
        self._inherit_previous_model_mapping(tenant_id, sheet.id, model, operation)
        return {"sheet_id": sheet.id, "model_version_id": model.id}

    def record_transient_failure(
        self, tenant_id: str, payload: dict, message: str
    ) -> QuantitySyncFailure:
        failure = QuantitySyncFailure(
            id=str(uuid4()),
            tenant_id=tenant_id,
            project_code=payload["project"]["code"],
            error_code="TRANSIENT_SYNC_FAILURE",
            error_message=message,
            retriable=True,
            payload_json=payload,
        )
        self.db_session.add(failure)
        return failure

    def get_initial_operation_version(
        self, tenant_id: str, model_version_id: str
    ) -> QuantityOperationVersion:
        operation = self.db_session.scalar(
            select(QuantityOperationVersion)
            .where(
                QuantityOperationVersion.tenant_id == tenant_id,
                QuantityOperationVersion.model_version_id == model_version_id,
            )
            .order_by(QuantityOperationVersion.version_no)
        )
        if operation is None:
            raise ValueError("Operation version not found")
        return operation

    def get_model_parts(self, tenant_id: str, model_version_id: str) -> list[QuantityPart]:
        return list(
            self.db_session.scalars(
                select(QuantityPart).where(
                    QuantityPart.tenant_id == tenant_id,
                    QuantityPart.model_version_id == model_version_id,
                )
            )
        )

    def get_model_faces(self, tenant_id: str, model_version_id: str) -> list[QuantityFace]:
        return list(
            self.db_session.scalars(
                select(QuantityFace)
                .where(
                    QuantityFace.tenant_id == tenant_id,
                    QuantityFace.model_version_id == model_version_id,
                )
                .order_by(QuantityFace.code)
            )
        )

    def create_operation_version(
        self,
        tenant_id: str,
        sheet_id: str,
        model_version_id: str,
        source_operation_version_id: str | None,
        subject,
    ) -> QuantityOperationVersion:
        model = self.db_session.scalar(
            select(QuantityModelVersion).where(
                QuantityModelVersion.id == model_version_id,
                QuantityModelVersion.sheet_id == sheet_id,
                QuantityModelVersion.tenant_id == tenant_id,
            )
        )
        if model is None:
            raise ValueError("Model version not found")
        source = None
        if source_operation_version_id:
            source = self._get_operation(tenant_id, source_operation_version_id)
            if source.model_version_id != model_version_id:
                raise ValueError("Source operation version belongs to another model")
        version_no = (
            self.db_session.scalar(
                select(QuantityOperationVersion.version_no)
                .where(
                    QuantityOperationVersion.tenant_id == tenant_id,
                    QuantityOperationVersion.model_version_id == model_version_id,
                )
                .order_by(QuantityOperationVersion.version_no.desc())
            )
            or 0
        ) + 1
        operation = QuantityOperationVersion(
            id=str(uuid4()),
            tenant_id=tenant_id,
            model_version_id=model_version_id,
            version_no=version_no,
            status="draft",
            source_operation_version_id=source.id if source else None,
        )
        self.db_session.add(operation)
        self.db_session.flush()
        if source:
            self._copy_snapshots(source.id, operation.id, tenant_id)
        self._record_change(
            subject,
            "quantity.operation_version.create",
            operation.id,
            {"source": source_operation_version_id},
        )
        return operation

    def update_part(
        self,
        tenant_id: str,
        operation_version_id: str,
        part_id: str,
        sku_id: str | None,
        quantity: Decimal | None,
        notes: str | None,
        subject,
    ) -> QuantityMaterialSnapshot:
        operation = self._get_draft_operation(tenant_id, operation_version_id)
        part = self.db_session.scalar(
            select(QuantityPart).where(
                QuantityPart.id == part_id,
                QuantityPart.tenant_id == tenant_id,
                QuantityPart.model_version_id == operation.model_version_id,
            )
        )
        if part is None:
            raise ValueError("Part not found")
        snapshot = self.db_session.scalar(
            select(QuantityMaterialSnapshot).where(
                QuantityMaterialSnapshot.tenant_id == tenant_id,
                QuantityMaterialSnapshot.operation_version_id == operation.id,
                QuantityMaterialSnapshot.part_id == part.id,
            )
        )
        if snapshot is None:
            snapshot = QuantityMaterialSnapshot(
                id=str(uuid4()),
                tenant_id=tenant_id,
                operation_version_id=operation.id,
                part_id=part.id,
                quantity=quantity if quantity is not None else part.quantity,
                notes=notes,
            )
            self.db_session.add(snapshot)
        elif quantity is not None:
            snapshot.quantity = quantity
        if notes is not None:
            snapshot.notes = notes
        if sku_id is not None:
            self._apply_sku_snapshot(snapshot, tenant_id, sku_id)
        self._refresh_subtotal(snapshot)
        self.db_session.flush()
        self._record_change(
            subject, "quantity.part.update", part.id, {"operation_version_id": operation.id}
        )
        return snapshot

    def update_face(
        self,
        tenant_id: str,
        operation_version_id: str,
        face_id: str,
        sku_id: str | None,
        notes: str | None,
        subject,
    ) -> QuantityMaterialSnapshot:
        operation = self._get_draft_operation(tenant_id, operation_version_id)
        face = self.db_session.scalar(
            select(QuantityFace).where(
                QuantityFace.id == face_id,
                QuantityFace.tenant_id == tenant_id,
                QuantityFace.model_version_id == operation.model_version_id,
            )
        )
        if face is None:
            raise ValueError("Face not found")
        snapshot = self.db_session.scalar(
            select(QuantityMaterialSnapshot).where(
                QuantityMaterialSnapshot.tenant_id == tenant_id,
                QuantityMaterialSnapshot.operation_version_id == operation.id,
                QuantityMaterialSnapshot.face_id == face.id,
            )
        )
        if snapshot is None:
            snapshot = QuantityMaterialSnapshot(
                id=str(uuid4()),
                tenant_id=tenant_id,
                operation_version_id=operation.id,
                face_id=face.id,
                quantity=face.area_m2,
                notes=notes,
            )
            self.db_session.add(snapshot)
        elif notes is not None:
            snapshot.notes = notes
        if sku_id is not None:
            self._apply_sku_snapshot(snapshot, tenant_id, sku_id)
        self._refresh_subtotal(snapshot)
        self.db_session.flush()
        self._record_change(
            subject, "quantity.face.update", face.id, {"operation_version_id": operation.id}
        )
        return snapshot

    def publish_operation_version(self, tenant_id: str, operation_version_id: str, subject) -> None:
        operation = self._get_draft_operation(tenant_id, operation_version_id)
        operation.status = "published"
        self.db_session.flush()
        self._record_change(subject, "quantity.operation_version.publish", operation.id, {})

    def reprice_operation_version(self, tenant_id: str, operation_version_id: str, subject) -> None:
        operation = self._get_draft_operation(tenant_id, operation_version_id)
        snapshots = self.db_session.scalars(
            select(QuantityMaterialSnapshot).where(
                QuantityMaterialSnapshot.tenant_id == tenant_id,
                QuantityMaterialSnapshot.operation_version_id == operation.id,
                QuantityMaterialSnapshot.sku_id.is_not(None),
            )
        )
        for snapshot in snapshots:
            self._apply_sku_snapshot(snapshot, tenant_id, snapshot.sku_id)
            self._refresh_subtotal(snapshot)
        self.db_session.flush()
        self._record_change(subject, "quantity.operation_version.reprice", operation.id, {})

    def compare_operation_versions(
        self, tenant_id: str, left_operation_version_id: str, right_operation_version_id: str
    ) -> dict:
        left = self._operation_targets(tenant_id, left_operation_version_id)
        right = self._operation_targets(tenant_id, right_operation_version_id)
        added = [right[key] for key in right.keys() - left.keys()]
        deleted = [left[key] for key in left.keys() - right.keys()]
        changed = []
        for key in left.keys() & right.keys():
            fields = [
                field
                for field in ("quantity", "sku_id", "unit_price")
                if left[key][field] != right[key][field]
            ]
            if fields:
                changed.append(
                    {"key": key, "fields": fields, "before": left[key], "after": right[key]}
                )
        return {"added": added, "deleted": deleted, "changed": changed}

    def get_operation_total(self, tenant_id: str, operation_version_id: str) -> Decimal:
        self._get_operation(tenant_id, operation_version_id)
        total = self.db_session.scalar(
            select(func.coalesce(func.sum(QuantityMaterialSnapshot.subtotal), 0)).where(
                QuantityMaterialSnapshot.tenant_id == tenant_id,
                QuantityMaterialSnapshot.operation_version_id == operation_version_id,
            )
        )
        return Decimal(total)

    def create_export(
        self,
        tenant_id: str,
        sheet_id: str,
        operation_version_id: str,
        format: str,
        template: str,
        include_prices: bool,
        subject,
    ) -> QuantityExport:
        if format not in {"excel", "pdf"}:
            raise ValueError("Invalid export format")
        if template not in {"detailed", "simple"}:
            raise ValueError("Invalid export template")
        operation = self._get_operation(tenant_id, operation_version_id)
        model = self.db_session.scalar(
            select(QuantityModelVersion).where(
                QuantityModelVersion.id == operation.model_version_id,
                QuantityModelVersion.sheet_id == sheet_id,
                QuantityModelVersion.tenant_id == tenant_id,
            )
        )
        if model is None:
            raise ValueError("Operation version does not belong to quantity sheet")
        export = QuantityExport(
            id=str(uuid4()),
            tenant_id=tenant_id,
            operation_version_id=operation_version_id,
            format=format,
            template=template,
            include_prices=include_prices,
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(export)
        self.db_session.flush()
        self._record_change(
            subject,
            "quantity.export.create",
            export.id,
            {"format": format, "include_prices": include_prices},
        )
        return export

    def set_export_task_id(self, tenant_id: str, export_id: str, task_id: str) -> None:
        export = self.get_export(tenant_id, export_id)
        export.celery_task_id = task_id

    def get_export(self, tenant_id: str, export_id: str) -> QuantityExport:
        export = self.db_session.scalar(
            select(QuantityExport).where(
                QuantityExport.id == export_id,
                QuantityExport.tenant_id == tenant_id,
            )
        )
        if export is None:
            raise ValueError("Quantity export not found")
        return export

    def list_exports(
        self, tenant_id: str, sheet_id: str, created_by: str | None = None
    ) -> list[QuantityExport]:
        statement = (
            select(QuantityExport)
            .join(
                QuantityOperationVersion,
                QuantityExport.operation_version_id == QuantityOperationVersion.id,
            )
            .join(
                QuantityModelVersion,
                QuantityOperationVersion.model_version_id == QuantityModelVersion.id,
            )
            .where(
                QuantityExport.tenant_id == tenant_id,
                QuantityModelVersion.sheet_id == sheet_id,
            )
            .order_by(QuantityExport.created_at.desc())
        )
        if created_by is not None:
            statement = statement.where(QuantityExport.created_by == created_by)
        return list(self.db_session.scalars(statement))

    def list_sync_failures(
        self, tenant_id: str, project_code: str
    ) -> list[QuantitySyncFailure]:
        return list(
            self.db_session.scalars(
                select(QuantitySyncFailure)
                .where(
                    QuantitySyncFailure.tenant_id == tenant_id,
                    QuantitySyncFailure.project_code == project_code,
                )
                .order_by(QuantitySyncFailure.created_at.desc())
            )
        )

    def list_sheets(self, tenant_id: str) -> list[QuantitySheet]:
        return list(
            self.db_session.scalars(
                select(QuantitySheet)
                .where(QuantitySheet.tenant_id == tenant_id)
                .order_by(QuantitySheet.updated_at.desc())
            )
        )

    def get_sheet(self, tenant_id: str, sheet_id: str) -> QuantitySheet:
        sheet = self.db_session.scalar(
            select(QuantitySheet).where(
                QuantitySheet.id == sheet_id, QuantitySheet.tenant_id == tenant_id
            )
        )
        if sheet is None:
            raise ValueError("Quantity sheet not found")
        return sheet

    def get_model_versions(self, tenant_id: str, sheet_id: str) -> list[QuantityModelVersion]:
        return list(
            self.db_session.scalars(
                select(QuantityModelVersion)
                .where(
                    QuantityModelVersion.tenant_id == tenant_id,
                    QuantityModelVersion.sheet_id == sheet_id,
                )
                .order_by(QuantityModelVersion.version_no.desc())
            )
        )

    def get_operation_versions(
        self, tenant_id: str, sheet_id: str
    ) -> list[QuantityOperationVersion]:
        return list(
            self.db_session.scalars(
                select(QuantityOperationVersion)
                .join(
                    QuantityModelVersion,
                    QuantityOperationVersion.model_version_id == QuantityModelVersion.id,
                )
                .where(
                    QuantityOperationVersion.tenant_id == tenant_id,
                    QuantityModelVersion.sheet_id == sheet_id,
                )
                .order_by(QuantityOperationVersion.version_no.desc())
            )
        )

    def get_parts_for_sheet(self, tenant_id: str, sheet_id: str) -> list[QuantityPart]:
        return list(
            self.db_session.scalars(
                select(QuantityPart)
                .join(
                    QuantityModelVersion, QuantityPart.model_version_id == QuantityModelVersion.id
                )
                .where(
                    QuantityPart.tenant_id == tenant_id,
                    QuantityModelVersion.sheet_id == sheet_id,
                )
                .order_by(QuantityPart.code)
            )
        )

    def get_part_snapshot(
        self, tenant_id: str, operation_version_id: str, part_id: str
    ) -> QuantityMaterialSnapshot | None:
        return self.db_session.scalar(
            select(QuantityMaterialSnapshot).where(
                QuantityMaterialSnapshot.tenant_id == tenant_id,
                QuantityMaterialSnapshot.operation_version_id == operation_version_id,
                QuantityMaterialSnapshot.part_id == part_id,
            )
        )

    def _get_operation(self, tenant_id: str, operation_version_id: str) -> QuantityOperationVersion:
        operation = self.db_session.scalar(
            select(QuantityOperationVersion).where(
                QuantityOperationVersion.id == operation_version_id,
                QuantityOperationVersion.tenant_id == tenant_id,
            )
        )
        if operation is None:
            raise ValueError("Operation version not found")
        return operation

    def _get_draft_operation(
        self, tenant_id: str, operation_version_id: str
    ) -> QuantityOperationVersion:
        operation = self._get_operation(tenant_id, operation_version_id)
        if operation.status != "draft":
            raise ValueError("Operation version is locked")
        return operation

    def _apply_sku_snapshot(
        self, snapshot: QuantityMaterialSnapshot, tenant_id: str, sku_id: str
    ) -> None:
        row = self.db_session.execute(
            select(MaterialSku.name, MaterialBrand.name)
            .join(MaterialProduct, MaterialSku.product_id == MaterialProduct.id)
            .join(MaterialBrand, MaterialProduct.brand_id == MaterialBrand.id)
            .where(
                MaterialSku.id == sku_id,
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.status == "active",
                MaterialSku.deleted_at.is_(None),
            )
        ).first()
        if row is None:
            raise ValueError("SKU not found or inactive")
        snapshot.sku_id = sku_id
        snapshot.sku_name = row[0]
        snapshot.brand_name = row[1]
        price = MaterialService(self.db_session).get_current_price(sku_id, tenant_id)
        if price is None:
            snapshot.price_list_id = None
            snapshot.price_list_name = None
            snapshot.currency = None
            snapshot.unit_price = None
            return
        unit_price, currency, _, price_list_id, price_list_name, _ = price
        snapshot.unit_price = unit_price
        snapshot.currency = currency
        snapshot.price_list_id = price_list_id
        snapshot.price_list_name = price_list_name

    def _refresh_subtotal(self, snapshot: QuantityMaterialSnapshot) -> None:
        snapshot.subtotal = (
            Decimal(snapshot.quantity) * Decimal(snapshot.unit_price)
            if snapshot.unit_price is not None
            else None
        )

    def _copy_snapshots(
        self, source_operation_id: str, target_operation_id: str, tenant_id: str
    ) -> None:
        for source in self.db_session.scalars(
            select(QuantityMaterialSnapshot).where(
                QuantityMaterialSnapshot.operation_version_id == source_operation_id,
                QuantityMaterialSnapshot.tenant_id == tenant_id,
            )
        ):
            self.db_session.add(
                QuantityMaterialSnapshot(
                    id=str(uuid4()),
                    tenant_id=tenant_id,
                    operation_version_id=target_operation_id,
                    part_id=source.part_id,
                    face_id=source.face_id,
                    sku_id=source.sku_id,
                    sku_name=source.sku_name,
                    brand_name=source.brand_name,
                    price_list_id=source.price_list_id,
                    price_list_name=source.price_list_name,
                    currency=source.currency,
                    unit_price=source.unit_price,
                    quantity=source.quantity,
                    subtotal=source.subtotal,
                    notes=source.notes,
                )
            )

    def _inherit_previous_model_mapping(
        self,
        tenant_id: str,
        sheet_id: str,
        model: QuantityModelVersion,
        operation: QuantityOperationVersion,
    ) -> None:
        previous = self.db_session.scalar(
            select(QuantityModelVersion)
            .where(
                QuantityModelVersion.tenant_id == tenant_id,
                QuantityModelVersion.sheet_id == sheet_id,
                QuantityModelVersion.version_no < model.version_no,
            )
            .order_by(QuantityModelVersion.version_no.desc())
        )
        if previous is None:
            return
        source_operation = self.db_session.scalar(
            select(QuantityOperationVersion)
            .where(
                QuantityOperationVersion.tenant_id == tenant_id,
                QuantityOperationVersion.model_version_id == previous.id,
            )
            .order_by(QuantityOperationVersion.version_no.desc())
        )
        if source_operation is None:
            return
        old_parts = self._part_key_map(tenant_id, previous.id)
        new_parts = {
            key: part_id for part_id, key in self._part_key_map(tenant_id, model.id).items()
        }
        old_snapshots = self.db_session.scalars(
            select(QuantityMaterialSnapshot).where(
                QuantityMaterialSnapshot.tenant_id == tenant_id,
                QuantityMaterialSnapshot.operation_version_id == source_operation.id,
                QuantityMaterialSnapshot.part_id.is_not(None),
            )
        )
        for snapshot in old_snapshots:
            key = old_parts.get(snapshot.part_id)
            new_part_id = new_parts.get(key) if key else None
            if new_part_id is None:
                continue
            new_part = self.db_session.get(QuantityPart, new_part_id)
            if new_part is None:
                continue
            self.db_session.add(
                QuantityMaterialSnapshot(
                    id=str(uuid4()),
                    tenant_id=tenant_id,
                    operation_version_id=operation.id,
                    part_id=new_part.id,
                    sku_id=snapshot.sku_id,
                    sku_name=snapshot.sku_name,
                    brand_name=snapshot.brand_name,
                    price_list_id=snapshot.price_list_id,
                    price_list_name=snapshot.price_list_name,
                    currency=snapshot.currency,
                    unit_price=snapshot.unit_price,
                    quantity=new_part.quantity,
                    subtotal=Decimal(new_part.quantity) * Decimal(snapshot.unit_price)
                    if snapshot.unit_price is not None
                    else None,
                )
            )
        old_faces = self._face_key_map(tenant_id, previous.id)
        new_faces = {
            key: face_id for face_id, key in self._face_key_map(tenant_id, model.id).items()
        }
        old_face_snapshots = self.db_session.scalars(
            select(QuantityMaterialSnapshot).where(
                QuantityMaterialSnapshot.tenant_id == tenant_id,
                QuantityMaterialSnapshot.operation_version_id == source_operation.id,
                QuantityMaterialSnapshot.face_id.is_not(None),
            )
        )
        for snapshot in old_face_snapshots:
            key = old_faces.get(snapshot.face_id)
            new_face_id = new_faces.get(key) if key else None
            if new_face_id is None:
                continue
            new_face = self.db_session.get(QuantityFace, new_face_id)
            if new_face is None:
                continue
            self.db_session.add(
                QuantityMaterialSnapshot(
                    id=str(uuid4()),
                    tenant_id=tenant_id,
                    operation_version_id=operation.id,
                    face_id=new_face.id,
                    sku_id=snapshot.sku_id,
                    sku_name=snapshot.sku_name,
                    brand_name=snapshot.brand_name,
                    price_list_id=snapshot.price_list_id,
                    price_list_name=snapshot.price_list_name,
                    currency=snapshot.currency,
                    unit_price=snapshot.unit_price,
                    quantity=new_face.area_m2,
                    subtotal=Decimal(new_face.area_m2) * Decimal(snapshot.unit_price)
                    if snapshot.unit_price is not None
                    else None,
                )
            )
        self.db_session.flush()

    def _part_key_map(self, tenant_id: str, model_version_id: str) -> dict:
        rows = self.db_session.execute(
            select(QuantityPart, QuantityComponent.code)
            .join(QuantityComponent, QuantityPart.component_id == QuantityComponent.id)
            .where(
                QuantityPart.tenant_id == tenant_id,
                QuantityPart.model_version_id == model_version_id,
            )
        ).all()
        return {
            part.id: f"{component_code}:part:{part.code}:{part.material_tag}"
            for part, component_code in rows
        }

    def _face_key_map(self, tenant_id: str, model_version_id: str) -> dict:
        rows = self.db_session.execute(
            select(QuantityFace, QuantityComponent.code)
            .join(QuantityComponent, QuantityFace.component_id == QuantityComponent.id)
            .where(
                QuantityFace.tenant_id == tenant_id,
                QuantityFace.model_version_id == model_version_id,
            )
        ).all()
        return {
            face.id: f"{component_code}:face:{face.code}:{face.material_tag}"
            for face, component_code in rows
        }

    def _operation_targets(self, tenant_id: str, operation_version_id: str) -> dict:
        operation = self._get_operation(tenant_id, operation_version_id)
        part_keys = self._part_key_map(tenant_id, operation.model_version_id)
        snapshots = {
            snapshot.part_id: snapshot
            for snapshot in self.db_session.scalars(
                select(QuantityMaterialSnapshot).where(
                    QuantityMaterialSnapshot.tenant_id == tenant_id,
                    QuantityMaterialSnapshot.operation_version_id == operation.id,
                    QuantityMaterialSnapshot.part_id.is_not(None),
                )
            )
        }
        parts = self.get_model_parts(tenant_id, operation.model_version_id)
        targets = {
            part_keys[part.id]: {
                "key": part_keys[part.id],
                "quantity": snapshots[part.id].quantity if part.id in snapshots else part.quantity,
                "sku_id": snapshots[part.id].sku_id if part.id in snapshots else None,
                "unit_price": snapshots[part.id].unit_price if part.id in snapshots else None,
            }
            for part in parts
        }
        face_keys = self._face_key_map(tenant_id, operation.model_version_id)
        face_snapshots = {
            snapshot.face_id: snapshot
            for snapshot in self.db_session.scalars(
                select(QuantityMaterialSnapshot).where(
                    QuantityMaterialSnapshot.tenant_id == tenant_id,
                    QuantityMaterialSnapshot.operation_version_id == operation.id,
                    QuantityMaterialSnapshot.face_id.is_not(None),
                )
            )
        }
        faces = self.db_session.scalars(
            select(QuantityFace).where(
                QuantityFace.tenant_id == tenant_id,
                QuantityFace.model_version_id == operation.model_version_id,
            )
        )
        targets.update(
            {
                face_keys[face.id]: {
                    "key": face_keys[face.id],
                    "quantity": face_snapshots[face.id].quantity
                    if face.id in face_snapshots
                    else face.area_m2,
                    "sku_id": face_snapshots[face.id].sku_id if face.id in face_snapshots else None,
                    "unit_price": face_snapshots[face.id].unit_price
                    if face.id in face_snapshots
                    else None,
                }
                for face in faces
            }
        )
        return targets

    def _record_change(self, subject, action: str, target_id: str, payload: dict) -> None:
        self._outbox.write_event(
            tenant_id=subject.tenant_id if hasattr(subject, "tenant_id") else None,
            event_type=action,
            aggregate_id=target_id,
            payload=payload,
        )
        self._audit.record_event(
            subject_scope=SubjectScope.TENANT,
            identity_user_id=subject.identity_user_id,
            client_id=subject.client_id,
            client_type=subject.client_type,
            action=action,
            result="success",
            trace_id="",
            tenant_id=subject.tenant_id if hasattr(subject, "tenant_id") else None,
            membership_id=subject.membership_id,
            target_type="quantity_operation_version",
            target_id=target_id,
            payload_diff=payload,
        )
