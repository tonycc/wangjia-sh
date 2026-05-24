from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from app.core.privacy import mask_phone
from app.db import models as db_models
from app.domains.floorplans.schemas import FloorPlanSnapshot
from app.domains.leads.schemas import ConsultLead, LeadStatus
from app.domains.rendering.schemas import (
    RenderJobListItem,
    RenderJobStatus,
    RenderSceneStatus,
)
from app.domains.styles.schemas import StyleTemplate
from app.domains.styles.seed import seed_default_style_templates


class AdminDashboardApiHealth(BaseModel):
    status: Literal["ok"] = "ok"
    message: str = "后端聚合指标可用"


class AdminDashboardLeadCounts(BaseModel):
    total: int = 0
    by_status: dict[LeadStatus, int] = Field(default_factory=dict)


class AdminDashboardSummary(BaseModel):
    task_counts: dict[RenderJobStatus, int] = Field(default_factory=dict)
    failed_scene_count: int = 0
    lead_counts: AdminDashboardLeadCounts = Field(default_factory=AdminDashboardLeadCounts)
    enabled_style_count: int = 0
    api_health: AdminDashboardApiHealth = Field(default_factory=AdminDashboardApiHealth)
    recent_render_jobs: list[RenderJobListItem] = Field(default_factory=list)
    recent_leads: list[ConsultLead] = Field(default_factory=list)


class AdminDashboardService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def get_summary(self) -> AdminDashboardSummary:
        seed_default_style_templates(self.db_session)

        return AdminDashboardSummary(
            task_counts=self._get_task_counts(),
            failed_scene_count=self._get_failed_scene_count(),
            lead_counts=self._get_lead_counts(),
            enabled_style_count=self._get_enabled_style_count(),
            api_health=AdminDashboardApiHealth(),
            recent_render_jobs=self._get_recent_render_jobs(),
            recent_leads=self._get_recent_leads(),
        )

    def _get_task_counts(self) -> dict[RenderJobStatus, int]:
        counts = {status: 0 for status in RenderJobStatus}
        rows = self.db_session.execute(
            select(db_models.RenderJob.status, func.count(db_models.RenderJob.id)).group_by(
                db_models.RenderJob.status
            )
        ).all()
        for status, count in rows:
            counts[RenderJobStatus(status)] = count
        return counts

    def _get_failed_scene_count(self) -> int:
        return self.db_session.scalar(
            select(func.count(db_models.RenderScene.id)).where(
                db_models.RenderScene.status == RenderSceneStatus.FAILED.value
            )
        ) or 0

    def _get_lead_counts(self) -> AdminDashboardLeadCounts:
        rows = self.db_session.execute(
            select(db_models.ConsultLead.status, func.count(db_models.ConsultLead.id)).group_by(
                db_models.ConsultLead.status
            )
        ).all()
        by_status: dict[LeadStatus, int] = {
            "new": 0,
            "contacted": 0,
            "invalid": 0,
            "closed": 0,
        }
        total = 0
        for status, count in rows:
            by_status[status] = count
            total += count
        return AdminDashboardLeadCounts(total=total, by_status=by_status)

    def _get_enabled_style_count(self) -> int:
        return self.db_session.scalar(
            select(func.count(db_models.StyleTemplate.id)).where(
                db_models.StyleTemplate.enabled.is_(True)
            )
        ) or 0

    def _get_recent_render_jobs(self) -> list[RenderJobListItem]:
        jobs = self.db_session.scalars(
            select(db_models.RenderJob)
            .order_by(desc(db_models.RenderJob.created_at), desc(db_models.RenderJob.id))
            .limit(6)
            .options(
                selectinload(db_models.RenderJob.floor_plan_snapshot),
                selectinload(db_models.RenderJob.style_template),
                selectinload(db_models.RenderJob.scenes),
            )
        ).all()
        return [self._to_render_job_list_item_schema(job) for job in jobs]

    def _get_recent_leads(self) -> list[ConsultLead]:
        leads = self.db_session.scalars(
            select(db_models.ConsultLead)
            .order_by(desc(db_models.ConsultLead.created_at), desc(db_models.ConsultLead.id))
            .limit(6)
        ).all()
        return [self._to_lead_schema(lead) for lead in leads]

    def _to_render_job_list_item_schema(self, job: db_models.RenderJob) -> RenderJobListItem:
        completed_scene_count = sum(
            scene.status == RenderSceneStatus.SUCCEEDED.value for scene in job.scenes
        )
        failed_scene_count = sum(
            scene.status == RenderSceneStatus.FAILED.value for scene in job.scenes
        )
        return RenderJobListItem(
            id=job.id,
            status=RenderJobStatus(job.status),
            floor_plan_snapshot=self._to_floor_plan_snapshot_schema(job.floor_plan_snapshot),
            style_template=self._to_style_template_schema(job.style_template),
            completed_scene_count=completed_scene_count,
            failed_scene_count=failed_scene_count,
            failure_summary=job.failure_summary,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def _to_floor_plan_snapshot_schema(
        self,
        snapshot: db_models.FloorPlanSnapshot | None,
    ) -> FloorPlanSnapshot | None:
        if snapshot is None:
            return None
        return FloorPlanSnapshot(
            id=snapshot.id,
            source_plan_id=snapshot.source_plan_id,
            city=snapshot.city,
            community_name=snapshot.community_name,
            name=snapshot.name,
            area_square_meters=snapshot.area_square_meters,
            room_summary=snapshot.room_summary,
            raw_snapshot_url=snapshot.raw_snapshot_url,
        )

    def _to_style_template_schema(
        self,
        template: db_models.StyleTemplate | None,
    ) -> StyleTemplate | None:
        if template is None:
            return None
        return StyleTemplate(
            id=template.id,
            code=template.code,
            name=template.name,
            description=template.description,
            enabled=template.enabled,
            prompt_config=template.prompt_config,
        )

    def _to_lead_schema(self, lead: db_models.ConsultLead) -> ConsultLead:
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
