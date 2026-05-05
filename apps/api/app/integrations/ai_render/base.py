from typing import Protocol

from pydantic import BaseModel


class AiRenderRequest(BaseModel):
    job_id: str
    scene_id: str
    room_type: str
    style_code: str


class AiRenderResult(BaseModel):
    image_url: str
    width: int
    height: int
    provider_request_id: str


class AiRenderError(Exception):
    pass


class AiRenderAdapter(Protocol):
    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        pass
