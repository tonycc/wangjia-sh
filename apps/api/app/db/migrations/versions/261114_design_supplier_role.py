"""初始化设计供应商角色，并改绑设计供应商登录账号。

角色权限从 brand-party 的全局模板复制。只把设计供应商账号上的 brand-party
绑定改成 design-supplier。回滚把本次改过的绑定改回 brand-party。

Revision ID: 261114_design_supplier_role
Revises: 261113_design_supplier_brand_party
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "261114_design_supplier_role"
down_revision: str | None = "261113_design_brand_party"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTOR = "migration:261114-design-role"
_DESCRIPTION = "设计供应商登录账号。初始权限与供应商相同，可按租户单独调整。"


def _role_id(connection: sa.Connection, code: str) -> str | None:
    return connection.execute(
        sa.text(
            """
            SELECT id FROM roles
            WHERE code = :code AND tenant_id IS NULL AND deleted_at IS NULL
            """
        ),
        {"code": code},
    ).scalar()


def _ensure_design_supplier_role(connection: sa.Connection, brand_role_id: str) -> str:
    existing = _role_id(connection, "design-supplier")
    now = datetime.now(UTC)
    if existing is None:
        existing = str(uuid4())
        connection.execute(
            sa.text(
                """
                INSERT INTO roles (
                    id, tenant_id, code, scope, name, description, is_system,
                    created_at, created_by, updated_at, updated_by, deleted_at, version
                ) VALUES (
                    :id, NULL, 'design-supplier', 'tenant', '设计供应商', :description, :is_system,
                    :now, :actor, :now, :actor, NULL, 1
                )
                """
            ),
            {
                "id": existing,
                "description": _DESCRIPTION,
                "is_system": True,
                "now": now,
                "actor": _ACTOR,
            },
        )
    copied = connection.execute(
        sa.text(
            """
            SELECT permission_id FROM role_permissions
            WHERE role_id = :role_id AND deleted_at IS NULL
            """
        ),
        {"role_id": brand_role_id},
    ).all()
    present = {
        row.permission_id
        for row in connection.execute(
            sa.text("SELECT permission_id FROM role_permissions WHERE role_id = :role_id"),
            {"role_id": existing},
        ).all()
    }
    for row in copied:
        if row.permission_id in present:
            continue
        connection.execute(
            sa.text(
                """
                INSERT INTO role_permissions (
                    id, role_id, permission_id,
                    created_at, created_by, updated_at, updated_by, deleted_at, version
                ) VALUES (
                    :id, :role_id, :permission_id,
                    :now, :actor, :now, :actor, NULL, 1
                )
                """
            ),
            {
                "id": str(uuid4()),
                "role_id": existing,
                "permission_id": row.permission_id,
                "now": now,
                "actor": _ACTOR,
            },
        )
    return existing


def _design_accounts(connection: sa.Connection) -> list[tuple[str, str]]:
    return list(
        connection.execute(
            sa.text(
                """
                SELECT bp.tenant_id, bpa.identity_user_id
                FROM brand_parties bp
                JOIN brand_party_accounts bpa ON bpa.brand_party_id = bp.id
                WHERE bp.supplier_category = 'design'
                  AND bp.deleted_at IS NULL
                  AND bpa.deleted_at IS NULL
                """
            )
        ).all()
    )


def _reassign(
    connection: sa.Connection,
    *,
    tenant_id: str,
    user_id: str,
    old_role_id: str,
    new_role_id: str,
    only_actor: str | None,
) -> None:
    membership_id = connection.execute(
        sa.text(
            """
            SELECT id FROM tenant_memberships
            WHERE identity_user_id = :user_id
              AND tenant_id = :tenant_id
              AND deleted_at IS NULL
            """
        ),
        {"user_id": user_id, "tenant_id": tenant_id},
    ).scalar()
    if membership_id is None:
        return
    bindings = connection.execute(
        sa.text(
            """
            SELECT id, role_id, updated_by FROM tenant_membership_roles
            WHERE membership_id = :membership_id AND deleted_at IS NULL
            """
        ),
        {"membership_id": membership_id},
    ).all()
    current = next((row for row in bindings if row.role_id == old_role_id), None)
    if current is None:
        return
    if only_actor is not None and current.updated_by != only_actor:
        return
    now = datetime.now(UTC)
    has_target = any(row.role_id == new_role_id for row in bindings)
    if has_target:
        connection.execute(
            sa.text(
                """
                UPDATE tenant_membership_roles
                SET deleted_at = :now, updated_at = :now, updated_by = :actor
                WHERE id = :binding_id
                """
            ),
            {"now": now, "actor": _ACTOR, "binding_id": current.id},
        )
    else:
        connection.execute(
            sa.text(
                """
                UPDATE tenant_membership_roles
                SET role_id = :role_id, updated_at = :now, updated_by = :actor
                WHERE id = :binding_id
                """
            ),
            {"role_id": new_role_id, "now": now, "actor": _ACTOR, "binding_id": current.id},
        )
    connection.execute(
        sa.text(
            """
            UPDATE tenant_memberships
            SET permission_version = permission_version + 1,
                updated_at = :now,
                updated_by = :actor
            WHERE id = :membership_id
            """
        ),
        {"now": now, "actor": _ACTOR, "membership_id": membership_id},
    )


def upgrade() -> None:
    connection = op.get_bind()
    brand_role_id = _role_id(connection, "brand-party")
    if brand_role_id is None:
        return
    design_role_id = _ensure_design_supplier_role(connection, brand_role_id)
    for tenant_id, user_id in _design_accounts(connection):
        _reassign(
            connection,
            tenant_id=tenant_id,
            user_id=user_id,
            old_role_id=brand_role_id,
            new_role_id=design_role_id,
            only_actor=None,
        )


def downgrade() -> None:
    connection = op.get_bind()
    brand_role_id = _role_id(connection, "brand-party")
    design_role_id = _role_id(connection, "design-supplier")
    if brand_role_id is None or design_role_id is None:
        return
    for tenant_id, user_id in _design_accounts(connection):
        _reassign(
            connection,
            tenant_id=tenant_id,
            user_id=user_id,
            old_role_id=design_role_id,
            new_role_id=brand_role_id,
            only_actor=_ACTOR,
        )
