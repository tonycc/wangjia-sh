"""新增文档表的模型/迁移一致性与部分唯一索引行为。"""

from importlib import import_module
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.db.models import PlanDocumentRecord, utcnow


def test_plan_document_migration_roundtrip(monkeypatch):
    migration = import_module("app.db.migrations.versions.261007_plan_documents")
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        migration.upgrade()
        assert {c["name"] for c in sa.inspect(connection).get_columns("plan_documents")} == set(
            PlanDocumentRecord.__table__.columns.keys()
        )
        values = dict(
            tenant_id="tenant",
            user_id="user",
            source_plan_id="plan",
            revision=1,
            recent_uploads=[],
            document={},
            document_bytes=2,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        first = str(uuid4())
        connection.execute(PlanDocumentRecord.__table__.insert().values(id=first, **values))
        with pytest.raises(sa.exc.IntegrityError):
            connection.execute(
                PlanDocumentRecord.__table__.insert().values(id=str(uuid4()), **values)
            )
        connection.execute(
            PlanDocumentRecord.__table__.update()
            .where(PlanDocumentRecord.id == first)
            .values(deleted_at=utcnow())
        )
        connection.execute(PlanDocumentRecord.__table__.insert().values(id=str(uuid4()), **values))
        migration.downgrade()
        assert "plan_documents" not in sa.inspect(connection).get_table_names()
