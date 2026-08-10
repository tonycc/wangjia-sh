"""make role codes reusable after soft deletion

Revision ID: 260810_iam_role_lifecycle
Revises: 260809_qty_sync_designer
Create Date: 2026-08-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260810_iam_role_lifecycle"
down_revision: str | None = "260809_qty_sync_designer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("uq_roles_platform_code", table_name="roles")
    op.drop_index("uq_roles_tenant_code", table_name="roles")
    op.create_index(
        "uq_roles_platform_code",
        "roles",
        ["code"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NULL AND deleted_at IS NULL"),
        sqlite_where=sa.text("tenant_id IS NULL AND deleted_at IS NULL"),
    )
    op.create_index(
        "uq_roles_tenant_code",
        "roles",
        ["tenant_id", "code"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NOT NULL AND deleted_at IS NULL"),
        sqlite_where=sa.text("tenant_id IS NOT NULL AND deleted_at IS NULL"),
    )


def _roles_table() -> sa.TableClause:
    return sa.table(
        "roles",
        sa.column("id", sa.String),
        sa.column("tenant_id", sa.String),
        sa.column("code", sa.String),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
    )


def _legacy_role_key(tenant_id: str | None, code: str) -> tuple[str, str | None, str]:
    return ("platform" if tenant_id is None else "tenant", tenant_id, code)


def _make_role_codes_unique_for_downgrade(bind: sa.Connection) -> None:
    """Keep soft-deleted role history while restoring the old unique indexes.

    The upgrade intentionally permits reusing a code after soft deletion. The
    old indexes included deleted rows, so simply recreating them would fail for
    a valid post-upgrade database. Only duplicate soft-deleted rows are renamed;
    active rows are never changed.
    """
    roles = _roles_table()
    rows = list(bind.execute(sa.select(roles)).mappings())
    rows.sort(
        key=lambda row: (
            row["tenant_id"] or "",
            row["code"],
            row["deleted_at"] is not None,
            str(row["id"]),
        )
    )

    used_keys: set[tuple[str, str | None, str]] = set()
    for row in rows:
        key = _legacy_role_key(row["tenant_id"], row["code"])
        if key not in used_keys:
            used_keys.add(key)
            continue
        if row["deleted_at"] is None:
            raise RuntimeError(
                "Cannot downgrade roles: duplicate active role codes exist"
            )

        suffix = f"-deleted-{str(row['id'])[:8]}"
        base = str(row["code"])
        max_base_length = max(1, 64 - len(suffix))
        candidate = f"{base[:max_base_length]}{suffix}"
        sequence = 2
        while _legacy_role_key(row["tenant_id"], candidate) in used_keys or bind.scalar(
            sa.select(roles.c.id).where(
                roles.c.id != row["id"],
                roles.c.tenant_id == row["tenant_id"]
                if row["tenant_id"] is not None
                else roles.c.tenant_id.is_(None),
                roles.c.code == candidate,
            )
        ) is not None:
            extra_suffix = f"-{sequence}"
            candidate = (
                f"{base[: max(1, 64 - len(suffix) - len(extra_suffix))]}"
                f"{suffix}{extra_suffix}"
            )
            sequence += 1

        bind.execute(
            roles.update()
            .where(roles.c.id == row["id"])
            .values(code=candidate)
        )
        used_keys.add(_legacy_role_key(row["tenant_id"], candidate))


def downgrade() -> None:
    op.drop_index("uq_roles_tenant_code", table_name="roles")
    op.drop_index("uq_roles_platform_code", table_name="roles")
    _make_role_codes_unique_for_downgrade(op.get_bind())
    op.create_index(
        "uq_roles_platform_code",
        "roles",
        ["code"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NULL"),
        sqlite_where=sa.text("tenant_id IS NULL"),
    )
    op.create_index(
        "uq_roles_tenant_code",
        "roles",
        ["tenant_id", "code"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NOT NULL"),
        sqlite_where=sa.text("tenant_id IS NOT NULL"),
    )
