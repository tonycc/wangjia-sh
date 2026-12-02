"""工作流审核 M0 数据层：产品审核状态约束、批次表与通用审批表约束。"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

import app.db.models  # noqa: F401  注册全部模型，保证外键目标表存在
from app.db.base import Base
from app.domains.material.models import (
    MaterialApprovalBatch,
    MaterialImportBatch,
    MaterialProduct,
)
from app.domains.workflow.models import (
    WorkflowDefinition,
    WorkflowDefinitionNode,
    WorkflowInstance,
    WorkflowInstanceItem,
    WorkflowTask,
)

TENANT_ID = "tenant-1"


def _set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = OFF")
    cursor.close()


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    event.listen(engine, "connect", _set_sqlite_pragma)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        yield session


def _product(**overrides) -> MaterialProduct:
    values = {
        "id": str(uuid4()),
        "tenant_id": TENANT_ID,
        "code": f"P-{uuid4().hex[:8]}",
        "name": "测试产品",
    }
    values.update(overrides)
    return MaterialProduct(**values)


def _instance(**overrides) -> WorkflowInstance:
    values = {
        "id": str(uuid4()),
        "tenant_id": TENANT_ID,
        "definition_id": "def-1",
        "definition_version": 1,
        "biz_type": "material_product_listing",
        "target_type": "material_approval_batch",
        "target_id": str(uuid4()),
        "title": "测试批次",
        "current_step_order": 1,
        "total_steps": 1,
        "applicant_id": "user-1",
        "submitted_at": datetime.now(UTC),
        "payload_snapshot_json": {"nodes": []},
    }
    values.update(overrides)
    return WorkflowInstance(**values)


def _item(instance_id: str, target_id: str, **overrides) -> WorkflowInstanceItem:
    values = {
        "id": str(uuid4()),
        "tenant_id": TENANT_ID,
        "instance_id": instance_id,
        "target_type": "material_product",
        "target_id": target_id,
        "snapshot_json": {},
    }
    values.update(overrides)
    return WorkflowInstanceItem(**values)


class TestProductApprovalStatus:
    def test_new_product_defaults_to_draft(self, db_session: Session):
        product = _product(status="discontinued")
        db_session.add(product)
        db_session.commit()
        assert product.approval_status == "draft"

    def test_active_product_must_be_approved(self, db_session: Session):
        db_session.add(_product(status="active"))
        with pytest.raises(IntegrityError, match="ck_products_active_must_approved"):
            db_session.commit()

    def test_approved_product_can_be_active(self, db_session: Session):
        product = _product(status="active", approval_status="approved")
        db_session.add(product)
        db_session.commit()
        assert product.status == "active"

    def test_unknown_approval_status_is_rejected(self, db_session: Session):
        db_session.add(_product(status="discontinued", approval_status="published"))
        with pytest.raises(IntegrityError, match="ck_products_approval_status"):
            db_session.commit()

    def test_product_links_import_and_approval_batches(self, db_session: Session):
        import_batch = MaterialImportBatch(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            batch_no="IMP-20261202-001",
            source_filename="新品.xlsx",
            imported_count=1,
        )
        approval_batch = MaterialApprovalBatch(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            batch_no="APR-20261202-001",
            title="新品提审",
            source_kind="import",
            import_batch_id=import_batch.id,
        )
        product = _product(
            status="discontinued",
            import_batch_id=import_batch.id,
            latest_approval_batch_id=approval_batch.id,
        )
        db_session.add_all([import_batch, approval_batch, product])
        db_session.commit()
        assert product.import_batch_id == import_batch.id
        assert product.latest_approval_batch_id == approval_batch.id


class TestMaterialBatches:
    def test_import_batch_requires_at_least_one_product(self, db_session: Session):
        db_session.add(
            MaterialImportBatch(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                batch_no="IMP-EMPTY",
                source_filename="空.xlsx",
                imported_count=0,
            )
        )
        with pytest.raises(IntegrityError, match="ck_material_import_batches_count"):
            db_session.commit()

    def test_approval_batch_source_kind_is_constrained(self, db_session: Session):
        db_session.add(
            MaterialApprovalBatch(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                batch_no="APR-BAD",
                title="非法来源",
                source_kind="api",
            )
        )
        with pytest.raises(IntegrityError, match="ck_material_approval_batches_source_kind"):
            db_session.commit()

    def test_batch_no_is_unique_per_tenant_while_active(self, db_session: Session):
        first = MaterialApprovalBatch(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            batch_no="APR-DUP",
            title="批次一",
            source_kind="manual",
        )
        db_session.add(first)
        db_session.commit()
        db_session.add(
            MaterialApprovalBatch(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                batch_no="APR-DUP",
                title="批次二",
                source_kind="manual",
            )
        )
        with pytest.raises(IntegrityError):
            db_session.commit()
        db_session.rollback()

        first.deleted_at = datetime.now(UTC)
        db_session.commit()
        db_session.add(
            MaterialApprovalBatch(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                batch_no="APR-DUP",
                title="批次三",
                source_kind="manual",
            )
        )
        db_session.commit()


class TestWorkflowTables:
    def test_workflow_tables_have_no_material_foreign_keys(self, db_session: Session):
        inspector = inspect(db_session.connection())
        for table in (
            "workflow_definitions",
            "workflow_definition_nodes",
            "workflow_instances",
            "workflow_instance_items",
            "workflow_tasks",
            "workflow_actions",
        ):
            referred = {fk["referred_table"] for fk in inspector.get_foreign_keys(table)}
            assert not any(name.startswith("materials_") for name in referred), table

    def test_definition_is_unique_per_tenant_and_biz_type(self, db_session: Session):
        for _ in range(2):
            db_session.add(
                WorkflowDefinition(
                    id=str(uuid4()),
                    tenant_id=TENANT_ID,
                    biz_type="material_product_listing",
                    name="产品上架审批",
                )
            )
        with pytest.raises(IntegrityError):
            db_session.commit()

    def test_definition_defaults_enabled_with_version_one(self, db_session: Session):
        definition = WorkflowDefinition(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            biz_type="material_product_listing",
            name="产品上架审批",
        )
        db_session.add(definition)
        db_session.commit()
        assert definition.enabled is True
        assert definition.version == 1

    def test_node_step_order_starts_from_one(self, db_session: Session):
        db_session.add(
            WorkflowDefinitionNode(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                definition_id="def-1",
                step_order=0,
                name="运营审核",
                approver_role_id="role-1",
            )
        )
        with pytest.raises(IntegrityError, match="ck_workflow_def_nodes_step_order"):
            db_session.commit()

    def test_instance_accepts_partially_approved_and_rejects_cancelled(
        self, db_session: Session
    ):
        db_session.add(_instance(status="partially_approved"))
        db_session.commit()
        db_session.add(_instance(status="cancelled"))
        with pytest.raises(IntegrityError, match="ck_workflow_instances_status"):
            db_session.commit()

    def test_same_target_cannot_be_pending_in_two_instances(self, db_session: Session):
        first, second = _instance(), _instance()
        db_session.add_all([first, second])
        db_session.add(_item(first.id, "product-1"))
        db_session.commit()

        db_session.add(_item(second.id, "product-1"))
        with pytest.raises(IntegrityError):
            db_session.commit()

    def test_target_can_reenter_review_after_previous_item_is_closed(
        self, db_session: Session
    ):
        first, second = _instance(), _instance()
        db_session.add_all([first, second])
        rejected = _item(first.id, "product-1")
        db_session.add(rejected)
        db_session.commit()

        rejected.item_status = "rejected"
        db_session.commit()
        db_session.add(_item(second.id, "product-1"))
        db_session.commit()

    def test_task_status_allows_cancelled(self, db_session: Session):
        instance = _instance()
        db_session.add(instance)
        task = WorkflowTask(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            instance_id=instance.id,
            step_order=1,
            node_name="运营审核",
            assignee_role_id="role-1",
            status="cancelled",
        )
        db_session.add(task)
        db_session.commit()
        assert task.status == "cancelled"
