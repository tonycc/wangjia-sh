"""工作流引擎测试夹具：SQLite 内存库 + 真实 IAM 种子 + 假业务处理器。"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.tenancy import DEFAULT_TENANT_ID
from app.domains.brand_party.models import BrandParty, BrandPartyAccount
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject
from app.domains.identity.models import (
    IdentityUser,
    Permission,
    Role,
    RolePermission,
    TenantMembership,
    TenantMembershipRole,
)
from app.domains.identity.role_grants import permission_codes_for_role
from app.domains.identity.seed import seed_identity
from app.domains.workflow import handlers as workflow_handlers
from app.domains.workflow.handlers import (
    MATERIAL_PRODUCT_LISTING,
    register_handler,
    unregister_handler,
)
from app.domains.workflow.models import WorkflowInstance, WorkflowInstanceItem
from app.domains.workflow.seed import seed_workflow_defaults
from app.domains.workflow.service import WorkflowItemInput

TENANT_ID = DEFAULT_TENANT_ID
REVIEW = "material:product:review"
CONFIG = "workflow:config:manage"


@dataclass
class FakeHandler:
    biz_type: str = MATERIAL_PRODUCT_LISTING
    blockers: dict[str, str] = field(default_factory=dict)
    calls: list[tuple[str, list[str]]] = field(default_factory=list)

    def final_approval_blockers(self, db, instance, items):
        return {
            i.target_id: self.blockers[i.target_id] for i in items if i.target_id in self.blockers
        }

    def on_items_rejected(self, db, instance, items):
        self.calls.append(("rejected", sorted(i.target_id for i in items)))

    def on_batch_approved(self, db, instance, items):
        self.calls.append(("approved", sorted(i.target_id for i in items)))

    def on_batch_withdrawn(self, db, instance, items):
        self.calls.append(("withdrawn", sorted(i.target_id for i in items)))


class Env:
    def __init__(self, db: Session, handler: FakeHandler) -> None:
        self.db = db
        self.handler = handler

    def role(self, code: str) -> Role:
        return self.db.scalar(select(Role).where(Role.code == code, Role.tenant_id.is_(None)))

    def custom_role(self, name: str, permissions: list[str]) -> Role:
        role = Role(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code=f"custom-{uuid4().hex[:8]}",
            scope="tenant",
            name=name,
            is_system=False,
        )
        self.db.add(role)
        self.db.flush()
        for code in permissions:
            permission = self.db.scalar(select(Permission).where(Permission.code == code))
            self.db.add(
                RolePermission(id=str(uuid4()), role_id=role.id, permission_id=permission.id)
            )
        self.db.flush()
        return role

    def user(self, name: str, *roles: Role, supplier: bool = False) -> CurrentSubject:
        user = IdentityUser(
            id=str(uuid4()),
            email=f"{uuid4().hex[:8]}@example.test",
            password_hash="x",
            display_name=name,
            status="active",
        )
        self.db.add(user)
        self.db.flush()
        membership = TenantMembership(
            id=str(uuid4()), identity_user_id=user.id, tenant_id=TENANT_ID, status="active"
        )
        self.db.add(membership)
        self.db.flush()
        for role in roles:
            self.db.add(
                TenantMembershipRole(id=str(uuid4()), membership_id=membership.id, role_id=role.id)
            )
        if supplier:
            party = BrandParty(id=str(uuid4()), tenant_id=TENANT_ID, name=f"{name}品牌")
            self.db.add(party)
            self.db.flush()
            self.db.add(
                BrandPartyAccount(
                    id=str(uuid4()),
                    tenant_id=TENANT_ID,
                    brand_party_id=party.id,
                    identity_user_id=user.id,
                )
            )
        self.db.flush()
        permissions = sorted(
            {code for role in roles for code in permission_codes_for_role(self.db, role, TENANT_ID)}
        )
        return CurrentSubject(
            identity_user_id=user.id,
            tenant_id=TENANT_ID,
            membership_id=membership.id,
            session_id="session",
            client_id="supply-web",
            client_type="web",
            subject_scope="tenant",
            roles=[role.code for role in roles],
            permissions=permissions,
            permission_version=1,
            session_expires_at=datetime.now(UTC) + timedelta(days=1),
        )

    def submit(self, applicant: CurrentSubject, targets: list[str], title: str = "批次"):
        from app.domains.workflow.service import WorkflowExecutionService

        return WorkflowExecutionService(self.db).start_instance(
            tenant_id=TENANT_ID,
            biz_type=MATERIAL_PRODUCT_LISTING,
            target_type="material_approval_batch",
            target_id=str(uuid4()),
            title=title,
            items=[
                WorkflowItemInput(
                    target_type="material_product", target_id=t, snapshot={"name": f"产品{t}"}
                )
                for t in targets
            ],
            applicant_id=applicant.identity_user_id,
        )

    def items(self, instance: WorkflowInstance) -> dict[str, str]:
        rows = self.db.scalars(
            select(WorkflowInstanceItem).where(WorkflowInstanceItem.instance_id == instance.id)
        ).all()
        return {row.target_id: row.item_status for row in rows}


@pytest.fixture
def session_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        seed_identity(db, environment="test")
        seed_workflow_defaults(db)
        db.commit()
    return factory


@pytest.fixture
def handler():
    fake = FakeHandler()
    # 保存并还原真实处理器，避免同一 worker 上后续用例丢失物料处理器
    previous = workflow_handlers._HANDLERS.get(fake.biz_type)
    register_handler(fake)
    yield fake
    unregister_handler(fake.biz_type)
    if previous is not None:
        register_handler(previous)


@pytest.fixture
def env(session_factory, handler):
    with session_factory() as db:
        yield Env(db, handler)
