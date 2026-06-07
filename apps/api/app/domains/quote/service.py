from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.quote.errors import (
    BomItemNotFoundError,
    QuoteNotFoundError,
)
from app.domains.quote.models import (
    BomItem,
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
