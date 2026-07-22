"""RENDER-001 step 6: Three.js + pinned Chromium adapter."""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path

import pytest

from scripts.renderer_spike.contracts import SpikeError, SpikeErrorCode
from scripts.renderer_spike.runner import SpikeRunner, load_fixture_package
from scripts.renderer_spike.three_adapter import (
    REQUIRED_THREE_VERSION,
    ThreeSceneRendererAdapter,
    package_root,
    three_module_dir,
)

FIXTURES_ROOT = Path(__file__).resolve().parents[3] / "eval" / "renderer-fixtures"
THREE_PKG = package_root()


def _three_ready() -> bool:
    if not (THREE_PKG / "package.json").is_file() or three_module_dir(THREE_PKG) is None:
        return False
    try:
        proc = subprocess.run(
            [
                "node",
                "--input-type=module",
                "-e",
                "import { chromium } from 'playwright'; console.log(chromium.executablePath())",
            ],
            cwd=THREE_PKG,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if proc.returncode != 0:
        return False
    return Path(proc.stdout.strip()).is_file()


@pytest.mark.skipif(not _three_ready(), reason="renderer-spike-three deps not installed")
def test_three_package_pins_required_version() -> None:
    import json

    pkg = json.loads((THREE_PKG / "package.json").read_text(encoding="utf-8"))
    assert pkg["dependencies"]["three"] == REQUIRED_THREE_VERSION


@pytest.mark.skipif(not _three_ready(), reason="renderer-spike-three deps not installed")
def test_three_preflight_webgl2() -> None:
    adapter = ThreeSceneRendererAdapter(fixtures_root=FIXTURES_ROOT)
    report = adapter.preflight()
    assert report.candidate_id == "three"
    assert report.supports_gbuffer is True
    assert "three:0.185.1" in report.engine_version
    assert report.details.get("webgl2", {}).get("ok") is True


@pytest.mark.skipif(not _three_ready(), reason="renderer-spike-three deps not installed")
def test_three_smoke_six_outputs(tmp_path: Path) -> None:
    fixture_id = "living-rect-openings"
    if not (FIXTURES_ROOT / fixture_id / "package.json").is_file():
        pytest.skip("fixtures missing")
    if not (FIXTURES_ROOT / fixture_id / "artifacts" / "preview.glb").is_file():
        pytest.skip("renderer fixture binary assets are unavailable")
    package = load_fixture_package(FIXTURES_ROOT, fixture_id)
    runner = SpikeRunner(
        fixtures_root=FIXTURES_ROOT,
        out_root=tmp_path / "runner",
        offline=True,
        evaluate=False,
        timeout_s=180.0,
    )
    assert isinstance(runner.resolve_adapter("three"), ThreeSceneRendererAdapter)

    adapter = ThreeSceneRendererAdapter(fixtures_root=FIXTURES_ROOT)
    bundle = adapter.render(
        package,
        tmp_path / "direct",
        timeout_s=180.0,
        run_id="three-direct-1",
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
    depth = struct.unpack(f"<{w * h}f", bundle.files["depth-f32le.bin"])
    assert any(d > 0 for d in depth)
    assert bundle.manifest.candidate_id == "three"


def test_three_missing_package_dir_fails_preflight(tmp_path: Path) -> None:
    adapter = ThreeSceneRendererAdapter(
        fixtures_root=FIXTURES_ROOT,
        package_dir=tmp_path / "missing-pkg",
    )
    with pytest.raises(SpikeError) as exc:
        adapter.preflight()
    assert exc.value.code == SpikeErrorCode.SPIKE_PREFLIGHT_FAILED
