import pytest
from sqlalchemy import String, create_engine, select
from sqlalchemy.orm import Mapped, Session, mapped_column, sessionmaker

from app.domains.identity.base import PlatformBase, TenantScopedBase, _AuditedBase


class _TestAudited(_AuditedBase):
    __tablename__ = "_test_audited"
    label: Mapped[str] = mapped_column(String(64))


class _TestTenantScoped(TenantScopedBase):
    __tablename__ = "_test_tenant_scoped"
    label: Mapped[str] = mapped_column(String(64))


class _TestPlatform(PlatformBase):
    __tablename__ = "_test_platform"
    label: Mapped[str] = mapped_column(String(64))


@pytest.fixture
def audited_session():
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    _TestAudited.__table__.create(engine, checkfirst=True)
    _TestTenantScoped.__table__.create(engine, checkfirst=True)
    _TestPlatform.__table__.create(engine, checkfirst=True)
    session_factory = sessionmaker(bind=engine)
    with session_factory() as session:
        yield session


class TestAuditedBase:
    def test_id_is_string_36(self, audited_session: Session):
        obj = _TestAudited(id="abc-123", label="test")
        audited_session.add(obj)
        audited_session.commit()
        fetched = audited_session.scalar(
            select(_TestAudited).where(_TestAudited.id == "abc-123")
        )
        assert fetched is not None
        assert fetched.id == "abc-123"

    def test_created_at_populated(self, audited_session: Session):
        obj = _TestAudited(id="t1", label="test")
        audited_session.add(obj)
        audited_session.commit()
        assert obj.created_at is not None
        assert obj.updated_at is not None

    def test_created_by_nullable(self, audited_session: Session):
        obj = _TestAudited(id="t2", label="test")
        audited_session.add(obj)
        audited_session.commit()
        assert obj.created_by is None

    def test_updated_by_nullable(self, audited_session: Session):
        obj = _TestAudited(id="t3", label="test")
        audited_session.add(obj)
        audited_session.commit()
        assert obj.updated_by is None

    def test_version_defaults_to_1(self, audited_session: Session):
        obj = _TestAudited(id="t4", label="test")
        audited_session.add(obj)
        audited_session.commit()
        assert obj.version == 1

    def test_deleted_at_nullable(self, audited_session: Session):
        obj = _TestAudited(id="t5", label="test")
        audited_session.add(obj)
        audited_session.commit()
        assert obj.deleted_at is None


class TestTenantScopedBase:
    def test_has_tenant_id(self, audited_session: Session):
        obj = _TestTenantScoped(id="t6", tenant_id="tid-1", label="test")
        audited_session.add(obj)
        audited_session.commit()
        fetched = audited_session.scalar(
            select(_TestTenantScoped).where(_TestTenantScoped.id == "t6")
        )
        assert fetched is not None
        assert fetched.tenant_id == "tid-1"

    def test_inherits_audited_fields(self, audited_session: Session):
        obj = _TestTenantScoped(id="t7", tenant_id="tid-2", label="test")
        audited_session.add(obj)
        audited_session.commit()
        assert obj.created_at is not None
        assert obj.version == 1
        assert obj.deleted_at is None

    def test_tenant_id_not_nullable(self, audited_session: Session):
        with pytest.raises(Exception):  # noqa: B017
            obj = _TestTenantScoped(id="t8", label="no-tenant")
            audited_session.add(obj)
            audited_session.commit()


class TestPlatformBase:
    def test_has_no_tenant_id(self, audited_session: Session):
        obj = _TestPlatform(id="t9", label="test")
        audited_session.add(obj)
        audited_session.commit()
        fetched = audited_session.scalar(
            select(_TestPlatform).where(_TestPlatform.id == "t9")
        )
        assert fetched is not None
        assert not hasattr(fetched, "tenant_id")

    def test_inherits_audited_fields(self, audited_session: Session):
        obj = _TestPlatform(id="t10", label="test")
        audited_session.add(obj)
        audited_session.commit()
        assert obj.created_at is not None
        assert obj.version == 1
