from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.material.image_storage import ProductImageStorage
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialProductTag,
    MaterialSku,
    MaterialTag,
)
from app.domains.material.service import MaterialService
from app.domains.material.validity import is_product_expired, product_not_expired_clause
from app.domains.outbox.service import OutboxService
from app.domains.projects.models import Project, ProjectProduct
from app.domains.quantity.errors import InvalidProjectProductError
from app.domains.quantity.export import render_excel, render_pdf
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

MISSING_MATERIAL_TAG = "未指定材质"


class QuantityService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session
        self._audit = IdentityAuditService(db_session)
        self._outbox = OutboxService(db_session)
        self._product_images = ProductImageStorage()
        self.visible_project_codes: set[str] | None = None

    def ingest(
        self,
        tenant_id: str,
        payload: SuQuantityPayload,
        designer_account: str | None = None,
    ) -> dict:
        if payload.protocol_version != 2:
            raise ValueError("Unsupported protocol version")
        if (
            self.visible_project_codes is not None
            and payload.project.code not in self.visible_project_codes
        ):
            raise PermissionError("无权向该项目推送算量数据")
        existing = self.db_session.scalar(
            select(QuantityModelVersion).where(
                QuantityModelVersion.tenant_id == tenant_id,
                QuantityModelVersion.idempotency_key == payload.idempotency_key,
            )
        )
        if existing:
            self._merge_sync_metadata(existing, payload)
            return {
                "sheet_id": existing.sheet_id,
                "model_version_id": existing.id,
                "deduplicated": True,
            }
        resolved_project_products = self._resolve_project_product_ids(tenant_id, payload)
        project = self.db_session.scalar(
            select(Project).where(
                Project.tenant_id == tenant_id,
                Project.code == payload.project.code,
                Project.deleted_at.is_(None),
            )
        )
        sheet_name = project.name if project is not None else payload.project.name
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
                name=sheet_name,
            )
            self.db_session.add(sheet)
            self.db_session.flush()
        elif project is not None and sheet.name != project.name:
            sheet.name = project.name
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
            model_version_no=payload.model_version_no.strip() if payload.model_version_no else None,
            update_content=payload.update_content.strip() if payload.update_content else None,
            designer_account=designer_account,
            idempotency_key=payload.idempotency_key,
            payload_json=payload.model_dump(mode="json"),
        )
        self.db_session.add(model)
        self.db_session.flush()
        component_by_code: dict[str, QuantityComponent] = {}
        parent_code_links: list[tuple[QuantityComponent, str]] = []
        for component_data in payload.components:
            component = QuantityComponent(
                id=str(uuid4()),
                tenant_id=tenant_id,
                model_version_id=model.id,
                code=component_data.code,
                name=component_data.name,
                component_type=component_data.component_type,
                quantity_tag=(
                    component_data.quantity_tag.strip()
                    if component_data.quantity_tag
                    else None
                ),
                strategy=(
                    component_data.strategy.strip()
                    if component_data.strategy and component_data.strategy.strip()
                    else None
                ),
                confidence=component_data.confidence,
                project_product_id=(
                    resolved_project_products.get(component_data.project_product_id)
                    if component_data.project_product_id is not None
                    else None
                ),
            )
            self.db_session.add(component)
            self.db_session.flush()
            component_by_code[component.code] = component
            if component_data.parent_code:
                parent_code_links.append((component, component_data.parent_code))
            for face_data in component_data.faces:
                self.db_session.add(
                    QuantityFace(
                        id=str(uuid4()),
                        tenant_id=tenant_id,
                        model_version_id=model.id,
                        component_id=component.id,
                        code=face_data.code,
                        material_tag=face_data.material_tag or MISSING_MATERIAL_TAG,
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
                        material_tag=(
                            part_data.material_tag
                            or part_data.name
                            or MISSING_MATERIAL_TAG
                        ),
                    )
                )
        for component, parent_code in parent_code_links:
            parent_component = component_by_code.get(parent_code)
            if parent_component is not None:
                component.parent_id = parent_component.id
        if parent_code_links:
            self.db_session.flush()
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
        return {"sheet_id": sheet.id, "model_version_id": model.id, "deduplicated": False}

    @staticmethod
    def _merge_sync_metadata(
        existing: QuantityModelVersion,
        payload: SuQuantityPayload,
    ) -> None:
        """幂等重放时仅更新同步记录展示元数据（插件版本、文件大小等），不动算量主体。"""
        base = dict(existing.payload_json) if isinstance(existing.payload_json, dict) else {}
        updated = False
        for field in (
            "su_plugin_version",
            "design_id",
            "design_name",
            "file_size_kb",
            "checksum",
            "extras",
        ):
            value = getattr(payload, field)
            if value is not None and base.get(field) != value:
                base[field] = value
                updated = True
        if updated:
            existing.payload_json = base

    def _resolve_project_product_ids(
        self,
        tenant_id: str,
        payload: SuQuantityPayload,
    ) -> dict[str, str]:
        requested_ids = sorted(
            {
                component.project_product_id
                for component in payload.components
                if component.project_product_id is not None
            }
        )
        if not requested_ids:
            return {}

        valid_mapping_ids = set(
            self.db_session.scalars(
                select(ProjectProduct.id)
                .join(
                    Project,
                    and_(
                        Project.id == ProjectProduct.project_id,
                        Project.tenant_id == tenant_id,
                        Project.deleted_at.is_(None),
                    ),
                )
                .join(
                    MaterialProduct,
                    and_(
                        MaterialProduct.id == ProjectProduct.product_id,
                        MaterialProduct.tenant_id == tenant_id,
                        MaterialProduct.deleted_at.is_(None),
                        MaterialProduct.status == "active",
                        product_not_expired_clause(),
                    ),
                )
                .where(
                    ProjectProduct.tenant_id == tenant_id,
                    ProjectProduct.id.in_(requested_ids),
                    ProjectProduct.deleted_at.is_(None),
                    Project.code == payload.project.code,
                )
            ).all()
        )
        resolved: dict[str, str] = {mid: mid for mid in valid_mapping_ids}
        remaining_ids = sorted(set(requested_ids) - valid_mapping_ids)
        if remaining_ids:
            project = self.db_session.scalar(
                select(Project).where(
                    Project.tenant_id == tenant_id,
                    Project.code == payload.project.code,
                    Project.deleted_at.is_(None),
                )
            )
            if project is not None:
                valid_products = list(
                    self.db_session.scalars(
                        select(MaterialProduct).where(
                            MaterialProduct.tenant_id == tenant_id,
                            MaterialProduct.id.in_(remaining_ids),
                            MaterialProduct.deleted_at.is_(None),
                            MaterialProduct.status == "active",
                            product_not_expired_clause(),
                        )
                    ).all()
                )
                if valid_products:
                    product_ids = [p.id for p in valid_products]
                    existing_by_product = {
                        pp.product_id: pp.id
                        for pp in self.db_session.scalars(
                            select(ProjectProduct).where(
                                ProjectProduct.tenant_id == tenant_id,
                                ProjectProduct.project_id == project.id,
                                ProjectProduct.product_id.in_(product_ids),
                                ProjectProduct.deleted_at.is_(None),
                            )
                        ).all()
                    }
                    for product in valid_products:
                        mapping_id = existing_by_product.get(product.id)
                        if mapping_id is None:
                            mapping = ProjectProduct(
                                id=str(uuid4()),
                                tenant_id=tenant_id,
                                project_id=project.id,
                                product_id=product.id,
                                project_product_code="",
                            )
                            self.db_session.add(mapping)
                            self.db_session.flush()
                            mapping_id = mapping.id
                        resolved[product.id] = mapping_id

        invalid_ids = sorted(set(requested_ids) - set(resolved.keys()))
        if invalid_ids:
            raise InvalidProjectProductError(invalid_ids)
        return resolved

    def record_transient_failure(
        self,
        tenant_id: str,
        payload: dict,
        message: str,
        duration_ms: int | None = None,
    ) -> QuantitySyncFailure:
        failure = QuantitySyncFailure(
            id=str(uuid4()),
            tenant_id=tenant_id,
            project_code=payload["project"]["code"],
            error_code="TRANSIENT_SYNC_FAILURE",
            error_message=message,
            duration_ms=duration_ms,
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

    def get_model_component_names(
        self, tenant_id: str, model_version_id: str
    ) -> dict[str, str]:
        rows = self.db_session.execute(
            select(QuantityComponent.id, QuantityComponent.name).where(
                QuantityComponent.tenant_id == tenant_id,
                QuantityComponent.model_version_id == model_version_id,
                QuantityComponent.deleted_at.is_(None),
            )
        ).all()
        return {component_id: name for component_id, name in rows}

    def _product_spec_map(self, tenant_id: str, product_ids: list[str]) -> dict[str, str | None]:
        if not product_ids:
            return {}
        specs_by_product: dict[str, list[str]] = {}
        rows = self.db_session.execute(
            select(MaterialSku.product_id, MaterialSku.spec)
            .where(
                MaterialSku.product_id.in_(product_ids),
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
                MaterialSku.status == "active",
            )
            .order_by(MaterialSku.code, MaterialSku.id)
        ).all()
        for product_id, raw_spec in rows:
            spec = (raw_spec or "").strip()
            if spec:
                values = specs_by_product.setdefault(product_id, [])
                if spec not in values:
                    values.append(spec)
        return {
            product_id: " / ".join(specs_by_product.get(product_id, [])) or None
            for product_id in product_ids
        }

    def get_model_project_product_mappings(
        self, tenant_id: str, model_version_id: str,
    ) -> dict[str, dict[str, str | None]]:
        """当前模型组件的有效项目产品；不创建运营 SKU 或价格快照。"""
        rows = self.db_session.execute(
            select(
                QuantityComponent.id,
                ProjectProduct.id.label("project_product_id"),
                ProjectProduct.project_product_code,
                MaterialProduct.id.label("product_id"),
                MaterialProduct.code.label("catalog_code"),
                MaterialProduct.name.label("product_name"),
                MaterialProduct.model.label("model"),
                MaterialProduct.primary_image_key.label("primary_image_key"),
            )
            .join(
                QuantityModelVersion,
                and_(
                    QuantityModelVersion.id == QuantityComponent.model_version_id,
                    QuantityModelVersion.tenant_id == tenant_id,
                    QuantityModelVersion.deleted_at.is_(None),
                ),
            )
            .join(
                QuantitySheet,
                and_(
                    QuantitySheet.id == QuantityModelVersion.sheet_id,
                    QuantitySheet.tenant_id == tenant_id,
                    QuantitySheet.deleted_at.is_(None),
                ),
            )
            .join(
                ProjectProduct,
                and_(
                    ProjectProduct.id == QuantityComponent.project_product_id,
                    ProjectProduct.tenant_id == tenant_id,
                    ProjectProduct.deleted_at.is_(None),
                ),
            )
            .join(
                Project,
                and_(
                    Project.id == ProjectProduct.project_id,
                    Project.tenant_id == tenant_id,
                    Project.code == QuantitySheet.project_code,
                    Project.deleted_at.is_(None),
                ),
            )
            .join(
                MaterialProduct,
                and_(
                    MaterialProduct.id == ProjectProduct.product_id,
                    MaterialProduct.tenant_id == tenant_id,
                    MaterialProduct.deleted_at.is_(None),
                    MaterialProduct.status == "active",
                    product_not_expired_clause(),
                ),
            )
            .where(
                QuantityComponent.tenant_id == tenant_id,
                QuantityComponent.model_version_id == model_version_id,
                QuantityComponent.deleted_at.is_(None),
            )
        ).all()
        spec_by_product = self._product_spec_map(
            tenant_id, list({row.product_id for row in rows})
        )
        return {
            row.id: {
                "project_product_id": row.project_product_id,
                "project_product_code": row.project_product_code or None,
                "catalog_code": row.catalog_code,
                "product_name": row.product_name,
                "primary_image_url": self._product_images.url(
                    tenant_id, row.product_id, row.primary_image_key
                ),
                "spec": spec_by_product.get(row.product_id),
                "model": row.model or None,
            }
            for row in rows
        }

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
        self.get_sheet(tenant_id, sheet_id)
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
        self.get_sheet(tenant_id, sheet_id)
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

    def render_export_file(
        self,
        tenant_id: str,
        sheet_id: str,
        operation_version_id: str,
        format: str,
        template: str,
        include_prices: bool,
        subject,
    ) -> tuple[bytes, str, str]:
        sheet = self.get_sheet(tenant_id, sheet_id)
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

        snapshots_by_part = {
            snapshot.part_id: snapshot
            for snapshot in self.db_session.scalars(
                select(QuantityMaterialSnapshot).where(
                    QuantityMaterialSnapshot.tenant_id == tenant_id,
                    QuantityMaterialSnapshot.operation_version_id == operation.id,
                )
            )
        }
        rows: list[dict] = []
        for part, component in self.db_session.execute(
            select(QuantityPart, QuantityComponent)
            .join(QuantityComponent, QuantityPart.component_id == QuantityComponent.id)
            .where(
                QuantityPart.tenant_id == tenant_id,
                QuantityPart.model_version_id == operation.model_version_id,
            )
        ):
            snapshot = snapshots_by_part.get(part.id)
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
        project_info = {"code": sheet.project_code, "name": sheet.name}
        content = (
            render_excel(template, include_prices, project_info, rows)
            if format == "excel"
            else render_pdf(template, include_prices, project_info, rows)
        )
        content_type = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            if format == "excel"
            else "application/pdf"
        )
        extension = "xlsx" if format == "excel" else "pdf"
        export = QuantityExport(
            id=str(uuid4()),
            tenant_id=tenant_id,
            operation_version_id=operation_version_id,
            format=format,
            template=template,
            include_prices=include_prices,
            status="completed",
            completed_at=datetime.now(UTC),
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(export)
        self.db_session.flush()
        self._record_change(
            subject,
            "quantity.export.download",
            export.id,
            {"format": format, "template": template, "include_prices": include_prices},
        )
        filename = f"{sheet.project_code}_M{model.version_no}_V{operation.version_no}.{extension}"
        return content, content_type, filename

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

    def list_sync_failures(self, tenant_id: str, project_code: str) -> list[QuantitySyncFailure]:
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

    def _count_model_entities(
        self, tenant_id: str, model_ids: list[str]
    ) -> dict[str, tuple[int, int, int]]:
        if not model_ids:
            return {}
        comp_counts = dict(
            self.db_session.execute(
                select(QuantityComponent.model_version_id, func.count(QuantityComponent.id))
                .where(
                    QuantityComponent.tenant_id == tenant_id,
                    QuantityComponent.model_version_id.in_(model_ids),
                    QuantityComponent.deleted_at.is_(None),
                )
                .group_by(QuantityComponent.model_version_id)
            ).all()
        )
        face_counts = dict(
            self.db_session.execute(
                select(QuantityFace.model_version_id, func.count(QuantityFace.id))
                .where(
                    QuantityFace.tenant_id == tenant_id,
                    QuantityFace.model_version_id.in_(model_ids),
                    QuantityFace.deleted_at.is_(None),
                )
                .group_by(QuantityFace.model_version_id)
            ).all()
        )
        part_counts = dict(
            self.db_session.execute(
                select(QuantityPart.model_version_id, func.count(QuantityPart.id))
                .where(
                    QuantityPart.tenant_id == tenant_id,
                    QuantityPart.model_version_id.in_(model_ids),
                    QuantityPart.deleted_at.is_(None),
                )
                .group_by(QuantityPart.model_version_id)
            ).all()
        )
        return {
            model_id: (
                int(comp_counts.get(model_id, 0)),
                int(face_counts.get(model_id, 0)),
                int(part_counts.get(model_id, 0)),
            )
            for model_id in model_ids
        }

    def list_sync_records(
        self,
        tenant_id: str,
        keyword: str | None = None,
        status: str | None = None,
    ) -> list[dict]:
        if self.visible_project_codes is not None and not self.visible_project_codes:
            return []
        records: list[dict] = []
        if status in (None, "success"):
            stmt = (
                select(QuantityModelVersion, QuantitySheet)
                .join(QuantitySheet, QuantityModelVersion.sheet_id == QuantitySheet.id)
                .where(
                    QuantityModelVersion.tenant_id == tenant_id,
                    QuantityModelVersion.deleted_at.is_(None),
                    QuantitySheet.tenant_id == tenant_id,
                    QuantitySheet.deleted_at.is_(None),
                )
                .order_by(QuantityModelVersion.created_at.desc())
            )
            if self.visible_project_codes is not None:
                stmt = stmt.where(QuantitySheet.project_code.in_(self.visible_project_codes))
            rows = self.db_session.execute(stmt).all()
            counts_by_model = self._count_model_entities(
                tenant_id, [model.id for model, _ in rows]
            )
            for model, sheet in rows:
                records.append(
                    self._build_success_sync_record(
                        sheet, model, counts=counts_by_model.get(model.id, (0, 0, 0))
                    )
                )

        if status in (None, "failed"):
            failure_stmt = (
                select(QuantitySyncFailure)
                .where(
                    QuantitySyncFailure.tenant_id == tenant_id,
                    QuantitySyncFailure.deleted_at.is_(None),
                )
                .order_by(QuantitySyncFailure.created_at.desc())
            )
            if self.visible_project_codes is not None:
                failure_stmt = failure_stmt.where(
                    QuantitySyncFailure.project_code.in_(self.visible_project_codes)
                )
            failures = self.db_session.scalars(failure_stmt)
            records.extend(self._build_failure_sync_record(failure) for failure in failures)

        search = keyword.strip().casefold() if keyword else ""
        if search:
            records = [
                record
                for record in records
                if search in record["project_code"].casefold()
                or search in record["payload"]["design_name"].casefold()
                or search in (record.get("designer_account") or "").casefold()
            ]
        records.sort(key=lambda record: record["synced_at"], reverse=True)
        return records

    def get_sync_record(
        self, tenant_id: str, record_id: str, *, include_prices: bool = False
    ) -> dict:
        model = self.db_session.scalar(
            select(QuantityModelVersion)
            .join(QuantitySheet, QuantityModelVersion.sheet_id == QuantitySheet.id)
            .where(
                QuantityModelVersion.id == record_id,
                QuantityModelVersion.tenant_id == tenant_id,
                QuantityModelVersion.deleted_at.is_(None),
                QuantitySheet.tenant_id == tenant_id,
                QuantitySheet.deleted_at.is_(None),
            )
        )
        if model is not None:
            sheet = self.db_session.get(QuantitySheet, model.sheet_id)
            if sheet is not None:
                self._require_visible_project(sheet.project_code)
                return self._build_success_sync_record(
                    sheet, model, include_model=True, include_prices=include_prices
                )

        failure = self.db_session.scalar(
            select(QuantitySyncFailure).where(
                QuantitySyncFailure.id == record_id,
                QuantitySyncFailure.tenant_id == tenant_id,
                QuantitySyncFailure.deleted_at.is_(None),
            )
        )
        if failure is not None:
            self._require_visible_project(failure.project_code)
            return self._build_failure_sync_record(failure, include_model=True)
        raise ValueError("Quantity sync record not found")

    def _component_price_summary(
        self, tenant_id: str, model_version_id: str
    ) -> dict[str, tuple[Decimal | None, Decimal | None]]:
        latest_op = self.db_session.scalar(
            select(QuantityOperationVersion)
            .where(
                QuantityOperationVersion.tenant_id == tenant_id,
                QuantityOperationVersion.model_version_id == model_version_id,
                QuantityOperationVersion.deleted_at.is_(None),
            )
            .order_by(QuantityOperationVersion.version_no.desc())
        )
        if latest_op is None:
            return {}
        rows = self.db_session.execute(
            select(
                QuantityPart.component_id,
                QuantityMaterialSnapshot.unit_price,
                QuantityMaterialSnapshot.subtotal,
            )
            .join(
                QuantityMaterialSnapshot,
                and_(
                    QuantityMaterialSnapshot.part_id == QuantityPart.id,
                    QuantityMaterialSnapshot.operation_version_id == latest_op.id,
                    QuantityMaterialSnapshot.tenant_id == tenant_id,
                ),
            )
            .where(
                QuantityPart.tenant_id == tenant_id,
                QuantityPart.model_version_id == model_version_id,
                QuantityPart.deleted_at.is_(None),
            )
        ).all()
        unit_prices: dict[str, list[Decimal]] = {}
        subtotals: dict[str, list[Decimal]] = {}
        for comp_id, unit_price, subtotal in rows:
            if unit_price is not None:
                unit_prices.setdefault(comp_id, []).append(Decimal(unit_price))
            if subtotal is not None:
                subtotals.setdefault(comp_id, []).append(Decimal(subtotal))
        result: dict[str, tuple[Decimal | None, Decimal | None]] = {}
        for comp_id in set(unit_prices) | set(subtotals):
            prices = unit_prices.get(comp_id, [])
            subs = subtotals.get(comp_id, [])
            resolved_unit = prices[0] if prices and len(set(prices)) == 1 else (
                prices[0] if len(prices) == 1 else None
            )
            resolved_sub = sum(subs, Decimal(0)) if subs else None
            result[comp_id] = (resolved_unit, resolved_sub)
        return result

    def _build_success_sync_record(
        self,
        sheet: QuantitySheet,
        model: QuantityModelVersion,
        include_model: bool = False,
        counts: tuple[int, int, int] | None = None,
        include_prices: bool = False,
    ) -> dict:
        if include_model or counts is None:
            model_components = self._get_sync_model_components(model.tenant_id, model.id)
            if include_model and include_prices:
                price_by_comp = self._component_price_summary(model.tenant_id, model.id)
                for comp in model_components:
                    unit_price, subtotal = price_by_comp.get(comp["id"], (None, None))
                    comp["unit_price"] = unit_price
                    comp["subtotal"] = subtotal
            component_count = len(model_components)
            face_count = sum(len(component["faces"]) for component in model_components)
            part_count = sum(len(component["parts"]) for component in model_components)
            payload_model = model_components if include_model else []
        else:
            component_count, face_count, part_count = counts
            payload_model = []
        raw_payload = model.payload_json if isinstance(model.payload_json, dict) else {}
        project = raw_payload.get("project")
        project = project if isinstance(project, dict) else {}
        design_name = str(
            raw_payload.get("design_name") or project.get("name") or sheet.name
        )
        return {
            "id": model.id,
            "project_code": sheet.project_code,
            "sheet_id": sheet.id,
            "status": "success",
            "model_source_version": model.source_version,
            "model_version_no": model.model_version_no,
            "update_content": model.update_content,
            "designer_account": model.designer_account,
            "component_count": component_count,
            "face_count": face_count,
            "part_count": part_count,
            "duration_ms": model.duration_ms,
            "error_code": None,
            "error_message": None,
            "retriable": False,
            "synced_at": model.created_at,
            "payload": {
                "su_plugin_version": str(raw_payload.get("su_plugin_version") or ""),
                "design_id": str(raw_payload.get("design_id") or ""),
                "design_name": design_name,
                "model_key": str(raw_payload.get("model_key") or model.model_key),
                "source_version": str(
                    raw_payload.get("source_version") or model.source_version
                ),
                "file_size_kb": self._to_optional_int(raw_payload.get("file_size_kb")),
                "component_count": component_count,
                "face_count": face_count,
                "part_count": part_count,
                "checksum": str(raw_payload.get("checksum") or ""),
                "extras": self._stringify_extras(raw_payload.get("extras")),
                "model": payload_model,
            },
            "raw_payload": raw_payload if include_model and raw_payload else None,
        }

    def _build_failure_sync_record(
        self,
        failure: QuantitySyncFailure,
        include_model: bool = False,
    ) -> dict:
        raw_payload = failure.payload_json if isinstance(failure.payload_json, dict) else {}
        model_components = self._build_payload_model(raw_payload, failure.tenant_id)
        payload = self._build_failure_payload(
            raw_payload,
            failure.project_code,
            model_components,
        )
        if not include_model:
            payload["model"] = []
        return {
            "id": failure.id,
            "project_code": failure.project_code,
            "sheet_id": None,
            "status": "failed",
            "model_source_version": payload["source_version"],
            "model_version_no": raw_payload.get("model_version_no") or None,
            "update_content": raw_payload.get("update_content") or None,
            "designer_account": failure.designer_account,
            "component_count": payload["component_count"],
            "face_count": payload["face_count"],
            "part_count": payload["part_count"],
            "duration_ms": failure.duration_ms,
            "error_code": failure.error_code,
            "error_message": failure.error_message,
            "retriable": failure.retriable,
            "synced_at": failure.created_at,
            "payload": payload,
            "raw_payload": raw_payload if include_model and raw_payload else None,
        }

    def _get_sync_model_components(self, tenant_id: str, model_version_id: str) -> list[dict]:
        components = list(
            self.db_session.scalars(
                select(QuantityComponent)
                .where(
                    QuantityComponent.tenant_id == tenant_id,
                    QuantityComponent.model_version_id == model_version_id,
                    QuantityComponent.deleted_at.is_(None),
                )
                .order_by(QuantityComponent.code)
            )
        )
        faces = list(
            self.db_session.scalars(
                select(QuantityFace)
                .where(
                    QuantityFace.tenant_id == tenant_id,
                    QuantityFace.model_version_id == model_version_id,
                    QuantityFace.deleted_at.is_(None),
                )
                .order_by(QuantityFace.code)
            )
        )
        parts = list(
            self.db_session.scalars(
                select(QuantityPart)
                .where(
                    QuantityPart.tenant_id == tenant_id,
                    QuantityPart.model_version_id == model_version_id,
                    QuantityPart.deleted_at.is_(None),
                )
                .order_by(QuantityPart.code)
            )
        )
        faces_by_component: dict[str, list[dict]] = {}
        parts_by_component: dict[str, list[dict]] = {}
        for face in faces:
            faces_by_component.setdefault(face.component_id, []).append(
                {
                    "id": face.id,
                    "code": face.code,
                    "material_tag": face.material_tag,
                    "area_m2": face.area_m2,
                }
            )
        for part in parts:
            parts_by_component.setdefault(part.component_id, []).append(
                {
                    "id": part.id,
                    "face_id": part.face_id,
                    "code": part.code,
                    "name": part.name,
                    "quantity": part.quantity,
                    "unit": part.unit,
                    "material_tag": part.material_tag,
                }
            )
        components = [
            {
                "id": component.id,
                "code": component.code,
                "name": component.name,
                "component_type": component.component_type,
                "quantity_tag": component.quantity_tag,
                "project_product_id": component.project_product_id,
                "faces": faces_by_component.get(component.id, []),
                "parts": parts_by_component.get(component.id, []),
            }
            for component in components
        ]
        return self._enrich_project_product_mappings(tenant_id, components)

    def _enrich_project_product_mappings(
        self,
        tenant_id: str | None,
        components: list[dict],
    ) -> list[dict]:
        empty_mapping = {
            "project_product_code": None,
            "catalog_code": None,
            "product_name": None,
            "primary_image_url": None,
            "spec": None,
            "model": None,
            "category_name": None,
            "brand_name": None,
            "tag_names": [],
            "unit_price": None,
            "subtotal": None,
        }
        if tenant_id is None:
            return [
                {**component, **empty_mapping.copy()}
                for component in components
            ]

        project_product_ids = sorted(
            {
                component.get("project_product_id")
                for component in components
                if component.get("project_product_id")
            }
        )
        mapping_by_id: dict[str, dict] = {}
        if project_product_ids:
            rows = self.db_session.execute(
                select(ProjectProduct, MaterialProduct, MaterialCategory, MaterialBrand)
                .join(
                    MaterialProduct,
                    and_(
                        MaterialProduct.id == ProjectProduct.product_id,
                        MaterialProduct.tenant_id == tenant_id,
                        MaterialProduct.deleted_at.is_(None),
                    ),
                )
                # 产品类目可为空，必须外连接，否则无类目产品的组件会显示为未关联。
                .outerjoin(
                    MaterialCategory,
                    and_(
                        MaterialCategory.id == MaterialProduct.category_id,
                        MaterialCategory.tenant_id == tenant_id,
                        MaterialCategory.deleted_at.is_(None),
                    ),
                )
                .outerjoin(
                    MaterialBrand,
                    and_(
                        MaterialBrand.id == MaterialProduct.brand_id,
                        MaterialBrand.tenant_id == tenant_id,
                        MaterialBrand.deleted_at.is_(None),
                    ),
                )
                .where(
                    ProjectProduct.tenant_id == tenant_id,
                    ProjectProduct.id.in_(project_product_ids),
                    ProjectProduct.deleted_at.is_(None),
                )
            ).all()
            tag_names_by_product: dict[str, list[str]] = {}
            product_ids = [product.id for _, product, _, _ in rows]
            if product_ids:
                tag_rows = self.db_session.execute(
                    select(MaterialProductTag.product_id, MaterialTag.name)
                    .join(
                        MaterialTag,
                        and_(
                            MaterialTag.id == MaterialProductTag.tag_id,
                            MaterialTag.tenant_id == tenant_id,
                            MaterialTag.deleted_at.is_(None),
                        ),
                    )
                    .where(
                        MaterialProductTag.tenant_id == tenant_id,
                        MaterialProductTag.product_id.in_(product_ids),
                        MaterialProductTag.deleted_at.is_(None),
                    )
                    .order_by(MaterialProductTag.product_id, MaterialTag.name)
                ).all()
                for product_id, tag_name in tag_rows:
                    tag_names_by_product.setdefault(product_id, []).append(tag_name)

            spec_by_product = self._product_spec_map(tenant_id, product_ids)
            for mapping, product, category, brand in rows:
                mapping_by_id[mapping.id] = {
                    "project_product_code": mapping.project_product_code or None,
                    "catalog_code": product.code,
                    "product_name": product.name,
                    "primary_image_url": self._product_images.url(
                        tenant_id, product.id, product.primary_image_key
                    ),
                    "spec": spec_by_product.get(product.id),
                    "model": product.model or None,
                    "category_name": category.name if category else None,
                    "brand_name": brand.name if brand else None,
                    "tag_names": tag_names_by_product.get(product.id, []),
                }

        return [
            {
                **component,
                **empty_mapping,
                **mapping_by_id.get(component.get("project_product_id"), {}),
            }
            for component in components
        ]

    def _build_failure_payload(
        self,
        raw_payload: dict,
        project_code: str,
        model_components: list[dict],
    ) -> dict:
        project = raw_payload.get("project")
        project = project if isinstance(project, dict) else {}
        design_name = str(
            raw_payload.get("design_name") or project.get("name") or project_code
        )
        component_count = len(model_components) or self._to_int(
            raw_payload.get("component_count")
        )
        face_count = sum(len(component["faces"]) for component in model_components) or self._to_int(
            raw_payload.get("face_count")
        )
        part_count = sum(len(component["parts"]) for component in model_components) or self._to_int(
            raw_payload.get("part_count")
        )
        return {
            "su_plugin_version": str(raw_payload.get("su_plugin_version") or ""),
            "design_id": str(raw_payload.get("design_id") or ""),
            "design_name": design_name,
            "model_key": str(raw_payload.get("model_key") or ""),
            "source_version": str(raw_payload.get("source_version") or ""),
            "file_size_kb": self._to_optional_int(raw_payload.get("file_size_kb")),
            "component_count": component_count,
            "face_count": face_count,
            "part_count": part_count,
            "checksum": str(raw_payload.get("checksum") or ""),
            "extras": self._stringify_extras(raw_payload.get("extras")),
            "model": model_components,
        }

    def _build_payload_model(
        self,
        raw_payload: dict,
        tenant_id: str | None = None,
    ) -> list[dict]:
        components = raw_payload.get("components")
        if not isinstance(components, list):
            return []
        result = []
        for index, component in enumerate(components):
            if not isinstance(component, dict):
                continue
            component_id = str(
                component.get("code") or component.get("id") or f"component-{index + 1}"
            )
            faces = []
            for face_index, face in enumerate(component.get("faces") or []):
                if not isinstance(face, dict):
                    continue
                face_id = str(face.get("code") or face.get("id") or f"face-{face_index + 1}")
                faces.append(
                    {
                        "id": face_id,
                        "code": str(face.get("code") or face_id),
                        "material_tag": str(face.get("material_tag") or ""),
                        "area_m2": face.get("area_m2") or 0,
                    }
                )
            parts = []
            for part_index, part in enumerate(component.get("parts") or []):
                if not isinstance(part, dict):
                    continue
                part_id = str(part.get("code") or part.get("id") or f"part-{part_index + 1}")
                parts.append(
                    {
                        "id": part_id,
                        "face_id": part.get("face_id"),
                        "code": str(part.get("code") or part_id),
                        "name": str(part.get("name") or part_id),
                        "quantity": part.get("quantity") or 0,
                        "unit": str(part.get("unit") or ""),
                        "material_tag": str(part.get("material_tag") or ""),
                    }
                )
            result.append(
                {
                    "id": component_id,
                    "code": str(component.get("code") or component_id),
                    "name": str(component.get("name") or component_id),
                    "component_type": str(component.get("component_type") or ""),
                    "quantity_tag": (
                        str(component.get("quantity_tag")).strip()
                        if component.get("quantity_tag")
                        else None
                    ),
                    "project_product_id": (
                        str(component.get("project_product_id"))
                        if component.get("project_product_id")
                        else None
                    ),
                    "faces": faces,
                    "parts": parts,
                }
            )
        return self._enrich_project_product_mappings(tenant_id, result)

    @staticmethod
    def _stringify_extras(value: object) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}
        return {str(key): str(item) for key, item in value.items()}

    @staticmethod
    def _to_int(value: object) -> int:
        try:
            return int(value) if value is not None else 0
        except (TypeError, ValueError):
            return 0

    @classmethod
    def _to_optional_int(cls, value: object) -> int | None:
        return None if value is None else cls._to_int(value)

    def list_sheets(self, tenant_id: str) -> list[QuantitySheet]:
        if self.visible_project_codes is not None and not self.visible_project_codes:
            return []
        stmt = select(QuantitySheet).where(QuantitySheet.tenant_id == tenant_id)
        if self.visible_project_codes is not None:
            stmt = stmt.where(QuantitySheet.project_code.in_(self.visible_project_codes))
        return list(
            self.db_session.scalars(stmt.order_by(QuantitySheet.updated_at.desc()))
        )

    def get_sheet(self, tenant_id: str, sheet_id: str) -> QuantitySheet:
        sheet = self.db_session.scalar(
            select(QuantitySheet).where(
                QuantitySheet.id == sheet_id, QuantitySheet.tenant_id == tenant_id
            )
        )
        if sheet is None:
            raise ValueError("Quantity sheet not found")
        self._require_visible_project(sheet.project_code)
        return sheet

    def _require_visible_project(self, project_code: str) -> None:
        if (
            self.visible_project_codes is not None
            and project_code not in self.visible_project_codes
        ):
            raise ValueError("Quantity sheet not found")

    def list_sheet_summaries(
        self, tenant_id: str, *, can_read_price: bool
    ) -> list[dict]:
        sheets = self.list_sheets(tenant_id)
        if not sheets:
            return []
        sheet_ids = [sheet.id for sheet in sheets]

        latest_model_by_sheet: dict[str, QuantityModelVersion] = {}
        for model in self.db_session.scalars(
            select(QuantityModelVersion)
            .where(
                QuantityModelVersion.tenant_id == tenant_id,
                QuantityModelVersion.sheet_id.in_(sheet_ids),
            )
            .order_by(QuantityModelVersion.version_no.desc())
        ):
            latest_model_by_sheet.setdefault(model.sheet_id, model)

        latest_op_by_sheet: dict[str, QuantityOperationVersion] = {}
        for op, sheet_id in self.db_session.execute(
            select(QuantityOperationVersion, QuantityModelVersion.sheet_id)
            .join(
                QuantityModelVersion,
                QuantityOperationVersion.model_version_id == QuantityModelVersion.id,
            )
            .where(
                QuantityOperationVersion.tenant_id == tenant_id,
                QuantityModelVersion.sheet_id.in_(sheet_ids),
            )
            .order_by(
                QuantityModelVersion.version_no.desc(),
                QuantityOperationVersion.version_no.desc(),
            )
        ).all():
            latest_op_by_sheet.setdefault(sheet_id, op)

        op_model_ids = sorted({op.model_version_id for op in latest_op_by_sheet.values()})
        op_ids = [op.id for op in latest_op_by_sheet.values()]

        parts_by_model: dict[str, list[tuple[str, str]]] = {}
        if op_model_ids:
            for part_id, model_version_id, component_id in self.db_session.execute(
                select(
                    QuantityPart.id,
                    QuantityPart.model_version_id,
                    QuantityPart.component_id,
                ).where(
                    QuantityPart.tenant_id == tenant_id,
                    QuantityPart.model_version_id.in_(op_model_ids),
                )
            ).all():
                parts_by_model.setdefault(model_version_id, []).append((part_id, component_id))

        mapped_components_by_model: dict[str, set[str]] = {}
        if op_model_ids:
            for comp_id, model_version_id in self.db_session.execute(
                select(QuantityComponent.id, QuantityComponent.model_version_id)
                .join(
                    QuantityModelVersion,
                    and_(
                        QuantityModelVersion.id == QuantityComponent.model_version_id,
                        QuantityModelVersion.tenant_id == tenant_id,
                        QuantityModelVersion.deleted_at.is_(None),
                    ),
                )
                .join(
                    QuantitySheet,
                    and_(
                        QuantitySheet.id == QuantityModelVersion.sheet_id,
                        QuantitySheet.tenant_id == tenant_id,
                        QuantitySheet.deleted_at.is_(None),
                    ),
                )
                .join(
                    ProjectProduct,
                    and_(
                        ProjectProduct.id == QuantityComponent.project_product_id,
                        ProjectProduct.tenant_id == tenant_id,
                        ProjectProduct.deleted_at.is_(None),
                    ),
                )
                .join(
                    Project,
                    and_(
                        Project.id == ProjectProduct.project_id,
                        Project.tenant_id == tenant_id,
                        Project.code == QuantitySheet.project_code,
                        Project.deleted_at.is_(None),
                    ),
                )
                .join(
                    MaterialProduct,
                    and_(
                        MaterialProduct.id == ProjectProduct.product_id,
                        MaterialProduct.tenant_id == tenant_id,
                        MaterialProduct.deleted_at.is_(None),
                        MaterialProduct.status == "active",
                        product_not_expired_clause(),
                    ),
                )
                .where(
                    QuantityComponent.tenant_id == tenant_id,
                    QuantityComponent.model_version_id.in_(op_model_ids),
                    QuantityComponent.deleted_at.is_(None),
                )
            ).all():
                mapped_components_by_model.setdefault(model_version_id, set()).add(comp_id)

        matched_parts_by_op: dict[str, set[str]] = {}
        totals_by_op: dict[str, Decimal] = {}
        if op_ids:
            for op_id, part_id in self.db_session.execute(
                select(
                    QuantityMaterialSnapshot.operation_version_id,
                    QuantityMaterialSnapshot.part_id,
                ).where(
                    QuantityMaterialSnapshot.tenant_id == tenant_id,
                    QuantityMaterialSnapshot.operation_version_id.in_(op_ids),
                    QuantityMaterialSnapshot.sku_id.is_not(None),
                )
            ).all():
                matched_parts_by_op.setdefault(op_id, set()).add(part_id)

            if can_read_price:
                for op_id, total in self.db_session.execute(
                    select(
                        QuantityMaterialSnapshot.operation_version_id,
                        func.coalesce(func.sum(QuantityMaterialSnapshot.subtotal), 0),
                    )
                    .where(
                        QuantityMaterialSnapshot.tenant_id == tenant_id,
                        QuantityMaterialSnapshot.operation_version_id.in_(op_ids),
                    )
                    .group_by(QuantityMaterialSnapshot.operation_version_id)
                ).all():
                    totals_by_op[op_id] = Decimal(total)

        summaries: list[dict] = []
        for sheet in sheets:
            latest_model = latest_model_by_sheet.get(sheet.id)
            latest_op = latest_op_by_sheet.get(sheet.id)
            parts = parts_by_model.get(latest_op.model_version_id, []) if latest_op else []
            mapped_comps = (
                mapped_components_by_model.get(latest_op.model_version_id, set())
                if latest_op
                else set()
            )
            matched_part_ids = matched_parts_by_op.get(latest_op.id, set()) if latest_op else set()
            matched_part_count = sum(
                1
                for part_id, comp_id in parts
                if comp_id in mapped_comps or part_id in matched_part_ids
            )
            part_count = len(parts)
            summaries.append(
                {
                    "id": sheet.id,
                    "project_code": sheet.project_code,
                    "name": sheet.name,
                    "status": sheet.status,
                    "latest_model_version_no": latest_model.version_no if latest_model else None,
                    "latest_model_source_version": (
                        latest_model.source_version if latest_model else None
                    ),
                    "latest_operation_version_no": latest_op.version_no if latest_op else None,
                    "latest_operation_status": latest_op.status if latest_op else None,
                    "part_count": part_count,
                    "matched_part_count": matched_part_count,
                    "unmatched_part_count": part_count - matched_part_count,
                    "match_rate": round((matched_part_count / part_count) * 100)
                    if part_count
                    else 0,
                    "total_amount": (
                        totals_by_op.get(latest_op.id, Decimal(0))
                        if can_read_price and latest_op
                        else None
                    ),
                    "last_synced_at": latest_model.created_at if latest_model else None,
                    "updated_at": sheet.updated_at,
                }
            )
        return summaries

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
                .order_by(
                    QuantityModelVersion.version_no.desc(),
                    QuantityOperationVersion.version_no.desc(),
                )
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
            select(
                MaterialSku.name,
                MaterialBrand.name,
                MaterialProduct.status,
                MaterialProduct.valid_until,
            )
            .join(MaterialProduct, MaterialSku.product_id == MaterialProduct.id)
            .outerjoin(MaterialBrand, MaterialProduct.brand_id == MaterialBrand.id)
            .where(
                MaterialSku.id == sku_id,
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.status == "active",
                MaterialSku.deleted_at.is_(None),
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
            )
        ).first()
        if row is None or row[2] != "active":
            raise ValueError("SKU not found or inactive")
        if is_product_expired(row[3]):
            raise ValueError("产品已过有效期，不能再使用")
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
