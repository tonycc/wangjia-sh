import unicodedata
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field, field_validator

from app.domains.floorplans.room_surfaces import RoomCeiling
from app.domains.plan_documents.schemas import PlanDocument

# 只支持中国大陆手机号。
MainlandPhone = Annotated[str, Field(pattern=r"^1[3-9][0-9]{9}$", examples=["13800138000"])]
SmsCode = Annotated[str, Field(pattern=r"^[0-9]{6}$", examples=["123456"])]


class SmsCodePurpose(StrEnum):
    LOGIN = "login"
    DELETE_ACCOUNT = "delete_account"


class SmsCodeRequest(BaseModel):
    phone: MainlandPhone
    purpose: SmsCodePurpose = SmsCodePurpose.LOGIN
    captcha_ticket: str = Field(min_length=1, max_length=2048)
    captcha_randstr: str = Field(min_length=1, max_length=128)


class CaptchaConfig(BaseModel):
    # 腾讯云验证码的公开 AppId；为空表示本地环境，不做人机验证。
    app_id: int | None


class SmsCodeSent(BaseModel):
    resend_after_seconds: int
    expires_in_seconds: int


class PhoneCodeRequest(BaseModel):
    phone: MainlandPhone
    code: SmsCode


class PlanWebUser(BaseModel):
    id: str
    # 打码后的登录手机号；在小程序换绑过其他号码时为空。
    phone: str | None = None


class PlanWebFloorPlan(BaseModel):
    """户型摘要；不含原始数据的存储地址。"""

    source_plan_id: str
    city: str
    community_name: str
    name: str
    area_square_meters: float
    room_summary: str


class PlanWebStructureSnapshot(BaseModel):
    id: str
    floor_plan_snapshot_id: str
    rooms: list[dict]
    walls: list[dict]
    openings: list[dict]
    element_mesh_summary: list[dict]
    room_ceilings: list[RoomCeiling] | None = None


class PlanWebImportedFloorPlan(BaseModel):
    floor_plan: PlanWebFloorPlan
    structure_snapshot: PlanWebStructureSnapshot


class SaveUserPlanRequest(BaseModel):
    # 上次打开或保存时的版本；新建时为空。
    expected_version: int | None = Field(default=None, ge=1)
    document: PlanDocument

    @field_validator("document")
    @classmethod
    def _printable_name(cls, document: PlanDocument) -> PlanDocument:
        # 名称另存为文本列，Postgres 不接受空字符。
        if any(unicodedata.category(char) == "Cc" for char in document.name):
            raise ValueError("方案名不能包含控制字符")
        return document


class UserPlanSaved(BaseModel):
    id: str
    version: int
    updated_at: datetime


class UserPlanView(UserPlanSaved):
    created_at: datetime
    floor_plan: PlanWebFloorPlan
    document: PlanDocument


class UserPlanPage(BaseModel):
    items: list[UserPlanView]
    total: int
    page: int
    page_size: int
