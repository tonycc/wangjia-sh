"""整份文档的串行写入、乐观锁和墓碑；不调用布局求解或 3D 绑定。"""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.models import FloorPlanSnapshot, PlanDocumentRecord, StructureSnapshot, User, utcnow
from app.domains.plan_documents.schemas import PlanWriteResult, SavePlanDocument


def fail(status: int, code: str, **details):
    raise HTTPException(status, detail={"code": code, **details})


class PlanDocumentService:
    def __init__(self, db: Session, user_id: str):
        self.db = db
        self.user_id = user_id
        # C 端会话当前没有可切换租户；租户由服务端固定，不能从请求体指定。
        self.tenant_id = DEFAULT_TENANT_ID

    def _lock_owner(self):
        # PostgreSQL 锁定归属行，覆盖“尚无方案行”的创建与删除竞态。
        # SQLite 不支持 FOR UPDATE，以同一条写锁提供测试/本地等价串行化。
        if self.db.get_bind().dialect.name == "sqlite":
            self.db.execute(update(User).where(User.id == self.user_id).values(id=self.user_id))
        user = self.db.scalar(select(User).where(User.id == self.user_id).with_for_update())
        if user is None:
            fail(404, "not_found")

    def _owned(self, instance_id: str):
        row = self.db.get(PlanDocumentRecord, instance_id, populate_existing=True)
        if row and (row.user_id != self.user_id or row.tenant_id != self.tenant_id):
            fail(404, "not_found")
        return row

    def active(self, plan_id: str):
        return self.db.scalar(
            select(PlanDocumentRecord).where(
                PlanDocumentRecord.tenant_id == self.tenant_id,
                PlanDocumentRecord.user_id == self.user_id,
                PlanDocumentRecord.source_plan_id == plan_id,
                PlanDocumentRecord.deleted_at.is_(None),
            )
        )

    def get(self, plan_id: str):
        row = self.active(plan_id)
        if row is None:
            fail(404, "not_found")
        return {
            "id": row.id,
            "revision": row.revision,
            "document": row.document,
            "updated_at": row.updated_at,
        }

    def list(self, limit: int, offset: int):
        rows = self.db.execute(
            select(PlanDocumentRecord, FloorPlanSnapshot)
            .join(
                FloorPlanSnapshot,
                PlanDocumentRecord.floor_plan_snapshot_id == FloorPlanSnapshot.id,
            )
            .where(
                PlanDocumentRecord.tenant_id == self.tenant_id,
                PlanDocumentRecord.user_id == self.user_id,
                PlanDocumentRecord.deleted_at.is_(None),
            )
            .order_by(PlanDocumentRecord.updated_at.desc(), PlanDocumentRecord.id)
            .limit(limit)
            .offset(offset)
        )
        return [
            {
                "id": row.id,
                "plan_id": row.source_plan_id,
                "name": row.name,
                "community_name": snapshot.community_name,
                "area_square_meters": float(snapshot.area_square_meters),
                "revision": row.revision,
                "updated_at": row.updated_at,
            }
            for row, snapshot in rows
        ]

    def put(self, instance_id: UUID, request: SavePlanDocument):
        self._lock_owner()
        key = str(instance_id)
        row = self._owned(key)
        if row and row.deleted_at is not None:
            fail(410, "instance_deleted")
        if row and row.source_plan_id != request.plan_id:
            fail(422, "source_mismatch")
        document = request.document.model_dump(mode="json")
        if row and row.document["source"] != document["source"]:
            fail(422, "source_mismatch")
        if row:
            for upload in row.recent_uploads:
                if upload["id"] == str(request.upload_id):
                    return PlanWriteResult(
                        id=instance_id,
                        acknowledged_revision=upload["revision"],
                        current_revision=row.revision,
                    )
        if request.base_revision == 0:
            if row:
                fail(409, "revision_conflict", current_revision=row.revision)
            other = self.active(request.plan_id)
            if other:
                fail(
                    409,
                    "instance_conflict",
                    instance_id=other.id,
                    current_revision=other.revision,
                    source=other.document["source"],
                )
            if request.structure_snapshot_id is None:
                fail(422, "snapshot_required")
            snapshot = self.db.get(StructureSnapshot, str(request.structure_snapshot_id))
            if snapshot is None or (
                snapshot.created_by_user_id is not None
                and snapshot.created_by_user_id != self.user_id
            ):
                fail(404, "not_found")
            floorplan = self.db.get(FloorPlanSnapshot, snapshot.floor_plan_snapshot_id)
            if floorplan is None or floorplan.source_plan_id != request.plan_id:
                fail(422, "source_mismatch")
            row = PlanDocumentRecord(
                id=key,
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                source_plan_id=request.plan_id,
                floor_plan_snapshot_id=floorplan.id,
                structure_snapshot_id=snapshot.id,
                revision=0,
                recent_uploads=[],
            )
        elif row is None:
            fail(404, "not_found")
        elif row.revision != request.base_revision:
            fail(409, "revision_conflict", current_revision=row.revision)
        row.revision += 1
        row.document = document
        row.document_bytes = len(request.document.model_dump_json().encode("utf-8"))
        row.name = request.document.name
        row.schema_version = request.document.schemaVersion
        row.updated_at = utcnow()
        row.recent_uploads = (
            row.recent_uploads + [{"id": str(request.upload_id), "revision": row.revision}]
        )[-20:]
        try:
            with self.db.begin_nested():
                self.db.add(row)
                self.db.flush()
        except IntegrityError:
            # 同用户创建由归属锁串行化；跨用户撞实例 ID 不泄露存在性。
            self._owned(key)
            other = self.active(request.plan_id)
            if other:
                fail(
                    409,
                    "instance_conflict",
                    instance_id=other.id,
                    current_revision=other.revision,
                    source=other.document["source"],
                )
            raise
        return PlanWriteResult(
            id=instance_id, acknowledged_revision=row.revision, current_revision=row.revision
        )

    def delete(self, instance_id: UUID):
        self._lock_owner()
        key = str(instance_id)
        row = self._owned(key)
        if row and row.deleted_at is not None:
            return
        if row is None:
            row = PlanDocumentRecord(
                id=key, tenant_id=self.tenant_id, user_id=self.user_id, revision=0
            )
        row.deleted_at = utcnow()
        row.updated_at = row.deleted_at
        row.document = None
        row.recent_uploads = []
        row.document_bytes = 0
        row.name = row.schema_version = None
        row.floor_plan_snapshot_id = row.structure_snapshot_id = None
        try:
            with self.db.begin_nested():
                self.db.add(row)
                self.db.flush()
        except IntegrityError:
            self._owned(key)
            raise
