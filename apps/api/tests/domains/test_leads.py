from datetime import UTC, date, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanService
from app.domains.leads.schemas import CreateConsultLeadRequest
from app.domains.leads.service import EmptyLeadUpdateError, LeadService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.schemas import CreateRenderJobRequest
from app.domains.rendering.service import (
    RenderJobNotFoundError,
    RenderJobService,
)
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from tests.helpers.ai_models import seed_default_ai_model


class FakeRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        pass


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db_session: Session) -> db_models.User:
    user = db_models.User(id="user-001", openid="mock-openid-lead-001")
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture(autouse=True)
def default_ai_model(db_session: Session) -> None:
    seed_default_ai_model(db_session)


def create_render_job(
    db_session: Session,
    user: db_models.User,
    style_template_id: str = "style-modern-minimal",
) -> db_models.RenderJob:
    render_job_service = RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(
            db_session=db_session,
            adapter=MockKujialeAdapter(),
            cache=KujialeCache(db_session),
        ),
        quota_service=QuotaService(db_session=db_session, daily_limit=5),
        queue=FakeRenderJobQueue(),
    )
    created = render_job_service.create_render_job(
        user.id,
        CreateRenderJobRequest(
            plan_id="kjl-sz-sunshine-a2",
            style_template_id=style_template_id,
        ),
        tenant_id=DEFAULT_TENANT_ID,
    )
    job = db_session.get(db_models.RenderJob, created.id)
    assert job is not None
    return job


def create_lead_request(
    phone: str = "13800000000",
    contact_name: str = "王先生",
    city: str = "深圳",
    note: str | None = "希望周末联系",
) -> CreateConsultLeadRequest:
    return CreateConsultLeadRequest(
        phone=phone,
        contact_name=contact_name,
        city=city,
        note=note,
    )


def test_create_lead_persists_render_job_user_plan_and_style_links(
    db_session: Session,
    user: db_models.User,
) -> None:
    job = create_render_job(db_session, user)
    service = LeadService(db_session=db_session)

    lead = service.create_lead(user.id, job.id, create_lead_request())

    stored = db_session.get(db_models.ConsultLead, lead.id)
    lead_count = db_session.scalar(select(func.count()).select_from(db_models.ConsultLead))

    assert stored is not None
    assert lead_count == 1
    assert stored.user_id == user.id
    assert stored.render_job_id == job.id
    assert stored.floor_plan_snapshot_id == job.floor_plan_snapshot_id
    assert stored.style_template_id == job.style_template_id
    assert stored.phone == "13800000000"
    assert stored.phone_hash
    assert stored.phone_hash != "13800000000"
    assert stored.contact_name == "王先生"
    assert stored.city == "深圳"
    assert stored.note == "希望周末联系"
    assert stored.status == "new"
    assert lead.user_id == user.id
    assert lead.render_job_id == job.id
    assert lead.plan_snapshot_id == job.floor_plan_snapshot_id
    assert lead.style_template_id == job.style_template_id
    assert lead.phone == "138****0000"


def test_create_lead_rejects_unknown_or_other_user_render_job(
    db_session: Session,
    user: db_models.User,
) -> None:
    other_user = db_models.User(id="user-002", openid="mock-openid-lead-002")
    db_session.add(other_user)
    db_session.commit()
    job = create_render_job(db_session, user)
    service = LeadService(db_session=db_session)

    with pytest.raises(RenderJobNotFoundError):
        service.create_lead(user.id, "not-found", create_lead_request())

    with pytest.raises(RenderJobNotFoundError):
        service.create_lead(other_user.id, job.id, create_lead_request())


def test_list_admin_leads_filters_by_status_style_and_date_range(
    db_session: Session,
    user: db_models.User,
) -> None:
    modern_job = create_render_job(db_session, user, style_template_id="style-modern-minimal")
    warm_job = create_render_job(db_session, user, style_template_id="style-warm-wood")
    service = LeadService(db_session=db_session)
    modern_lead = service.create_lead(
        user.id,
        modern_job.id,
        create_lead_request(contact_name="现代客户"),
    )
    warm_lead = service.create_lead(
        user.id,
        warm_job.id,
        create_lead_request(phone="13900000000", contact_name="原木客户"),
    )
    modern_row = db_session.get(db_models.ConsultLead, modern_lead.id)
    warm_row = db_session.get(db_models.ConsultLead, warm_lead.id)
    assert modern_row is not None
    assert warm_row is not None
    modern_row.status = "contacted"
    modern_row.created_at = datetime(2026, 5, 4, 9, 0, tzinfo=UTC)
    warm_row.created_at = datetime(2026, 5, 5, 9, 0, tzinfo=UTC)
    db_session.commit()

    new_leads = service.list_admin_leads(status="new")
    warm_style_leads = service.list_admin_leads(style_template_id="style-warm-wood")
    date_filtered_leads = service.list_admin_leads(
        date_from=date(2026, 5, 5),
        date_to=date(2026, 5, 5),
    )

    assert [lead.id for lead in new_leads] == [warm_lead.id]
    assert [lead.id for lead in warm_style_leads] == [warm_lead.id]
    assert [lead.id for lead in date_filtered_leads] == [warm_lead.id]


def test_update_admin_lead_status_creates_followup(
    db_session: Session,
    user: db_models.User,
) -> None:
    job = create_render_job(db_session, user)
    service = LeadService(db_session=db_session)
    lead = service.create_lead(user.id, job.id, create_lead_request())

    updated = service.update_admin_lead(
        lead_id=lead.id,
        status="contacted",
        follow_up_note="已电话联系，用户希望周末回访",
        operator_id="admin-local",
    )

    assert updated.status == "contacted"
    assert updated.followups[0].note == "已电话联系，用户希望周末回访"
    assert updated.followups[0].tenant_id == "system_default"
    assert updated.phone == "138****0000"


def test_update_admin_lead_returns_new_followup_with_non_expiring_session() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    session = session_factory()
    try:
        user = db_models.User(id="user-non-expiring-001", openid="mock-openid-non-expiring")
        session.add(user)
        session.commit()
        seed_default_ai_model(session)
        job = create_render_job(session, user)
        service = LeadService(db_session=session)
        lead = service.create_lead(user.id, job.id, create_lead_request())

        updated = service.update_admin_lead(
            lead_id=lead.id,
            status="contacted",
            follow_up_note="非过期 session 立即返回跟进",
            operator_id="admin-local",
        )

        assert updated.status == "contacted"
        assert len(updated.followups) == 1
        assert updated.followups[0].note == "非过期 session 立即返回跟进"
    finally:
        session.close()


def test_update_admin_lead_rejects_empty_update_without_creating_followup(
    db_session: Session,
    user: db_models.User,
) -> None:
    job = create_render_job(db_session, user)
    service = LeadService(db_session=db_session)
    lead = service.create_lead(user.id, job.id, create_lead_request())

    with pytest.raises(EmptyLeadUpdateError):
        service.update_admin_lead(
            lead_id=lead.id,
            status=None,
            follow_up_note=None,
            operator_id="admin-local",
        )

    followup_count = db_session.scalar(
        select(func.count()).select_from(db_models.ConsultLeadFollowUp)
    )
    stored = db_session.get(db_models.ConsultLead, lead.id)
    assert followup_count == 0
    assert stored is not None
    assert stored.status == "new"
