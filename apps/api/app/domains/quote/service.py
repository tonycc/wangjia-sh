from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.storage import build_storage
from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.material.service import MaterialService
from app.domains.outbox.service import OutboxService
from app.domains.quote.errors import (
    BomItemNotFoundError,
    PriceNotAvailableError,
    QuoteNotFoundError,
)
from app.domains.quote.models import (
    BomItem,
    QuoteExport,
    QuoteImport,
    QuoteProject,
    QuoteScene,
)
from app.domains.quote.schemas import (
    BomItemResponse,
    BomItemUpdate,
    QuoteDetailResponse,
    QuoteImportInfo,
    QuoteListResponse,
    QuoteProjectListItem,
    QuoteSceneResponse,
)
from app.domains.quote.su_schemas import SuIngestPayload


def _make_audit_data(
    subject, action: str, target_type: str, target_id: str
) -> dict:
    return {
        "subject_scope": SubjectScope.TENANT,
        "identity_user_id": subject.identity_user_id,
        "client_id": subject.client_id,
        "client_type": subject.client_type,
        "action": action,
        "result": "success",
        "trace_id": "",
        "tenant_id": subject.tenant_id,
        "membership_id": subject.membership_id,
        "target_type": target_type,
        "target_id": target_id,
    }


class QuoteService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session
        self._audit = IdentityAuditService(db_session)
        self._outbox = OutboxService(db_session)

    # ------------------------------------------------------------------
    # List
    # ------------------------------------------------------------------
    def list_quotes(
        self,
        tenant_id: str,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        stmt = select(QuoteProject).where(
            QuoteProject.tenant_id == tenant_id,
            QuoteProject.deleted_at.is_(None),
        )

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    QuoteProject.code.ilike(pattern),
                    QuoteProject.name.ilike(pattern),
                    QuoteProject.client_name.ilike(pattern),
                )
            )

        if status is not None:
            stmt = stmt.where(QuoteProject.status == status)

        # Count total
        count_stmt = stmt.with_only_columns(func.count()).order_by(None)
        total = self.db_session.scalar(count_stmt) or 0

        # Paginate
        stmt = stmt.order_by(desc(QuoteProject.created_at))
        offset = (page - 1) * page_size
        projects = self.db_session.scalars(
            stmt.offset(offset).limit(page_size)
        ).all()

        return QuoteListResponse(
            total=total,
            page=page,
            page_size=page_size,
            items=[self._to_project_list_item(p) for p in projects],
        ).model_dump()

    # ------------------------------------------------------------------
    # Detail
    # ------------------------------------------------------------------
    def get_quote_detail(self, tenant_id: str, quote_id: str) -> dict:
        project = self._get_project_or_raise(quote_id, tenant_id)

        # Find active import
        active_import = self.db_session.scalar(
            select(QuoteImport).where(
                QuoteImport.quote_project_id == quote_id,
                QuoteImport.tenant_id == tenant_id,
                QuoteImport.status == "active",
            )
        )

        scenes: list[QuoteScene] = []
        bom_items_by_scene: dict[str, list[BomItem]] = {}

        if active_import is not None:
            # Get scenes ordered by sort_order
            scenes = self.db_session.scalars(
                select(QuoteScene).where(
                    QuoteScene.import_id == active_import.id,
                    QuoteScene.tenant_id == tenant_id,
                    QuoteScene.deleted_at.is_(None),
                ).order_by(QuoteScene.sort_order)
            ).all()

            # Get all bom items for these scenes
            scene_ids = [s.id for s in scenes]
            if scene_ids:
                all_bom = self.db_session.scalars(
                    select(BomItem).where(
                        BomItem.scene_id.in_(scene_ids),
                        BomItem.tenant_id == tenant_id,
                        BomItem.deleted_at.is_(None),
                    )
                ).all()
                for item in all_bom:
                    bom_items_by_scene.setdefault(item.scene_id, []).append(item)

        # Build scene responses with bom items and computed subtotals
        scene_responses: list[QuoteSceneResponse] = []
        total_amount = Decimal("0")
        unmapped_count = 0
        bom_count = 0

        for scene in scenes:
            items = bom_items_by_scene.get(scene.id, [])
            bom_responses: list[BomItemResponse] = []
            for item in items:
                subtotal = self._compute_subtotal(item)
                bom_responses.append(
                    BomItemResponse(
                        id=item.id,
                        scene_id=item.scene_id,
                        surface_type=item.surface_type,
                        material_tag=item.material_tag,
                        quantity=item.quantity,
                        unit=item.unit,
                        mapped_sku_id=item.mapped_sku_id,
                        sku_code_snapshot=item.sku_code_snapshot,
                        sku_name_snapshot=item.sku_name_snapshot,
                        brand_name_snapshot=item.brand_name_snapshot,
                        unit_price_snapshot=item.unit_price_snapshot,
                        subtotal=subtotal,
                        notes=item.notes,
                    )
                )
                bom_count += 1
                if item.mapped_sku_id is None:
                    unmapped_count += 1
                if subtotal is not None:
                    total_amount += subtotal

            scene_responses.append(
                QuoteSceneResponse(
                    id=scene.id,
                    code=scene.code,
                    name=scene.name,
                    area_m2=scene.area_m2,
                    sort_order=scene.sort_order,
                    bom_items=bom_responses,
                )
            )

        return QuoteDetailResponse(
            id=project.id,
            code=project.code,
            name=project.name,
            client_name=project.client_name,
            address=project.address,
            status=project.status,
            active_import=(
                QuoteImportInfo(
                    id=active_import.id,
                    status=active_import.status,
                    protocol_version=active_import.protocol_version,
                    plugin_version=active_import.plugin_version,
                    su_version=active_import.su_version,
                    created_at=active_import.created_at,
                )
                if active_import
                else None
            ),
            scenes=scene_responses,
            total_amount=total_amount if bom_count > 0 else None,
            unmapped_count=unmapped_count,
            bom_count=bom_count,
            created_at=project.created_at,
            updated_at=project.updated_at,
        ).model_dump()

    # ------------------------------------------------------------------
    # BoM update
    # ------------------------------------------------------------------
    def update_bom_item(
        self,
        tenant_id: str,
        quote_id: str,
        item_id: str,
        data: BomItemUpdate,
        subject,
    ) -> dict:
        # Verify project exists for this tenant
        self._get_project_or_raise(quote_id, tenant_id)

        # Get bom item and verify tenant
        bom = self._get_bom_item_or_raise(item_id, tenant_id)

        # Verify bom item belongs to this quote (via scene -> import -> project)
        if not self._bom_belongs_to_quote(bom, quote_id, tenant_id):
            raise BomItemNotFoundError(item_id)

        # Capture before state
        before = {
            "quantity": str(bom.quantity),
            "notes": bom.notes,
        }

        changes = data.model_dump(exclude_unset=True)
        if not changes:
            # No changes - return current state
            return self._to_bom_item_response(bom)

        # Update fields
        if "quantity" in changes and changes["quantity"] is not None:
            bom.quantity = changes["quantity"]
        if "notes" in changes:
            bom.notes = changes["notes"]

        bom.updated_by = subject.identity_user_id
        bom.version += 1
        self.db_session.flush()

        # Write audit with before/after diff
        self._audit.record_event(
            **_make_audit_data(
                subject, "quote.bom.update", "quotes_bom_item", bom.id
            ),
            payload_diff={"before": before, "after": {
                "quantity": str(bom.quantity),
                "notes": bom.notes,
            }},
        )

        return self._to_bom_item_response(bom)

    def _bom_belongs_to_quote(
        self, bom: BomItem, quote_id: str, tenant_id: str
    ) -> bool:
        """Check if bom item belongs to the given quote project."""
        # bom.scene_id -> scene -> import -> project
        scene = self.db_session.scalar(
            select(QuoteScene).where(
                QuoteScene.id == bom.scene_id,
                QuoteScene.tenant_id == tenant_id,
            )
        )
        if scene is None:
            return False
        imp = self.db_session.scalar(
            select(QuoteImport).where(
                QuoteImport.id == scene.import_id,
                QuoteImport.tenant_id == tenant_id,
            )
        )
        if imp is None:
            return False
        return imp.quote_project_id == quote_id

    # ------------------------------------------------------------------
    # Archive
    # ------------------------------------------------------------------
    def archive_quote(self, tenant_id: str, quote_id: str, subject) -> None:
        project = self._get_project_or_raise(quote_id, tenant_id)
        project.status = "archived"
        project.updated_by = subject.identity_user_id
        project.version += 1
        self.db_session.flush()

        self._audit.record_event(
            **_make_audit_data(
                subject, "quote.archive", "quotes_project", project.id
            ),
        )

    # ------------------------------------------------------------------
    # Delete (soft)
    # ------------------------------------------------------------------
    def delete_quote(self, tenant_id: str, quote_id: str, subject) -> None:
        project = self._get_project_or_raise(quote_id, tenant_id)
        project.deleted_at = datetime.now(UTC)
        project.updated_by = subject.identity_user_id
        project.version += 1
        self.db_session.flush()

        self._audit.record_event(
            **_make_audit_data(
                subject, "quote.delete", "quotes_project", project.id
            ),
        )

    # ------------------------------------------------------------------
    # SU Ingestion
    # ------------------------------------------------------------------
    def ingest_su_payload(
        self, tenant_id: str, payload: SuIngestPayload, subject
    ) -> dict:
        """Process SU plugin push in a single transaction."""
        # 1. Check idempotency - if same idempotency_key exists, return existing
        existing_import = self.db_session.scalar(
            select(QuoteImport).where(
                QuoteImport.tenant_id == tenant_id,
                QuoteImport.idempotency_key == payload.idempotency_key,
            )
        )
        if existing_import is not None:
            return {
                "quote_id": existing_import.quote_project_id,
                "import_id": existing_import.id,
                "web_url": f"/supply/quote/{existing_import.quote_project_id}",
            }

        # 2. Upsert project (find by code or create)
        existing_project = self.db_session.scalar(
            select(QuoteProject).where(
                QuoteProject.tenant_id == tenant_id,
                QuoteProject.code == payload.project.code,
                QuoteProject.deleted_at.is_(None),
            )
        )
        if existing_project is not None:
            # Update project info
            existing_project.name = payload.project.name
            existing_project.client_name = payload.project.client_name
            existing_project.address = payload.project.address
            existing_project.updated_by = subject.identity_user_id
            project = existing_project
        else:
            project = QuoteProject(
                id=str(uuid4()),
                tenant_id=tenant_id,
                code=payload.project.code,
                name=payload.project.name,
                client_name=payload.project.client_name,
                address=payload.project.address,
                status="active",
                created_by=subject.identity_user_id,
                updated_by=subject.identity_user_id,
            )
            self.db_session.add(project)

        # 3. Supersede previous active import
        prev_active = self.db_session.scalar(
            select(QuoteImport).where(
                QuoteImport.quote_project_id == project.id,
                QuoteImport.tenant_id == tenant_id,
                QuoteImport.status == "active",
            )
        )
        if prev_active is not None:
            prev_active.status = "superseded"
            prev_active.updated_by = subject.identity_user_id

        # 4. Create new import
        new_import = QuoteImport(
            id=str(uuid4()),
            tenant_id=tenant_id,
            quote_project_id=project.id,
            idempotency_key=payload.idempotency_key,
            status="active",
            protocol_version=payload.protocol_version,
            plugin_version=payload.plugin_meta.plugin_version,
            su_version=payload.plugin_meta.su_version,
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(new_import)

        # 5. Inherit mappings from previous batch
        if prev_active is not None:
            inherited = self._inherit_mappings(prev_active, tenant_id)
        else:
            inherited = {}
            self._inherit_conflicts = []

        # 6. Write scenes and bom
        scene_count = 0
        bom_count = 0
        for scene_data in payload.scenes:
            scene = QuoteScene(
                id=str(uuid4()),
                tenant_id=tenant_id,
                import_id=new_import.id,
                code=scene_data.code,
                name=scene_data.name,
                area_m2=scene_data.area_m2,
                sort_order=scene_data.sort_order,
                created_by=subject.identity_user_id,
                updated_by=subject.identity_user_id,
            )
            self.db_session.add(scene)
            scene_count += 1

            for bom_data in scene_data.bom:
                tag = bom_data.material_tag
                mapping = inherited.get(tag, {})
                bom = BomItem(
                    id=str(uuid4()),
                    tenant_id=tenant_id,
                    scene_id=scene.id,
                    import_id=new_import.id,
                    surface_type=bom_data.surface,
                    material_tag=tag,
                    quantity=bom_data.quantity,
                    unit=bom_data.unit,
                    mapped_sku_id=mapping.get("mapped_sku_id"),
                    sku_code_snapshot=mapping.get("sku_code_snapshot"),
                    sku_name_snapshot=mapping.get("sku_name_snapshot"),
                    brand_name_snapshot=mapping.get("brand_name_snapshot"),
                    unit_price_snapshot=mapping.get("unit_price_snapshot"),
                    price_list_id_snapshot=mapping.get("price_list_id_snapshot"),
                    created_by=subject.identity_user_id,
                    updated_by=subject.identity_user_id,
                )
                self.db_session.add(bom)
                bom_count += 1

        self.db_session.flush()

        # 7. Write outbox
        self._outbox.write_event(
            tenant_id=tenant_id,
            event_type="quote.ingested",
            aggregate_id=new_import.id,
            payload={
                "quote_id": project.id,
                "import_id": new_import.id,
                "tenant_id": tenant_id,
                "scene_count": scene_count,
                "bom_count": bom_count,
                "imported_by": subject.identity_user_id,
                "mapping_inherit_conflicts": self._inherit_conflicts,
            },
        )

        # 8. Audit
        self._audit.record_event(
            **_make_audit_data(
                subject, "quote.ingest", "quote_import", new_import.id
            ),
        )

        return {
            "quote_id": project.id,
            "import_id": new_import.id,
            "web_url": f"/supply/quote/{project.id}",
        }

    def _inherit_mappings(
        self, prev_import, tenant_id: str
    ) -> dict[str, dict]:
        """Return dict of material_tag -> snapshot dict from previous import's mapped bom items."""
        if prev_import is None:
            self._inherit_conflicts = []
            return {}

        # Get all mapped bom items from previous active import
        mapped_items = self.db_session.scalars(
            select(BomItem).where(
                BomItem.import_id == prev_import.id,
                BomItem.tenant_id == tenant_id,
                BomItem.mapped_sku_id.isnot(None),
                BomItem.deleted_at.is_(None),
            )
        ).all()

        # Group by material_tag, detect conflicts
        by_tag: dict[str, list[BomItem]] = {}
        for item in mapped_items:
            by_tag.setdefault(item.material_tag, []).append(item)

        result: dict[str, dict] = {}
        conflicts: list[str] = []

        for tag, items in by_tag.items():
            # Check if all items with this tag map to the same SKU
            sku_ids = {item.mapped_sku_id for item in items}
            prices = [
                str(item.unit_price_snapshot) if item.unit_price_snapshot is not None else None
                for item in items
            ]
            price_set = set(prices)

            if len(sku_ids) == 1 and len(price_set) == 1:
                item = items[0]
                result[tag] = {
                    "mapped_sku_id": item.mapped_sku_id,
                    "sku_code_snapshot": item.sku_code_snapshot,
                    "sku_name_snapshot": item.sku_name_snapshot,
                    "brand_name_snapshot": item.brand_name_snapshot,
                    "unit_price_snapshot": item.unit_price_snapshot,
                    "price_list_id_snapshot": item.price_list_id_snapshot,
                }
            else:
                conflicts.append(tag)

        self._inherit_conflicts = conflicts
        return result

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------
    VALID_EXPORT_FORMATS = {"excel", "pdf"}
    VALID_EXPORT_TEMPLATES = {"detailed", "summary", "simple"}

    def create_export(
        self,
        tenant_id: str,
        quote_id: str,
        format: str,
        template: str,
        subject,
        celery_task_id: str | None = None,
    ) -> dict:
        """Create an export record. Returns export dict."""
        # Verify quote exists and belongs to tenant
        self._get_project_or_raise(quote_id, tenant_id)

        # Validate format and template
        if format not in self.VALID_EXPORT_FORMATS:
            raise ValueError(
                f"Invalid format: {format}. Must be one of {self.VALID_EXPORT_FORMATS}"
            )
        if template not in self.VALID_EXPORT_TEMPLATES:
            raise ValueError(
                f"Invalid template: {template}. Must be one of {self.VALID_EXPORT_TEMPLATES}"
            )

        export = QuoteExport(
            id=str(uuid4()),
            tenant_id=tenant_id,
            quote_project_id=quote_id,
            format=format,
            template=template,
            status="pending",
            celery_task_id=celery_task_id,
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db_session.add(export)
        self.db_session.flush()

        # Audit: quote.export.request
        self._audit.record_event(
            **_make_audit_data(
                subject, "quote.export.request", "quote_export", export.id
            ),
        )

        return self._to_export_response(export)

    def mark_export_failed(
        self, tenant_id: str, quote_id: str, export_id: str,
        error_message: str, subject=None,
    ) -> None:
        """Mark an export as failed (e.g. when Celery dispatch fails)."""
        export = self.db_session.scalar(
            select(QuoteExport).where(
                QuoteExport.id == export_id,
                QuoteExport.quote_project_id == quote_id,
                QuoteExport.tenant_id == tenant_id,
            )
        )
        if export is not None:
            export.status = "failed"
            export.error_message = error_message
            export.completed_at = datetime.now(UTC)
            if subject is not None:
                self._audit.record_event(
                    **_make_audit_data(
                        subject, "quote.export.fail", "quote_export", export.id,
                    ),
                )

    def set_export_task_id(
        self, tenant_id: str, quote_id: str, export_id: str, task_id: str
    ) -> None:
        """Store the Celery task id on an existing export record."""
        export = self.db_session.scalar(
            select(QuoteExport).where(
                QuoteExport.id == export_id,
                QuoteExport.quote_project_id == quote_id,
                QuoteExport.tenant_id == tenant_id,
            )
        )
        if export is not None:
            export.celery_task_id = task_id

    def get_export_status(
        self, tenant_id: str, quote_id: str, export_id: str
    ) -> dict:
        """Get export status with download URL if completed."""
        export = self.db_session.scalar(
            select(QuoteExport).where(
                QuoteExport.id == export_id,
                QuoteExport.quote_project_id == quote_id,
                QuoteExport.tenant_id == tenant_id,
            )
        )
        if export is None:
            raise QuoteNotFoundError(f"Export {export_id} not found")

        result = self._to_export_response(export)

        # If completed, generate signed URL
        if export.status == "completed" and export.file_object_id:
            try:
                storage = build_storage(get_settings())
                result["file_url"] = storage.signed_url(
                    export.file_object_id, expires_seconds=3600
                )
            except Exception:
                result["file_url"] = None

        return result

    @staticmethod
    def _to_export_response(export: QuoteExport) -> dict:
        return {
            "id": export.id,
            "quote_project_id": export.quote_project_id,
            "format": export.format,
            "template": export.template,
            "status": export.status,
            "file_url": None,
            "error_message": export.error_message,
            "created_at": export.created_at.isoformat() if export.created_at else None,
            "completed_at": export.completed_at.isoformat() if export.completed_at else None,
        }

    # ------------------------------------------------------------------
    # SKU Mapping
    # ------------------------------------------------------------------
    def map_bom_item_to_sku(
        self, tenant_id: str, quote_id: str, item_id: str, sku_id: str, subject
    ) -> dict:
        """Map a BoM item to a Material SKU and write price snapshot."""
        # 1. Get the bom item, verify it belongs to the quote and tenant
        bom = self._get_bom_item_or_raise(item_id, tenant_id)

        # Verify bom belongs to quote_id (via import -> project)
        self._get_project_or_raise(quote_id, tenant_id)

        bom_import = self.db_session.scalar(
            select(QuoteImport).where(
                QuoteImport.id == bom.import_id,
                QuoteImport.tenant_id == tenant_id,
            )
        )
        if bom_import is None or bom_import.quote_project_id != quote_id:
            raise BomItemNotFoundError(item_id)

        # 2. Get SKU (validates tenant scope via MaterialService)
        material_svc = MaterialService(self.db_session)
        sku = material_svc._get_sku_or_raise(sku_id, tenant_id)

        # 3. Get SKU product and brand for snapshot
        product = material_svc._get_product_or_raise(sku.product_id, tenant_id)
        brand = material_svc._get_brand_or_raise(product.brand_id, tenant_id)

        # 4. Get current price
        price = material_svc.get_current_price(sku_id, tenant_id)
        if price is None:
            raise PriceNotAvailableError(sku_id)

        # 5. Write snapshot
        bom.mapped_sku_id = sku.id
        bom.sku_code_snapshot = sku.code
        bom.sku_name_snapshot = sku.name
        bom.brand_name_snapshot = brand.name
        bom.unit_price_snapshot = price[0]  # unit_price
        bom.price_list_id_snapshot = price[3]  # price_list_id
        bom.updated_by = subject.identity_user_id
        bom.version += 1

        self.db_session.flush()

        # 6. Audit
        self._audit.record_event(
            **_make_audit_data(
                subject, "quote.bom.map_sku", "quote_bom_item", bom.id
            ),
        )

        # 7. Return updated bom with computed subtotal
        self._compute_subtotal(bom)
        return self._to_bom_item_response(bom)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _get_project_or_raise(
        self, project_id: str, tenant_id: str
    ) -> QuoteProject:
        project = self.db_session.scalar(
            select(QuoteProject).where(
                QuoteProject.id == project_id,
                QuoteProject.tenant_id == tenant_id,
                QuoteProject.deleted_at.is_(None),
            )
        )
        if project is None:
            raise QuoteNotFoundError(project_id)
        return project

    def _get_bom_item_or_raise(
        self, item_id: str, tenant_id: str
    ) -> BomItem:
        bom = self.db_session.scalar(
            select(BomItem).where(
                BomItem.id == item_id,
                BomItem.tenant_id == tenant_id,
                BomItem.deleted_at.is_(None),
            )
        )
        if bom is None:
            raise BomItemNotFoundError(item_id)
        return bom

    @staticmethod
    def _compute_subtotal(bom_item: BomItem) -> Decimal | None:
        if (
            bom_item.quantity is not None
            and bom_item.unit_price_snapshot is not None
        ):
            return bom_item.quantity * bom_item.unit_price_snapshot
        return None

    def _to_project_list_item(self, project: QuoteProject) -> dict:
        return QuoteProjectListItem(
            id=project.id,
            code=project.code,
            name=project.name,
            client_name=project.client_name,
            status=project.status,
            created_at=project.created_at,
            updated_at=project.updated_at,
        ).model_dump()

    def _to_bom_item_response(self, bom: BomItem) -> dict:
        return BomItemResponse(
            id=bom.id,
            scene_id=bom.scene_id,
            surface_type=bom.surface_type,
            material_tag=bom.material_tag,
            quantity=bom.quantity,
            unit=bom.unit,
            mapped_sku_id=bom.mapped_sku_id,
            sku_code_snapshot=bom.sku_code_snapshot,
            sku_name_snapshot=bom.sku_name_snapshot,
            brand_name_snapshot=bom.brand_name_snapshot,
            unit_price_snapshot=bom.unit_price_snapshot,
            subtotal=self._compute_subtotal(bom),
            notes=bom.notes,
        ).model_dump()
