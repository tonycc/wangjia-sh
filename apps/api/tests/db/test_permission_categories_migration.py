from datetime import UTC, datetime
from importlib import import_module

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
    ]


def _create_previous_schema(connection: sa.Connection) -> None:
    metadata = sa.MetaData()
    permissions = sa.Table(
        "permissions",
        metadata,
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        *_audit_columns(),
    )
    role_permissions = sa.Table(
        "role_permissions",
        metadata,
        sa.Column("role_id", sa.String(36), nullable=False),
        sa.Column("permission_id", sa.String(36), nullable=False),
        *_audit_columns(),
        sa.UniqueConstraint(
            "role_id",
            "permission_id",
            name="uq_role_permission",
        ),
    )
    memberships = sa.Table(
        "tenant_memberships",
        metadata,
        sa.Column("permission_version", sa.Integer(), nullable=False),
        *_audit_columns(),
    )
    metadata.create_all(connection)

    now = datetime.now(UTC)
    permission_rows = [
        ("p-admin", "admin:read"),
        ("p-analytics", "analytics:dashboard:read"),
        ("p-quantity-read", "quantity:read"),
        ("p-quantity-write", "quantity:write"),
    ]
    connection.execute(
        permissions.insert(),
        [
            {
                "id": permission_id,
                "code": code,
                "scope": "tenant",
                "description": code,
                "created_at": now,
                "updated_at": now,
                "version": 1,
            }
            for permission_id, code in permission_rows
        ],
    )
    connection.execute(
        role_permissions.insert(),
        [
            {
                "id": "rp-admin",
                "role_id": "role-admin",
                "permission_id": "p-admin",
                "created_at": now,
                "updated_at": now,
                "version": 1,
            },
            {
                "id": "rp-quantity-read",
                "role_id": "role-quantity",
                "permission_id": "p-quantity-read",
                "created_at": now,
                "updated_at": now,
                "version": 1,
            },
            {
                "id": "rp-quantity-write",
                "role_id": "role-quantity",
                "permission_id": "p-quantity-write",
                "created_at": now,
                "updated_at": now,
                "version": 1,
            },
        ],
    )
    connection.execute(
        memberships.insert(),
        {
            "id": "membership-1",
            "permission_version": 2,
            "created_at": now,
            "updated_at": now,
            "version": 1,
        },
    )


def test_permission_category_migration_classifies_and_preserves_access(
    monkeypatch,
) -> None:
    migration = import_module("app.db.migrations.versions.260811_permission_categories")
    engine = sa.create_engine("sqlite:///:memory:")

    with engine.begin() as connection:
        _create_previous_schema(connection)
        operations = Operations(MigrationContext.configure(connection))
        monkeypatch.setattr(migration, "op", operations)

        migration.upgrade()

        permissions = sa.Table(
            "permissions",
            sa.MetaData(),
            autoload_with=connection,
        )
        role_permissions = sa.Table(
            "role_permissions",
            sa.MetaData(),
            autoload_with=connection,
        )
        memberships = sa.Table(
            "tenant_memberships",
            sa.MetaData(),
            autoload_with=connection,
        )
        permission_rows = {
            row["code"]: row for row in connection.execute(sa.select(permissions)).mappings()
        }

        assert permission_rows["analytics:dashboard:read"]["category_name"] == "概览"
        assert permission_rows["project:read"]["category"] == "project"
        assert permission_rows["project:read"]["category_order"] == 30
        assert permission_rows["project:write"]["category_name"] == "项目管理"

        role_codes = set(
            connection.execute(
                sa.select(
                    role_permissions.c.role_id,
                    permissions.c.code,
                ).join(
                    permissions,
                    permissions.c.id == role_permissions.c.permission_id,
                )
            ).all()
        )
        assert ("role-admin", "analytics:dashboard:read") in role_codes
        assert ("role-quantity", "project:read") in role_codes
        assert ("role-quantity", "project:write") in role_codes
        assert connection.scalar(sa.select(memberships.c.permission_version)) == 3

        migration.downgrade()

        reverted_permissions = sa.Table(
            "permissions",
            sa.MetaData(),
            autoload_with=connection,
        )
        reverted_codes = set(connection.scalars(sa.select(reverted_permissions.c.code)).all())
        assert "project:read" not in reverted_codes
        assert "project:write" not in reverted_codes
        assert "category" not in reverted_permissions.c
        assert connection.scalar(sa.select(memberships.c.permission_version)) == 4
