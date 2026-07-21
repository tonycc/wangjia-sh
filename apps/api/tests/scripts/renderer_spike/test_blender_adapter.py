"""RENDER-001 step 5: Blender 4.5 LTS adapter preflight / controlled failures / smoke."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scripts.renderer_spike.blender_adapter import (
    BlenderSceneRendererAdapter,
    default_tools_blender_bin,
    parse_blender_version,
    probe_blender_version,
    resolve_blender_bin,
)
from scripts.renderer_spike.contracts import SpikeError, SpikeErrorCode
from scripts.renderer_spike.evaluator import build_protect_mask_png
from scripts.renderer_spike.runner import SpikeRunner, load_fixture_package

FIXTURES_ROOT = Path(__file__).resolve().parents[3] / "eval" / "renderer-fixtures"


def test_parse_blender_version() -> None:
    assert parse_blender_version("BLENDER_VERSION 4.5.11 LTS") == (4, 5, 11)
    assert parse_blender_version("nope") is None


def test_resolve_blender_bin_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RENDER_SPIKE_BLENDER_BIN", raising=False)
    monkeypatch.setattr(
        "scripts.renderer_spike.blender_adapter.default_tools_blender_bin",
        lambda: None,
    )
    with pytest.raises(SpikeError) as exc:
        resolve_blender_bin(None)
    assert exc.value.code == SpikeErrorCode.SPIKE_PREFLIGHT_FAILED


def test_protect_mask_builder_dilates() -> None:
    import struct

    width, height = 8, 8
    codes = [0] * (width * height)
    codes[3 * width + 3] = 1
    blob = struct.pack(f"<{width * height}I", *codes)
    png = build_protect_mask_png(
        semantic_u32le=blob,
        width=width,
        height=height,
        code_to_semantic_id={1: "wall-a"},
        protect_semantic_ids={"wall-a"},
        dilate_px=1,
    )
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(png) > 32


@pytest.mark.skipif(
    default_tools_blender_bin() is None and not os.environ.get("RENDER_SPIKE_BLENDER_BIN"),
    reason="Blender 4.5 LTS not installed",
)
def test_blender_preflight_reports_4_5() -> None:
    adapter = BlenderSceneRendererAdapter(fixtures_root=FIXTURES_ROOT)
    report = adapter.preflight()
    assert report.candidate_id == "blender"
    assert report.supports_gbuffer is True
    assert report.engine_version.startswith("4.5.")
    version_label, parsed = probe_blender_version(resolve_blender_bin())
    assert parsed[:2] == (4, 5)
    assert "4.5" in version_label


@pytest.mark.skipif(
    default_tools_blender_bin() is None and not os.environ.get("RENDER_SPIKE_BLENDER_BIN"),
    reason="Blender 4.5 LTS not installed",
)
def test_blender_smoke_one_fixture_six_outputs(tmp_path: Path) -> None:
    fixture_id = "living-rect-openings"
    if not (FIXTURES_ROOT / fixture_id / "package.json").is_file():
        pytest.skip("fixtures missing")
    package = load_fixture_package(FIXTURES_ROOT, fixture_id)
    adapter = BlenderSceneRendererAdapter(fixtures_root=FIXTURES_ROOT)
    # runner wires blender factory with fixtures_root
    runner = SpikeRunner(
        fixtures_root=FIXTURES_ROOT,
        out_root=tmp_path / "runner-out",
        offline=True,
        evaluate=False,
        timeout_s=300.0,
    )
    assert isinstance(runner.resolve_adapter("blender"), BlenderSceneRendererAdapter)

    bundle = adapter.render(
        package,
        tmp_path / "direct",
        timeout_s=300.0,
        run_id="blender-direct-1",
    )
    assert set(bundle.files) == {
        "pbr_base.png",
        "depth-f32le.bin",
        "normal-world-f32le.bin",
        "semantic-u32le.bin",
        "instance-u32le.bin",
        "protect-mask.png",
    }
    w = package.camera.width_px
    h = package.camera.height_px
    assert len(bundle.files["depth-f32le.bin"]) == w * h * 4
    assert len(bundle.files["semantic-u32le.bin"]) == w * h * 4
    assert bundle.manifest.candidate_id == "blender"
    assert bundle.manifest.engine_version.startswith("4.5.")
    # depth should not be entirely miss
    import struct

    depth = struct.unpack(f"<{w * h}f", bundle.files["depth-f32le.bin"])
    assert any(d > 0 for d in depth)
