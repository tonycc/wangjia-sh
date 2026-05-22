from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

LeadStatus = Literal["new", "contacted", "invalid", "closed"]


class CreateConsultLeadRequest(BaseModel):
    phone: str = Field(pattern=r"^1\d{10}$", examples=["13800000000"])
    contact_name: str = Field(min_length=1)
    city: str = Field(min_length=1)
    note: str | None = None


class ConsultLead(BaseModel):
    id: str
    user_id: str
    render_job_id: str
    plan_snapshot_id: str
    style_template_id: str
    phone: str
    contact_name: str
    city: str
    note: str | None = None
    status: LeadStatus = "new"


class ConsultLeadFollowUp(BaseModel):
    id: str
    tenant_id: str
    lead_id: str
    operator_id: str
    status: LeadStatus
    note: str | None = None
    created_at: datetime


class ConsultLeadDetail(ConsultLead):
    followups: list[ConsultLeadFollowUp] = Field(default_factory=list)


class UpdateConsultLeadRequest(BaseModel):
    status: LeadStatus | None = None
    follow_up_note: str | None = Field(default=None, max_length=1000)

    @field_validator("follow_up_note")
    @classmethod
    def strip_follow_up_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("follow_up_note must not be blank")
        return stripped

    @model_validator(mode="after")
    def require_status_or_follow_up_note(self) -> "UpdateConsultLeadRequest":
        if self.status is None and self.follow_up_note is None:
            raise ValueError("status or follow_up_note is required")
        return self


class SubmitConsultLeadResponse(ConsultLead):
    duplicated: bool = False
