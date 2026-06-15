from app.core.storage import StorageObject
from app.domains.floorplans.colored_preview_service import ColoredPreviewService
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.integrations.ai_render.base import AiRenderRequest, AiRenderResult


class _Adapter:
    def __init__(self) -> None:
        self.requests: list[AiRenderRequest] = []

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        self.requests.append(request)
        return AiRenderResult(
            image_url="wanxiang://x",
            image_bytes=b"colored-png",
            mime_type="image/png",
            width=1280,
            height=1280,
            provider_request_id="r",
        )


class _Storage:
    def put_bytes(self, path: str, content_type: str, data: bytes) -> StorageObject:
        return StorageObject(
            path=path,
            url=f"http://assets.test/{path}",
            content_type=content_type,
            size_bytes=len(data),
        )

    def put_json(self, path: str, data: object) -> StorageObject:
        raise AssertionError("unused")

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"http://assets.test/{path}"


def _model() -> SpatialModel:
    room = RoomGeometry(
        id="843",
        name="客厅",
        room_type="living_room",
        area=20.0,
        polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 3000), Point2D(0, 3000)],
    )
    return SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[])


def test_generate_returns_image_url_canvas_and_overlay() -> None:
    adapter = _Adapter()
    service = ColoredPreviewService(
        spatial_model_provider=lambda plan_id: _model(),
        renderer=adapter,
        storage=_Storage(),
        canvas_size=512,
    )
    result = service.generate(
        "plan-1",
        style_name="侘寂原木",
        style_prompt_config={"style_keywords": ["原木", "侘寂"], "material_keywords": ["木饰面"]},
        room_name_overrides={"843": "次卧"},
    )

    assert result["image_url"] == "http://assets.test/floorplans/plan-1/colored-preview.png"
    assert result["canvas"] == {"width": 512, "height": 512}
    # overlay uses the user's room name override, not the raw mesh name "客厅"
    assert [r["name"] for r in result["overlay"]["rooms"]] == ["次卧"]
    # the adapter was given the lineart as a no-text, style-aware control image
    req = adapter.requests[0]
    assert req.control_image_bytes is not None
    assert "不要" in req.prompt and "文字" in req.prompt  # no-text instruction
    assert "侘寂原木" in req.prompt  # style name woven in
    assert "原木" in req.prompt and "木饰面" in req.prompt  # style + material keywords
    # room-accurate prompt: the real (overridden) room, single-room forbids internal walls
    assert "次卧" in req.prompt
    assert "隔墙" in req.prompt
    # furniture plan injected (consistency with renders)
    assert "次卧家具布置" in req.prompt
    assert "床" in req.prompt and "衣柜" in req.prompt
