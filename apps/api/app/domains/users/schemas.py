from datetime import datetime

from pydantic import BaseModel, Field

from app.domains.leads.schemas import ConsultLead
from app.domains.quotas.schemas import QuotaSummary
from app.domains.rendering.schemas import RenderJobListItem


class WechatLoginRequest(BaseModel):
    code: str = Field(min_length=1, examples=["login-code-001"])


class AuthSession(BaseModel):
    user_id: str
    session_token: str
    phone_bound: bool = False


class WechatPhoneBindRequest(BaseModel):
    code: str = Field(min_length=1, examples=["phone-code-001"])


class CurrentUser(BaseModel):
    id: str
    openid: str
    phone: str | None = None


class UserListItem(BaseModel):
    id: str
    # 从 C 端网站注册的用户没有 openid。
    openid: str | None = None
    phone: str | None = None
    created_at: datetime
    updated_at: datetime


class UserSearchRequest(BaseModel):
    keyword: str = Field(default="", max_length=128)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class UserPage(BaseModel):
    items: list[UserListItem]
    total: int
    page: int
    page_size: int


class UserDetail(BaseModel):
    id: str
    openid: str | None = None
    phone: str | None = None
    phone_bound: bool
    quota: QuotaSummary
    recent_render_jobs: list[RenderJobListItem] = Field(default_factory=list)
    recent_leads: list[ConsultLead] = Field(default_factory=list)
