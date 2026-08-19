import base64
import json
import socket

import httpx
import pytest

from app.domains.rendering.recovery_contracts import RepairRegionV1
from app.domains.rendering.repair import build_typed_repair_request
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
        {
            "text": (
                "输入图角色（按发送顺序）：图1=白模结构控制图；"
                "图2=语义分区控制图；图3=风格参考图。"
                "按图1白模、图2语义、图3风格渲染"
            )
        },
    ]
    assert content == expected


def _typed_repair() -> object:
    region = RepairRegionV1(
        target_object_id="slot-sofa-1",
        source="instance_expected",
        source_asset_content_hash="a" * 64,
        normalized_bbox=(100 / 2048, 120 / 2048, 460 / 2048, 380 / 2048),
        pixel_bbox=(100, 120, 460, 380),
        source_width=2048,
        source_height=2048,
        padding_policy_version="repair-padding-v1",
    )
    return build_typed_repair_request(
        source_asset_content_hash="a" * 64,
        region=region,
        object_name="三人沙发",
        model_config_hash="b" * 64,
    )


def test_typed_repair_emits_single_image_three_layer_bbox_list() -> None:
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
            repair=_typed_repair(),
        )
    )

    parameters = json.loads(captured[0].content)["parameters"]
    # 业务层只交付类型化 repair 请求；适配器边界转为已验证的单图三层 bbox_list，
    # 且不发送 mask/seed/实例图。
    assert parameters["bbox_list"] == [[[100, 120, 460, 380]]]
    assert "mask" not in parameters
    assert "seed" not in parameters
    assert "instance_map" not in parameters


def test_main_generate_payload_omits_bbox_list() -> None:
    captured: list[httpx.Request] = []
    adapter = _adapter(_multi_image_handler(captured))
    adapter.render_scene(
        _request(
            control_maps=[
                _control_map("whitebox", "https://ctrl.example/whitebox.png", "whitebox"),
                _control_map("semantic", "https://ctrl.example/semantic.png", "semantic"),
            ]
        )
    )
    parameters = json.loads(captured[0].content)["parameters"]
    assert "bbox_list" not in parameters
