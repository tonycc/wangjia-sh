from __future__ import annotations

from pydantic import BaseModel

from app.domains.leads.schemas import ConsultLead
from app.domains.rendering.schemas import RenderJob


class DashboardSummary(BaseModel):
    task_counts: dict[str, int]
    failed_scene_count: int
    enabled_style_count: int
    lead_counts: dict[str, int]
    api_health: dict[str, str]
    recent_render_jobs: list[RenderJob]
    recent_leads: list[ConsultLead]
