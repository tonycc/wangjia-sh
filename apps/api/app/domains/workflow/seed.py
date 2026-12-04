"""租户默认审批流种子：每个租户每种业务类型缺失定义时补建 1 级默认流程。

默认节点绑定系统角色（如 ``project-ops``），不做在职成员校验：新租户尚无成员，
由企业管理员后续在「审批流配置」中调整。已存在的定义（含管理员显式停用的）不会被覆盖。
"""

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.identity.models import Role, Tenant
from app.domains.workflow.handlers import BIZ_TYPES, BizTypeConfig
from app.domains.workflow.models import WorkflowDefinition, WorkflowDefinitionNode


def _system_role(db: Session, code: str) -> Role | None:
    return db.scalar(
        select(Role).where(
            Role.code == code,
            Role.tenant_id.is_(None),
            Role.scope == "tenant",
            Role.deleted_at.is_(None),
        )
    )


def ensure_default_definitions(db: Session, tenant_id: str) -> int:
    """为单个租户补建缺失的默认流程定义，返回新建数量。"""
    created = 0
    for config in BIZ_TYPES.values():
        if _ensure_definition(db, tenant_id, config):
            created += 1
    if created:
        db.flush()
    return created


def _ensure_definition(db: Session, tenant_id: str, config: BizTypeConfig) -> bool:
    existing = db.scalar(
        select(WorkflowDefinition.id).where(
            WorkflowDefinition.tenant_id == tenant_id,
            WorkflowDefinition.biz_type == config.biz_type,
            WorkflowDefinition.scope_id.is_(None),
            WorkflowDefinition.deleted_at.is_(None),
        )
    )
    if existing is not None:
        return False
    role = _system_role(db, config.default_role_code)
    if role is None:
        # 系统角色尚未种子化时不建定义，提交审核会 Fail-Closed
        return False
    definition = WorkflowDefinition(
        id=str(uuid4()),
        tenant_id=tenant_id,
        biz_type=config.biz_type,
        name=config.name,
        enabled=True,
    )
    db.add(definition)
    db.flush()
    db.add(
        WorkflowDefinitionNode(
            id=str(uuid4()),
            tenant_id=tenant_id,
            definition_id=definition.id,
            step_order=1,
            name=config.default_node_name,
            approver_role_id=role.id,
        )
    )
    return True


def seed_workflow_defaults(db: Session) -> int:
    """启动时为所有未删除租户补建默认流程。"""
    tenant_ids = db.scalars(select(Tenant.id).where(Tenant.deleted_at.is_(None))).all()
    return sum(ensure_default_definitions(db, tenant_id) for tenant_id in tenant_ids)
