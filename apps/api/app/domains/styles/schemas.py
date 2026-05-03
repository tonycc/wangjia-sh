from pydantic import BaseModel


class StyleTemplate(BaseModel):
    id: str
    code: str
    name: str
    description: str
    enabled: bool
    prompt_config: dict


class UpdateStyleTemplateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    enabled: bool | None = None
    prompt_config: dict | None = None
