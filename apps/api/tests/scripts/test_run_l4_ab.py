import argparse
import json
import types

import pytest

from app.integrations.ai_render.base import AiRenderResult
from scripts import run_l4_ab as m


def test_parse_scene_specs_default_three() -> None:
    assert m.parse_scene_specs(m.DEFAULT_SCENES) == [
        ("cache-l-3r-01", "22"), ("cache-l-8r-02", "342"), ("cache-x-11r-05", "107"),
    ]


def test_parse_scene_specs_rejects_malformed() -> None:
    with pytest.raises(ValueError, match="alias:room_id"):
        m.parse_scene_specs("bad")


def test_a_arm_prompt_is_production_shaped() -> None:
    model, room = m.target_room("cache-l-8r-02", "342")
    prompt, negative = m.a_arm_prompt(model, room, 512, 512)
    assert "现代简约" in prompt
    assert "不要增加或删减任何门窗" in prompt  # 生产 builder 的防增减
    assert negative  # 负面词非空


def test_controls_only_renders_without_api(tmp_path) -> None:
    out = tmp_path / "out"
    args = argparse.Namespace(
        out=str(out), scenes="cache-l-8r-02:342", controls_only=True,
        url_map="", tenant_id="t", liblib_ultra_name="", ali_multimodal_name="",
        refine_prompt=m.REFINE_PROMPT, width=256, height=256, sleep=0.0,
    )
    m.run_ab(args)  # 不读 DB、不调 API
    assert (out / "cache-l-8r-02-r342-control.png").read_bytes().startswith(b"\x89PNG")


def _fake_scalars(items):
    return types.SimpleNamespace(all=lambda: items)


def test_load_renderer_picks_single(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.integrations.ai_render.factory.build_ai_renderer_from_model",
        lambda entity: f"renderer<{entity.name}>",
    )
    ent = types.SimpleNamespace(name="Liblib", is_default=False)
    session = types.SimpleNamespace(scalars=lambda stmt: _fake_scalars([ent]))
    renderer, entity = m.load_renderer_by_protocol(session, "liblib_ultra", "t")
    assert renderer == "renderer<Liblib>" and entity is ent


def test_load_renderer_none_raises() -> None:
    session = types.SimpleNamespace(scalars=lambda stmt: _fake_scalars([]))
    with pytest.raises(SystemExit, match="未找到协议"):
        m.load_renderer_by_protocol(session, "liblib_ultra", "t")


def test_load_renderer_ambiguous_without_default_raises() -> None:
    two = [
        types.SimpleNamespace(name="A", is_default=False),
        types.SimpleNamespace(name="B", is_default=False),
    ]
    session = types.SimpleNamespace(scalars=lambda stmt: _fake_scalars(two))
    with pytest.raises(SystemExit, match="有多个模型"):
        m.load_renderer_by_protocol(session, "ali_multimodal", "t")


def test_ab_pipes_a_output_into_b(tmp_path, monkeypatch) -> None:
    a_png, b_png = b"\x89PNG-A-image", b"\x89PNG-B-refined"
    captured: dict = {}

    class ARenderer:
        def render_scene(self, request):
            captured["a_control_url"] = request.control_maps[0].url
            captured["a_prompt"] = request.prompt
            return AiRenderResult(
                image_url="a://", image_bytes=a_png, width=1280, height=1280,
                provider_request_id="a", usage_json={"points_cost": 23},
            )

    class BRenderer:
        def render_scene(self, request):
            # B 臂精修:收到 A 的产出图作参考,不再传 control_maps URL
            captured["b_ref_bytes"] = request.control_image_bytes
            captured["b_prompt"] = request.prompt
            return AiRenderResult(
                image_url="b://", image_bytes=b_png, width=1280, height=1280,
                provider_request_id="b", usage_json={},
            )

    def fake_load(session, protocol, tenant, name=None):
        renderer = ARenderer() if protocol == "liblib_ultra" else BRenderer()
        return renderer, types.SimpleNamespace(name=protocol)

    monkeypatch.setattr(m, "load_renderer_by_protocol", fake_load)
    monkeypatch.setattr("app.db.session.SessionLocal",
                        lambda: types.SimpleNamespace(close=lambda: None))

    url_map = tmp_path / "url-map.json"
    url_map.write_text(json.dumps({"cache-l-8r-02:342": "https://cdn.example.com/c.png"}))
    out = tmp_path / "out"
    args = argparse.Namespace(
        out=str(out), scenes="cache-l-8r-02:342", controls_only=False,
        url_map=str(url_map), tenant_id="t", liblib_ultra_name="", ali_multimodal_name="",
        refine_prompt=m.REFINE_PROMPT, width=256, height=256, sleep=0.0,
    )
    m.run_ab(args)

    # A 收到图床控制 URL;B 收到 A 的产出图 bytes(串联)
    assert captured["a_control_url"] == "https://cdn.example.com/c.png"
    assert captured["b_ref_bytes"] == a_png
    assert "家具" in captured["b_prompt"]
    assert (out / "cache-l-8r-02-r342-A.png").read_bytes() == a_png
    assert (out / "cache-l-8r-02-r342-B.png").read_bytes() == b_png
    probes = json.loads((out / "probes.json").read_text())
    assert probes[0]["a_usage"]["points_cost"] == 23 and "a_ms" in probes[0]


def test_ab_skips_scene_missing_control_url(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(m, "load_renderer_by_protocol",
                        lambda *a, **k: (object(), types.SimpleNamespace(name="x")))
    monkeypatch.setattr("app.db.session.SessionLocal",
                        lambda: types.SimpleNamespace(close=lambda: None))
    out = tmp_path / "out"
    args = argparse.Namespace(
        out=str(out), scenes="cache-l-8r-02:342", controls_only=False,
        url_map="", tenant_id="t", liblib_ultra_name="", ali_multimodal_name="",
        refine_prompt=m.REFINE_PROMPT, width=256, height=256, sleep=0.0,
    )
    m.run_ab(args)  # 无 url-map → 跳过该场景,不抛出
    probes = json.loads((out / "probes.json").read_text())
    assert probes[0]["error"] == "missing control url"
