"""Regression coverage for the role-code lifecycle migration."""

from datetime import UTC, datetime
from importlib import import_module

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def _create_previous_schema(connection: sa.Connection) -> sa.Table:
    metadata = sa.MetaData()
    roles = sa.Table(
        "roles",
        metadata,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    sa.Index(
        "uq_roles_platform_code",
        roles.c.code,
        unique=True,
        sqlite_where=sa.text("tenant_id IS NULL"),
    )
    sa.Index(
        "uq_roles_tenant_code",
        roles.c.tenant_id,
        roles.c.code,
        unique=True,
        sqlite_where=sa.text("tenant_id IS NOT NULL"),
    )
    metadata.create_all(connection)
    return roles


def test_role_lifecycle_downgrade_preserves_reused_code_history(monkeypatch) -> None:
    migration = import_module("app.db.migrations.versions.260810_iam_role_lifecycle")
    engine = sa.create_engine("sqlite:///:memory:")

    with engine.begin() as connection:
        roles = _create_previous_schema(connection)
        operations = Operations(MigrationContext.configure(connection))
        monkeypatch.setattr(migration, "op", operations)

        migration.upgrade()
        now = datetime.now(UTC)
        connection.execute(
            roles.insert(),
            [
                {
                    "id": "active-role",
                    "tenant_id": "tenant-1",
                    "code": "role-material",
                    "scope": "tenant",
                    "name": "当前角色",
                    "deleted_at": None,
                },
                {
                    "id": "deleted-role",
                    "tenant_id": "tenant-1",
                    "code": "role-material",
                    "scope": "tenant",
                    "name": "历史角色",
                    "deleted_at": now,
                },
            ],
        )

        migration.downgrade()

        rows = connection.execute(
            sa.select(roles.c.id, roles.c.code).order_by(roles.c.id)
        ).all()
        assert rows == [
            ("active-role", "role-material"),
            ("deleted-role", "role-material-deleted-deleted-"),
        ]
