import base64
import json
import socket

import httpx
import pytest

from app.integrations.ai_render.ali_multimodal import AliMultimodalRenderAdapter
from app.integrations.ai_render.base import AiRenderControlMap, AiRenderRequest


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        ],
    )


def _control_map(name: str, url: str, role: str) -> AiRenderControlMap:
    return AiRenderControlMap(
        name=name,
        url=url,
        content_type="image/png",
        size_bytes=3,
        role=role,
    )


def _request(**changes: object) -> AiRenderRequest:
    values: dict[str, object] = {
        "job_id": "job-1",
        "scene_id": "scene-1",
        "room_type": "living_room",
        "style_code": "modern_minimal",
        "prompt": "按图1白模、图2语义、图3风格渲染",
    }
    values.update(changes)
    return AiRenderRequest(**values)


def _adapter(handler, **kwargs: object) -> AliMultimodalRenderAdapter:
    options: dict[str, object] = {
        "api_key": "ali-key",
        "endpoint_url": "https://model.example/generation",
        "model": "wan2.7-image-pro",
        "size": "2048x2048",
        "timeout_seconds": 30,
        "client": httpx.Client(transport=httpx.MockTransport(handler)),
    }
    options.update(kwargs)
    return AliMultimodalRenderAdapter(**options)  # type: ignore[arg-type]


def _success_payload() -> dict[str, object]:
    return {
        "request_id": "req-1",
        "output": {
            "choices": [
                {"message": {"content": [{"image": "https://assets.example/out.png"}]}}
            ]
        },
        "usage": {},
    }


_CONTROL_IMAGES = {
    "https://ctrl.example/whitebox.png": b"wb",
    "https://ctrl.example/semantic.png": b"sm",
    "https://ctrl.example/style.png": b"st",
}


def _multi_image_handler(captured: list[httpx.Request]):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            captured.append(request)
            return httpx.Response(200, json=_success_payload())
        url = str(request.url)
        return httpx.Response(
            200,
            headers={"content-type": "image/png"},
            content=_CONTROL_IMAGES.get(url, b"out"),
        )

    return handler


def test_multi_control_maps_ordered_content() -> None:
    captured: list[httpx.Request] = []
    adapter = _adapter(_multi_image_handler(captured))

    adapter.render_scene(
        _request(
            control_maps=[
                _control_map("whitebox", "https://ctrl.example/whitebox.png", "whitebox"),
                _control_map("semantic", "https://ctrl.example/semantic.png", "semantic"),
                _control_map("style", "https://ctrl.example/style.png", "style_ref"),
            ]
        )
    )

    body = json.loads(captured[0].content)
    content = body["input"]["messages"][0]["content"]
    expected = [
        {"image": "data:image/png;base64," + base64.b64encode(b"wb").decode("ascii")},
        {"image": "data:image/png;base64," + base64.b64encode(b"sm").decode("ascii")},
        {"image": "data:image/png;base64," + base64.b64encode(b"st").decode("ascii")},
        {"text": "按图1白模、图2语义、图3风格渲染"},
    ]
    assert content == expected


def test_control_maps_take_precedence_over_single_control_image() -> None:
    captured: list[httpx.Request] = []
    adapter = _adapter(_multi_image_handler(captured))

    adapter.render_scene(
        _request(
            control_image_bytes=b"legacy-single",
            control_maps=[
                _control_map("whitebox", "https://ctrl.example/whitebox.png", "whitebox"),
            ],
        )
    )

    content = json.loads(captured[0].content)["input"]["messages"][0]["content"]
    images = [item["image"] for item in content if "image" in item]
    assert images == [
        "data:image/png;base64," + base64.b64encode(b"wb").decode("ascii")
    ]


def test_bbox_list_passthrough_to_parameters() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            captured.append(request)
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"wb")

    adapter = _adapter(handler)
    adapter.render_scene(
        _request(
            control_maps=[
                _control_map("whitebox", "https://ctrl.example/whitebox.png", "whitebox"),
            ],
            extra_edit_parameters={"bbox_list": [[], [100, 120, 460, 380]]},
        )
    )

    parameters = json.loads(captured[0].content)["parameters"]
    assert parameters["bbox_list"] == [[], [100, 120, 460, 380]]
