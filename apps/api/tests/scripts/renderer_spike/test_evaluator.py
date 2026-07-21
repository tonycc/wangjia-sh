"""RENDER-001 step 3: independent frame evaluator + expected golden helpers."""

from __future__ import annotations

import math
import struct
from io import BytesIO

from PIL import Image, ImageDraw

from scripts.renderer_spike.canonical import package_content_hash
from scripts.renderer_spike.contracts import (
    SPIKE_SCHEMA_VERSION,
    CoordinateSystemV1,
    SpikeCameraV1,
    SpikeExpectedV1,
    SpikeFileRefV1,
    SpikeFrameBundleManifestV1,
    SpikeFrameBundleV1,
    SpikeInstanceV1,
    SpikeLightingV1,
    SpikeOpeningProjectionV1,
    SpikeSamplePointV1,
    SpikeScenePackageV1,
    SpikeVec3V1,
)
from scripts.renderer_spike.evaluator import (
    DEPTH_TOL_M,
    NORMAL_TOL_DEG,
    OPENING_PROJ_TOL_PX,
    build_opening_projection,
    build_sample_point,
    evaluate_frame_bundle,
    project_world_point_px,
)


def _vec(x: float, y: float, z: float) -> SpikeVec3V1:
    return SpikeVec3V1(x=x, y=y, z=z)


def _package(
    *,
    expected: SpikeExpectedV1,
    width: int = 64,
    height: int = 64,
) -> SpikeScenePackageV1:
    pkg = SpikeScenePackageV1(
        schema_version=SPIKE_SCHEMA_VERSION,
        fixture_id="eval-unit",
        target_room_id="room-1",
        scene_spec_snapshot_id="snap-eval",
        scene_spec_content_hash="a" * 64,
        compiler_version="scene-compiler-v6",
        geometry_rules_version="scene-geometry-v3",
        asset_match_rules_version="scene-asset-match-v6",
        compiler_manifest_hash="b" * 64,
        compiler_manifest_canonical_json='{"schema_version":1}',
        preview_glb_hash="c" * 64,
        coordinate_system=CoordinateSystemV1(),
        camera=SpikeCameraV1(
            eye=_vec(0.0, 1.6, 0.0),
            target=_vec(0.0, 1.2, 4.0),
            up=_vec(0.0, 1.0, 0.0),
            horizontal_fov_deg=60.0,
            near_m=0.05,
            far_m=50.0,
            width_px=width,
            height_px=height,
        ),
        lighting=SpikeLightingV1(
            rig_id="stylekit-light-v1",
            exposure=1.0,
            color_space="srgb",
            tone_mapping="aces",
        ),
        assets=[
            SpikeFileRefV1(
                path="artifacts/preview.glb",
                sha256="d" * 64,
                kind="preview_glb",
                byte_size=1,
            )
        ],
        instances=[
            SpikeInstanceV1(
                semantic_id="floor-1",
                instance_id="node:floor-1",
                kind="structure",
                translation_m=_vec(0.0, 0.0, 2.0),
                rotation_deg=_vec(0.0, 0.0, 0.0),
                scale=_vec(1.0, 1.0, 1.0),
                binding_version="v1",
            ),
            SpikeInstanceV1(
                semantic_id="door-1",
                instance_id="opening:door-1",
                kind="opening",
                translation_m=_vec(1.0, 1.0, 3.0),
                rotation_deg=_vec(0.0, 0.0, 0.0),
                scale=_vec(1.0, 1.0, 1.0),
                binding_version="v1",
            ),
        ],
        expected=expected,
        package_tool_version="pkg-v1",
        git_commit="local",
    )
    return pkg.model_copy(update={"package_content_hash": package_content_hash(pkg)})


def _png_rgb(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (width, height), rgb)
    # add mild gradient so PBR dynamic range passes
    draw = ImageDraw.Draw(img)
    for x in range(width):
        shade = 40 + int(140 * x / max(1, width - 1))
        draw.line([(x, 0), (x, height - 1)], fill=(shade, shade // 2 + 40, 80))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _png_mask(width: int, height: int) -> bytes:
    img = Image.new("L", (width, height), 0)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _paint_rect(
    codes: list[int],
    width: int,
    *,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    code: int,
) -> None:
    height = len(codes) // width
    for y in range(max(0, y0), min(height, y1 + 1)):
        for x in range(max(0, x0), min(width, x1 + 1)):
            codes[y * width + x] = code


def _bundle_from_scene(
    package: SpikeScenePackageV1,
    *,
    break_depth: bool = False,
    break_opening: bool = False,
    shrink_opening: bool = False,
    blank_pbr: bool = False,
) -> SpikeFrameBundleV1:
    w = package.camera.width_px
    h = package.camera.height_px
    pixels = w * h
    miss = -1.0

    sem_ids = sorted(package.expected.visible_semantic_ids)
    inst_ids = sorted(package.expected.visible_instance_ids)
    sem_map = {sid: i + 1 for i, sid in enumerate(sem_ids)}
    inst_map = {iid: i + 1 for i, iid in enumerate(inst_ids)}

    sem_codes = [0] * pixels
    inst_codes = [0] * pixels
    depth = [miss] * pixels
    normals = [0.0] * (pixels * 3)

    # fill a background structure region so coverage / PBR non-empty pass
    floor_sem = sem_map.get("floor-1", 1)
    floor_inst = inst_map.get("node:floor-1", 1)
    _paint_rect(sem_codes, w, x0=4, y0=4, x1=w - 5, y1=h - 5, code=floor_sem)
    _paint_rect(inst_codes, w, x0=4, y0=4, x1=w - 5, y1=h - 5, code=floor_inst)
    for y in range(4, h - 4):
        for x in range(4, w - 4):
            idx = y * w + x
            depth[idx] = 3.0
            normals[idx * 3 : idx * 3 + 3] = [0.0, 1.0, 0.0]

    for sample in package.expected.structure_sample_points:
        x = int(round(sample.x_px))
        y = int(round(sample.y_px))
        if x < 0 or y < 0 or x >= w or y >= h:
            continue
        idx = y * w + x
        sem_codes[idx] = sem_map[sample.expected_semantic_id]
        inst_codes[idx] = inst_map[sample.expected_instance_id]
        d = sample.expected_depth_m if sample.expected_depth_m is not None else 2.0
        if break_depth:
            d += DEPTH_TOL_M * 3
        depth[idx] = d
        if sample.expected_normal is not None:
            n = sample.expected_normal
            normals[idx * 3 : idx * 3 + 3] = [n.x, n.y, n.z]
        else:
            normals[idx * 3 : idx * 3 + 3] = [0.0, 1.0, 0.0]

    for proj in package.expected.opening_projections:
        code = inst_map.get(f"opening:{proj.opening_id}") or inst_map.get(proj.semantic_id)
        assert code is not None
        x0 = int(math.floor(proj.x0_px))
        y0 = int(math.floor(proj.y0_px))
        x1 = int(math.ceil(proj.x1_px))
        y1 = int(math.ceil(proj.y1_px))
        if break_opening:
            x0 -= int(OPENING_PROJ_TOL_PX) + 3
            x1 += int(OPENING_PROJ_TOL_PX) + 3
        if shrink_opening:
            x0 += int(OPENING_PROJ_TOL_PX) + 1
            x1 -= int(OPENING_PROJ_TOL_PX) + 1
        sem_code = sem_map.get(proj.semantic_id, floor_sem)
        _paint_rect(sem_codes, w, x0=x0, y0=y0, x1=x1, y1=y1, code=sem_code)
        _paint_rect(inst_codes, w, x0=x0, y0=y0, x1=x1, y1=y1, code=code)
        for y in range(max(0, y0), min(h, y1 + 1)):
            for x in range(max(0, x0), min(w, x1 + 1)):
                idx = y * w + x
                depth[idx] = 3.5
                normals[idx * 3 : idx * 3 + 3] = [0.0, 0.0, -1.0]

    if blank_pbr:
        img = Image.new("RGB", (w, h), (0, 0, 0))
        buf = BytesIO()
        img.save(buf, format="PNG")
        pbr = buf.getvalue()
    else:
        pbr = _png_rgb(w, h, (120, 110, 100))

    files = {
        "depth-f32le.bin": struct.pack(f"<{pixels}f", *depth),
        "normal-world-f32le.bin": struct.pack(f"<{pixels * 3}f", *normals),
        "semantic-u32le.bin": struct.pack(f"<{pixels}I", *sem_codes),
        "instance-u32le.bin": struct.pack(f"<{pixels}I", *inst_codes),
        "pbr_base.png": pbr,
        "protect-mask.png": _png_mask(w, h),
    }

    from hashlib import sha256

    output_hashes = {name: sha256(blob).hexdigest() for name, blob in files.items()}
    manifest = SpikeFrameBundleManifestV1(
        package_content_hash=package.package_content_hash or "",
        candidate_id="synthetic",
        adapter_version="synth-v1",
        engine_version="synth-engine",
        width_px=w,
        height_px=h,
        color_space="srgb",
        tone_mapping="aces",
        exposure=1.0,
        depth_miss_value=miss,
        normal_background=(0.0, 0.0, 0.0),
        semantic_id_to_code=sem_map,
        code_to_semantic_id={c: s for s, c in sem_map.items()},
        instance_id_to_code=inst_map,
        code_to_instance_id={c: i for i, c in inst_map.items()},
        protect_mask_rule_version="protect-v1",
        protect_dilate_px=1,
        output_files=output_hashes,
        started_at_unix_ms=1,
        ended_at_unix_ms=2,
        stage_timings_ms={"total": 1.0},
        peak_rss_bytes=1024,
        warnings=[],
        exit_status="ok",
    )
    return SpikeFrameBundleV1(manifest=manifest, files=files)


def test_project_and_build_sample_helpers_are_finite() -> None:
    expected = SpikeExpectedV1(
        visible_semantic_ids=["floor-1"],
        visible_instance_ids=["node:floor-1"],
    )
    package = _package(expected=expected)
    pix = project_world_point_px(package, (0.0, 0.0, 4.0))
    assert pix is not None
    sample = build_sample_point(
        package,
        sample_id="floor",
        point_m=(0.0, 0.01, 3.0),
        expected_semantic_id="floor-1",
        expected_instance_id="node:floor-1",
        expected_normal=(0.0, 1.0, 0.0),
    )
    assert sample is not None
    assert sample.expected_depth_m is not None
    assert 0.0 <= sample.x_px < package.camera.width_px
    opening = build_opening_projection(
        package,
        opening_id="door-1",
        semantic_id="door-1",
        corners_m=[
            (-0.4, 0.0, 3.5),
            (0.4, 0.0, 3.5),
            (-0.4, 2.0, 3.5),
            (0.4, 2.0, 3.5),
        ],
    )
    assert opening is not None
    assert opening.x1_px >= opening.x0_px


def test_evaluator_passes_synthetic_perfect_bundle() -> None:
    sample = SpikeSamplePointV1(
        sample_id="floor-center",
        x_px=32.0,
        y_px=40.0,
        expected_semantic_id="floor-1",
        expected_instance_id="node:floor-1",
        expected_depth_m=3.0,
        expected_normal=_vec(0.0, 1.0, 0.0),
    )
    opening = SpikeOpeningProjectionV1(
        opening_id="door-1",
        semantic_id="door-1",
        x0_px=20.0,
        y0_px=18.0,
        x1_px=28.0,
        y1_px=42.0,
    )
    expected = SpikeExpectedV1(
        visible_semantic_ids=["floor-1", "door-1"],
        visible_instance_ids=["node:floor-1", "opening:door-1"],
        opening_projections=[opening],
        structure_sample_points=[sample],
    )
    package = _package(expected=expected)
    bundle = _bundle_from_scene(package)
    report = evaluate_frame_bundle(package, bundle)
    assert report.hard_gate_passed, [i.code for i in report.issues]
    assert report.metrics["sample_id_accuracy"] == 1.0


def test_evaluator_fails_depth_and_opening_and_blank_pbr() -> None:
    sample = SpikeSamplePointV1(
        sample_id="floor-center",
        x_px=32.0,
        y_px=40.0,
        expected_semantic_id="floor-1",
        expected_instance_id="node:floor-1",
        expected_depth_m=3.0,
        expected_normal=_vec(0.0, 1.0, 0.0),
    )
    opening = SpikeOpeningProjectionV1(
        opening_id="door-1",
        semantic_id="door-1",
        x0_px=20.0,
        y0_px=18.0,
        x1_px=28.0,
        y1_px=42.0,
    )
    expected = SpikeExpectedV1(
        visible_semantic_ids=["floor-1", "door-1"],
        visible_instance_ids=["node:floor-1", "opening:door-1"],
        opening_projections=[opening],
        structure_sample_points=[sample],
    )
    package = _package(expected=expected)

    depth_report = evaluate_frame_bundle(
        package, _bundle_from_scene(package, break_depth=True)
    )
    assert any(i.code == "sample_depth_error" for i in depth_report.issues)
    assert not depth_report.hard_gate_passed

    opening_report = evaluate_frame_bundle(
        package, _bundle_from_scene(package, break_opening=True)
    )
    assert any(i.code == "opening_projection_error" for i in opening_report.issues)

    shrink_report = evaluate_frame_bundle(
        package, _bundle_from_scene(package, shrink_opening=True)
    )
    assert any(i.code == "opening_projection_error" for i in shrink_report.issues)

    blank_report = evaluate_frame_bundle(
        package, _bundle_from_scene(package, blank_pbr=True)
    )
    assert any(i.code == "pbr_blank" for i in blank_report.issues)

    # normal tolerance constant remains tight
    assert DEPTH_TOL_M == 0.005
    assert NORMAL_TOL_DEG == 1.0


def test_evaluator_rejects_required_furniture_without_real_lod_or_pixels() -> None:
    furniture_id = "furniture:sofa:0"
    expected = SpikeExpectedV1(
        visible_semantic_ids=["floor-1", "sofa:0"],
        visible_instance_ids=["node:floor-1", furniture_id],
        required_furniture_instance_ids=[furniture_id],
        visible_instance_min_pixels={furniture_id: 8},
    )
    package = _package(expected=expected)
    identity = [
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
    ]
    furniture = SpikeInstanceV1(
        semantic_id="sofa:0",
        instance_id=furniture_id,
        kind="furniture",
        translation_m=_vec(0.0, 0.0, 4.0),
        rotation_deg=_vec(0.0, 0.0, 0.0),
        scale=_vec(1.0, 1.0, 1.0),
        binding_version="asset-v1",
        required=True,
        canonical_frame_version=1,
        source_to_canonical_matrix=identity,
        world_matrix=identity,
        source_to_world_matrix=identity,
        forward_world=_vec(0.0, 0.0, 1.0),
        canonical_bounds_min_m=_vec(-1.0, 0.0, -0.4),
        canonical_bounds_max_m=_vec(1.0, 0.8, 0.4),
    )
    package = package.model_copy(update={"instances": [*package.instances, furniture]})
    package = package.model_copy(update={"package_content_hash": package_content_hash(package)})
    report = evaluate_frame_bundle(package, _bundle_from_scene(package))
    codes = {issue.code for issue in report.issues}
    assert "required_furniture_lod_missing" in codes
    assert "furniture_visibility_too_low" in codes
    assert not report.hard_gate_passed
