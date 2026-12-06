"""产品上架审批的工作流业务处理器：在审批引擎同一事务内回写产品审核状态。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.brand_party.models import BrandParty, BrandPartyAccount
from app.domains.material.image_storage import ProductImageStorage
from app.domains.material.models import MaterialApprovalBatch, MaterialProduct
from app.domains.material.validity import is_product_expired
from app.domains.workflow.handlers import (
    MATERIAL_PRODUCT_LISTING,
    get_handler,
    register_handler,
)
from app.domains.workflow.models import WorkflowInstance, WorkflowInstanceItem

APPROVAL_BATCH_TARGET = "material_approval_batch"
# 供应商独立审批流程的适用范围类型
SUPPLIER_SCOPE = "brand_party"
PRODUCT_TARGET = "material_product"
EXPIRED_REJECT_REASON = "产品已过有效期，请更新有效期后重新提交"

def _products(
    db: Session, instance: WorkflowInstance, items: list[WorkflowInstanceItem]
) -> list[MaterialProduct]:
    ids = [item.target_id for item in items if item.target_type == PRODUCT_TARGET]
    if not ids:
        return []
    return list(
        db.scalars(
            select(MaterialProduct)
            .where(
                MaterialProduct.id.in_(ids),
                MaterialProduct.tenant_id == instance.tenant_id,
                MaterialProduct.deleted_at.is_(None),
            )
            .order_by(MaterialProduct.id)
        ).all()
    )


def active_supplier_party(db: Session, tenant_id: str, identity_user_id: str) -> str | None:
    """当前账号在本租户绑定的启用供应商主体（不抛错版本，供可见性判断）。"""
    return db.scalar(
        select(BrandParty.id)
        .join(BrandPartyAccount, BrandPartyAccount.brand_party_id == BrandParty.id)
        .where(
            BrandPartyAccount.identity_user_id == identity_user_id,
            BrandPartyAccount.tenant_id == tenant_id,
            BrandPartyAccount.status == "active",
            BrandPartyAccount.deleted_at.is_(None),
            BrandParty.tenant_id == tenant_id,
            BrandParty.status == "active",
            BrandParty.deleted_at.is_(None),
        )
    )


class MaterialProductBatchHandler:
    biz_type = MATERIAL_PRODUCT_LISTING

    def __init__(self) -> None:
        self._images = ProductImageStorage()

    # -- 状态回调 -------------------------------------------------------------
    def final_approval_blockers(self, db, instance, items) -> dict[str, str]:
        blockers: dict[str, str] = {}
        found = {product.id: product for product in _products(db, instance, items)}
        for item in items:
            product = found.get(item.target_id)
            if product is None:
                blockers[item.target_id] = "产品已被删除，无法上架"
            elif is_product_expired(product.valid_until):
                blockers[item.target_id] = EXPIRED_REJECT_REASON
        return blockers

    def on_items_rejected(self, db, instance, items) -> None:
        reasons = {item.target_id: item.reject_reason for item in items}
        for product in _products(db, instance, items):
            product.approval_status = "rejected"
            product.status = "discontinued"
            product.latest_reject_reason = reasons.get(product.id)
            product.updated_by = instance.updated_by
            product.version += 1
        db.flush()

    def on_batch_approved(self, db, instance, items) -> None:
        for product in _products(db, instance, items):
            product.approval_status = "approved"
            product.status = "active"
            product.latest_reject_reason = None
            product.updated_by = instance.updated_by
            product.version += 1
        db.flush()

    def on_batch_withdrawn(self, db, instance, items) -> None:
        for product in _products(db, instance, items):
            product.approval_status = "draft"
            product.status = "discontinued"
            product.updated_by = instance.updated_by
            product.version += 1
        db.flush()

    # -- 可选钩子 -------------------------------------------------------------
    def target_filter(self, db, tenant_id: str, filters: dict[str, str]):
        query = select(MaterialApprovalBatch.id).where(
            MaterialApprovalBatch.tenant_id == tenant_id,
            MaterialApprovalBatch.deleted_at.is_(None),
        )
        if filters.get("source_kind"):
            query = query.where(MaterialApprovalBatch.source_kind == filters["source_kind"])
        if filters.get("source_party_id"):
            query = query.where(MaterialApprovalBatch.source_party_id == filters["source_party_id"])
        return query

    def enrich_items(self, db, instance, items) -> dict[str, dict]:
        snap_by_target = {item.target_id: (item.snapshot_json or {}) for item in items}
        live: dict[str, dict] = {}
        for product in _products(db, instance, items):
            existing = snap_by_target.get(product.id, {})
            entry: dict[str, object] = {
                "image_url": self._images.url(
                    product.tenant_id, product.id, product.primary_image_key
                ),
                "approval_status": product.approval_status,
            }
            if "is_delivery_standard" not in existing:
                entry["is_delivery_standard"] = product.is_delivery_standard
            if "is_centralized" not in existing:
                entry["is_centralized"] = product.is_centralized
            if "remark" not in existing:
                entry["remark"] = product.remark
            live[product.id] = entry
        return live

    def scope_options(self, db, tenant_id: str, scope_type: str) -> list[dict]:
        """可配置独立审批流程的产品供应商（含已停用，供配置列表标注状态）。"""
        if scope_type != SUPPLIER_SCOPE:
            return []
        parties = db.scalars(
            select(BrandParty)
            .where(
                BrandParty.tenant_id == tenant_id,
                BrandParty.supplier_category == "product",
                BrandParty.deleted_at.is_(None),
            )
            .order_by(BrandParty.name, BrandParty.id)
        ).all()
        return [
            {
                "id": party.id,
                "name": party.name,
                "status": "active" if party.status == "active" else "inactive",
            }
            for party in parties
        ]

    def scope_is_active(self, db, tenant_id: str, scope_type: str, scope_id: str) -> bool:
        if scope_type != SUPPLIER_SCOPE:
            return False
        return (
            db.scalar(
                select(BrandParty.id).where(
                    BrandParty.id == scope_id,
                    BrandParty.tenant_id == tenant_id,
                    BrandParty.supplier_category == "product",
                    BrandParty.status == "active",
                    BrandParty.deleted_at.is_(None),
                )
            )
            is not None
        )

    def can_view(self, db, instance, subject) -> bool:
        # 与 resolve_catalog_owner 同口径：material:write 为运营方；持
        # material:own:write 的供应商账号只能看本供应商发起的批次
        permissions = set(subject.permissions)
        if "material:write" in permissions:
            return True
        if "material:own:write" in permissions:
            source_party_id = db.scalar(
                select(MaterialApprovalBatch.source_party_id).where(
                    MaterialApprovalBatch.id == instance.target_id,
                    MaterialApprovalBatch.tenant_id == instance.tenant_id,
                )
            )
            return source_party_id is not None and source_party_id == active_supplier_party(
                db, instance.tenant_id, subject.identity_user_id
            )
        return "material:product:manage" in permissions


def register_material_workflow_handler() -> None:
    """幂等注册；应用启动时调用。"""
    try:
        if isinstance(get_handler(MATERIAL_PRODUCT_LISTING), MaterialProductBatchHandler):
            return
    except Exception:  # noqa: BLE001 - 未注册时 get_handler 抛错，直接注册
        pass
    register_handler(MaterialProductBatchHandler())
