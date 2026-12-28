#!/usr/bin/env python3
"""安全推进生产 expand migration，并验证语义类别目录。

现有生产库只有在 STYLE-COVER contract migration 已完成、旧列已经删除后，才允许
越过 ``260827_layout_solver_ver``。全新空库没有可被破坏的历史数据，可以直接重放
完整迁移链。迁移目标固定在本文件中，避免环境变量把生产库意外推进到未审核 head。

2026-10-13 起目标推进到 ``261012_drop_plan_documents``（户型编辑器 M3/RENDER-DOC 发布，生产仅内部
测试，确认可放弃旧布局数据）：途经 ``261008_retire_layout`` 会删除旧布局覆盖与编译/预览缓存；
存在私有或改墙派生快照时该迁移自行中止，应用不会切换。

2026-11-05 起目标推进到 ``261104_role_overrides``。从 ``261012`` 之后的迁移都是加列或建新表：
手机号登录、产品主图、运营户型布局、供应商、组织与项目运营、客服工单、租户角色权限覆盖。
已有运营管理员会改名为项目运营并归到总公司。

2026-11-11 起目标推进到 ``261114_design_supplier_role``。结构上只给供应商增加
``supplier_category``，已有行默认为产品供应商。其余修订改角色显示名、补菜单权限、
停用已无功能的报价权限，并把设计供应商登录账号改到独立角色。

2026-11-12 起目标推进到 ``261117_project_design_supplier``。供应商登录账号增加
``is_admin``，每家最早的账号为唯一管理员。内部账号权限不再写进供应商角色。
项目增加可选的 ``design_supplier_id``，只允许关联本租户的设计供应商。

2026-11-18 起目标推进到 ``261118_product_model``。产品表 ``materials_products``
增加可选的 ``model``（型号）列，已有产品默认为空。

2026-11-19 起目标推进到 ``261119_granular_tenant_modules``。将租户模块授权按一级目录
维度拆分（旧 ``supply`` 展开为 ``project``/``supplier``/``material``，并为现有租户补齐
``support``），无破坏性结构变更。

2026-12-07 起目标推进到 ``261205_workflow_scoped_flows``。涵盖产品有效期
（``261120_product_valid_until``）、算量策略与置信度（``261121_quantity_comp_strategy``）、
通用审批流与物料审核批次（``261202_workflow_approval_m0``，含存量产品回填为 ``approved``
与审核权限补授）以及供应商独立审批流与节点指定审批人（``261205_workflow_scoped_flows``），
均为非破坏性扩展迁移。

2026-12-23 起目标推进到 ``261223_plan_web_accounts``。``users.openid`` 改为可空，并增加
``login_phone_hash`` 与 ``plan_web_session_version``，供 C 端网站用手机号登录。旧版应用可在
新结构上运行；开放网站注册后会出现没有 ``openid`` 的用户，后端不能再回退到本次之前的版本。

2026-12-24 起目标推进到 ``261224_user_plans``，新建用户方案表 ``user_plans``，并给
``kujiale_floorplans`` 增加可空的 ``community_name``。开放网站注册后，
后端不能再回退到本次之前的版本：旧版本合并账号时不会转移方案，会连带删除。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal  # noqa: E402
from app.domains.design_assets.models import DesignAssetSemanticCategory  # noqa: E402
from app.domains.design_assets.semantic_categories import (  # noqa: E402
    GLOBAL_CATEGORY_SEED,
    GLOBAL_TENANT_ID,
)

TARGET_REVISION = "261228_quota_ledger_user_plan"
LEGACY_CONTRACT_COLUMN = "cover_reference_asset_id"
DESIGN_ASSET_ROOM_TYPE_COLUMN = "applicable_room_type_codes_json"
PLAN_RENDER_COLUMNS = {
    "render_jobs": ("plan_document_json", "plan_document_sha256"),
    "render_scenes": ("plan_room_id",),
}
# 261012 之后、当前应用启动所依赖的表和列。缺任意一项时不得切换应用。
CURRENT_APP_SCHEMA = {
    "users": ("login_phone_hash", "plan_web_session_version"),
    "user_plans": ("document", "version"),
    "kujiale_floorplans": ("community_name",),
    "identity_users": ("phone",),
    "materials_products": (
        "primary_image_key",
        "model",
        "valid_until",
        "approval_status",
        "import_batch_id",
        "latest_approval_batch_id",
        "latest_reject_reason",
    ),
    "ops_plan_layouts": (),
    "brand_parties": ("stock_status", "is_annual_standard", "supplier_category"),
    "brand_party_accounts": ("is_admin",),
    "identity_organizations": ("kind",),
    "tenant_memberships": ("headquarters", "organization_id"),
    "projects_projects": ("headquarters", "organization_id", "design_supplier_id"),
    "support_tickets": ("status",),
    "tenant_system_role_overrides": ("role_id",),
    "quantities_components": ("strategy", "confidence"),
    "workflow_definitions": ("scope_type", "scope_id"),
    "workflow_definition_nodes": ("approver_role_id",),
    "workflow_definition_node_approvers": ("node_id", "identity_user_id"),
    "workflow_instances": ("status",),
    "workflow_instance_items": ("item_status",),
    "workflow_tasks": ("status",),
    "workflow_task_assignees": ("task_id", "identity_user_id"),
    "workflow_actions": ("detail_json",),
    "materials_import_batches": ("batch_no",),
    "materials_approval_batches": ("batch_no", "workflow_instance_id"),
}


class ProductionExpandBlocked(RuntimeError):
    """生产 expand migration 尚未满足安全前置条件。"""


def contract_gate_state(connection: Connection) -> str:
    """确认现有库已完成 contract；仅真正的空库可以直接重放完整迁移链。"""

    inspector = inspect(connection)
    table_names = set(inspector.get_table_names())
    if "alembic_version" not in table_names:
        if table_names:
            raise ProductionExpandBlocked(
                "database contains tables but has no alembic_version; refusing to infer an empty "
                "database"
            )
        return "empty_database"

    if "style_templates" not in table_names:
        raise ProductionExpandBlocked(
            "versioned database is missing style_templates; refusing to advance an inconsistent "
            "schema"
        )

    columns = {column["name"] for column in inspector.get_columns("style_templates")}
    if LEGACY_CONTRACT_COLUMN in columns:
        raise ProductionExpandBlocked(
            "STYLE-COVER contract migration is required before production expand; run "
            "infra/production/scripts/run-contract-migration.sh for the active release, then "
            "retry deployment"
        )
    return "contract_complete"


def semantic_catalog_errors(db: Session) -> list[str]:
    """返回生产全局类别与当前运行时冻结目录之间的差异。"""

    expected = {
        code: {
            "label": label,
            "layout_category": layout_category,
            "aliases": sorted(aliases),
            "sort_order": sort_order,
        }
        for code, label, layout_category, aliases, sort_order in GLOBAL_CATEGORY_SEED
    }
    rows = list(
        db.scalars(
            select(DesignAssetSemanticCategory)
            .where(DesignAssetSemanticCategory.tenant_id == GLOBAL_TENANT_ID)
            .order_by(DesignAssetSemanticCategory.code)
        ).all()
    )
    actual = {row.code: row for row in rows}
    errors: list[str] = []

    missing = sorted(expected.keys() - actual.keys())
    unexpected = sorted(actual.keys() - expected.keys())
    if missing:
        errors.append(f"missing global categories: {','.join(missing)}")
    if unexpected:
        errors.append(f"unexpected global categories: {','.join(unexpected)}")

    for code in sorted(expected.keys() & actual.keys()):
        wanted = expected[code]
        row = actual[code]
        mismatches = []
        if row.label != wanted["label"]:
            mismatches.append("label")
        if row.layout_category != wanted["layout_category"]:
            mismatches.append("layout_category")
        if sorted(row.aliases_json or []) != wanted["aliases"]:
            mismatches.append("aliases")
        if row.sort_order != wanted["sort_order"]:
            mismatches.append("sort_order")
        if row.enabled is not True:
            mismatches.append("enabled")
        if row.deleted_at is not None:
            mismatches.append("deleted_at")
        if mismatches:
            errors.append(f"global category {code} mismatch: {','.join(mismatches)}")

    return errors


def schema_errors(connection: Connection) -> list[str]:
    """确认应用当前版本依赖的新增列已经落到生产数据库。"""

    inspector = inspect(connection)
    table_names = set(inspector.get_table_names())
    if "design_assets" not in table_names:
        return ["missing table design_assets"]

    columns = {column["name"] for column in inspector.get_columns("design_assets")}
    if DESIGN_ASSET_ROOM_TYPE_COLUMN not in columns:
        return [f"missing design_assets column {DESIGN_ASSET_ROOM_TYPE_COLUMN}"]
    errors = []
    # 方案出图（261011）：任务冻结提交文档，场景记录方案房间。
    for table, required in PLAN_RENDER_COLUMNS.items():
        if table not in table_names:
            errors.append(f"missing table {table}")
            continue
        present = {column["name"] for column in inspector.get_columns(table)}
        errors.extend(f"missing {table} column {name}" for name in required if name not in present)
    for table, required in CURRENT_APP_SCHEMA.items():
        if table not in table_names:
            errors.append(f"missing table {table}")
            continue
        present = {column["name"] for column in inspector.get_columns(table)}
        errors.extend(f"missing {table} column {name}" for name in required if name not in present)
    if "users" in table_names:
        openid = next(c for c in inspector.get_columns("users") if c["name"] == "openid")
        if not openid["nullable"]:
            errors.append("users.openid must be nullable")
    return errors


def _alembic_config() -> Config:
    api_root = Path(__file__).resolve().parents[1]
    config = Config(str(api_root / "alembic.ini"))
    config.set_main_option("script_location", str(api_root / "app/db/migrations"))
    config.set_main_option("prepend_sys_path", str(api_root))
    return config


def main() -> int:
    try:
        with SessionLocal() as db:
            gate_state = contract_gate_state(db.connection())
    except ProductionExpandBlocked as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    print(
        json.dumps(
            {"contract_gate": gate_state, "target_revision": TARGET_REVISION},
            ensure_ascii=False,
            sort_keys=True,
        ),
        flush=True,
    )
    command.upgrade(_alembic_config(), TARGET_REVISION)

    with SessionLocal() as db:
        schema_errors_found = schema_errors(db.connection())
        errors = semantic_catalog_errors(db)
    if schema_errors_found:
        print("ERROR: production schema verification failed", file=sys.stderr)
        for error in schema_errors_found:
            print(f"- {error}", file=sys.stderr)
        return 3
    if errors:
        print("ERROR: semantic category catalog verification failed", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 3

    print(
        json.dumps(
            {
                "global_category_count": len(GLOBAL_CATEGORY_SEED),
                "semantic_category_catalog": "verified",
                "target_revision": TARGET_REVISION,
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
