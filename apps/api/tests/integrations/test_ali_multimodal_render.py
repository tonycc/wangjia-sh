import base64
import json
import socket
import traceback

import httpx
import pytest

from app.core.outbound_url import UnsafeOutboundUrlError
from app.integrations.ai_render.ali_multimodal import AliMultimodalRenderAdapter
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest
from app.integrations.ai_render.safe_http import MAX_IMAGE_BYTES, MAX_PROVIDER_JSON_BYTES


class TrackingStream(httpx.SyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks
        self.closed = False

    def __iter__(self):
        yield from self.chunks

    def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        ],
    )


def _request(**changes: object) -> AiRenderRequest:
    values: dict[str, object] = {
        "job_id": "job-1",
        "scene_id": "scene-1",
        "room_type": "living_room",
        "style_code": "modern_minimal",
        "prompt": "render this room",
    }
    values.update(changes)
    return AiRenderRequest(**values)


def _adapter(handler, *, size: str = "1024x1024") -> AliMultimodalRenderAdapter:
    return AliMultimodalRenderAdapter(
        api_key=" ‘ali-key’ ",
        endpoint_url="https://model.example/generation",
        model="wan2.6-image",
        size=size,
        timeout_seconds=30,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def _success_payload(*, usage: dict[str, object] | None = None) -> dict[str, object]:
    return {
        "request_id": "req-1",
        "output": {
            "choices": [
                {
                    "message": {
                        "content": [{"image": "https://assets.example/image.png"}]
                    }
                }
            ]
        },
        "usage": usage or {},
    }


def test_ali_adapter_sends_prompt_control_map_and_negative_prompt() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    from app.integrations.ai_render.base import AiRenderControlMap

    result = _adapter(handler).render_scene(
        _request(
            control_maps=[
                AiRenderControlMap(
                    name="whitebox", url="https://ctrl.example/whitebox.png",
                    content_type="image/png", size_bytes=4, role="whitebox",
                )
            ],
            negative_prompt="text, watermark",
        )
    )

    body = json.loads(captured[1].content)  # [0] 是 control_map 下载 GET,[1] 才是发包 POST
    content = body["input"]["messages"][0]["content"]
    # control_map 经下载内联为 base64 图(阶段 D:control_image_bytes 已删除)
    assert content == [
        {"image": "data:image/png;base64," + base64.b64encode(b"png").decode("ascii")},
        {
            "text": (
                "输入图角色（按发送顺序）：图1=白模结构控制图。"
                "render this room"
            )
        },
    ]
    assert body["parameters"] == {
        "size": "1024*1024",
        "n": 1,
        "negative_prompt": "text, watermark",
    }
    assert captured[1].headers["authorization"] == "Bearer ali-key"
    assert "authorization" not in captured[0].headers
    assert result.image_bytes == b"png"


def test_ali_adapter_accepts_dashscope_usage_size() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload(usage={"size": "1280*960"}))
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    result = _adapter(handler).render_scene(_request())

    assert (result.width, result.height) == (1280, 960)


def _adapter_with_extra(
    handler, extra: dict, *, model: str = "wan2.6-image"
) -> AliMultimodalRenderAdapter:
    return AliMultimodalRenderAdapter(
        api_key="ali-key", endpoint_url="https://model.example/generation",
        model=model, size="1024x1024", timeout_seconds=30,
        extra_parameters=extra,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_ali_adapter_merges_extra_parameters() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    _adapter_with_extra(handler, {"prompt_extend": False, "watermark": False}).render_scene(
        _request()
    )

    parameters = json.loads(captured[0].content)["parameters"]
    assert parameters["prompt_extend"] is False
    assert parameters["watermark"] is False
    assert parameters["size"] == "1024*1024"  # 内置键仍在


def test_ali_adapter_extra_parameters_override_builtin() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    _adapter_with_extra(handler, {"size": "1280*720"}).render_scene(_request())

    parameters = json.loads(captured[0].content)["parameters"]
    assert parameters["size"] == "1280*720"  # extra 覆盖内置 size


def test_frozen_request_size_overrides_model_and_extra_parameters() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    result = _adapter_with_extra(handler, {"size": "1280*1280"}).render_scene(
        _request(requested_output_size=(960, 1280))
    )

    parameters = json.loads(captured[0].content)["parameters"]
    assert parameters["size"] == "960*1280"
    assert (result.width, result.height) == (960, 1280)


def test_frozen_request_rejects_provider_output_size_mismatch() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(
                200,
                json=_success_payload(usage={"width": 1024, "height": 1024}),
            )
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    with pytest.raises(AiRenderError, match="frozen viewport contract"):
        _adapter(handler).render_scene(
            _request(requested_output_size=(960, 1280))
        )


def test_ali_adapter_echoes_configured_seed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    result = _adapter_with_extra(handler, {"seed": 12345}).render_scene(_request())

    assert result.seed == 12345  # OPT1-13 seed 遗留闭合(请求侧回显)


@pytest.mark.parametrize("model", ["wan2.7-image", "wan2.7-image-pro"])
def test_wan27_moves_negative_constraints_into_text(model: str) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    _adapter_with_extra(
        handler,
        {"negative_prompt": "杂乱陈设", "prompt_extend": True, "watermark": False},
        model=model,
    ).render_scene(_request(
        prompt="保持用户机位及家具外观。", negative_prompt="文字、水印、家具移位",
    ))

    body = json.loads(captured[0].content)
    assert body["parameters"] == {"size": "1024*1024", "n": 1, "watermark": False}
    content = body["input"]["messages"][0]["content"]
    assert len(content) == 1
    assert content[0]["text"] == (
        "保持用户机位及家具外观。\n禁止出现以下内容或变化：文字、水印、家具移位、杂乱陈设。"
    )


@pytest.mark.parametrize(
    "model",
    ["wan2.6-image", "qwen-image-2.0-pro", "qwen-image-2.0-pro-2026-04-22"],
)
def test_models_supporting_negative_prompt_keep_separate_constraints(model: str) -> None:
    adapter = _adapter_with_extra(
        lambda request: pytest.fail("payload without images must not make HTTP calls"),
        {"negative_prompt": "杂乱陈设", "prompt_extend": False, "temperature": 0.2},
        model=model,
    )

    body = adapter._request_payload(_request(negative_prompt="家具移位"))

    assert body["input"]["messages"][0]["content"] == [{"text": "render this room"}]
    assert body["parameters"] == {
        "size": "1024*1024", "n": 1,
        "negative_prompt": "家具移位、杂乱陈设", "prompt_extend": False,
    }


@pytest.mark.parametrize("model", ["wan2.7-image-pro", "wan2.6-image", "qwen-image-2.0-pro"])
def test_model_extras_cannot_change_single_scene_output_contract(model: str) -> None:
    adapter = _adapter_with_extra(
        lambda request: pytest.fail("payload without images must not make HTTP calls"),
        {
            "n": 4, "size": "2048*2048", "enable_sequential": True,
            "enable_interleave": True, "max_images": 12, "stream": True,
            "bbox_list": [[[0, 0, 100, 100]]], "control_strength": 0.8,
            "seed": 12345, "watermark": False,
        },
        model=model,
    )

    body = adapter._request_payload(_request(requested_output_size=(960, 1280)))

    assert body["parameters"] == {
        "size": "960*1280", "n": 1, "seed": 12345, "watermark": False,
    }


def test_unknown_model_uses_conservative_parameters_and_text_constraints() -> None:
    adapter = _adapter_with_extra(
        lambda request: pytest.fail("payload without images must not make HTTP calls"),
        {"seed": 123, "prompt_extend": True, "negative_prompt": "杂乱", "arbitrary": True},
        model="custom-image-model",
    )

    body = adapter._request_payload(_request(negative_prompt="家具移位"))

    assert body["parameters"] == {"size": "1024*1024", "n": 1}
    assert body["input"]["messages"][0]["content"][0]["text"].endswith(
        "禁止出现以下内容或变化：家具移位、杂乱。"
    )


def test_wan27_preserves_image_order_roles_and_fallback_prompt_with_constraints() -> None:
    from app.integrations.ai_render.base import AiRenderControlMap

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(
            200, headers={"content-type": "image/png"}, content=request.url.path.encode(),
        )

    adapter = _adapter_with_extra(handler, {}, model="wan2.7-image-pro")
    body = adapter._request_payload(_request(
        prompt="", negative_prompt="文字、水印",
        control_maps=[
            AiRenderControlMap(
                name=role, role=role, url=f"https://ctrl.example/{role}.png",
                content_type="image/png", size_bytes=4,
            )
            for role in ("whitebox", "appearance_ref")
        ],
    ))

    content = body["input"]["messages"][0]["content"]
    assert len(content) == 3
    for index, role in enumerate(("whitebox", "appearance_ref")):
        assert base64.b64decode(content[index]["image"].split(",", 1)[1]) == (
            f"/{role}.png".encode()
        )
    assert content[-1]["text"].startswith(
        "输入图角色（按发送顺序）：图1=白模结构控制图；图2=外观参考图。"
        "Create a realistic interior design render"
    )
    assert content[-1]["text"].endswith("禁止出现以下内容或变化：文字、水印。")
    assert "negative_prompt" not in body["parameters"]


def test_ali_adapter_passes_through_usage() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(
                200,
                json=_success_payload(usage={"width": 1024, "height": 1024, "image_count": 1}),
            )
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    result = _adapter(handler).render_scene(_request())

    assert result.usage_json == {"width": 1024, "height": 1024, "image_count": 1}


def test_ali_adapter_accepts_token_plan_width_height_usage() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(
                200,
                json=_success_payload(usage={"width": 1536, "height": 1024}),
            )
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"jpg")

    result = _adapter(handler).render_scene(_request())

    assert (result.width, result.height) == (1536, 1024)


def test_ali_adapter_rejects_missing_image_url() -> None:
    adapter = _adapter(
        lambda request: httpx.Response(
            200,
            json={
                "output": {
                    "choices": [{"message": {"content": [{"text": "refused"}]}}]
                }
            },
        )
    )

    with pytest.raises(AiRenderError, match="missing image URL"):
        adapter.render_scene(_request())


def test_ali_adapter_validates_download_url_before_get(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, **kwargs: [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("127.0.0.1" if host == "127.0.0.1" else "8.8.8.8", port),
            )
        ],
    )
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "output": {
                    "choices": [
                        {"message": {"content": [{"image": "https://127.0.0.1/x.png"}]}}
                    ]
                }
            },
        )

    with pytest.raises(UnsafeOutboundUrlError):
        _adapter(handler).render_scene(_request())

    assert [request.method for request in requests] == ["POST"]


@pytest.mark.parametrize("status_code", [302, 400, 500])
def test_ali_adapter_converts_generation_non_2xx_to_render_error(status_code: int) -> None:
    adapter = _adapter(lambda request: httpx.Response(status_code, text="provider error"))

    with pytest.raises(AiRenderError, match="generation failed"):
        adapter.render_scene(_request())


def test_ali_adapter_converts_bad_json_to_render_error() -> None:
    adapter = _adapter(
        lambda request: httpx.Response(
            200,
            content=b"not-json",
            headers={"content-type": "text/plain"},
        )
    )

    with pytest.raises(AiRenderError, match="invalid JSON"):
        adapter.render_scene(_request())


@pytest.mark.parametrize(
    ("headers", "content", "message"),
    [
        ({"content-type": "text/html"}, b"not an image", "non-image"),
        ({"content-type": "image/png"}, b"", "empty content"),
    ],
)
def test_ali_adapter_rejects_invalid_download(
    headers: dict[str, str], content: bytes, message: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(200, headers=headers, content=content)

    with pytest.raises(AiRenderError, match=message):
        _adapter(handler).render_scene(_request())


def test_ali_adapter_uses_fallback_prompt_size_and_scene_request_id() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.method == "POST":
            payload = _success_payload()
            payload.pop("request_id")
            return httpx.Response(200, json=payload)
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    result = _adapter(handler, size="2048x1024").render_scene(
        _request(
            prompt="",
            layout_constraints=["Keep the door", "Preserve the window"],
        )
    )

    body = json.loads(captured[0].content)
    prompt = body["input"]["messages"][0]["content"][0]["text"]
    assert "living room" in prompt
    assert "modern minimal" in prompt
    assert "Floor-plan constraints:" in prompt
    assert "1. Keep the door 2. Preserve the window" in prompt
    assert (result.width, result.height) == (2048, 1024)
    assert result.provider_request_id == "scene-1"


def test_ali_adapter_rejects_image_content_length_over_limit_and_closes() -> None:
    image_stream = TrackingStream([b"not-read"])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(
            200,
            headers={
                "content-type": "image/png",
                "content-length": str(MAX_IMAGE_BYTES + 1),
            },
            stream=image_stream,
        )

    with pytest.raises(AiRenderError, match="exceeds size limit"):
        _adapter(handler).render_scene(_request())

    assert image_stream.closed is True


def test_ali_adapter_rejects_chunked_provider_json_over_limit_and_closes() -> None:
    json_stream = TrackingStream([b"x" * MAX_PROVIDER_JSON_BYTES, b"x"])
    adapter = _adapter(lambda request: httpx.Response(200, stream=json_stream))

    with pytest.raises(AiRenderError, match="exceeds size limit"):
        adapter.render_scene(_request())

    assert json_stream.closed is True


def test_ali_adapter_redacts_upstream_error_body() -> None:
    secret = "sk-sensitive-upstream-body"
    adapter = _adapter(lambda request: httpx.Response(401, text=secret))

    with pytest.raises(AiRenderError) as captured:
        adapter.render_scene(_request())

    assert "401" in str(captured.value)
    assert secret not in str(captured.value)


def test_ali_adapter_converts_network_error_without_leaking_url() -> None:
    secret = "secret-query-value"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed {request.url}?token={secret}", request=request)

    adapter = _adapter(handler)

    with pytest.raises(AiRenderError) as captured:
        adapter.render_scene(_request())

    formatted = "".join(traceback.format_exception(captured.value))
    assert captured.value.__cause__ is None
    assert captured.value.__suppress_context__ is True
    assert secret not in str(captured.value)
    assert "model.example" not in str(captured.value)
    assert secret not in formatted


def test_ali_download_suppresses_sensitive_network_exception_chain() -> None:
    secret = "secret-query-value"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        raise httpx.ReadError(
            f"failed https://assets.example/image.png?token={secret}",
            request=request,
        )

    adapter = _adapter(handler)

    with pytest.raises(AiRenderError) as captured:
        adapter.render_scene(_request())

    formatted = "".join(traceback.format_exception(captured.value))
    assert captured.value.__cause__ is None
    assert captured.value.__suppress_context__ is True
    assert secret not in formatted


def test_ali_adapter_only_closes_owned_client(monkeypatch: pytest.MonkeyPatch) -> None:
    owned_client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200)))
    owned_close_calls = 0
    injected_close_calls = 0
    original_owned_close = owned_client.close

    def close_owned() -> None:
        nonlocal owned_close_calls
        owned_close_calls += 1
        original_owned_close()

    monkeypatch.setattr(owned_client, "close", close_owned)
    monkeypatch.setattr(
        "app.integrations.ai_render.ali_multimodal.build_safe_http_client",
        lambda **kwargs: owned_client,
    )
    owned = AliMultimodalRenderAdapter(
        api_key="key",
        endpoint_url="https://model.example/generation",
        model="model",
        size="1K",
        timeout_seconds=1,
    )
    injected_client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200))
    )
    original_injected_close = injected_client.close

    def close_injected() -> None:
        nonlocal injected_close_calls
        injected_close_calls += 1
        original_injected_close()

    monkeypatch.setattr(injected_client, "close", close_injected)
    injected = AliMultimodalRenderAdapter(
        api_key="key",
        endpoint_url="https://model.example/generation",
        model="model",
        size="1K",
        timeout_seconds=1,
        client=injected_client,
    )

    owned.close()
    injected.close()

    assert owned_close_calls == 1
    assert injected_close_calls == 0
    injected_client.close = original_injected_close
    injected_client.close()


@pytest.mark.parametrize("overflow", [False, True])
def test_wan27_validates_final_text_budget_before_any_network(overflow: bool) -> None:
    from app.integrations.ai_render.base import AiRenderControlMap

    calls = []
    adapter = _adapter_with_extra(
        lambda request: calls.append(request), {}, model="wan2.7-image-pro",
    )
    request = _request(
        negative_prompt="禁止移动家具",
        control_maps=[AiRenderControlMap(
            name="whitebox", role="whitebox", url="https://ctrl.example/image.png",
            content_type="image/png", size_bytes=3,
        )],
    )
    # 先用本地图片计算角色前缀和负面约束的预算，不进行网络请求。
    adapter._download = lambda _: (b"png", "image/png")
    baseline = adapter._request_payload(request)["input"]["messages"][0]["content"][-1]["text"]
    request = request.model_copy(update={
        "prompt": "柔" * (5000 - len(baseline) + len(request.prompt) + int(overflow)),
    })
    if overflow:
        adapter._download = lambda _: pytest.fail("oversize input must not download images")
        with pytest.raises(AiRenderError, match="5001.*5000"):
            adapter.render_scene(request)
    else:
        body = adapter._request_payload(request)
        assert len(body["input"]["messages"][0]["content"][-1]["text"]) == 5000
    assert calls == []


def test_qwen_rejects_combined_negative_prompt_over_budget() -> None:
    adapter = _adapter_with_extra(
        lambda _: pytest.fail("must reject before HTTP"),
        {"negative_prompt": "乙" * 100}, model="qwen-image-2.0-pro",
    )
    with pytest.raises(AiRenderError, match="负面提示词超过 500"):
        adapter.render_scene(_request(negative_prompt="甲" * 400))


@pytest.mark.parametrize("status", [200, 400])
def test_effective_request_is_recorded_before_provider_call(status: int) -> None:
    from app.integrations.ai_render.base import AiRenderControlMap

    recorded = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            body = json.loads(request.content)
            assert len(recorded) == 1
            assert recorded[0]["prompt"] == body["input"]["messages"][0]["content"][-1]["text"]
            assert recorded[0]["parameters"] == body["parameters"]
            return httpx.Response(status, json=_success_payload())
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    adapter = _adapter_with_extra(
        handler, {"n": 4, "prompt_extend": False}, model="wan2.7-image-pro",
    )
    request = _request(
        negative_prompt="不要移动家具", on_provider_request_prepared=recorded.append,
        requested_output_size=(960, 1280),
        control_maps=[AiRenderControlMap(
            name="whitebox", role="whitebox", url="https://ctrl.example/image.png?signature=test",
            content_type="image/png", size_bytes=3,
        )],
    )
    if status == 400:
        with pytest.raises(AiRenderError, match="status 400"):
            adapter.render_scene(request)
    else:
        adapter.render_scene(request)
    assert recorded[0]["parameters"] == {"size": "960*1280", "n": 1}
    assert recorded[0]["transform_version"] == "ali-multimodal-request-v1"
    assert recorded[0]["prompt"].endswith("禁止出现以下内容或变化：不要移动家具。")
    assert recorded[0]["image_roles"] == ["whitebox"]
    assert "signature=" not in json.dumps(recorded)
    assert "base64" not in json.dumps(recorded)
    assert "ali-key" not in json.dumps(recorded)
    assert "on_provider_request_prepared" not in request.model_dump()


def test_failed_request_recording_prevents_provider_submission() -> None:
    def fail_recording(_data):
        raise RuntimeError("storage unavailable")

    adapter = _adapter_with_extra(
        lambda _: pytest.fail("must not submit without request record"),
        {}, model="wan2.7-image-pro",
    )
    with pytest.raises(RuntimeError, match="storage unavailable"):
        adapter.render_scene(_request(on_provider_request_prepared=fail_recording))
