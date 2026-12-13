"""本企业左侧导航的显示名称与一级菜单顺序。

目录键与管理端 SupplyLayout 保持一致。只保存和默认配置不同的覆盖。
"""

from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AdminConfig

NAVIGATION_CONFIG_KEY = "navigation"
NAVIGATION_LABEL_MAX_LENGTH = 16


@dataclass(frozen=True)
class NavigationDefinition:
    key: str
    kind: Literal["group", "item"]
    default_label: str
    parent_key: str | None = None


NAVIGATION: tuple[NavigationDefinition, ...] = (
    NavigationDefinition("group:overview", "group", "概览"),
    NavigationDefinition("item:/supply/admin", "item", "概览", "group:overview"),
    NavigationDefinition("group:business", "group", "业务管理"),
    NavigationDefinition("item:/supply/admin/render-jobs", "item", "渲染任务", "group:business"),
    NavigationDefinition("item:/supply/admin/plan-layouts", "item", "户型布局", "group:business"),
    NavigationDefinition("item:/admin/design-assets", "item", "3D 家具库", "group:business"),
    NavigationDefinition("item:/admin/plan-furniture", "item", "2D 家具库", "group:business"),
    NavigationDefinition(
        "item:/supply/admin/style-templates", "item", "设计风格", "group:business",
    ),
    NavigationDefinition("item:/supply/admin/leads", "item", "线索管理", "group:business"),
    NavigationDefinition("item:/supply/admin/users", "item", "用户管理", "group:business"),
    NavigationDefinition("group:project", "group", "项目管理"),
    NavigationDefinition("item:/supply/projects", "item", "项目列表", "group:project"),
    NavigationDefinition("item:/supply/quantities", "item", "算量单列表", "group:project"),
    NavigationDefinition(
        "item:/supply/quantities/sync-records", "item", "同步记录", "group:project",
    ),
    NavigationDefinition("group:supplier", "group", "供应商管理"),
    NavigationDefinition(
        "item:/supply/brand-parties/product", "item", "产品供应商", "group:supplier",
    ),
    NavigationDefinition(
        "item:/supply/brand-parties/design", "item", "设计供应商", "group:supplier",
    ),
    NavigationDefinition("item:/supply/supplier-accounts", "item", "内部账号", "group:supplier"),
    NavigationDefinition("group:material", "group", "物料中心"),
    NavigationDefinition("item:/supply/materials/categories", "item", "类目管理", "group:material"),
    NavigationDefinition("item:/supply/materials/tags", "item", "标签管理", "group:material"),
    NavigationDefinition("item:/supply/materials/brands", "item", "品牌管理", "group:material"),
    NavigationDefinition("item:/supply/materials/products", "item", "产品管理", "group:material"),
    NavigationDefinition("group:review", "group", "审核中心"),
    NavigationDefinition("item:/supply/materials/reviews", "item", "产品审核", "group:review"),
    NavigationDefinition("group:support", "group", "客服工单"),
    NavigationDefinition("item:/supply/admin/support", "item", "工单列表", "group:support"),
    NavigationDefinition("group:system", "group", "系统设置"),
    NavigationDefinition("item:/supply/admin/config", "item", "运营配置", "group:system"),
    NavigationDefinition("item:/supply/settings/profile", "item", "基础信息", "group:system"),
    NavigationDefinition("item:/supply/settings/navigation", "item", "菜单管理", "group:system"),
    NavigationDefinition("item:/supply/settings/organization", "item", "组织架构", "group:system"),
    NavigationDefinition("item:/supply/permissions", "item", "权限目录", "group:system"),
    NavigationDefinition("item:/supply/roles", "item", "角色管理", "group:system"),
    NavigationDefinition(
        "item:/supply/settings/workflows", "item", "审批配置", "group:system",
    ),
    NavigationDefinition("item:/supply/users", "item", "用户管理", "group:system"),
    NavigationDefinition("item:/supply/users/sessions", "item", "用户会话", "group:system"),
)

_DEFAULTS = {item.key: item.default_label for item in NAVIGATION}
_DEFAULT_GROUP_ORDER: tuple[str, ...] = tuple(
    item.key for item in NAVIGATION if item.kind == "group"
)
_GROUP_KEYS = set(_DEFAULT_GROUP_ORDER)
_GROUP_MAP = {item.key: item for item in NAVIGATION if item.kind == "group"}
_ITEMS_BY_GROUP: dict[str, list[NavigationDefinition]] = {
    key: [] for key in _DEFAULT_GROUP_ORDER
}
for _item in NAVIGATION:
    if _item.kind == "item" and _item.parent_key in _ITEMS_BY_GROUP:
        _ITEMS_BY_GROUP[_item.parent_key].append(_item)


class NavigationEntry(BaseModel):
    key: str
    kind: Literal["group", "item"]
    parent_key: str | None = None
    default_label: str
    label: str


class NavigationResponse(BaseModel):
    entries: list[NavigationEntry]
    group_order: list[str] = Field(default_factory=list)


class UpdateNavigationRequest(BaseModel):
    labels: dict[str, str] = Field(default_factory=dict)
    group_order: list[str] | None = None


def normalize_navigation_labels(labels: dict[str, str]) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for key, raw in labels.items():
        if key not in _DEFAULTS:
            raise ValueError("UNKNOWN_NAVIGATION_KEY")
        if not isinstance(raw, str):
            raise ValueError("INVALID_NAVIGATION_LABEL")
        label = raw.strip()
        if not label or label == _DEFAULTS[key]:
            continue
        if len(label) > NAVIGATION_LABEL_MAX_LENGTH or any(ord(char) < 32 for char in label):
            raise ValueError("INVALID_NAVIGATION_LABEL")
        cleaned[key] = label
    return cleaned


def normalize_navigation_group_order(group_order: list[str] | None) -> list[str]:
    if not group_order:
        return []
    seen: set[str] = set()
    ordered: list[str] = []
    for key in group_order:
        if not isinstance(key, str) or key not in _GROUP_KEYS:
            raise ValueError("UNKNOWN_NAVIGATION_GROUP")
        if key in seen:
            raise ValueError("INVALID_NAVIGATION_GROUP_ORDER")
        seen.add(key)
        ordered.append(key)
    for key in _DEFAULT_GROUP_ORDER:
        if key not in seen:
            ordered.append(key)
    if ordered == list(_DEFAULT_GROUP_ORDER):
        return []
    return ordered


def resolve_navigation_group_order(group_order: list[str] | None) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    if group_order:
        for key in group_order:
            if isinstance(key, str) and key in _GROUP_KEYS and key not in seen:
                seen.add(key)
                ordered.append(key)
    for key in _DEFAULT_GROUP_ORDER:
        if key not in seen:
            ordered.append(key)
    return ordered


def _extract_group_order(value_json: object) -> list[str]:
    raw_order = value_json.get("group_order") if isinstance(value_json, dict) else None
    if not isinstance(raw_order, list):
        return []
    resolved = resolve_navigation_group_order(
        [item for item in raw_order if isinstance(item, str)]
    )
    if resolved == list(_DEFAULT_GROUP_ORDER):
        return []
    return resolved


def _stored_navigation(db: Session, tenant_id: str) -> tuple[dict[str, str], list[str]]:
    row = db.scalar(
        select(AdminConfig).where(
            AdminConfig.tenant_id == tenant_id,
            AdminConfig.key == NAVIGATION_CONFIG_KEY,
        )
    )
    value_json = row.value_json if row and isinstance(row.value_json, dict) else None
    raw_labels = value_json.get("labels") if value_json else None
    labels: dict[str, str] = {}
    if isinstance(raw_labels, dict):
        labels = {
            str(key): str(value)
            for key, value in raw_labels.items()
            if isinstance(key, str) and isinstance(value, str)
        }
    return labels, _extract_group_order(value_json)


def _entry_for(item: NavigationDefinition, labels: dict[str, str]) -> NavigationEntry:
    override = labels.get(item.key, "").strip()
    label = item.default_label
    if (
        override
        and override != item.default_label
        and len(override) <= NAVIGATION_LABEL_MAX_LENGTH
    ):
        label = override
    return NavigationEntry(
        key=item.key,
        kind=item.kind,
        parent_key=item.parent_key,
        default_label=item.default_label,
        label=label,
    )


def navigation_response(
    labels: dict[str, str],
    group_order: list[str] | None = None,
) -> NavigationResponse:
    resolved_order = resolve_navigation_group_order(group_order)
    entries: list[NavigationEntry] = []
    for group_key in resolved_order:
        entries.append(_entry_for(_GROUP_MAP[group_key], labels))
        for item in _ITEMS_BY_GROUP[group_key]:
            entries.append(_entry_for(item, labels))
    return NavigationResponse(entries=entries, group_order=resolved_order)


def load_navigation(db: Session, tenant_id: str) -> NavigationResponse:
    labels, group_order = _stored_navigation(db, tenant_id)
    return navigation_response(labels, group_order)


def save_navigation(
    db: Session,
    tenant_id: str,
    labels: dict[str, str],
    actor_id: str,
    group_order: list[str] | None = None,
) -> NavigationResponse:
    cleaned_labels = normalize_navigation_labels(labels)
    row = db.scalar(
        select(AdminConfig).where(
            AdminConfig.tenant_id == tenant_id,
            AdminConfig.key == NAVIGATION_CONFIG_KEY,
        )
    )
    if group_order is None:
        cleaned_group_order = _extract_group_order(row.value_json if row else None)
    else:
        cleaned_group_order = normalize_navigation_group_order(group_order)
    payload: dict[str, object] = {"labels": cleaned_labels}
    if cleaned_group_order:
        payload["group_order"] = cleaned_group_order
    if row is None:
        db.add(
            AdminConfig(
                id=str(uuid4()),
                tenant_id=tenant_id,
                key=NAVIGATION_CONFIG_KEY,
                value_json=payload,
                updated_by_identity_user_id=actor_id,
            )
        )
    else:
        row.value_json = payload
        row.updated_by_identity_user_id = actor_id
    db.flush()
    return navigation_response(cleaned_labels, cleaned_group_order)
