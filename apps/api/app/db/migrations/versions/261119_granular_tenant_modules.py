"""按一级目录维度拆分租户模块授权（业务管理拆为渲染与运营）。

将 tenant_module_access 中的旧模块 `supply` 平滑展开为 `project`、`supplier`、`material`，
并为现有活跃租户补齐默认开通的 `support`（此前客服工单无模块限制），确保升级后不丢权限。

Revision ID: 261119_granular_tenant_modules
Revises: 261118_product_model
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "261119_granular_tenant_modules"
down_revision: str | None = "261118_product_model"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SPLIT_FROM_SUPPLY = ("project", "supplier", "material")


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)

    # 1. 将旧的 supply 模块展开为 project / supplier / material
    supply_rows = bind.execute(
        sa.text(
            "SELECT tenant_id, enabled, enabled_at, disabled_at "
            "FROM tenant_module_access WHERE module_code = 'supply'"
        )
    ).mappings().all()

    for row in supply_rows:
        tenant_id = row["tenant_id"]
        for module_code in _SPLIT_FROM_SUPPLY:
            exists = bind.execute(
                sa.text(
                    "SELECT 1 FROM tenant_module_access "
                    "WHERE tenant_id = :tenant_id AND module_code = :module_code"
                ),
                {"tenant_id": tenant_id, "module_code": module_code},
            ).scalar()
            if exists is not None:
                continue
            bind.execute(
                sa.text(
                    "INSERT INTO tenant_module_access "
                    "(id, tenant_id, module_code, enabled, enabled_at, disabled_at, "
                    "created_at, updated_at, version) "
                    "VALUES (:id, :tenant_id, :module_code, :enabled, :enabled_at, "
                    ":disabled_at, :now, :now, 1)"
                ),
                {
                    "id": str(uuid4()),
                    "tenant_id": tenant_id,
                    "module_code": module_code,
                    "enabled": row["enabled"],
                    "enabled_at": row["enabled_at"],
                    "disabled_at": row["disabled_at"],
                    "now": now,
                },
            )

    bind.execute(sa.text("DELETE FROM tenant_module_access WHERE module_code = 'supply'"))

    # 2. 为现有未删除租户补齐 support 模块默认开通（保持此前客服工单默认可用的行为）
    tenant_ids = bind.execute(
        sa.text("SELECT id FROM tenants WHERE deleted_at IS NULL")
    ).scalars().all()

    for tenant_id in tenant_ids:
        exists = bind.execute(
            sa.text(
                "SELECT 1 FROM tenant_module_access "
                "WHERE tenant_id = :tenant_id AND module_code = 'support'"
            ),
            {"tenant_id": tenant_id},
        ).scalar()
        if exists is not None:
            continue
        bind.execute(
            sa.text(
                "INSERT INTO tenant_module_access "
                "(id, tenant_id, module_code, enabled, enabled_at, disabled_at, "
                "created_at, updated_at, version) "
                "VALUES (:id, :tenant_id, 'support', :enabled, :now, NULL, :now, :now, 1)"
            ),
            {
                "id": str(uuid4()),
                "tenant_id": tenant_id,
                "enabled": True,
                "now": now,
            },
        )


def downgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)

    split_rows = bind.execute(
        sa.text(
            "SELECT tenant_id, enabled, enabled_at, disabled_at "
            "FROM tenant_module_access "
            "WHERE module_code IN ('project', 'supplier', 'material')"
        )
    ).mappings().all()

    by_tenant: dict[str, dict] = {}
    for row in split_rows:
        tid = row["tenant_id"]
        current = by_tenant.get(tid)
        if current is None:
            by_tenant[tid] = dict(row)
        elif row["enabled"] and not current["enabled"]:
            by_tenant[tid] = dict(row)

    for tid, row in by_tenant.items():
        exists = bind.execute(
            sa.text(
                "SELECT 1 FROM tenant_module_access "
                "WHERE tenant_id = :tenant_id AND module_code = 'supply'"
            ),
            {"tenant_id": tid},
        ).scalar()
        if exists is None:
            bind.execute(
                sa.text(
                    "INSERT INTO tenant_module_access "
                    "(id, tenant_id, module_code, enabled, enabled_at, disabled_at, "
                    "created_at, updated_at, version) "
                    "VALUES (:id, :tenant_id, 'supply', :enabled, :enabled_at, "
                    ":disabled_at, :now, :now, 1)"
                ),
                {
                    "id": str(uuid4()),
                    "tenant_id": tid,
                    "enabled": row["enabled"],
                    "enabled_at": row["enabled_at"],
                    "disabled_at": row["disabled_at"],
                    "now": now,
                },
            )

    bind.execute(
        sa.text(
            "DELETE FROM tenant_module_access "
            "WHERE module_code IN ('project', 'supplier', 'material', 'support')"
        )
    )
