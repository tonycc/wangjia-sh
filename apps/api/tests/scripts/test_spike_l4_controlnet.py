import argparse
import json
import types
from pathlib import Path

import pytest

from scripts.spike_l4_controlnet import (
    DEFAULT_SCENES,
    _resolve_liblib_credentials,
    build_payload,
    parse_scene_specs,
    render_control,
    room_prompt,
    run_scene,
    sign_query,
    source_image_value,
    url_map_key,
)


def _fake_scalars(items):
    return types.SimpleNamespace(all=lambda: items)


def test_sign_query_deterministic_urlsafe_no_padding() -> None:
    first = sign_query("/api/generate/webui/text2img", "sk", timestamp="123", nonce="abc")
    second = sign_query("/api/generate/webui/text2img", "sk", timestamp="123", nonce="abc")
    assert first == second  # 固定 ts/nonce 下确定性
    assert first["Timestamp"] == "123" and first["SignatureNonce"] == "abc"
    signature = first["Signature"]
    assert "=" not in signature  # 去填充
    assert len(signature) == 27  # SHA1 20 字节 → base64 28 字符去 1 个 =
    # urlsafe 字符集(+/ → -_)
    assert all(c.isalnum() or c in "-_" for c in signature)
    # uri 变化 → 签名变化
    other = sign_query("/api/generate/webui/status", "sk", timestamp="123", nonce="abc")
    assert other["Signature"] != signature


def test_resolve_liblib_credentials_reads_and_splits(monkeypatch) -> None:
    # --use-default-model:从 DB liblib_ultra 模型读密文 → 解密 → 拆 AK:SK(凭据不上命令行)
    ent = types.SimpleNamespace(name="Liblib", is_default=False, api_key_ciphertext="cipher")
    session = types.SimpleNamespace(
        scalars=lambda stmt: _fake_scalars([ent]), close=lambda: None,
    )
    monkeypatch.setattr("app.db.session.SessionLocal", lambda: session)
    monkeypatch.setattr("app.core.secret_crypto.decrypt", lambda token: "myAK:mySK")
    assert _resolve_liblib_credentials("t", None) == ("myAK", "mySK")


def test_resolve_liblib_credentials_none_raises(monkeypatch) -> None:
    session = types.SimpleNamespace(
        scalars=lambda stmt: _fake_scalars([]), close=lambda: None,
    )
    monkeypatch.setattr("app.db.session.SessionLocal", lambda: session)
    with pytest.raises(SystemExit, match="未找到 liblib_ultra"):
        _resolve_liblib_credentials("t", None)


def test_url_map_key_includes_furniture_variant() -> None:
    base = argparse.Namespace(furniture_style="none")
    foot = argparse.Namespace(furniture_style="footprint")
    assert url_map_key(base, "a", "1") == "a:1"             # 无变体:向后兼容 OPT4-2
    assert url_map_key(foot, "a", "1") == "a:1:footprint"   # 变体入键,三档各自 URL


def test_parse_scene_specs_default_three_anchors() -> None:
    specs = parse_scene_specs(DEFAULT_SCENES)
    assert specs == [
        ("cache-l-3r-01", "22"),
        ("cache-l-8r-02", "342"),
        ("cache-x-11r-05", "107"),
    ]


def test_parse_scene_specs_rejects_malformed() -> None:
    with pytest.raises(ValueError, match="alias:room_id"):
        parse_scene_specs("no-room-id")


def test_source_image_value_datauri_and_raw() -> None:
    png = b"\x89PNG\r\n\x1a\n"
    datauri = source_image_value(png)
    assert datauri.startswith("data:image/png;base64,")
    raw = source_image_value(png, raw_b64=True)
    assert not raw.startswith("data:")
    assert datauri.endswith(raw)


def test_build_payload_controlnet_unit_and_lora() -> None:
    payload = build_payload(
        template_uuid="tpl", checkpoint="ckpt", prompt="p", source_image="img",
        control_model="cn-model", control_weight=0.8, width=1280, height=1280,
        seed=42, steps=30, cfg_scale=7.0, sampler=15, control_mode=2,
        lora="lora-1", lora_weight=0.7,
    )
    assert payload["templateUuid"] == "tpl"
    params = payload["generateParams"]
    assert params["checkPointId"] == "ckpt" and params["seed"] == 42
    assert params["additionalNetwork"] == [{"modelId": "lora-1", "weight": 0.7}]
    unit = params["controlNet"][0]
    # 关键:preprocessor=0(None,直喂线稿)、controlWeight 透传、ControlNet 优先
    assert unit["preprocessor"] == 0
    assert unit["controlWeight"] == 0.8
    assert unit["controlMode"] == 2
    assert unit["model"] == "cn-model" and unit["sourceImage"] == "img"
    # 无 LoRA 时不带 additionalNetwork 键
    bare = build_payload(
        template_uuid="tpl", checkpoint="ckpt", prompt="p", source_image="img",
        control_model="cn-model", control_weight=1.0, width=64, height=64,
        seed=1, steps=20, cfg_scale=7.0, sampler=15, control_mode=0,
    )
    assert "additionalNetwork" not in bare["generateParams"]


def test_room_prompt_maps_known_types_and_falls_back() -> None:
    assert "living room" in room_prompt("living_room", None)
    assert "主卧" in room_prompt("unknown_type", "主卧")
    assert "room" in room_prompt(None, None)


def test_render_control_anchor_scene_yields_png() -> None:
    png, prompt = render_control("cache-l-3r-01", "22", 320, 320)
    assert png.startswith(b"\x89PNG")
    assert prompt  # room_type/name 至少落到兜底 label


def test_scene_prompt_lists_visible_openings() -> None:
    # 客厅锚点(3 门):prompt 须含开口数量摘要与方位短语(对齐生产图文一致设计)
    from scripts.spike_l4_controlnet import _target_room, scene_prompt

    model, room = _target_room("cache-l-8r-02", "342")
    prompt = scene_prompt(model, room, 1280, 1280)
    assert "exactly 3 wall openings" in prompt
    assert "doorway" in prompt
    assert "do not add or remove" in prompt


def test_run_scene_with_mocked_http(tmp_path, monkeypatch) -> None:
    from scripts import spike_l4_controlnet as spike

    calls: list[str] = []

    def fake_post_json(client, url, payload):
        calls.append(url)
        if spike.TEXT2IMG_URI in url:
            # 提交:校验 controlNet 单元确实带 base64 sourceImage
            unit = payload["generateParams"]["controlNet"][0]
            assert unit["sourceImage"].startswith("data:image/png;base64,")
            return {"generateUuid": "uuid-1"}
        return {
            "generateStatus": 5, "generateMsg": "", "pointsCost": 3,
            "accountBalance": 497,
            "images": [{"imageUrl": "https://cdn/img.png", "seed": 7, "auditStatus": 3}],
        }

    monkeypatch.setattr(spike, "_post_json", fake_post_json)
    monkeypatch.setattr(spike, "download_image", lambda client, url: b"\x89PNGfake")

    args = argparse.Namespace(
        api="webui", access_key="ak", secret_key="sk", template="tpl", checkpoint="ckpt",
        control_model="cn", lora="", lora_weight=0.8, width=320, height=320,
        seed=42, steps=20, cfg=7.0, sampler=15, control_mode=2, preprocessor=0,
        control_end_step=1.0, poll_interval=0.0, timeout=5.0, b64_raw=False,
    )
    probe = run_scene(
        None, args, tmp_path, "cache-l-3r-01", "22", 1.0, url_map={}
    )
    assert probe["generate_status"] == 5
    assert probe["points_cost"] == 3
    assert probe["images"][0]["seed"] == 7
    assert Path(probe["images"][0]["path"]).read_bytes() == b"\x89PNGfake"
    assert (tmp_path / "cache-l-3r-01-r22-control.png").exists()
    assert len(calls) == 2  # 提交 1 次 + 轮询 1 次即终态


def test_run_scene_prefers_url_map(tmp_path, monkeypatch) -> None:
    from scripts import spike_l4_controlnet as spike

    def fake_post_json(client, url, payload):
        if spike.TEXT2IMG_URI in url:
            unit = payload["generateParams"]["controlNet"][0]
            assert unit["sourceImage"] == "https://oss/control.png"
            return {"generateUuid": "uuid-2"}
        return {"generateStatus": 5, "images": []}

    monkeypatch.setattr(spike, "_post_json", fake_post_json)
    args = argparse.Namespace(
        api="webui", access_key="ak", secret_key="sk", template="tpl", checkpoint="ckpt",
        control_model="cn", lora="", lora_weight=0.8, width=320, height=320,
        seed=42, steps=20, cfg=7.0, sampler=15, control_mode=2, preprocessor=0,
        control_end_step=1.0, poll_interval=0.0, timeout=5.0, b64_raw=False,
    )
    probe = run_scene(
        None, args, tmp_path, "cache-l-3r-01", "22", 0.8,
        url_map={"cache-l-3r-01:22": "https://oss/control.png"},
    )
    assert probe["generate_status"] == 5


def test_build_ultra_payload_shape() -> None:
    from scripts.spike_l4_controlnet import build_ultra_payload

    payload = build_ultra_payload(
        template_uuid="tpl-ultra", prompt="p", control_image="img",
        control_type="line", width=1280, height=1280,
    )
    assert payload["templateUuid"] == "tpl-ultra"
    params = payload["generateParams"]
    assert params["imageSize"] == {"width": 1280, "height": 1280}
    assert params["controlnet"] == {"controlType": "line", "controlImage": "img"}
    assert params["imgCount"] == 1


def test_run_scene_ultra_mode_hits_ultra_endpoint(tmp_path, monkeypatch) -> None:
    from scripts import spike_l4_controlnet as spike

    def fake_post_json(client, url, payload):
        if spike.ULTRA_URI in url:
            # ultra 简参:controlnet 对象 + 无 checkPointId
            assert "checkPointId" not in payload["generateParams"]
            unit = payload["generateParams"]["controlnet"]
            assert unit["controlType"] == "line"
            assert unit["controlImage"].startswith("data:image/png;base64,")
            return {"generateUuid": "uuid-ultra"}
        assert spike.STATUS_URI in url  # 轮询走 status 端点
        return {"generateStatus": 5, "pointsCost": 10, "images": []}

    monkeypatch.setattr(spike, "_post_json", fake_post_json)
    args = argparse.Namespace(
        api="ultra", ultra_template="tpl-ultra", control_type="line",
        access_key="ak", secret_key="sk", width=320, height=320,
        poll_interval=0.0, timeout=5.0, b64_raw=False,
    )
    probe = run_scene(None, args, tmp_path, "cache-l-3r-01", "22", 1.0, url_map={})
    assert probe["generate_status"] == 5 and probe["points_cost"] == 10


def test_poll_times_out(monkeypatch) -> None:
    from scripts import spike_l4_controlnet as spike

    monkeypatch.setattr(spike, "_post_json", lambda *a, **k: {"generateStatus": 2})
    args = argparse.Namespace(
        access_key="ak", secret_key="sk", poll_interval=0.0, timeout=-1.0
    )
    with pytest.raises(RuntimeError, match="轮询超时"):
        spike.poll(None, args, "uuid-x")


def test_query_model_version_falls_back_between_uris(monkeypatch) -> None:
    from scripts import spike_l4_controlnet as spike

    seen: list[str] = []

    def fake_post_json(client, url, payload):
        seen.append(url)
        if spike.MODEL_VERSION_URIS[0] in url:
            raise RuntimeError("HTTP 404")  # 第一条路径不存在 → 落到第二条
        assert payload == {"versionUuid": "v-1"}
        return {"model_name": "XL ArchiVision", "baseAlgo": "SDXL"}

    monkeypatch.setattr(spike, "_post_json", fake_post_json)
    args = argparse.Namespace(access_key="ak", secret_key="sk")
    data = spike.query_model_version(None, args, "v-1")
    assert data["baseAlgo"] == "SDXL"
    assert len(seen) == 2


def test_query_model_version_raises_when_all_uris_fail(monkeypatch) -> None:
    from scripts import spike_l4_controlnet as spike

    def fake_post_json(client, url, payload):
        raise RuntimeError("HTTP 404")

    monkeypatch.setattr(spike, "_post_json", fake_post_json)
    args = argparse.Namespace(access_key="ak", secret_key="sk")
    with pytest.raises(RuntimeError, match="查询模型版本失败"):
        spike.query_model_version(None, args, "v-x")


def test_submit_retries_on_429_then_succeeds(monkeypatch) -> None:
    from scripts import spike_l4_controlnet as spike

    monkeypatch.setattr(spike.time, "sleep", lambda s: None)  # 不真等退避
    attempts: list[int] = []

    def fake_post_json(client, url, payload):
        attempts.append(1)
        if len(attempts) < 3:
            raise RuntimeError("API code=429 msg=请求过多，请稍后重试")
        return {"generateUuid": "uuid-ok"}

    monkeypatch.setattr(spike, "_post_json", fake_post_json)
    args = argparse.Namespace(api="ultra", access_key="ak", secret_key="sk", retries=3)
    assert spike.submit(None, args, {}) == "uuid-ok"
    assert len(attempts) == 3  # 2 次 429 + 1 次成功


def test_submit_param_error_raises_immediately(monkeypatch) -> None:
    from scripts import spike_l4_controlnet as spike

    attempts: list[int] = []

    def fake_post_json(client, url, payload):
        attempts.append(1)
        raise RuntimeError("API code=100000 msg=参数无效: controlnet.controlImage")

    monkeypatch.setattr(spike, "_post_json", fake_post_json)
    args = argparse.Namespace(api="ultra", access_key="ak", secret_key="sk", retries=3)
    with pytest.raises(RuntimeError, match="参数无效"):
        spike.submit(None, args, {})
    assert len(attempts) == 1  # 参数错误不重试,不烧时间


def test_render_control_clean_restores_palette_and_differs() -> None:
    from app.domains.rendering import semantic_map as sm
    from scripts.spike_l4_controlnet import render_control, render_control_clean

    before = dict(sm.PALETTE)
    clean_png, prompt = render_control_clean("cache-l-3r-01", "22", 256, 256)
    assert sm.PALETTE == before  # 临时改色板必须恢复
    assert clean_png.startswith(b"\x89PNG") and prompt
    plain_png, _ = render_control("cache-l-3r-01", "22", 256, 256)
    assert clean_png != plain_png  # 消隐图与全边线图不同(隐藏线被剔除)


def test_control_filename_by_style() -> None:
    from scripts.spike_l4_controlnet import control_filename

    plain = argparse.Namespace(control_style="lineart")
    clean = argparse.Namespace(control_style="clean")
    solid = argparse.Namespace(control_style="solid")
    assert control_filename(plain, "a", "1") == "a-r1-control.png"
    assert control_filename(clean, "a", "1") == "a-r1-control-clean.png"
    assert control_filename(solid, "a", "1") == "a-r1-control-solid.png"


def test_solid_style_routes_to_production_renderer(tmp_path) -> None:
    # solid 档已产线化:spike 与生产共用 semantic_map.render_room_solid
    from scripts.spike_l4_controlnet import render_control_clean, render_scene_control

    args = argparse.Namespace(control_style="solid", width=256, height=256)
    solid_png, prompt = render_scene_control(args, "cache-l-8r-02", "342")
    assert solid_png.startswith(b"\x89PNG")
    assert "exactly 3 wall openings" in prompt  # 开口摘要仍随 solid 档下发
    clean_png, _ = render_control_clean("cache-l-8r-02", "342", 256, 256)
    assert solid_png != clean_png  # 门被实心填充,图必不同


def test_probes_json_shape(tmp_path) -> None:
    # probes.json 结构约定:args 快照不含密钥(main 中排除),此处验证序列化形状
    payload = {"args": {"out": str(tmp_path)}, "probes": [{"label": "x"}]}
    path = tmp_path / "probes.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    parsed = json.loads(path.read_text(encoding="utf-8"))
    assert "access_key" not in parsed["args"] and parsed["probes"][0]["label"] == "x"
