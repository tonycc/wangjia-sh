"""租户可配置业务模块单源定义。

按企业管理端一级目录维度划分（业务管理拆分为渲染与运营）：
- render: 渲染（渲染任务、户型布局、设计资产、设计风格，以及运营配置）
- ops: 运营（线索管理、C 端用户管理，以及运营配置）
- support: 客服工单（工单列表）
- project: 项目管理（项目列表、算量单列表、同步记录、SU 算量同步）
- supplier: 供应商管理（产品供应商、设计供应商、供应商内部账号）
- material: 物料中心（类目管理、标签管理、品牌管理、产品管理）
"""

from __future__ import annotations

from typing import Literal

TenantModuleCode = Literal[
    "render",
    "ops",
    "support",
    "project",
    "supplier",
    "material",
]

TENANT_MODULE_CODES: tuple[TenantModuleCode, ...] = (
    "render",
    "ops",
    "support",
    "project",
    "supplier",
    "material",
)

TENANT_MODULE_CODE_SET: frozenset[str] = frozenset(TENANT_MODULE_CODES)

# 新建租户默认开通供应链相关三个业务目录，等价于旧版默认 ["supply"]。
DEFAULT_TENANT_MODULES: tuple[TenantModuleCode, ...] = (
    "project",
    "supplier",
    "material",
)

_RENDER_PERMISSION_CODES: frozenset[str] = frozenset(
    {
        "render:job:read",
        "design_asset:read",
        "design_asset:write",
        "design_asset:review",
        "design_asset:publish",
        "ops:plan_layout:write",
        "style:manage",
    }
)

_OPS_PERMISSION_CODES: frozenset[str] = frozenset(
    {
        "admin:user:read",
        "admin:leads:write",
    }
)

_RENDER_OR_OPS_PERMISSION_CODES: frozenset[str] = frozenset(
    {
        "admin:read",
        "admin:config:write",
    }
)


def required_modules_for_permission(code: str, category: str) -> tuple[str, ...]:
    """返回某条租户权限所需的模块代码（满足其一即允许）；返回空元组表示公共基础权限。"""
    if code in _RENDER_PERMISSION_CODES:
        return ("render",)
    if code in _OPS_PERMISSION_CODES:
        return ("ops",)
    if code in _RENDER_OR_OPS_PERMISSION_CODES:
        return ("render", "ops")
    if category == "support" or code.startswith("support:"):
        return ("support",)
    if category == "project" or code.startswith(("project:", "quantity:")):
        return ("project",)
    if category == "supplier" or code.startswith("brand_party:"):
        return ("supplier",)
    if category == "material" or code.startswith("material:"):
        return ("material",)
    return ()


def permission_allowed_for_modules(
    code: str,
    category: str,
    enabled_modules: set[str],
) -> bool:
    """判断租户已开通模块集合是否允许分配/展示该权限。"""
    required = required_modules_for_permission(code, category)
    if not required:
        return True
    return any(module_code in enabled_modules for module_code in required)
