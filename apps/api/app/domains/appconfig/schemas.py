from pydantic import BaseModel


class AppConfig(BaseModel):
    """Public, non-sensitive runtime flags the miniapp reads to toggle UI entries."""

    consult_lead_enabled: bool
    render_space_plan_enabled: bool
