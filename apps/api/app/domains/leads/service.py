from datetime import date, datetime, time
from uuid import uuid4

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.privacy import hash_phone, mask_phone
from app.core.storage import Storage, build_storage
from app.core.tenancy import resolve_miniapp_tenant_context
from app.db import models as db_models
from app.domains.leads.schemas import (
    ConsultLead,
    ConsultLeadDetail,
    ConsultLeadFollowUp,
    CreateConsultLeadRequest,
    LeadStatus,
)


class LeadNotFoundError(Exception):
    def __init__(self, lead_id: str) -> None:
        self.lead_id = lead_id
        super().__init__(f"Lead not found: {lead_id}")


class EmptyLeadUpdateError(ValueError):
    def __init__(self) -> None:
        super().__init__("status or a non-blank follow_up_note is required")


class LeadService:
    def __init__(self, db_session: Session, storage: Storage | None = None) -> None:
        self.db_session = db_session
        self.storage = storage

    def create_lead(
        self,
        user_id: str,
        request: CreateConsultLeadRequest,
    ) -> ConsultLead:
        render_job_id = request.render_job_id
        floor_plan_snapshot_id = request.floor_plan_snapshot_id
        style_template_id = request.style_template_id
        user_plan_id = request.user_plan_id

        if render_job_id:
            job = self.db_session.get(db_models.RenderJob, render_job_id)
            if job is not None and job.user_id == user_id:
                floor_plan_snapshot_id = floor_plan_snapshot_id or job.floor_plan_snapshot_id
                style_template_id = style_template_id or job.style_template_id
                user_plan_id = user_plan_id or job.user_plan_id
            else:
                render_job_id = None

        lead = db_models.ConsultLead(
            id=str(uuid4()),
            user_id=user_id,
            render_job_id=render_job_id,
            user_plan_id=user_plan_id,
            floor_plan_snapshot_id=floor_plan_snapshot_id,
            style_template_id=style_template_id,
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
        return self._to_schema(lead)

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

    def get_admin_lead(self, lead_id: str) -> ConsultLeadDetail:
        return self._to_detail_schema(self._get_admin_lead_or_raise(lead_id))

    def update_admin_lead(
        self,
        lead_id: str,
        status: LeadStatus | None,
        follow_up_note: str | None,
        operator_id: str,
        tenant_id: str | None = None,
        commit: bool = True,
    ) -> ConsultLeadDetail:
        normalized_note = follow_up_note.strip() if follow_up_note is not None else None
        if follow_up_note is not None and normalized_note == "":
            raise EmptyLeadUpdateError()
        if status is None and normalized_note is None:
            raise EmptyLeadUpdateError()

        lead = self._get_admin_lead_or_raise(lead_id)
        next_status = status or lead.status
        lead.status = next_status
        resolved_tenant_id = (
            tenant_id
            if tenant_id is not None
            else resolve_miniapp_tenant_context(self.db_session).tenant_id
        )
        self.db_session.add(
            db_models.ConsultLeadFollowUp(
                id=str(uuid4()),
                tenant_id=resolved_tenant_id,
                lead_id=lead.id,
                operator_id=operator_id,
                status=next_status,
                note=normalized_note,
            )
        )
        if commit:
            self.db_session.commit()
        else:
            self.db_session.flush()
        return self.get_admin_lead(lead.id)

    def _get_admin_lead_or_raise(self, lead_id: str) -> db_models.ConsultLead:
        lead = self.db_session.scalar(
            select(db_models.ConsultLead)
            .options(
                selectinload(db_models.ConsultLead.followups),
                selectinload(db_models.ConsultLead.render_job)
                .selectinload(db_models.RenderJob.scenes)
                .selectinload(db_models.RenderScene.assets),
            )
            .execution_options(populate_existing=True)
            .where(db_models.ConsultLead.id == lead_id)
        )
        if lead is None:
            raise LeadNotFoundError(lead_id)
        return lead

    def _resolve_render_image_url(self, lead: db_models.ConsultLead) -> str | None:
        job = lead.render_job
        if job is None:
            return None
        for scene in job.scenes:
            for asset in scene.assets:
                path = asset.object_path or asset.image_url
                if not path:
                    continue
                if path.startswith(("http://", "https://", "data:")):
                    return path
                storage = self.storage or build_storage(get_settings())
                return storage.signed_url(path, 3600)
        return None

    def _to_schema(self, lead: db_models.ConsultLead) -> ConsultLead:
        return ConsultLead(
            id=lead.id,
            user_id=lead.user_id,
            render_job_id=lead.render_job_id,
            user_plan_id=lead.user_plan_id,
            plan_snapshot_id=lead.floor_plan_snapshot_id,
            style_template_id=lead.style_template_id,
            render_image_url=self._resolve_render_image_url(lead),
            phone=mask_phone(lead.phone),
            contact_name=lead.contact_name,
            city=lead.city,
            note=lead.note,
            status=lead.status,
        )

    def _to_detail_schema(self, lead: db_models.ConsultLead) -> ConsultLeadDetail:
        return ConsultLeadDetail(
            **self._to_schema(lead).model_dump(),
            followups=[
                ConsultLeadFollowUp(
                    id=followup.id,
                    tenant_id=followup.tenant_id,
                    lead_id=followup.lead_id,
                    operator_id=followup.operator_id,
                    status=followup.status,
                    note=followup.note,
                    created_at=followup.created_at,
                )
                for followup in lead.followups
            ],
        )
