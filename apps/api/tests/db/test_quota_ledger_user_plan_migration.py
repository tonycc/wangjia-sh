"""daily_quota_ledger.user_plan_id 增量迁移升降级验证。"""

from importlib import import_module

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_daily_quota_ledger_user_plan_id_upgrade_and_downgrade(monkeypatch):
    migration = import_module("app.db.migrations.versions.261228_daily_quota_ledger_user_plan_id")
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "CREATE TABLE daily_quota_ledger ("
                "id VARCHAR(36) PRIMARY KEY, "
                "user_id VARCHAR(36) NOT NULL)"
            )
        )
        ops = Operations(MigrationContext.configure(connection))
        monkeypatch.setattr(migration, "op", ops)

        migration.upgrade()
        cols = {c["name"] for c in sa.inspect(connection).get_columns("daily_quota_ledger")}
        idxs = {i["name"] for i in sa.inspect(connection).get_indexes("daily_quota_ledger")}
        assert "user_plan_id" in cols
        assert "ix_daily_quota_ledger_user_plan_id" in idxs

        migration.downgrade()
        cols = {c["name"] for c in sa.inspect(connection).get_columns("daily_quota_ledger")}
        idxs = {i["name"] for i in sa.inspect(connection).get_indexes("daily_quota_ledger")}
        assert "user_plan_id" not in cols
        assert "ix_daily_quota_ledger_user_plan_id" not in idxs
