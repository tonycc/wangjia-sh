"""RENDER-001 step 1: freeze SpikeScenePackage / FrameBundle / adapter / CLI contracts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from scripts.renderer_spike.adapter import FakeSceneRendererAdapter, SceneRendererAdapter
from scripts.renderer_spike.canonical import (
    canonical_json_bytes,
    frame_bundle_content_hash,
    package_canonical_json,
    package_content_hash,
    sha256_hex,
)
from scripts.renderer_spike.contracts import (
    FRAME_BUNDLE_FILES,
    SPIKE_SCHEMA_VERSION,
    AdapterCapabilityReport,
    AdapterHealthReport,
    CancelResult,
    CoordinateSystemV1,
    SpikeCameraV1,
    SpikeError,
    SpikeErrorCode,
    SpikeExpectedV1,
    SpikeFileRefV1,
    SpikeFrameBundleManifestV1,
    SpikeFrameBundleV1,
    SpikeInstanceV1,
    SpikeLightingV1,
    SpikeScenePackageV1,
    SpikeVec3V1,
)
from scripts.run_renderer_spike import build_parser


def _vec(x: float, y: float, z: float) -> SpikeVec3V1:
    return SpikeVec3V1(x=x, y=y, z=z)


def _minimal_package(**overrides: object) -> SpikeScenePackageV1:
    base = {
        "schema_version": SPIKE_SCHEMA_VERSION,
        "fixture_id": "living-rect-openings",
        "target_room_id": "room-living-01",
        "scene_spec_snapshot_id": "snap-001",
        "scene_spec_content_hash": "a" * 64,
        "compiler_version": "scene-compiler-v6",
        "geometry_rules_version": "scene-geometry-v3",
        "asset_match_rules_version": "scene-asset-match-v6",
        "compiler_manifest_hash": "b" * 64,
        "compiler_manifest_canonical_json": '{"schema_version":1}',
        "preview_glb_hash": "c" * 64,
        "coordinate_system": CoordinateSystemV1(),
        "camera": SpikeCameraV1(
            eye=_vec(0.0, 1.6, 0.0),
            target=_vec(0.0, 1.2, 3.0),
            up=_vec(0.0, 1.0, 0.0),
            horizontal_fov_deg=60.0,
            near_m=0.05,
            far_m=50.0,
            width_px=1024,
            height_px=1024,
        ),
        "lighting": SpikeLightingV1(
            rig_id="stylekit-light-v1",
            exposure=1.0,
            color_space="srgb",
            tone_mapping="aces",
            environment={"intensity": 1.0},
            lights=[{"id": "key", "type": "directional", "intensity": 1.0}],
        ),
        "assets": [
            SpikeFileRefV1(
                path="assets/sofa.render.glb",
                sha256="d" * 64,
                kind="render_lod",
                byte_size=128,
            ),
            SpikeFileRefV1(
                path="textures/floor_basecolor.png",
                sha256="e" * 64,
                kind="pbr_texture",
                byte_size=256,
            ),
        ],
        "instances": [
            SpikeInstanceV1(
                semantic_id="wall.north",
                instance_id="inst.wall.north",
                kind="structure",
                translation_m=_vec(0.0, 1.4, 3.0),
                rotation_deg=_vec(0.0, 0.0, 0.0),
                scale=_vec(1.0, 1.0, 1.0),
                binding_version="geom-v3",
            ),
            SpikeInstanceV1(
                semantic_id="furn.sofa",
                instance_id="inst.furn.sofa",
                kind="furniture",
                translation_m=_vec(1.0, 0.0, 1.5),
                rotation_deg=_vec(0.0, 90.0, 0.0),
                scale=_vec(1.0, 1.0, 1.0),
                binding_version="asset-v6",
                asset_path="assets/sofa.render.glb",
            ),
        ],
        "expected": SpikeExpectedV1(
            visible_semantic_ids=["wall.north", "furn.sofa"],
            visible_instance_ids=["inst.wall.north", "inst.furn.sofa"],
            opening_projections=[],
            structure_sample_points=[],
        ),
        "package_tool_version": "renderer-spike-package-v1",
        "git_commit": "deadbeef",
    }
    base.update(overrides)
    return SpikeScenePackageV1.model_validate(base)


def test_spike_scene_package_rejects_unknown_fields() -> None:
    pkg = _minimal_package()
    data = pkg.model_dump(mode="python")
    data["unexpected"] = True
    with pytest.raises(ValidationError):
        SpikeScenePackageV1.model_validate(data)


def test_spike_scene_package_requires_meter_coordinate_convention() -> None:
    with pytest.raises(ValidationError):
        _minimal_package(
            coordinate_system=CoordinateSystemV1(
                axis_x="east",
                axis_y="up",
                axis_z="north",
                length_unit="millimeter",  # type: ignore[arg-type]
            )
        )


def test_package_canonical_hash_is_order_independent() -> None:
    left = _minimal_package(
        assets=[
            SpikeFileRefV1(path="a.glb", sha256="1" * 64, kind="render_lod", byte_size=1),
            SpikeFileRefV1(path="b.png", sha256="2" * 64, kind="pbr_texture", byte_size=2),
        ]
    )
    right = _minimal_package(
        assets=[
            SpikeFileRefV1(path="b.png", sha256="2" * 64, kind="pbr_texture", byte_size=2),
            SpikeFileRefV1(path="a.glb", sha256="1" * 64, kind="render_lod", byte_size=1),
        ]
    )
    assert package_content_hash(left) == package_content_hash(right)
    assert package_canonical_json(left) == package_canonical_json(right)


def test_package_content_hash_changes_when_file_hash_changes() -> None:
    base = _minimal_package()
    changed = _minimal_package(
        assets=[
            SpikeFileRefV1(
                path="assets/sofa.render.glb",
                sha256="f" * 64,
                kind="render_lod",
                byte_size=128,
            ),
            SpikeFileRefV1(
                path="textures/floor_basecolor.png",
                sha256="e" * 64,
                kind="pbr_texture",
                byte_size=256,
            ),
        ]
    )
    assert package_content_hash(base) != package_content_hash(changed)


def test_frame_bundle_requires_all_six_outputs() -> None:
    assert FRAME_BUNDLE_FILES == (
        "pbr_base.png",
        "depth-f32le.bin",
        "normal-world-f32le.bin",
        "semantic-u32le.bin",
        "instance-u32le.bin",
        "protect-mask.png",
    )
    manifest = SpikeFrameBundleManifestV1(
        schema_version=SPIKE_SCHEMA_VERSION,
        package_content_hash="a" * 64,
        candidate_id="fake",
        adapter_version="fake-v1",
        engine_version="fake-engine",
        width_px=1024,
        height_px=1024,
        color_space="srgb",
        tone_mapping="aces",
        exposure=1.0,
        depth_miss_value=-1.0,
        normal_background=(0.0, 0.0, 0.0),
        semantic_id_to_code={"wall.north": 1},
        code_to_semantic_id={1: "wall.north"},
        instance_id_to_code={"inst.wall.north": 1},
        code_to_instance_id={1: "inst.wall.north"},
        protect_mask_rule_version="protect-v1",
        protect_dilate_px=1,
        output_files={name: "0" * 64 for name in FRAME_BUNDLE_FILES},
        started_at_unix_ms=1,
        ended_at_unix_ms=2,
        stage_timings_ms={"total": 1},
        peak_rss_bytes=1024,
        warnings=[],
        exit_status="ok",
    )
    files = {name: b"x" for name in FRAME_BUNDLE_FILES}
    bundle = SpikeFrameBundleV1(manifest=manifest, files=files)
    assert set(bundle.files) == set(FRAME_BUNDLE_FILES)
    assert frame_bundle_content_hash(bundle)


def test_frame_bundle_rejects_missing_file() -> None:
    manifest = SpikeFrameBundleManifestV1(
        schema_version=SPIKE_SCHEMA_VERSION,
        package_content_hash="a" * 64,
        candidate_id="fake",
        adapter_version="fake-v1",
        engine_version="fake-engine",
        width_px=4,
        height_px=4,
        color_space="srgb",
        tone_mapping="aces",
        exposure=1.0,
        depth_miss_value=-1.0,
        normal_background=(0.0, 0.0, 0.0),
        semantic_id_to_code={},
        code_to_semantic_id={},
        instance_id_to_code={},
        code_to_instance_id={},
        protect_mask_rule_version="protect-v1",
        protect_dilate_px=0,
        output_files={name: "0" * 64 for name in FRAME_BUNDLE_FILES},
        started_at_unix_ms=1,
        ended_at_unix_ms=2,
        stage_timings_ms={},
        peak_rss_bytes=None,
        warnings=[],
        exit_status="ok",
    )
    with pytest.raises(ValidationError):
        SpikeFrameBundleV1(
            manifest=manifest,
            files={name: b"x" for name in FRAME_BUNDLE_FILES if name != "protect-mask.png"},
        )


def test_error_codes_cover_lifecycle_failures() -> None:
    required = {
        "SPIKE_PACKAGE_INVALID",
        "SPIKE_ASSET_HASH_MISMATCH",
        "SPIKE_ASSET_NOT_PRODUCTION_READY",
        "SPIKE_PREFLIGHT_FAILED",
        "SPIKE_TIMEOUT",
        "SPIKE_CANCELLED",
        "SPIKE_ENGINE_CRASH",
        "SPIKE_OUTPUT_INVALID",
        "SPIKE_NETWORK_FORBIDDEN",
        "SPIKE_RESIDUAL_PROCESS",
    }
    assert required.issubset({code.name for code in SpikeErrorCode})


def test_adapter_protocol_lifecycle(tmp_path: Path) -> None:
    adapter: SceneRendererAdapter = FakeSceneRendererAdapter()
    capability = adapter.preflight()
    assert isinstance(capability, AdapterCapabilityReport)
    assert capability.candidate_id == "fake"
    assert capability.supports_gbuffer is True

    pkg = _minimal_package()
    bundle = adapter.render(pkg, tmp_path / "out", timeout_s=5.0, run_id="run-1")
    assert isinstance(bundle, SpikeFrameBundleV1)
    assert bundle.manifest.package_content_hash == package_content_hash(pkg)

    cancel = adapter.cancel("run-1")
    assert isinstance(cancel, CancelResult)
    assert cancel.cleaned_up is True

    health = adapter.healthcheck()
    assert isinstance(health, AdapterHealthReport)
    assert health.ok is True


def test_adapter_timeout_raises_structured_error(tmp_path: Path) -> None:
    adapter = FakeSceneRendererAdapter(force_timeout=True)
    with pytest.raises(SpikeError) as exc:
        adapter.render(_minimal_package(), tmp_path, timeout_s=0.01, run_id="t1")
    assert exc.value.code == SpikeErrorCode.SPIKE_TIMEOUT


def test_adapter_cancel_raises_structured_error_when_active(tmp_path: Path) -> None:
    adapter = FakeSceneRendererAdapter(force_cancel_on_render=True)
    with pytest.raises(SpikeError) as exc:
        adapter.render(_minimal_package(), tmp_path, timeout_s=5.0, run_id="c1")
    assert exc.value.code == SpikeErrorCode.SPIKE_CANCELLED


def test_canonical_json_rejects_non_finite_float() -> None:
    with pytest.raises(ValueError, match="non_finite"):
        canonical_json_bytes({"v": float("nan")})


def test_cli_parser_exposes_required_subcommands() -> None:
    parser = build_parser()
    assert isinstance(parser, argparse.ArgumentParser)
    help_text = parser.format_help()
    for name in ("preflight", "smoke", "benchmark", "analyze"):
        assert name in help_text

    preflight = parser.parse_args(
        ["preflight", "--fixtures", "eval/renderer-fixtures", "--candidates", "blender,three"]
    )
    assert preflight.command == "preflight"
    assert preflight.candidates == "blender,three"

    smoke = parser.parse_args(
        [
            "smoke",
            "--fixtures",
            "eval/renderer-fixtures",
            "--candidates",
            "blender,three",
            "--offline",
            "--out",
            "runs/render-001-smoke",
        ]
    )
    assert smoke.command == "smoke"
    assert smoke.offline is True

    benchmark = parser.parse_args(
        [
            "benchmark",
            "--fixtures",
            "eval/renderer-fixtures",
            "--candidates",
            "blender,three",
            "--width",
            "1024",
            "--height",
            "1024",
            "--warmups",
            "1",
            "--repeats",
            "20",
            "--concurrency",
            "1,2,4",
            "--offline",
            "--out",
            "runs/render-001-full",
        ]
    )
    assert benchmark.repeats == 20
    assert benchmark.concurrency == "1,2,4"

    analyze = parser.parse_args(
        [
            "analyze",
            "--run",
            "runs/render-001-full",
            "--scores",
            "runs/render-001-full/scores-pbr.csv",
            "--out",
            "../../docs/eval/results/render-001-renderer-decision.md",
        ]
    )
    assert analyze.command == "analyze"


def test_sha256_hex_stable() -> None:
    assert sha256_hex(b"abc") == sha256_hex(b"abc")
    assert len(sha256_hex(b"abc")) == 64


def test_package_roundtrip_json() -> None:
    pkg = _minimal_package()
    restored = SpikeScenePackageV1.model_validate(json.loads(package_canonical_json(pkg)))
    assert package_content_hash(restored) == package_content_hash(pkg)
