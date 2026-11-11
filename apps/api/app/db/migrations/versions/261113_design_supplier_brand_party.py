"""设计供应商登录账号改回供应商角色。

只处理仍绑定租户内名为「设计师」的角色的设计供应商账号。已经是 brand-party
的账号不动。回滚不把账号重新绑回「设计师」。261114 再把设计供应商账号改到
design-supplier。

Revision ID: 261113_design_brand_party
Revises: 261112_quantity_under_project
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "261113_design_brand_party"
down_revision: str | None = "261112_quantity_under_project"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTOR = "migration:261113-design-brand"


def _brand_party_role_id(connection: sa.Connection) -> str | None:
    return connection.execute(
        sa.text(
            """
            SELECT id FROM roles
            WHERE code = 'brand-party' AND tenant_id IS NULL AND deleted_at IS NULL
            """
        )
    ).scalar()


def _designer_role_ids(connection: sa.Connection, tenant_id: str) -> list[str]:
    rows = connection.execute(
        sa.text(
            """
            SELECT id FROM roles
            WHERE tenant_id = :tenant_id AND name = '设计师' AND deleted_at IS NULL
            """
        ),
        {"tenant_id": tenant_id},
    ).all()
    return [row.id for row in rows]


def _reassign(
    connection: sa.Connection,
    *,
    tenant_id: str,
    user_id: str,
    old_role_id: str,
    new_role_id: str,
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
            SELECT id, role_id FROM tenant_membership_roles
            WHERE membership_id = :membership_id AND deleted_at IS NULL
            """
        ),
        {"membership_id": membership_id},
    ).all()
    current = next((row for row in bindings if row.role_id == old_role_id), None)
    if current is None:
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
    supplier_role_id = _brand_party_role_id(connection)
    if supplier_role_id is None:
        return
    accounts = connection.execute(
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
    for tenant_id, user_id in accounts:
        for designer_role_id in _designer_role_ids(connection, tenant_id):
            _reassign(
                connection,
                tenant_id=tenant_id,
                user_id=user_id,
                old_role_id=designer_role_id,
                new_role_id=supplier_role_id,
            )


def downgrade() -> None:
    return
