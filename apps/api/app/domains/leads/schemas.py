from pydantic import BaseModel, Field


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
    status: str = "new"


class SubmitConsultLeadResponse(ConsultLead):
    duplicated: bool = False
