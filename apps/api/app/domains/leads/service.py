from datetime import date, datetime, time
from uuid import uuid4

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.privacy import hash_phone, mask_phone
from app.db import models as db_models
from app.domains.leads.schemas import (
    ConsultLead,
    CreateConsultLeadRequest,
    SubmitConsultLeadResponse,
)
from app.domains.rendering.service import RenderJobNotFoundError


class LeadService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def create_lead(
        self,
        user_id: str,
        job_id: str,
        request: CreateConsultLeadRequest,
    ) -> SubmitConsultLeadResponse:
        job = self.db_session.scalar(
            select(db_models.RenderJob).where(
                db_models.RenderJob.id == job_id,
                db_models.RenderJob.user_id == user_id,
            )
        )
        if job is None:
            raise RenderJobNotFoundError(job_id)

        existing_lead = self.db_session.scalar(
            select(db_models.ConsultLead).where(
                db_models.ConsultLead.user_id == user_id,
                db_models.ConsultLead.render_job_id == job.id,
            )
        )
        if existing_lead is not None:
            return self._to_submit_schema(existing_lead, duplicated=True)

        lead = db_models.ConsultLead(
            id=str(uuid4()),
            user_id=user_id,
            render_job_id=job.id,
            floor_plan_snapshot_id=job.floor_plan_snapshot_id,
            style_template_id=job.style_template_id,
            phone=request.phone,
            phone_hash=hash_phone(request.phone, get_settings().phone_hash_secret),
            contact_name=request.contact_name,
            city=request.city,
            note=request.note,
            status="new",
        )
        self.db_session.add(lead)
        self.db_session.commit()
        self.db_session.refresh(lead)
        return self._to_submit_schema(lead, duplicated=False)

    def list_admin_leads(
        self,
        status: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        style_template_id: str | None = None,
    ) -> list[ConsultLead]:
        statement = select(db_models.ConsultLead)
        if status is not None:
            statement = statement.where(db_models.ConsultLead.status == status)
        if style_template_id is not None:
            statement = statement.where(
                db_models.ConsultLead.style_template_id == style_template_id
            )
        if date_from is not None:
            statement = statement.where(
                db_models.ConsultLead.created_at >= datetime.combine(date_from, time.min)
            )
        if date_to is not None:
            statement = statement.where(
                db_models.ConsultLead.created_at <= datetime.combine(date_to, time.max)
            )
        statement = statement.order_by(desc(db_models.ConsultLead.created_at))
        leads = self.db_session.scalars(statement).all()
        return [self._to_schema(lead) for lead in leads]

    def _to_schema(self, lead: db_models.ConsultLead) -> ConsultLead:
        return ConsultLead(
            id=lead.id,
            user_id=lead.user_id,
            render_job_id=lead.render_job_id,
            plan_snapshot_id=lead.floor_plan_snapshot_id,
            style_template_id=lead.style_template_id,
            phone=mask_phone(lead.phone),
            contact_name=lead.contact_name,
            city=lead.city,
            note=lead.note,
            status=lead.status,
        )

    def _to_submit_schema(
        self,
        lead: db_models.ConsultLead,
        duplicated: bool,
    ) -> SubmitConsultLeadResponse:
        return SubmitConsultLeadResponse(
            **self._to_schema(lead).model_dump(),
            duplicated=duplicated,
        )
