from typing import Protocol

from pydantic import BaseModel, Field


class AiRenderControlMap(BaseModel):
    name: str
    url: str
    content_type: str
    size_bytes: int


class AiRenderRequest(BaseModel):
    job_id: str
    scene_id: str
    room_type: str
    style_code: str
    prompt: str = ""
    negative_prompt: str = ""
    control_image_bytes: bytes | None = None
    control_image_mime: str = "image/png"
    control_maps: list[AiRenderControlMap] = Field(default_factory=list)
    layout_constraints: list[str] = Field(default_factory=list)


class AiRenderResult(BaseModel):
    image_url: str
    image_bytes: bytes | None = None
    mime_type: str = "image/jpeg"
    width: int
    height: int
    provider_request_id: str


class AiRenderError(Exception):
    pass


class AiRenderAdapter(Protocol):
    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        pass
