from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field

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
