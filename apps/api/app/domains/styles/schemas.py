from enum import StrEnum

from pydantic import BaseModel


class StyleCode(StrEnum):
    MODERN_MINIMAL = "modern_minimal"
    WARM_WOOD = "warm_wood"
    LIGHT_LUXURY = "light_luxury"


class StyleTemplate(BaseModel):
    id: str
    code: StyleCode
    name: str
    description: str
    enabled: bool
    prompt_config: dict


class UpdateStyleTemplateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    enabled: bool | None = None
    prompt_config: dict | None = None
