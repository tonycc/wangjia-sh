"""工作流 HTTP 路由：流程定义配置、审核工作台、批次详情、审批动作与在途转交。"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_permission,
    require_subject,
)
from app.domains.workflow.errors import WorkflowError
from app.domains.workflow.handlers import MATERIAL_PRODUCT_LISTING
from app.domains.workflow.schemas import (
    ApproveTaskRequest,
    BatchTaskActionRequest,
    BatchTaskActionResponse,
    CreateWorkflowDefinitionRequest,
    ItemStatus,
    ReassignTaskRequest,
    RejectTaskRequest,
    ScopeType,
    TaskTab,
    UpdateWorkflowDefinitionRequest,
    WithdrawInstanceRequest,
    WorkflowDefinitionListResponse,
    WorkflowDefinitionResponse,
    WorkflowInFlightListResponse,
    WorkflowInstanceDetail,
    WorkflowScopeOptionListResponse,
    WorkflowTaskListResponse,
)
from app.domains.workflow.service import (
    WORKFLOW_CONFIG_PERMISSION,
    WorkflowDefinitionService,
    WorkflowExecutionService,
    WorkflowQueryService,
)

router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])

DbSession = Annotated[Session, Depends(get_db_session)]
ConfigManager = Annotated[CurrentSubject, Depends(require_permission(WORKFLOW_CONFIG_PERMISSION))]


def _tenant_subject(subject: Annotated[CurrentSubject, Depends(require_subject)]) -> CurrentSubject:
    if subject.subject_scope != "tenant" or not subject.tenant_id or not subject.membership_id:
        raise HTTPException(
            status_code=403,
            detail={"code": "WRONG_SCOPE", "message": "Tenant context required"},
        )
    return subject


TenantSubject = Annotated[CurrentSubject, Depends(_tenant_subject)]


def _run[T](fn: Callable[[], T]) -> T:
    try:
        return fn()
    except WorkflowError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={**error.detail, "code": error.code, "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# 流程定义（企业管理员）
# ---------------------------------------------------------------------------
# 固定路径须声明在 /definitions/{definition_id} 之前
@router.get("/definitions", response_model=WorkflowDefinitionListResponse)
def list_definitions(
    subject: ConfigManager, db: DbSession, biz_type: str = MATERIAL_PRODUCT_LISTING
) -> WorkflowDefinitionListResponse:
    service = WorkflowDefinitionService(db)
    return _run(lambda: service.list_definitions(subject.tenant_id or "", biz_type))


@router.get("/definitions/scope-options", response_model=WorkflowScopeOptionListResponse)
def list_scope_options(
    subject: ConfigManager,
    db: DbSession,
    biz_type: str = MATERIAL_PRODUCT_LISTING,
    scope_type: ScopeType = "brand_party",
) -> WorkflowScopeOptionListResponse:
    service = WorkflowDefinitionService(db)
    return _run(lambda: service.scope_options(subject.tenant_id or "", biz_type, scope_type))


@router.post("/definitions", response_model=WorkflowDefinitionResponse, status_code=201)
def create_definition(
    payload: CreateWorkflowDefinitionRequest, subject: ConfigManager, db: DbSession
) -> WorkflowDefinitionResponse:
    service = WorkflowDefinitionService(db)
    return _run(lambda: service.create_definition(subject.tenant_id or "", payload, subject))


@router.get("/definitions/{definition_id}", response_model=WorkflowDefinitionResponse)
def get_definition(
    definition_id: str, subject: ConfigManager, db: DbSession
) -> WorkflowDefinitionResponse:
    service = WorkflowDefinitionService(db)
    return _run(lambda: service.get_definition(subject.tenant_id or "", definition_id))


@router.put("/definitions/{definition_id}", response_model=WorkflowDefinitionResponse)
def update_definition(
    definition_id: str,
    payload: UpdateWorkflowDefinitionRequest,
    subject: ConfigManager,
    db: DbSession,
) -> WorkflowDefinitionResponse:
    service = WorkflowDefinitionService(db)
    return _run(
        lambda: service.update_definition(subject.tenant_id or "", definition_id, payload, subject)
    )


@router.delete("/definitions/{definition_id}", response_model=WorkflowDefinitionListResponse)
def delete_definition(
    definition_id: str, subject: ConfigManager, db: DbSession
) -> WorkflowDefinitionListResponse:
    service = WorkflowDefinitionService(db)
    return _run(lambda: service.delete_definition(subject.tenant_id or "", definition_id, subject))


# ---------------------------------------------------------------------------
# 在途监控与转交（企业管理员）
# ---------------------------------------------------------------------------
@router.get("/instances/in-flight", response_model=WorkflowInFlightListResponse)
def list_in_flight(
    subject: ConfigManager,
    db: DbSession,
    biz_type: str = MATERIAL_PRODUCT_LISTING,
    keyword: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> WorkflowInFlightListResponse:
    service = WorkflowQueryService(db)
    return _run(
        lambda: service.list_in_flight(
            subject.tenant_id or "",
            subject,
            biz_type=biz_type,
            keyword=keyword,
            page=page,
            page_size=page_size,
        )
    )


@router.post("/tasks/{task_id}/reassign", response_model=WorkflowInstanceDetail)
def reassign_task(
    task_id: str,
    payload: ReassignTaskRequest,
    subject: ConfigManager,
    db: DbSession,
) -> WorkflowInstanceDetail:
    tenant_id = subject.tenant_id or ""

    def action() -> WorkflowInstanceDetail:
        instance = WorkflowExecutionService(db).reassign_task(
            tenant_id,
            task_id,
            subject,
            assignee_role_id=payload.assignee_role_id,
            assignee_user_ids=payload.assignee_user_ids,
            comment=payload.comment,
        )
        return WorkflowQueryService(db).get_instance(tenant_id, instance.id, subject)

    return _run(action)


# ---------------------------------------------------------------------------
# 审核工作台与详情
# ---------------------------------------------------------------------------
@router.get("/tasks", response_model=WorkflowTaskListResponse)
def list_tasks(
    subject: TenantSubject,
    db: DbSession,
    biz_type: str = MATERIAL_PRODUCT_LISTING,
    tab: TaskTab = "pending",
    keyword: str | None = None,
    source_kind: str | None = None,
    source_party_id: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> WorkflowTaskListResponse:
    service = WorkflowQueryService(db)
    return _run(
        lambda: service.list_tasks(
            subject.tenant_id or "",
            subject,
            biz_type=biz_type,
            tab=tab,
            keyword=keyword,
            page=page,
            page_size=page_size,
            filters={"source_kind": source_kind, "source_party_id": source_party_id},
        )
    )


@router.get("/instances/{instance_id}", response_model=WorkflowInstanceDetail)
def get_instance(
    instance_id: str,
    subject: TenantSubject,
    db: DbSession,
    item_status: ItemStatus | None = None,
    keyword: str | None = None,
) -> WorkflowInstanceDetail:
    service = WorkflowQueryService(db)
    return _run(
        lambda: service.get_instance(
            subject.tenant_id or "",
            instance_id,
            subject,
            item_status=item_status,
            keyword=keyword,
        )
    )


# ---------------------------------------------------------------------------
# 审批动作
# ---------------------------------------------------------------------------
@router.post("/tasks/batch-action", response_model=BatchTaskActionResponse)
def batch_task_action(
    payload: BatchTaskActionRequest,
    subject: TenantSubject,
    db: DbSession,
) -> BatchTaskActionResponse:
    service = WorkflowExecutionService(db)
    return _run(
        lambda: service.batch_action(
            subject.tenant_id or "",
            subject,
            task_ids=payload.task_ids,
            action=payload.action,
            comment=payload.comment,
        )
    )


@router.post("/tasks/{task_id}/approve", response_model=WorkflowInstanceDetail)
def approve_task(
    task_id: str,
    payload: ApproveTaskRequest,
    subject: TenantSubject,
    db: DbSession,
) -> WorkflowInstanceDetail:
    tenant_id = subject.tenant_id or ""

    def action() -> WorkflowInstanceDetail:
        instance = WorkflowExecutionService(db).approve_task(
            tenant_id,
            task_id,
            subject,
            comment=payload.comment,
            rejected_items=[(item.target_id, item.reason) for item in payload.rejected_items],
        )
        return WorkflowQueryService(db).get_instance(tenant_id, instance.id, subject)

    return _run(action)


@router.post("/tasks/{task_id}/reject", response_model=WorkflowInstanceDetail)
def reject_task(
    task_id: str,
    payload: RejectTaskRequest,
    subject: TenantSubject,
    db: DbSession,
) -> WorkflowInstanceDetail:
    tenant_id = subject.tenant_id or ""

    def action() -> WorkflowInstanceDetail:
        instance = WorkflowExecutionService(db).reject_task(
            tenant_id, task_id, subject, comment=payload.comment
        )
        return WorkflowQueryService(db).get_instance(tenant_id, instance.id, subject)

    return _run(action)


@router.post("/instances/{instance_id}/withdraw", response_model=WorkflowInstanceDetail)
def withdraw_instance(
    instance_id: str,
    payload: WithdrawInstanceRequest,
    subject: TenantSubject,
    db: DbSession,
) -> WorkflowInstanceDetail:
    tenant_id = subject.tenant_id or ""

    def action() -> WorkflowInstanceDetail:
        instance = WorkflowExecutionService(db).withdraw_instance(
            tenant_id, instance_id, subject, comment=payload.comment
        )
        return WorkflowQueryService(db).get_instance(tenant_id, instance.id, subject)

    return _run(action)
