from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

SupportStatus = Literal["pending", "replied", "closed"]
SupportAuthorKind = Literal["user", "staff"]


def _required_text(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("不能只包含空白")
    return stripped


class SupportRoleLabel(BaseModel):
    code: str
    name: str


class SupportMessageResponse(BaseModel):
    id: str
    author_kind: SupportAuthorKind
    author_display_name: str
    body: str
    created_at: datetime


class SupportTicketSummary(BaseModel):
    id: str
    subject: str
    status: SupportStatus
    submitter_user_id: str
    submitter_display_name: str
    roles: list[SupportRoleLabel]
    created_at: datetime
    updated_at: datetime


class SupportTicketDetail(SupportTicketSummary):
    messages: list[SupportMessageResponse]


class CreateSupportTicketRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("subject", "body")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _required_text(value)


class SupportMessageRequest(BaseModel):
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _required_text(value)
