from app.integrations.ai_render.base import (
    AiRenderError,
    AiRenderRequest,
    AiRenderResult,
)


class MockAiRenderAdapter:
    def __init__(self, failing_room_types: set[str] | None = None) -> None:
        self.failing_room_types = failing_room_types or set()

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        if request.room_type in self.failing_room_types:
            raise AiRenderError(f"mock render failed for {request.room_type}")

        return AiRenderResult(
            image_url=f"mock://render-jobs/{request.job_id}/scenes/{request.scene_id}.jpg",
            width=1024,
            height=768,
            provider_request_id=f"mock-{request.job_id}-{request.scene_id}",
        )
