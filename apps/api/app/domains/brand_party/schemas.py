from datetime import datetime

from pydantic import BaseModel, Field


class BrandPartyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    region: str | None = Field(default=None, max_length=128)
    contact_name: str = Field(min_length=1, max_length=64)
    contact_phone: str = Field(min_length=11, max_length=32)
    description: str | None = None
    account_name: str = Field(min_length=1, max_length=128)
    account: str = Field(min_length=1, max_length=255)
    password: str | None = Field(default=None, max_length=128)


class BrandPartyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    region: str | None = Field(default=None, max_length=128)
    contact_name: str | None = Field(default=None, min_length=1, max_length=64)
    contact_phone: str | None = Field(default=None, min_length=11, max_length=32)
    description: str | None = None


class BrandPartyAccountCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=128)
    account: str = Field(min_length=1, max_length=255)
    password: str | None = Field(default=None, max_length=128)


class BrandPartyAccountResponse(BaseModel):
    id: str
    display_name: str | None
    account: str
    status: str
    last_login_at: datetime | None = None


class BrandPartyResponse(BaseModel):
    id: str
    name: str
    region: str | None
    contact_name: str | None
    contact_phone: str | None
    description: str | None
    status: str
    primary_account: str | None
    created_at: datetime


class BrandPartyDetailResponse(BrandPartyResponse):
    accounts: list[BrandPartyAccountResponse]


class BrandPartyCreatedResponse(BrandPartyDetailResponse):
    initial_password: str


class BrandPartyAccountCreatedResponse(BrandPartyAccountResponse):
    initial_password: str


class PasswordResetResponse(BaseModel):
    initial_password: str
