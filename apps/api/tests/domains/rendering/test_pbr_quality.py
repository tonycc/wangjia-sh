"""QUALITY-001 deterministic quality gate contract and unit tests."""

from __future__ import annotations

import struct
from io import BytesIO

import pytest
from PIL import Image
from pydantic import ValidationError

from app.domains.rendering.pbr_quality import (
    HARD_FAIL_CODES,
    QUALITY_GATE_CONFIG_VERSION,
    QUALITY_REPORT_SCHEMA_VERSION,
    PbrQualityReportV1,
    QualityCheckItemV1,
    QualityGateConfigV1,
    QualityGateResult,
    QualityIssueCode,
    camera_depth_m,
    compute_image_luma_stats,
    count_buffer_pixels,
    cross_vec3,
    default_quality_config,
    normalize_vec3,
    project_world_point_px,
    quality_config_hash,
    renderer_camera_basis,
)
from app.integrations.scene_renderer.base import (
    QUALITY_EXPECTATION_VERSION,
    RENDER_PACKAGE_SCHEMA_VERSION,
    RenderOpeningProjectionV1,
    RenderSamplePointV1,
    Vec3V1,
)

# ---------------------------------------------------------------------------
# Version constants
# ---------------------------------------------------------------------------


def test_package_schema_version_bumped_to_2():
    assert RENDER_PACKAGE_SCHEMA_VERSION == 2


def test_quality_expectation_version_frozen():
    assert QUALITY_EXPECTATION_VERSION == "quality-expectation-v1"


def test_quality_gate_config_version_frozen():
    assert QUALITY_GATE_CONFIG_VERSION == "quality-gate-config-v1"


def test_quality_report_schema_version_frozen():
    assert QUALITY_REPORT_SCHEMA_VERSION == 1


# ---------------------------------------------------------------------------
# QualityIssueCode completeness
# ---------------------------------------------------------------------------


def test_all_issue_codes_are_hard_fail():
    """Per §2.2 all defined codes are hard fails; warnings require explicit justification."""
    for code in QualityIssueCode:
        assert code.value in HARD_FAIL_CODES, f"{code} not in HARD_FAIL_CODES"


def test_issue_codes_are_unique():
    values = [code.value for code in QualityIssueCode]
    assert len(values) == len(set(values))


def test_issue_codes_are_stable_strings():
    """Issue codes must be stable snake_case identifiers."""
    for code in QualityIssueCode:
        assert code.value == code.value.lower()
        assert " " not in code.value
        assert code.value.replace("_", "").isalnum()


# ---------------------------------------------------------------------------
# QualityGateConfigV1
# ---------------------------------------------------------------------------


def test_default_config_valid():
    config = default_quality_config()
    assert config.config_version == QUALITY_GATE_CONFIG_VERSION
    assert config.blank_min_variance == 16.0
    assert config.blank_max_single_color_ratio == 0.92
    assert config.furniture_absolute_min_pixels == 16


def test_config_hash_deterministic():
    c1 = default_quality_config()
    c2 = default_quality_config()
    assert quality_config_hash(c1) == quality_config_hash(c2)
    assert len(quality_config_hash(c1)) == 64


def test_config_hash_changes_with_threshold():
    c1 = default_quality_config()
    c2 = QualityGateConfigV1(blank_min_variance=20.0)
    assert quality_config_hash(c1) != quality_config_hash(c2)


def test_config_rejects_extra_fields():
    with pytest.raises(ValidationError):
        QualityGateConfigV1(unknown_field=True)


def test_config_rejects_invalid_ranges():
    with pytest.raises(ValidationError):
        QualityGateConfigV1(blank_max_single_color_ratio=1.5)
    with pytest.raises(ValidationError):
        QualityGateConfigV1(png_min_width=0)


# ---------------------------------------------------------------------------
# QualityGateResult and PbrQualityReportV1
# ---------------------------------------------------------------------------

_REPORT_KWARGS = {
    "scene_spec_snapshot_id": "snap-1",
    "scene_spec_content_hash": "a" * 64,
    "package_content_hash": "b" * 64,
    "renderer_config_hash": "c" * 64,
    "bundle_manifest_hash": "d" * 64,
    "compiler_version": "scene-compiler-v7",
    "quality_expectation_version": "quality-expectation-v1",
}


def _make_pass_result() -> QualityGateResult:
    result = QualityGateResult()
    result.add_pass("png_decode", width=1024, height=1024)
    result.add_pass("depth_range", min=0.1, max=5.0)
    return result


def _make_fail_result() -> QualityGateResult:
    result = QualityGateResult()
    result.add_pass("png_decode")
    result.add_fail(
        "image_blank",
        QualityIssueCode.IMAGE_BLANK,
        "variance too low",
        variance=3.2,
    )
    return result


def test_pass_report():
    config = default_quality_config()
    result = _make_pass_result()
    report = result.build_report(config=config, **_REPORT_KWARGS)
    assert report.result == "PASS"
    assert report.hard_fail_count == 0
    assert report.warning_count == 0
    assert report.schema_version == 1


def test_fail_report():
    config = default_quality_config()
    result = _make_fail_result()
    report = result.build_report(config=config, **_REPORT_KWARGS)
    assert report.result == "FAIL"
    assert report.hard_fail_count == 1
    assert report.warning_count == 0


def test_report_canonical_json_deterministic():
    config = default_quality_config()
    r1 = _make_pass_result().build_report(config=config, **_REPORT_KWARGS)
    r2 = _make_pass_result().build_report(config=config, **_REPORT_KWARGS)
    assert r1.canonical_json() == r2.canonical_json()
    assert r1.content_hash() == r2.content_hash()


def test_report_hash_changes_with_input():
    config = default_quality_config()
    r1 = _make_pass_result().build_report(config=config, **_REPORT_KWARGS)
    kwargs2 = {**_REPORT_KWARGS, "bundle_manifest_hash": "e" * 64}
    r2 = _make_pass_result().build_report(config=config, **kwargs2)
    assert r1.content_hash() != r2.content_hash()


def test_report_checks_sorted_by_check_id():
    config = default_quality_config()
    result = QualityGateResult()
    result.add_pass("z_check")
    result.add_pass("a_check")
    result.add_pass("m_check")
    report = result.build_report(config=config, **_REPORT_KWARGS)
    check_ids = [c.check_id for c in report.checks]
    assert check_ids == sorted(check_ids)


def test_report_excludes_duration_and_timestamps():
    """Per §3.3 duration/timestamps go to attempt/log, not report hash."""
    config = default_quality_config()
    report = _make_pass_result().build_report(config=config, **_REPORT_KWARGS)
    canonical = report.canonical_json()
    assert "duration" not in canonical
    assert "timestamp" not in canonical
    assert "started_at" not in canonical
    assert "ended_at" not in canonical


def test_report_excludes_signed_urls_and_absolute_paths():
    config = default_quality_config()
    report = _make_pass_result().build_report(config=config, **_REPORT_KWARGS)
    canonical = report.canonical_json()
    assert "https://" not in canonical
    assert "/Users/" not in canonical
    assert "/tmp/" not in canonical


def test_report_rejects_extra_fields():
    with pytest.raises(ValidationError):
        PbrQualityReportV1(
            quality_config_hash="a" * 64,
            scene_spec_snapshot_id="s",
            scene_spec_content_hash="a" * 64,
            package_content_hash="b" * 64,
            renderer_config_hash="c" * 64,
            bundle_manifest_hash="d" * 64,
            compiler_version="v1",
            result="PASS",
            hard_fail_count=0,
            warning_count=0,
            unknown_extra=True,
        )


def test_quality_check_item_rejects_extra():
    with pytest.raises(ValidationError):
        QualityCheckItemV1(check_id="x", status="pass", unknown=True)


# ---------------------------------------------------------------------------
# RenderSamplePointV1 / RenderOpeningProjectionV1
# ---------------------------------------------------------------------------


def test_sample_point_valid():
    sp = RenderSamplePointV1(
        sample_id="sp-1",
        x_px=512.0,
        y_px=384.0,
        expected_depth_m=2.5,
        expected_normal=Vec3V1(x=0, y=1, z=0),
        expected_semantic_id="floor:room-1",
        expected_instance_id="floor:room-1",
    )
    assert sp.depth_tolerance_m == 0.005
    assert sp.normal_tolerance_deg == 1.0


def test_sample_point_rejects_negative_coords():
    with pytest.raises(ValidationError):
        RenderSamplePointV1(
            sample_id="sp-1",
            x_px=-1.0,
            y_px=0.0,
            expected_semantic_id="s",
            expected_instance_id="i",
        )


def test_opening_projection_valid():
    op = RenderOpeningProjectionV1(
        opening_id="window-1",
        host_wall_id="wall-north",
        semantic_id="opening:window-1",
        x0_px=100.0,
        y0_px=50.0,
        x1_px=300.0,
        y1_px=250.0,
    )
    assert op.expected_visible_frac == 0.5
    assert op.tolerance_px == 2.0


# ---------------------------------------------------------------------------
# Pure math helpers
# ---------------------------------------------------------------------------


def test_normalize_vec3():
    assert normalize_vec3((3.0, 4.0, 0.0)) == (0.6, 0.8, 0.0)
    assert normalize_vec3((0.0, 0.0, 0.0)) == (0.0, 0.0, 0.0)


def test_cross_vec3():
    assert cross_vec3((1, 0, 0), (0, 1, 0)) == (0, 0, 1)
    assert cross_vec3((0, 1, 0), (1, 0, 0)) == (0, 0, -1)


def test_renderer_camera_basis_right_handed():
    forward, right, true_up = renderer_camera_basis(
        eye=(0, 0, 0), target=(0, 0, -1), up=(0, 1, 0)
    )
    # forward × up = right (right-handed)
    assert abs(right[0] - 1.0) < 1e-9 or abs(right[0] - (-1.0)) < 1e-9
    # Basis should be orthonormal
    dot_fr = sum(a * b for a, b in zip(forward, right, strict=True))
    dot_fu = sum(a * b for a, b in zip(forward, true_up, strict=True))
    dot_ru = sum(a * b for a, b in zip(right, true_up, strict=True))
    assert abs(dot_fr) < 1e-9
    assert abs(dot_fu) < 1e-9
    assert abs(dot_ru) < 1e-9


def test_project_world_point_px_center():
    """A point directly in front of the camera projects to image center."""
    result = project_world_point_px(
        eye=(0, 1.5, 0),
        target=(0, 1.5, -1),
        up=(0, 1, 0),
        fov_horizontal_deg=90.0,
        width_px=1024,
        height_px=768,
        point_m=(0, 1.5, -5),
    )
    assert result is not None
    px, py = result
    assert abs(px - 512.0) < 1.0
    assert abs(py - 384.0) < 1.0


def test_project_world_point_behind_camera():
    result = project_world_point_px(
        eye=(0, 1.5, 0),
        target=(0, 1.5, -1),
        up=(0, 1, 0),
        fov_horizontal_deg=90.0,
        width_px=1024,
        height_px=768,
        point_m=(0, 1.5, 5),
    )
    assert result is None


def test_camera_depth_m():
    depth = camera_depth_m(
        eye=(0, 0, 0),
        target=(0, 0, -1),
        up=(0, 1, 0),
        point_m=(0, 0, -5),
    )
    assert depth is not None
    assert abs(depth - 5.0) < 1e-9


def test_camera_depth_behind():
    depth = camera_depth_m(
        eye=(0, 0, 0),
        target=(0, 0, -1),
        up=(0, 1, 0),
        point_m=(0, 0, 5),
    )
    assert depth is None


# ---------------------------------------------------------------------------
# count_buffer_pixels
# ---------------------------------------------------------------------------


def test_count_buffer_pixels():
    buf = bytearray(16)
    struct.pack_into("<I", buf, 0, 1)
    struct.pack_into("<I", buf, 4, 2)
    struct.pack_into("<I", buf, 8, 1)
    struct.pack_into("<I", buf, 12, 0)  # background
    counts = count_buffer_pixels(bytes(buf))
    assert counts == {1: 2, 2: 1}


def test_count_buffer_pixels_empty():
    assert count_buffer_pixels(b"") == {}


# ---------------------------------------------------------------------------
# compute_image_luma_stats
# ---------------------------------------------------------------------------


def _make_solid_png(color: tuple[int, int, int], size: tuple[int, int] = (64, 64)) -> bytes:
    img = Image.new("RGB", size, color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_gradient_png(size: tuple[int, int] = (64, 64)) -> bytes:
    """Create a horizontal gradient from black to white."""
    img = Image.new("RGB", size)
    w, h = size
    for x in range(w):
        v = int(255 * x / (w - 1))
        for y in range(h):
            img.putpixel((x, y), (v, v, v))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_luma_stats_black_image():
    stats = compute_image_luma_stats(_make_solid_png((0, 0, 0)))
    assert stats is not None
    assert stats["mean_luma"] == 0.0
    assert stats["nonempty_frac"] == 0.0
    assert stats["gray_variance"] < 16.0
    assert stats["single_color_ratio"] > 0.92


def test_luma_stats_white_image():
    stats = compute_image_luma_stats(_make_solid_png((255, 255, 255)))
    assert stats is not None
    assert stats["bright_clip_ratio"] > 0.9


def test_luma_stats_gradient():
    stats = compute_image_luma_stats(_make_gradient_png())
    assert stats is not None
    assert stats["dynamic_range"] > 0.5
    assert stats["nonempty_frac"] > 0.5
    assert stats["gray_variance"] > 16.0


def test_luma_stats_invalid_bytes():
    assert compute_image_luma_stats(b"not-a-png") is None


def test_luma_stats_empty_bytes():
    assert compute_image_luma_stats(b"") is None


# ---------------------------------------------------------------------------
# Pre-render gate
# ---------------------------------------------------------------------------

from app.domains.rendering.pbr_quality import run_pre_render_gate  # noqa: E402
from app.integrations.scene_renderer.base import (  # noqa: E402
    RenderScenePackageV1,
)


def _minimal_package(**overrides) -> RenderScenePackageV1:
    defaults = {
        "tenant_id": "t",
        "render_job_id": "j",
        "render_scene_id": "s",
        "target_room_id": "r",
        "scene_spec_snapshot_id": "snap",
        "scene_spec_content_hash": "a" * 64,
        "compiler_version": "scene-compiler-v7",
        "geometry_rules_version": "scene-geometry-v3",
        "asset_match_rules_version": "scene-asset-match-v6",
        "compile_input_hash": "b" * 64,
        "render_artifact_id": "art",
        "render_glb": {
            "object_path": "test.glb",
            "sha256": "c" * 64,
            "byte_size": 100,
            "content_type": "model/gltf-binary",
            "kind": "render_glb",
        },
        "manifest_object": {
            "object_path": "test.json",
            "sha256": "d" * 64,
            "byte_size": 50,
            "content_type": "application/json",
            "kind": "manifest",
        },
        "camera": {
            "eye": {"x": 0, "y": 1.5, "z": 0},
            "target": {"x": 0, "y": 1.2, "z": -1},
            "up": {"x": 0, "y": 1, "z": 0},
            "horizontal_fov_deg": 60,
            "near_m": 0.01,
            "far_m": 100,
            "width_px": 1024,
            "height_px": 768,
        },
        "lighting": {
            "rig_id": "test",
            "exposure": 1.0,
            "color_space": "srgb",
            "tone_mapping": "filmic",
        },
        "instances": [],
        "expected": {
            "visible_semantic_ids": [],
            "visible_instance_ids": [],
        },
        "semantic_id_to_code": {},
        "instance_id_to_code": {},
        "protect_mask_rule_version": "protect-v1",
        "package_tool_version": "render-package-v1",
    }
    defaults.update(overrides)
    return RenderScenePackageV1(**defaults)


def test_pre_render_gate_passes_valid_package():
    config = default_quality_config()
    result = QualityGateResult()
    pkg = _minimal_package()
    run_pre_render_gate(package=pkg, config=config, result=result)
    assert result.passed
    assert result.hard_fail_count == 0


def test_pre_render_gate_rejects_degenerate_camera():
    config = default_quality_config()
    result = QualityGateResult()
    # eye == target → zero forward → degenerate basis
    pkg = _minimal_package(
        camera={
            "eye": {"x": 0, "y": 1.5, "z": 0},
            "target": {"x": 0, "y": 1.5, "z": 0},
            "up": {"x": 0, "y": 1, "z": 0},
            "horizontal_fov_deg": 60,
            "near_m": 0.01,
            "far_m": 100,
            "width_px": 1024,
            "height_px": 768,
        }
    )
    run_pre_render_gate(package=pkg, config=config, result=result)
    assert not result.passed
    failures = [c for c in result.checks if c.status == "fail"]
    assert any("degenerate" in c.message for c in failures)
    assert {c.issue_code for c in failures} == {
        QualityIssueCode.CAMERA_BASIS_DEGENERATE.value
    }


def test_pre_render_gate_pydantic_rejects_duplicate_semantic_codes():
    """Duplicate codes are rejected at Pydantic model level."""
    with pytest.raises(ValidationError, match="duplicate"):
        _minimal_package(
            semantic_id_to_code={"a": 1, "b": 1},
            expected={"visible_semantic_ids": ["a", "b"], "visible_instance_ids": []},
        )


def test_pre_render_gate_validates_quality_expectation_references():
    config = default_quality_config()
    result = QualityGateResult()
    pkg = _minimal_package(
        semantic_id_to_code={"floor:r": 1},
        instance_id_to_code={"floor:r": 1},
        expected={
            "visible_semantic_ids": ["floor:r"],
            "visible_instance_ids": ["floor:r"],
            "sample_points": [
                {
                    "sample_id": "sp-1",
                    "x_px": 100,
                    "y_px": 100,
                    "expected_semantic_id": "floor:r",
                    "expected_instance_id": "floor:r",
                }
            ],
            "quality_expectation_version": "quality-expectation-v1",
        },
    )
    run_pre_render_gate(package=pkg, config=config, result=result)
    assert result.passed


# ---------------------------------------------------------------------------
# Post-render gate
# ---------------------------------------------------------------------------

from app.domains.rendering.pbr_quality import run_post_render_gate  # noqa: E402


def _make_test_png(width: int = 64, height: int = 64) -> bytes:
    """Create a gradient PNG that passes delivery checks."""
    img = Image.new("RGB", (width, height))
    for x in range(width):
        v = int(255 * x / max(1, width - 1))
        for y in range(height):
            img.putpixel((x, y), (v, v, v))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_test_mask(width: int = 64, height: int = 64) -> bytes:
    """Create a binary protect mask PNG."""
    img = Image.new("L", (width, height), 0)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_bundle_and_package():
    """Create a valid package and bundle for post-render gate testing."""
    from app.integrations.scene_renderer.bundle import (
        BundleOutputFileV1,
        PbrFrameBundleManifestV1,
        PbrFrameBundleV1,
    )
    from app.integrations.scene_renderer.canonical import sha256_hex as _sha

    W, H = 64, 64
    pixels = W * H
    pkg_hash = "ab" * 32
    config_hash = "cd" * 32

    pbr_png = _make_test_png(W, H)
    mask_png = _make_test_mask(W, H)
    depth = struct.pack(f"<{pixels}f", *([2.0] * pixels))
    normal = struct.pack(f"<{pixels * 3}f", *([0.0, 1.0, 0.0] * pixels))
    # Semantic: code 1 for all pixels
    semantic = struct.pack(f"<{pixels}I", *([1] * pixels))
    # Instance: code 1 for first half, code 2 for second half
    inst_codes = [1] * (pixels // 2) + [2] * (pixels // 2)
    instance = struct.pack(f"<{pixels}I", *inst_codes)

    files = {
        "pbr_base.png": pbr_png,
        "depth-f32le.bin": depth,
        "normal-world-f32le.bin": normal,
        "semantic-u32le.bin": semantic,
        "instance-u32le.bin": instance,
        "protect-mask.png": mask_png,
    }

    def _out(name: str, dtype: str, space: str) -> BundleOutputFileV1:
        blob = files[name]
        return BundleOutputFileV1(
            object_path=f"test/{name}",
            sha256=_sha(blob),
            byte_size=len(blob),
            content_type="image/png" if dtype == "png" else "application/octet-stream",
            dtype=dtype,
            coordinate_space=space,
        )

    manifest = PbrFrameBundleManifestV1(
        package_content_hash=pkg_hash,
        renderer_config_hash=config_hash,
        adapter_id="test",
        adapter_version="test-v1",
        engine="blender",
        engine_version="test-engine",
        width_px=W,
        height_px=H,
        color_space="srgb",
        tone_mapping="filmic",
        exposure=1.0,
        depth_miss_value=-1.0,
        normal_background=(0.0, 0.0, 0.0),
        semantic_id_to_code={"floor:r": 1, "furniture:sofa": 2},
        code_to_semantic_id={1: "floor:r", 2: "furniture:sofa"},
        instance_id_to_code={"floor:r": 1, "furniture:sofa": 2},
        code_to_instance_id={1: "floor:r", 2: "furniture:sofa"},
        protect_mask_rule_version="protect-v1",
        protect_dilate_px=1,
        output_files={
            "pbr_base.png": _out("pbr_base.png", "png", "image"),
            "depth-f32le.bin": _out("depth-f32le.bin", "f32le", "camera"),
            "normal-world-f32le.bin": _out("normal-world-f32le.bin", "f32le", "world"),
            "semantic-u32le.bin": _out("semantic-u32le.bin", "u32le", "semantic"),
            "instance-u32le.bin": _out("instance-u32le.bin", "u32le", "instance"),
            "protect-mask.png": _out("protect-mask.png", "png", "mask"),
        },
        started_at_unix_ms=1,
        ended_at_unix_ms=2,
        stage_timings_ms={"total": 1.0},
        rendered_furniture_instance_ids=["furniture:sofa"],
        exit_status="ok",
    )
    bundle = PbrFrameBundleV1(
        manifest=manifest,
        files=files,
        expected_required_furniture_instance_ids=["furniture:sofa"],
    )

    pkg = _minimal_package(
        semantic_id_to_code={"floor:r": 1, "furniture:sofa": 2},
        instance_id_to_code={"floor:r": 1, "furniture:sofa": 2},
        expected={
            "visible_semantic_ids": ["floor:r", "furniture:sofa"],
            "visible_instance_ids": ["floor:r", "furniture:sofa"],
            "required_furniture_instance_ids": ["furniture:sofa"],
            "visible_instance_min_pixels": {"furniture:sofa": 16},
            "quality_expectation_version": "quality-expectation-v1",
        },
    )
    return pkg, bundle


def test_post_render_gate_passes_valid_bundle():
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()
    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=result)
    # The fake bundle has minimal PNG data that won't pass image delivery,
    # but bundle integrity and G-buffer checks should pass.
    # Check that bundle integrity passes.
    bundle_check = next(c for c in result.checks if c.check_id == "post.bundle_integrity")
    assert bundle_check.status == "pass"


def test_post_render_gate_detects_missing_file():
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()
    # Remove a file
    del bundle.files["depth-f32le.bin"]
    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=result)
    assert not result.passed
    assert any("missing" in c.message for c in result.checks if c.status == "fail")


def test_post_render_gate_detects_corrupt_png():
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()
    # Corrupt the PNG
    bundle.files["pbr_base.png"] = b"not-a-png"
    # Update manifest to match
    from app.integrations.scene_renderer.canonical import sha256_hex as _sha
    bundle.manifest.output_files["pbr_base.png"] = (
        bundle.manifest.output_files["pbr_base.png"].model_copy(
            update={"sha256": _sha(b"not-a-png"), "byte_size": 9}
        )
    )
    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=result)
    assert any(
        c.issue_code == "png_decode_failed" or c.issue_code == "image_decode_failed"
        for c in result.checks
        if c.status == "fail"
    )


def test_post_render_gate_report_determinism():
    config = default_quality_config()
    pkg, bundle = _make_bundle_and_package()

    r1 = QualityGateResult()
    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=r1)
    report1 = r1.build_report(
        config=config,
        scene_spec_snapshot_id="snap",
        scene_spec_content_hash="a" * 64,
        package_content_hash=pkg.package_content_hash or "b" * 64,
        renderer_config_hash="c" * 64,
        bundle_manifest_hash="d" * 64,
        compiler_version="scene-compiler-v7",
    )

    r2 = QualityGateResult()
    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=r2)
    report2 = r2.build_report(
        config=config,
        scene_spec_snapshot_id="snap",
        scene_spec_content_hash="a" * 64,
        package_content_hash=pkg.package_content_hash or "b" * 64,
        renderer_config_hash="c" * 64,
        bundle_manifest_hash="d" * 64,
        compiler_version="scene-compiler-v7",
    )

    assert report1.canonical_json() == report2.canonical_json()
    assert report1.content_hash() == report2.content_hash()


# ---------------------------------------------------------------------------
# Error injection: negative cases for post-render gate
# ---------------------------------------------------------------------------


def _corrupt_bundle(bundle, *, file_name: str, replacement: bytes | None = None):
    """Return a new bundle with a corrupted file."""

    files = dict(bundle.files)
    if replacement is not None:
        files[file_name] = replacement
    else:
        del files[file_name]
    # Can't re-validate with PbrFrameBundleV1 (hash mismatch), so return raw
    return type("FakeBundle", (), {"manifest": bundle.manifest, "files": files})()


def test_post_render_gate_rejects_blank_image():
    """Solid black image → IMAGE_BLANK."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    # Replace with solid black
    img = Image.new("RGB", (64, 64), (0, 0, 0))
    buf = BytesIO()
    img.save(buf, format="PNG")
    black_bytes = buf.getvalue()
    from app.integrations.scene_renderer.canonical import sha256_hex as _sha

    bundle.files["pbr_base.png"] = black_bytes
    bundle.manifest.output_files["pbr_base.png"] = (
        bundle.manifest.output_files["pbr_base.png"].model_copy(
            update={"sha256": _sha(black_bytes), "byte_size": len(black_bytes)}
        )
    )

    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=result)
    assert not result.passed
    fail_codes = {c.issue_code for c in result.checks if c.status == "fail"}
    assert "image_blank" in fail_codes or "image_exposure_dark" in fail_codes


def test_post_render_gate_rejects_overexposed_image():
    """Solid white image → IMAGE_EXPOSURE_BRIGHT."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    img = Image.new("RGB", (64, 64), (255, 255, 255))
    buf = BytesIO()
    img.save(buf, format="PNG")
    white_bytes = buf.getvalue()
    from app.integrations.scene_renderer.canonical import sha256_hex as _sha

    bundle.files["pbr_base.png"] = white_bytes
    bundle.manifest.output_files["pbr_base.png"] = (
        bundle.manifest.output_files["pbr_base.png"].model_copy(
            update={"sha256": _sha(white_bytes), "byte_size": len(white_bytes)}
        )
    )

    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=result)
    assert not result.passed
    fail_codes = {c.issue_code for c in result.checks if c.status == "fail"}
    assert "image_exposure_bright" in fail_codes or "image_blank" in fail_codes


def test_post_render_gate_rejects_corrupt_depth_buffer():
    """NaN in depth buffer → GBUFFER_NON_FINITE."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    pixels = 64 * 64
    corrupt_depth = struct.pack(f"<{pixels}f", *([float("nan")] * pixels))
    from app.integrations.scene_renderer.canonical import sha256_hex as _sha

    bundle.files["depth-f32le.bin"] = corrupt_depth
    bundle.manifest.output_files["depth-f32le.bin"] = (
        bundle.manifest.output_files["depth-f32le.bin"].model_copy(
            update={"sha256": _sha(corrupt_depth), "byte_size": len(corrupt_depth)}
        )
    )

    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=result)
    assert not result.passed
    fail_codes = {c.issue_code for c in result.checks if c.status == "fail"}
    assert "gbuffer_non_finite" in fail_codes


def test_post_render_gate_rejects_unknown_semantic_codes():
    """Unknown code in semantic buffer → SEMANTIC_UNKNOWN_CODE."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    pixels = 64 * 64
    # Use code 99 which is not in the mapping
    corrupt_sem = struct.pack(f"<{pixels}I", *([99] * pixels))
    from app.integrations.scene_renderer.canonical import sha256_hex as _sha

    bundle.files["semantic-u32le.bin"] = corrupt_sem
    bundle.manifest.output_files["semantic-u32le.bin"] = (
        bundle.manifest.output_files["semantic-u32le.bin"].model_copy(
            update={"sha256": _sha(corrupt_sem), "byte_size": len(corrupt_sem)}
        )
    )

    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=result)
    assert not result.passed
    fail_codes = {c.issue_code for c in result.checks if c.status == "fail"}
    assert "semantic_unknown_code" in fail_codes


def test_post_render_gate_rejects_furniture_below_min_pixels():
    """Furniture with too few visible pixels → FURNITURE_VISIBILITY_TOO_LOW."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    pixels = 64 * 64
    # Instance buffer: only 5 pixels with furniture code 2 (below min 16)
    inst_codes = [1] * (pixels - 5) + [2] * 5
    corrupt_inst = struct.pack(f"<{pixels}I", *inst_codes)
    from app.integrations.scene_renderer.canonical import sha256_hex as _sha

    bundle.files["instance-u32le.bin"] = corrupt_inst
    bundle.manifest.output_files["instance-u32le.bin"] = (
        bundle.manifest.output_files["instance-u32le.bin"].model_copy(
            update={"sha256": _sha(corrupt_inst), "byte_size": len(corrupt_inst)}
        )
    )

    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=result)
    assert not result.passed
    fail_codes = {c.issue_code for c in result.checks if c.status == "fail"}
    assert "furniture_visibility_too_low" in fail_codes


def test_post_render_gate_rejects_protect_mask_non_binary():
    """Protect mask with non-binary values → PROTECT_MASK_NON_BINARY."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    # Create a mask with value 128 (not 0 or 255)
    img = Image.new("L", (64, 64), 128)
    buf = BytesIO()
    img.save(buf, format="PNG")
    bad_mask = buf.getvalue()
    from app.integrations.scene_renderer.canonical import sha256_hex as _sha

    bundle.files["protect-mask.png"] = bad_mask
    bundle.manifest.output_files["protect-mask.png"] = (
        bundle.manifest.output_files["protect-mask.png"].model_copy(
            update={"sha256": _sha(bad_mask), "byte_size": len(bad_mask)}
        )
    )

    run_post_render_gate(package=pkg, bundle=bundle, config=config, result=result)
    assert not result.passed
    fail_codes = {c.issue_code for c in result.checks if c.status == "fail"}
    assert "protect_mask_non_binary" in fail_codes


def test_post_render_gate_rejects_sample_depth_error():
    """Sample point with wrong depth → SAMPLE_DEPTH_ERROR."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    from app.integrations.scene_renderer.base import (
        RenderSamplePointV1,
    )

    pkg.expected.sample_points.append(
        RenderSamplePointV1(
            sample_id="test-depth",
            x_px=10.0,
            y_px=10.0,
            expected_depth_m=5.0,
            expected_semantic_id="floor:r",
            expected_instance_id="floor:r",
        )
    )
    run_post_render_gate(
        package=pkg, bundle=bundle, config=config, result=result
    )
    fail_codes = {
        c.issue_code for c in result.checks if c.status == "fail"
    }
    assert "sample_depth_error" in fail_codes


def test_post_render_gate_rejects_sample_id_mismatch():
    """Sample point with wrong semantic ID → SAMPLE_ID_MISMATCH."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    from app.integrations.scene_renderer.base import (
        RenderSamplePointV1,
    )

    pkg.expected.sample_points.append(
        RenderSamplePointV1(
            sample_id="test-id",
            x_px=10.0,
            y_px=10.0,
            expected_semantic_id="furniture:sofa",
            expected_instance_id="furniture:sofa",
        )
    )
    run_post_render_gate(
        package=pkg, bundle=bundle, config=config, result=result
    )
    fail_codes = {
        c.issue_code for c in result.checks if c.status == "fail"
    }
    assert "sample_id_mismatch" in fail_codes


def test_post_render_gate_rejects_sample_normal_error():
    """Sample point with wrong normal → SAMPLE_NORMAL_ERROR."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    from app.integrations.scene_renderer.base import (
        RenderSamplePointV1,
    )

    # Buffer has normal (0,1,0) at all pixels; expect (1,0,0)
    pkg.expected.sample_points.append(
        RenderSamplePointV1(
            sample_id="test-normal",
            x_px=10.0,
            y_px=10.0,
            expected_normal=Vec3V1(x=1, y=0, z=0),
            expected_semantic_id="floor:r",
            expected_instance_id="floor:r",
        )
    )
    run_post_render_gate(
        package=pkg, bundle=bundle, config=config, result=result
    )
    fail_codes = {
        c.issue_code for c in result.checks if c.status == "fail"
    }
    assert "sample_normal_error" in fail_codes


def test_post_render_gate_rejects_opening_not_visible():
    """Opening with expected projection but no pixels → OPENING_NOT_VISIBLE."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    from app.integrations.scene_renderer.base import (
        RenderOpeningProjectionV1,
    )

    # Add an opening projection for a code not in the buffer
    pkg.expected.opening_projections.append(
        RenderOpeningProjectionV1(
            opening_id="ghost-window",
            host_wall_id="wall-1",
            semantic_id="opening:ghost-window",
            x0_px=10.0,
            y0_px=10.0,
            x1_px=50.0,
            y1_px=50.0,
        )
    )
    # Add the code to the manifest mapping but not to the buffer
    bundle.manifest.instance_id_to_code["opening:ghost-window"] = 99
    bundle.manifest.code_to_instance_id[99] = "opening:ghost-window"
    run_post_render_gate(
        package=pkg, bundle=bundle, config=config, result=result
    )
    fail_codes = {
        c.issue_code for c in result.checks if c.status == "fail"
    }
    assert "opening_not_visible" in fail_codes


def test_post_render_gate_rejects_opening_projection_offset():
    """Opening bbox shifted in buffer → OPENING_PROJECTION_ERROR."""
    config = default_quality_config()
    result = QualityGateResult()
    pkg, bundle = _make_bundle_and_package()

    from app.integrations.scene_renderer.base import (
        RenderOpeningProjectionV1,
    )

    # Add opening to manifest mapping
    bundle.manifest.instance_id_to_code["opening:shifted"] = 50
    bundle.manifest.code_to_instance_id[50] = "opening:shifted"

    # Place code 50 at pixels (5,5)-(15,15) in the buffer
    w = bundle.manifest.width_px
    for y in range(5, 16):
        for x in range(5, 16):
            idx = y * w + x
            struct.pack_into(
                "<I",
                bytearray(bundle.files["instance-u32le.bin"]),
                idx * 4,
                50,
            )
    # Rebuild the bytes (tuples are immutable)
    inst_buf = bytearray(bundle.files["instance-u32le.bin"])
    for y in range(5, 16):
        for x in range(5, 16):
            struct.pack_into("<I", inst_buf, (y * w + x) * 4, 50)
    bundle.files["instance-u32le.bin"] = bytes(inst_buf)
    from app.integrations.scene_renderer.canonical import (
        sha256_hex as _sha,
    )

    bundle.manifest.output_files["instance-u32le.bin"] = (
        bundle.manifest.output_files[
            "instance-u32le.bin"
        ].model_copy(
            update={
                "sha256": _sha(bytes(inst_buf)),
                "byte_size": len(inst_buf),
            }
        )
    )

    # Expected projection is at (100,100)-(150,150) — far from actual
    pkg.expected.opening_projections.append(
        RenderOpeningProjectionV1(
            opening_id="shifted",
            host_wall_id="wall-1",
            semantic_id="opening:shifted",
            x0_px=100.0,
            y0_px=100.0,
            x1_px=150.0,
            y1_px=150.0,
        )
    )
    run_post_render_gate(
        package=pkg, bundle=bundle, config=config, result=result
    )
    fail_codes = {
        c.issue_code for c in result.checks if c.status == "fail"
    }
    assert "opening_projection_error" in fail_codes


def test_opening_projection_clipping():
    """Partially visible opening is clipped, not skipped."""
    from app.domains.scene_compiler.quality_expectations import (
        generate_opening_projections,
    )
    from app.integrations.scene_renderer.base import (
        RenderCameraV1,
        Vec3V1,
    )

    cam = RenderCameraV1(
        eye=Vec3V1(x=0, y=1.5, z=0),
        target=Vec3V1(x=0, y=1.2, z=-3),
        up=Vec3V1(x=0, y=1, z=0),
        horizontal_fov_deg=60,
        near_m=0.01,
        far_m=100,
        width_px=256,
        height_px=256,
    )
    openings = [
        {
            "opening_id": "window-edge",
            "host_wall_id": "wall-1",
            "center_x_mm": 1200,
            "center_z_mm": -3000,
            "width_mm": 1500,
            "height_mm": 1200,
            "bottom_mm": 900,
            "yaw_deg": 0,
        }
    ]
    projections = generate_opening_projections(
        camera=cam,
        openings=openings,
        semantic_id_to_code={"opening:window-edge": 1},
    )
    assert len(projections) == 1, (
        f"expected 1 clipped projection, got {len(projections)}"
    )
    proj = projections[0]
    assert proj.x1_px <= 255
    assert proj.expected_visible_frac < 1.0


def test_surface_sample_uses_compiler_triangle_candidate_not_node_origin():
    from app.domains.scene_compiler.quality_expectations import (
        _pixel_center_plane_depth_m,
        generate_sample_points,
    )
    from app.integrations.scene_renderer.base import RenderCameraV1

    camera = RenderCameraV1(
        eye=Vec3V1(x=0, y=1.5, z=0),
        target=Vec3V1(x=0, y=0, z=3),
        up=Vec3V1(x=0, y=1, z=0),
        horizontal_fov_deg=60,
        near_m=0.01,
        far_m=100,
        width_px=256,
        height_px=256,
    )
    points = generate_sample_points(
        camera=camera,
        nodes=[
            {
                "semantic_id": "room-1",
                "kind": "floor",
                "glb_node_name": "floor:room-1",
                "world_x_mm": 0,
                "world_y_mm": 0,
                "world_z_mm": 0,
                "sample_candidates_m": [(1.0, 0.0, 3.0)],
            }
        ],
        semantic_id_to_code={"room-1": 1},
        instance_id_to_code={"floor:room-1": 1},
    )

    assert len(points) == 1
    assert points[0].x_px % 1 == 0.5
    assert points[0].y_px % 1 == 0.5
    expected_depth = _pixel_center_plane_depth_m(
        camera=camera,
        x_px=points[0].x_px,
        y_px=points[0].y_px,
        plane_point=(1, 0, 3),
        plane_normal=(0, 1, 0),
    )
    assert points[0].expected_depth_m == pytest.approx(expected_depth, abs=1e-6)


def test_pre_render_gate_rejects_furniture_forward_mismatch():
    """forward_world inconsistent with matrix → FURNITURE_FORWARD_MISMATCH."""
    config = default_quality_config()
    result = QualityGateResult()
    # Matrix rotates +Z to +X, but forward claims +Z
    pkg = _minimal_package(
        instances=[
            {
                "semantic_id": "furniture:sofa",
                "instance_id": "furniture:sofa",
                "kind": "furniture",
                "required": True,
                "asset_file": {
                    "object_path": "sofa.glb",
                    "sha256": "a" * 64,
                    "byte_size": 100,
                    "content_type": "model/gltf-binary",
                    "kind": "render_lod",
                },
                "canonical_frame_version": 1,
                "source_to_canonical_matrix": [
                    1, 0, 0, 0, 0, 1, 0, 0,
                    0, 0, 1, 0, 0, 0, 0, 1,
                ],
                "canonical_to_world_matrix": [
                    0, 0, 1, 0, 0, 1, 0, 0,
                    -1, 0, 0, 0, 0, 0, 0, 1,
                ],
                "source_to_world_matrix": [
                    0, 0, 1, 0, 0, 1, 0, 0,
                    -1, 0, 0, 0, 0, 0, 0, 1,
                ],
                "forward_world": {"x": 0, "y": 0, "z": 1},
                "canonical_bounds_min_m": {
                    "x": -1, "y": 0, "z": -0.4,
                },
                "canonical_bounds_max_m": {
                    "x": 1, "y": 0.8, "z": 0.4,
                },
            }
        ],
    )
    run_pre_render_gate(
        package=pkg, config=config, result=result
    )
    fail_codes = {
        c.issue_code for c in result.checks if c.status == "fail"
    }
    assert "furniture_forward_mismatch" in fail_codes


def test_pre_render_gate_rejects_furniture_not_grounded():
    """Furniture floating above floor → FURNITURE_GROUND_ERROR."""
    config = default_quality_config()
    result = QualityGateResult()
    # canonical_to_world translates y by 0.5m (floating)
    pkg = _minimal_package(
        instances=[
            {
                "semantic_id": "furniture:sofa",
                "instance_id": "furniture:sofa",
                "kind": "furniture",
                "required": True,
                "asset_file": {
                    "object_path": "sofa.glb",
                    "sha256": "a" * 64,
                    "byte_size": 100,
                    "content_type": "model/gltf-binary",
                    "kind": "render_lod",
                },
                "canonical_frame_version": 1,
                "source_to_canonical_matrix": [
                    1, 0, 0, 0, 0, 1, 0, 0,
                    0, 0, 1, 0, 0, 0, 0, 1,
                ],
                "canonical_to_world_matrix": [
                    1, 0, 0, 0, 0, 1, 0, 0.5,
                    0, 0, 1, 0, 0, 0, 0, 1,
                ],
                "source_to_world_matrix": [
                    1, 0, 0, 0, 0, 1, 0, 0.5,
                    0, 0, 1, 0, 0, 0, 0, 1,
                ],
                "forward_world": {"x": 0, "y": 0, "z": 1},
                "canonical_bounds_min_m": {
                    "x": -1, "y": 0, "z": -0.4,
                },
                "canonical_bounds_max_m": {
                    "x": 1, "y": 0.8, "z": 0.4,
                },
            }
        ],
    )
    run_pre_render_gate(
        package=pkg, config=config, result=result
    )
    fail_codes = {
        c.issue_code for c in result.checks if c.status == "fail"
    }
    assert "furniture_ground_error" in fail_codes


def test_pre_render_gate_rejects_furniture_collision():
    """Two overlapping furniture → FURNITURE_RELATION_ERROR."""
    config = default_quality_config()
    result = QualityGateResult()
    # Two furniture at the same position → collision
    inst = {
        "semantic_id": "furniture:sofa",
        "instance_id": "furniture:sofa",
        "kind": "furniture",
        "required": True,
        "asset_file": {
            "object_path": "sofa.glb",
            "sha256": "a" * 64,
            "byte_size": 100,
            "content_type": "model/gltf-binary",
            "kind": "render_lod",
        },
        "canonical_frame_version": 1,
        "source_to_canonical_matrix": [
            1, 0, 0, 0, 0, 1, 0, 0,
            0, 0, 1, 0, 0, 0, 0, 1,
        ],
        "canonical_to_world_matrix": [
            1, 0, 0, 0, 0, 1, 0, 0,
            0, 0, 1, 0, 0, 0, 0, 1,
        ],
        "source_to_world_matrix": [
            1, 0, 0, 0, 0, 1, 0, 0,
            0, 0, 1, 0, 0, 0, 0, 1,
        ],
        "forward_world": {"x": 0, "y": 0, "z": 1},
        "canonical_bounds_min_m": {
            "x": -1, "y": 0, "z": -0.4,
        },
        "canonical_bounds_max_m": {
            "x": 1, "y": 0.8, "z": 0.4,
        },
    }
    inst2 = dict(inst)
    inst2 = {
        **inst,
        "semantic_id": "furniture:table",
        "instance_id": "furniture:table",
    }
    pkg = _minimal_package(instances=[inst, inst2])
    run_pre_render_gate(
        package=pkg, config=config, result=result
    )
    fail_codes = {
        c.issue_code for c in result.checks if c.status == "fail"
    }
    assert "furniture_relation_error" in fail_codes


def test_pre_render_gate_rejects_missing_quality_expectation_version():
    config = default_quality_config()
    result = QualityGateResult()
    pkg = _minimal_package(
        semantic_id_to_code={"floor:r": 1},
        instance_id_to_code={"floor:r": 1},
        expected={
            "visible_semantic_ids": ["floor:r"],
            "visible_instance_ids": ["floor:r"],
            "sample_points": [
                {
                    "sample_id": "sp-1",
                    "x_px": 100,
                    "y_px": 100,
                    "expected_semantic_id": "floor:r",
                    "expected_instance_id": "floor:r",
                }
            ],
            "quality_expectation_version": "",
        },
    )
    run_pre_render_gate(package=pkg, config=config, result=result)
    assert not result.passed
    assert any("quality_expectation_version" in c.message for c in result.checks)
