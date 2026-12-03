"""业务类型配置与 WorkflowTargetHandler 注册表。

工作流引擎只认识 ``biz_type``；业务域在启动时注册处理器，引擎在同一数据库事务内
回调处理器更新业务对象状态。处理器不得自行提交事务。
"""

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from app.domains.workflow.errors import WorkflowError
from app.domains.workflow.models import WorkflowInstance, WorkflowInstanceItem


@dataclass(frozen=True)
class BizTypeConfig:
    biz_type: str
    name: str
    # 审批该业务类型所需的权限码
    review_permission: str
    # 审核动作所需的租户模块（审批流配置为公共基础权限，不受模块限制）
    review_module: str
    # 租户默认流程：1 级节点绑定的系统角色与节点名
    default_role_code: str
    default_node_name: str


MATERIAL_PRODUCT_LISTING = "material_product_listing"

BIZ_TYPES: dict[str, BizTypeConfig] = {
    MATERIAL_PRODUCT_LISTING: BizTypeConfig(
        biz_type=MATERIAL_PRODUCT_LISTING,
        name="产品上架审批",
        review_permission="material:product:review",
        review_module="material",
        default_role_code="project-ops",
        default_node_name="运营审核",
    ),
}


def get_biz_type(biz_type: str) -> BizTypeConfig:
    config = BIZ_TYPES.get(biz_type)
    if config is None:
        raise WorkflowError(
            "WORKFLOW_BIZ_TYPE_UNKNOWN", f"未知的审批业务类型：{biz_type}", status_code=404
        )
    return config


class WorkflowTargetHandler(Protocol):
    biz_type: str

    def final_approval_blockers(
        self, db: Session, instance: WorkflowInstance, items: list[WorkflowInstanceItem]
    ) -> dict[str, str]:
        """终审通过前复检：返回需自动单条驳回的 ``target_id -> 原因``（如已过期）。"""
        ...

    def on_items_rejected(
        self, db: Session, instance: WorkflowInstance, items: list[WorkflowInstanceItem]
    ) -> None:
        """明细被驳回（部分驳回、整批驳回或终审自动驳回）。"""
        ...

    def on_batch_approved(
        self, db: Session, instance: WorkflowInstance, items: list[WorkflowInstanceItem]
    ) -> None:
        """终审通过或停用审批流自动免审时，剩余明细全部通过。"""
        ...

    def on_batch_withdrawn(
        self, db: Session, instance: WorkflowInstance, items: list[WorkflowInstanceItem]
    ) -> None:
        """发起人或管理员撤回时，仍在审的明细退回。"""
        ...


_HANDLERS: dict[str, WorkflowTargetHandler] = {}


def register_handler(handler: WorkflowTargetHandler) -> None:
    get_biz_type(handler.biz_type)
    _HANDLERS[handler.biz_type] = handler


def unregister_handler(biz_type: str) -> None:
    _HANDLERS.pop(biz_type, None)


# ---------------------------------------------------------------------------
# 可选钩子：处理器按需实现，引擎缺省时跳过
#
# - ``target_filter(db, tenant_id, filters) -> Select | None``：按业务筛选条件
#   （如来源、供应商）返回可匹配实例 ``target_id`` 的子查询；
# - ``enrich_items(db, instance, items) -> dict[target_id, dict]``：为明细快照补充
#   实时字段（如带签名、会过期的图片地址），不改写不可变快照；
# - ``can_view(db, instance, subject) -> bool``：发起人、审核人与配置管理员以外，
#   业务侧额外允许查看审批单详情的主体（如同一供应商的其他账号）。
# ---------------------------------------------------------------------------
def optional_hook(biz_type: str, name: str):
    handler = _HANDLERS.get(biz_type)
    hook = getattr(handler, name, None) if handler is not None else None
    return hook if callable(hook) else None


def get_handler(biz_type: str) -> WorkflowTargetHandler:
    handler = _HANDLERS.get(biz_type)
    if handler is None:
        raise WorkflowError(
            "WORKFLOW_HANDLER_MISSING",
            f"审批业务类型 {biz_type} 未注册业务处理器",
            status_code=500,
        )
    return handler
