from pydantic import BaseModel, Field


class MockWechatLoginRequest(BaseModel):
    openid: str = Field(min_length=1, examples=["mock-openid-001"])


class AuthSession(BaseModel):
    user_id: str
    session_token: str


class BindPhoneRequest(BaseModel):
    phone: str = Field(pattern=r"^1\d{10}$", examples=["13800000000"])


class CurrentUser(BaseModel):
    id: str
    openid: str
    phone: str | None = None
