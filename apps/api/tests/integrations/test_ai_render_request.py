from app.integrations.ai_render.base import AiRenderRequest


def test_ai_render_request_defaults_prompt_fields_to_empty() -> None:
    request = AiRenderRequest(
        job_id="job-1", scene_id="scene-1", room_type="主卧", style_code="modern_minimal"
    )
    assert request.prompt == ""
    assert request.negative_prompt == ""


def test_ai_render_request_accepts_prompt_fields() -> None:
    request = AiRenderRequest(
        job_id="job-1",
        scene_id="scene-1",
        room_type="主卧",
        style_code="modern_minimal",
        prompt="为主卧生成效果图。",
        negative_prompt="文字、水印",
    )
    assert request.prompt == "为主卧生成效果图。"
    assert request.negative_prompt == "文字、水印"
