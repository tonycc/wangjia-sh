"""产品提审批次：导入来源批次查询、按批次提交审核与提审批次列表。

提审批次成单后不可变；审批流转由通用 workflow 实例承载，产品状态由
``MaterialProductBatchHandler`` 在同一事务内回写。本模块只 flush，由路由提交。
"""

from collections import defaultdict
from pathlib import PurePosixPath
from uuid import uuid4

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.domains.brand_party.models import BrandParty
from app.domains.identity.models import IdentityUser
from app.domains.material.errors import ApprovalSubmitError, ImportBatchNotFoundError
from app.domains.material.models import (
    MaterialApprovalBatch,
    MaterialBrand,
    MaterialCategory,
    MaterialImportBatch,
    MaterialProduct,
    MaterialSku,
)
from app.domains.material.schemas import (
    ApprovalBatchItemCounts,
    ApprovalBatchListResponse,
    ApprovalBatchResponse,
    ImportBatchResponse,
    SubmitApprovalBatchRequest,
)
from app.domains.material.validity import current_business_date, is_product_expired
from app.domains.material.workflow_handler import (
    APPROVAL_BATCH_TARGET,
    PRODUCT_TARGET,
    SUPPLIER_SCOPE,
)
from app.domains.workflow.access import display_name
from app.domains.workflow.handlers import MATERIAL_PRODUCT_LISTING
from app.domains.workflow.models import WorkflowInstance, WorkflowInstanceItem, WorkflowTask
from app.domains.workflow.service import WorkflowExecutionService, WorkflowItemInput

MAX_BATCH_PRODUCTS = 1000
WORKFLOW_CONFIG_PERMISSION = "workflow:config:manage"
SUBMITTABLE_STATUSES = ("draft", "rejected")
NOT_SUBMITTABLE_REASONS = {
    "pending": "产品正在审核中",
    "approved": "产品已审核通过，无需重复提交",
}


def generate_batch_no(db: Session, model, tenant_id: str, prefix: str) -> str:
    day = current_business_date().strftime("%Y%m%d")
    for _ in range(5):
        batch_no = f"{prefix}-{day}-{uuid4().hex[:6].upper()}"
        taken = db.scalar(
            select(model.id).where(model.tenant_id == tenant_id, model.batch_no == batch_no)
        )
        if taken is None:
            return batch_no
    raise RuntimeError(f"Unable to generate a unique {prefix} batch number")


class MaterialApprovalService:
    def __init__(self, db: Session, owner_party_id: str | None) -> None:
        self.db = db
        # 供应商账号只处理本供应商名下的产品与批次；运营方为 None
        self.owner_party_id = owner_party_id

    # ------------------------------------------------------------------
    # 导入来源批次
    # ------------------------------------------------------------------
    def list_import_batches(
        self, tenant_id: str, *, has_drafts: bool | None = None, limit: int = 100
    ) -> list[ImportBatchResponse]:
        draft_count = (
            select(func.count(MaterialProduct.id))
            .where(
                MaterialProduct.import_batch_id == MaterialImportBatch.id,
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.approval_status == "draft",
                MaterialProduct.deleted_at.is_(None),
            )
            .correlate(MaterialImportBatch)
            .scalar_subquery()
        )
        query = select(MaterialImportBatch, draft_count.label("draft_count")).where(
            MaterialImportBatch.tenant_id == tenant_id,
            MaterialImportBatch.deleted_at.is_(None),
        )
        if self.owner_party_id:
            query = query.where(MaterialImportBatch.source_party_id == self.owner_party_id)
        if has_drafts is True:
            query = query.where(draft_count > 0)
        elif has_drafts is False:
            query = query.where(draft_count == 0)
        rows = self.db.execute(
            query.order_by(MaterialImportBatch.created_at.desc(), MaterialImportBatch.id).limit(
                limit
            )
        ).all()
        batches = [row[0] for row in rows]
        party_names = self._party_names({batch.source_party_id for batch in batches})
        user_names = self._user_names({batch.created_by for batch in batches})
        return [
            ImportBatchResponse(
                id=batch.id,
                batch_no=batch.batch_no,
                source_filename=batch.source_filename,
                source_party_id=batch.source_party_id,
                source_party_name=party_names.get(batch.source_party_id),
                imported_count=batch.imported_count,
                draft_count=int(count or 0),
                created_by_name=user_names.get(batch.created_by),
                created_at=batch.created_at,
            )
            for batch, count in rows
        ]

    def create_import_batch(
        self, tenant_id: str, *, source_filename: str | None, imported_count: int, actor_id: str
    ) -> MaterialImportBatch:
        batch = MaterialImportBatch(
            id=str(uuid4()),
            tenant_id=tenant_id,
            batch_no=generate_batch_no(self.db, MaterialImportBatch, tenant_id, "IMP"),
            source_filename=(source_filename or "").strip()[:255] or "产品导入模板",
            source_party_id=self.owner_party_id,
            imported_count=imported_count,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(batch)
        self.db.flush()
        return batch

    # ------------------------------------------------------------------
    # 提交审核
    # ------------------------------------------------------------------
    def submit(
        self, tenant_id: str, data: SubmitApprovalBatchRequest, subject
    ) -> ApprovalBatchResponse:
        import_batch: MaterialImportBatch | None = None
        if data.import_batch_id:
            import_batch = self._get_import_batch(tenant_id, data.import_batch_id)
            products = self._lock_products(
                tenant_id,
                MaterialProduct.import_batch_id == import_batch.id,
                MaterialProduct.approval_status == "draft",
            )
            if not products:
                raise ApprovalSubmitError(
                    "APPROVAL_BATCH_EMPTY", "该导入批次没有待提交审核的草稿产品"
                )
            source_kind = "import"
        else:
            ids = list(dict.fromkeys(data.product_ids))
            products = self._lock_products(tenant_id, MaterialProduct.id.in_(ids))
            found = {product.id for product in products}
            missing = [product_id for product_id in ids if product_id not in found]
            if missing:
                raise ApprovalSubmitError(
                    "PRODUCT_NOT_FOUND",
                    f"{len(missing)} 款产品不存在或无权操作",
                    status_code=404,
                    products=[
                        {"product_id": pid, "reason": "产品不存在或无权操作"} for pid in missing
                    ],
                )
            source_kind = (
                "resubmit"
                if all(product.approval_status == "rejected" for product in products)
                else "manual"
            )
        if len(products) > MAX_BATCH_PRODUCTS:
            raise ApprovalSubmitError(
                "APPROVAL_BATCH_TOO_LARGE", f"单次提交审核最多 {MAX_BATCH_PRODUCTS} 款产品"
            )
        blocked = [
            {
                "product_id": product.id,
                "name": product.name,
                "reason": NOT_SUBMITTABLE_REASONS.get(product.approval_status, "当前状态不可提交"),
            }
            for product in products
            if product.approval_status not in SUBMITTABLE_STATUSES
        ]
        if blocked:
            raise ApprovalSubmitError(
                "PRODUCT_NOT_SUBMITTABLE",
                f"{len(blocked)} 款产品当前状态不可提交审核",
                status_code=409,
                products=blocked,
            )
        expired = [
            {"product_id": product.id, "name": product.name, "reason": "产品已过有效期"}
            for product in products
            if is_product_expired(product.valid_until)
        ]
        if expired:
            raise ApprovalSubmitError(
                "PRODUCT_EXPIRED_CANNOT_SUBMIT",
                f"{len(expired)} 款产品已过有效期，请更新有效期后再提交",
                products=expired,
            )

        actor_id = subject.identity_user_id
        batch = MaterialApprovalBatch(
            id=str(uuid4()),
            tenant_id=tenant_id,
            batch_no=generate_batch_no(self.db, MaterialApprovalBatch, tenant_id, "APR"),
            title=self._title(data.title, import_batch, len(products)),
            source_kind=source_kind,
            import_batch_id=import_batch.id if import_batch else None,
            source_party_id=self.owner_party_id,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(batch)
        self.db.flush()
        # 先锁定为待审；停用审批流时引擎会同步回调上架，之后不得再改写产品状态
        for product in products:
            product.approval_status = "pending"
            product.status = "discontinued"
            product.latest_approval_batch_id = batch.id
            product.latest_reject_reason = None
            product.updated_by = actor_id
            product.version += 1
        self.db.flush()

        party_name = self._party_names({self.owner_party_id}).get(self.owner_party_id)
        instance = WorkflowExecutionService(self.db).start_instance(
            tenant_id=tenant_id,
            biz_type=MATERIAL_PRODUCT_LISTING,
            target_type=APPROVAL_BATCH_TARGET,
            target_id=batch.id,
            title=batch.title,
            items=[
                WorkflowItemInput(PRODUCT_TARGET, product.id, snapshot)
                for product, snapshot in zip(
                    products, self._snapshots(tenant_id, products), strict=True
                )
            ],
            applicant_id=actor_id,
            action="resubmit" if source_kind == "resubmit" else "submit",
            # 供应商自己提交时按其独立审批流程匹配；运营方提交一律走默认流程
            scope=(SUPPLIER_SCOPE, self.owner_party_id) if self.owner_party_id else None,
            summary={
                "batch_no": batch.batch_no,
                "source_kind": source_kind,
                "source_party_id": self.owner_party_id,
                "source_party_name": party_name,
                "import_batch_no": import_batch.batch_no if import_batch else None,
                "product_count": len(products),
                "sample_names": [product.name for product in products[:3]],
            },
        )
        batch.workflow_instance_id = instance.id
        self.db.flush()
        return self._responses([batch], subject)[0]

    def _get_import_batch(self, tenant_id: str, batch_id: str) -> MaterialImportBatch:
        batch = self.db.scalar(
            select(MaterialImportBatch).where(
                MaterialImportBatch.id == batch_id,
                MaterialImportBatch.tenant_id == tenant_id,
                MaterialImportBatch.deleted_at.is_(None),
            )
        )
        if batch is None or (self.owner_party_id and batch.source_party_id != self.owner_party_id):
            raise ImportBatchNotFoundError(batch_id)
        return batch

    def _lock_products(self, tenant_id: str, *conditions) -> list[MaterialProduct]:
        query = select(MaterialProduct).where(
            MaterialProduct.tenant_id == tenant_id,
            MaterialProduct.deleted_at.is_(None),
            *conditions,
        )
        if self.owner_party_id:
            query = query.where(
                MaterialProduct.brand_id.in_(
                    select(MaterialBrand.id).where(
                        MaterialBrand.tenant_id == tenant_id,
                        MaterialBrand.brand_party_id == self.owner_party_id,
                        MaterialBrand.deleted_at.is_(None),
                    )
                )
            )
        # 按主键顺序加锁，避免并发提交互相死锁
        return list(
            self.db.scalars(
                query.order_by(MaterialProduct.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )

    def _title(
        self, requested: str | None, import_batch: MaterialImportBatch | None, count: int
    ) -> str:
        title = (requested or "").strip()
        if title:
            return title[:255]
        if import_batch is not None:
            stem = PurePosixPath(import_batch.source_filename).stem or import_batch.batch_no
            return f"{stem}（{count} 款）"[:255]
        party_name = self._party_names({self.owner_party_id}).get(self.owner_party_id)
        return f"{party_name or '运营'} 提审批次（{count} 款）"[:255]

    def _snapshots(self, tenant_id: str, products: list[MaterialProduct]) -> list[dict]:
        from app.domains.material.service import MaterialService

        ids = [product.id for product in products]
        helper = MaterialService(self.db)
        prices = helper._get_current_product_prices(tenant_id, ids)
        specs = helper._get_product_specs(tenant_id, ids)
        brand_ids = {product.brand_id for product in products if product.brand_id}
        category_ids = {product.category_id for product in products if product.category_id}
        brands = (
            dict(
                self.db.execute(
                    select(MaterialBrand.id, MaterialBrand.name).where(
                        MaterialBrand.id.in_(brand_ids)
                    )
                ).all()
            )
            if brand_ids
            else {}
        )
        categories = (
            dict(
                self.db.execute(
                    select(MaterialCategory.id, MaterialCategory.name).where(
                        MaterialCategory.id.in_(category_ids)
                    )
                ).all()
            )
            if category_ids
            else {}
        )
        # 按创建时间升序转 dict，保留每个产品最新 SKU 的单位
        units = dict(
            self.db.execute(
                select(MaterialSku.product_id, MaterialSku.unit)
                .where(MaterialSku.product_id.in_(ids), MaterialSku.deleted_at.is_(None))
                .order_by(MaterialSku.product_id, MaterialSku.created_at)
            ).all()
        )
        return [
            {
                "name": product.name,
                "code": product.code,
                "model": product.model,
                "brand_name": brands.get(product.brand_id),
                "category_name": categories.get(product.category_id),
                "specs": specs.get(product.id),
                "unit": units.get(product.id),
                "price": prices.get(product.id),
                "valid_until": product.valid_until.isoformat() if product.valid_until else None,
                "is_delivery_standard": product.is_delivery_standard,
                "is_centralized": product.is_centralized,
                "remark": product.remark,
            }
            for product in products
        ]

    # ------------------------------------------------------------------
    # 提审批次列表
    # ------------------------------------------------------------------
    def list_approval_batches(
        self,
        tenant_id: str,
        subject,
        *,
        status: str | None,
        source_kind: str | None,
        keyword: str | None,
        page: int,
        page_size: int,
    ) -> ApprovalBatchListResponse:
        filters = [
            MaterialApprovalBatch.tenant_id == tenant_id,
            MaterialApprovalBatch.deleted_at.is_(None),
            MaterialApprovalBatch.workflow_instance_id.is_not(None),
        ]
        if self.owner_party_id:
            filters.append(MaterialApprovalBatch.source_party_id == self.owner_party_id)
        if source_kind:
            filters.append(MaterialApprovalBatch.source_kind == source_kind)
        if keyword and keyword.strip():
            pattern = f"%{keyword.strip()}%"
            filters.append(
                or_(
                    MaterialApprovalBatch.batch_no.ilike(pattern),
                    MaterialApprovalBatch.title.ilike(pattern),
                )
            )
        if status == "rejected":
            # 仅保留仍有产品停留在本批次驳回态的批次；全部重提或删除后自动退出
            filters.append(self._open_rejected_clause(tenant_id))
        elif status:
            filters.append(
                MaterialApprovalBatch.workflow_instance_id.in_(
                    select(WorkflowInstance.id).where(
                        WorkflowInstance.tenant_id == tenant_id,
                        WorkflowInstance.status == status,
                    )
                )
            )
        total = int(
            self.db.scalar(select(func.count(MaterialApprovalBatch.id)).where(*filters)) or 0
        )
        batches = list(
            self.db.scalars(
                select(MaterialApprovalBatch)
                .where(*filters)
                .order_by(MaterialApprovalBatch.created_at.desc(), MaterialApprovalBatch.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            ).all()
        )
        return ApprovalBatchListResponse(
            items=self._responses(batches, subject),
            total=total,
            page=page,
            page_size=page_size,
        )

    def _open_rejected_clause(self, tenant_id: str):
        return exists().where(
            MaterialProduct.latest_approval_batch_id == MaterialApprovalBatch.id,
            MaterialProduct.tenant_id == tenant_id,
            MaterialProduct.approval_status == "rejected",
            MaterialProduct.deleted_at.is_(None),
        )

    def _responses(
        self, batches: list[MaterialApprovalBatch], subject
    ) -> list[ApprovalBatchResponse]:
        if not batches:
            return []
        instance_ids = [
            batch.workflow_instance_id for batch in batches if batch.workflow_instance_id
        ]
        instances = {
            instance.id: instance
            for instance in self.db.scalars(
                select(WorkflowInstance).where(WorkflowInstance.id.in_(instance_ids))
            ).all()
        }
        counts: dict[str, ApprovalBatchItemCounts] = defaultdict(ApprovalBatchItemCounts)
        for instance_id, item_status, total in self.db.execute(
            select(
                WorkflowInstanceItem.instance_id,
                WorkflowInstanceItem.item_status,
                func.count(WorkflowInstanceItem.id),
            )
            .where(
                WorkflowInstanceItem.instance_id.in_(instance_ids),
                WorkflowInstanceItem.deleted_at.is_(None),
            )
            .group_by(WorkflowInstanceItem.instance_id, WorkflowInstanceItem.item_status)
        ).all():
            bucket = counts[instance_id]
            setattr(bucket, item_status, getattr(bucket, item_status) + int(total))
            bucket.total += int(total)
        latest_item_reasons: dict[str, str] = {}
        for instance_id, reason in self.db.execute(
            select(WorkflowInstanceItem.instance_id, WorkflowInstanceItem.reject_reason)
            .where(
                WorkflowInstanceItem.instance_id.in_(instance_ids),
                WorkflowInstanceItem.item_status == "rejected",
                WorkflowInstanceItem.deleted_at.is_(None),
            )
            .order_by(WorkflowInstanceItem.handled_at, WorkflowInstanceItem.id)
        ).all():
            if reason:
                latest_item_reasons[instance_id] = reason
        current_tasks = {
            task.instance_id: task
            for task in self.db.scalars(
                select(WorkflowTask).where(
                    WorkflowTask.instance_id.in_(instance_ids),
                    WorkflowTask.status == "pending",
                    WorkflowTask.deleted_at.is_(None),
                )
            ).all()
        }
        batch_ids = [batch.id for batch in batches]
        open_rejected = dict(
            self.db.execute(
                select(MaterialProduct.latest_approval_batch_id, func.count(MaterialProduct.id))
                .where(
                    MaterialProduct.latest_approval_batch_id.in_(batch_ids),
                    MaterialProduct.approval_status == "rejected",
                    MaterialProduct.deleted_at.is_(None),
                )
                .group_by(MaterialProduct.latest_approval_batch_id)
            ).all()
        )
        import_batch_ids = {batch.import_batch_id for batch in batches if batch.import_batch_id}
        import_nos = (
            dict(
                self.db.execute(
                    select(MaterialImportBatch.id, MaterialImportBatch.batch_no).where(
                        MaterialImportBatch.id.in_(import_batch_ids)
                    )
                ).all()
            )
            if import_batch_ids
            else {}
        )
        party_names = self._party_names({batch.source_party_id for batch in batches})
        applicant_names = self._user_names(
            {instance.applicant_id for instance in instances.values()}
        )
        is_admin = WORKFLOW_CONFIG_PERMISSION in subject.permissions
        responses = []
        for batch in batches:
            instance = instances.get(batch.workflow_instance_id)
            if instance is None:
                continue
            task = current_tasks.get(instance.id)
            responses.append(
                ApprovalBatchResponse(
                    id=batch.id,
                    batch_no=batch.batch_no,
                    title=batch.title,
                    source_kind=batch.source_kind,
                    import_batch_id=batch.import_batch_id,
                    import_batch_no=import_nos.get(batch.import_batch_id),
                    source_party_id=batch.source_party_id,
                    source_party_name=party_names.get(batch.source_party_id),
                    workflow_instance_id=instance.id,
                    status=instance.status,
                    current_node_name=task.node_name if task else None,
                    current_step_order=instance.current_step_order,
                    total_steps=instance.total_steps,
                    counts=counts[instance.id],
                    open_rejected_count=int(open_rejected.get(batch.id, 0)),
                    latest_reject_reason=instance.reject_reason
                    or latest_item_reasons.get(instance.id),
                    applicant_id=instance.applicant_id,
                    applicant_name=applicant_names.get(instance.applicant_id),
                    can_withdraw=instance.status == "pending"
                    and (instance.applicant_id == subject.identity_user_id or is_admin),
                    submitted_at=instance.submitted_at,
                    completed_at=instance.completed_at,
                )
            )
        return responses

    def _party_names(self, party_ids: set[str | None]) -> dict[str, str]:
        ids = {party_id for party_id in party_ids if party_id}
        if not ids:
            return {}
        return dict(
            self.db.execute(
                select(BrandParty.id, BrandParty.name).where(BrandParty.id.in_(ids))
            ).all()
        )

    def _user_names(self, user_ids: set[str | None]) -> dict[str, str]:
        ids = {user_id for user_id in user_ids if user_id}
        if not ids:
            return {}
        return {
            user.id: display_name(user)
            for user in self.db.scalars(select(IdentityUser).where(IdentityUser.id.in_(ids))).all()
        }
