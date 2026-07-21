"""RENDER-002 production renderer boundary contracts."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domains.scene_compiler.canonical import sha256_hex
from app.integrations.scene_renderer.base import (
    AdapterCapabilityReport,
    AdapterHealthReport,
    CancelResult,
    CoordinateSystemV1,
    RenderCameraV1,
    RenderExpectedV1,
    RenderFileRefV1,
    RenderInstanceV1,
    RenderLightingV1,
    RenderScenePackageV1,
    SceneRendererAdapter,
    SceneRendererError,
    SceneRendererErrorCode,
    Vec3V1,
    package_canonical_json,
    package_content_hash,
)
from app.integrations.scene_renderer.bundle import (
    BundleOutputFileV1,
    PbrFrameBundleManifestV1,
    PbrFrameBundleV1,
    bundle_manifest_content_hash,
    pbr_bundle_object_paths,
)

HEX_A = "a" * 64
HEX_B = "b" * 64
HEX_C = "c" * 64
HEX_D = "d" * 64
HEX_E = "e" * 64


def _identity_matrix() -> list[float]:
    return [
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


def _file_ref(path: str, *, kind: str = "render_lod") -> RenderFileRefV1:
    return RenderFileRefV1(
        object_path=path,
        sha256=HEX_A,
        byte_size=123,
        content_type="model/gltf-binary",
        kind=kind,
        license_id="reviewed-license",
        quality_version="qa-v1",
    )


def _package(*, package_hash: str | None = None) -> RenderScenePackageV1:
    asset = _file_ref("design-assets/tenant-a/sofa/render.glb")
    return RenderScenePackageV1(
        tenant_id="tenant-a",
        render_job_id="job-1",
        render_scene_id="scene-1",
        target_room_id="room-living",
        scene_spec_snapshot_id="snapshot-1",
        scene_spec_content_hash=HEX_A,
        compiler_version="scene-compiler-v7",
        geometry_rules_version="scene-geometry-v4",
        asset_match_rules_version="scene-asset-match-v7",
        compile_input_hash=HEX_B,
        render_artifact_id="artifact-1",
        render_glb=_file_ref("compiled-scenes/tenant-a/snapshot-1/render.glb", kind="render_glb"),
        manifest_object=_file_ref(
            "compiled-scenes/tenant-a/snapshot-1/render.manifest.json",
            kind="manifest",
        ),
        coordinate_system=CoordinateSystemV1(),
        camera=RenderCameraV1(
            eye=Vec3V1(x=0.0, y=1.6, z=-4.0),
            target=Vec3V1(x=0.0, y=1.2, z=0.0),
            up=Vec3V1(x=0.0, y=1.0, z=0.0),
            horizontal_fov_deg=65.0,
            near_m=0.1,
            far_m=50.0,
            width_px=2,
            height_px=2,
        ),
        lighting=RenderLightingV1(
            rig_id="stylekit-lighting-v1",
            exposure=1.0,
            color_space="srgb",
            tone_mapping="filmic",
        ),
        assets=[asset],
        instances=[
            RenderInstanceV1(
                semantic_id="furniture:sofa",
                instance_id="furniture:slot-sofa",
                kind="furniture",
                required=True,
                asset_file=asset,
                canonical_frame_version=1,
                source_to_canonical_matrix=_identity_matrix(),
                canonical_to_world_matrix=_identity_matrix(),
                source_to_world_matrix=_identity_matrix(),
                forward_world=Vec3V1(x=0.0, y=0.0, z=1.0),
                canonical_bounds_min_m=Vec3V1(x=-1.0, y=0.0, z=-0.4),
                canonical_bounds_max_m=Vec3V1(x=1.0, y=0.8, z=0.4),
            )
        ],
        expected=RenderExpectedV1(
            visible_semantic_ids=["furniture:sofa"],
            visible_instance_ids=["furniture:slot-sofa"],
            required_furniture_instance_ids=["furniture:slot-sofa"],
        ),
        semantic_id_to_code={"furniture:sofa": 1},
        instance_id_to_code={"furniture:slot-sofa": 1},
        protect_mask_rule_version="protect-v1",
        package_tool_version="render-package-v1",
        package_content_hash=package_hash,
    )


def _bundle_files() -> dict[str, bytes]:
    return {
        "pbr_base.png": b"\x89PNG\r\n\x1a\npng-pbr",
        "depth-f32le.bin": b"\x00" * 16,
        "normal-world-f32le.bin": b"\x00" * 48,
        "semantic-u32le.bin": b"\x00" * 16,
        "instance-u32le.bin": b"\x00" * 16,
        "protect-mask.png": b"\x89PNG\r\n\x1a\npng-mask",
    }


def _manifest(files: dict[str, bytes]) -> PbrFrameBundleManifestV1:
    paths = pbr_bundle_object_paths(
        tenant_id="tenant-a",
        scene_spec_snapshot_id="snapshot-1",
        renderer_config_hash=HEX_C,
        package_content_hash=HEX_D,
        bundle_manifest_hash=HEX_E,
    )
    return PbrFrameBundleManifestV1(
        package_content_hash=HEX_D,
        renderer_config_hash=HEX_C,
        adapter_id="blender-eevee",
        adapter_version="scene-renderer-blender-v1",
        engine="blender",
        engine_version="4.5.11 LTS",
        width_px=2,
        height_px=2,
        color_space="srgb",
        tone_mapping="filmic",
        exposure=1.0,
        depth_miss_value=-1.0,
        normal_background=(0.0, 0.0, 0.0),
        semantic_id_to_code={"furniture:sofa": 1},
        code_to_semantic_id={1: "furniture:sofa"},
        instance_id_to_code={"furniture:slot-sofa": 1},
        code_to_instance_id={1: "furniture:slot-sofa"},
        protect_mask_rule_version="protect-v1",
        protect_dilate_px=1,
        output_files={
            name: BundleOutputFileV1(
                object_path=paths[name],
                sha256=sha256_hex(blob),
                byte_size=len(blob),
                content_type="application/octet-stream",
                dtype=(
                    "f32le"
                    if "f32le" in name
                    else "u32le"
                    if "u32le" in name
                    else "png"
                ),
                coordinate_space=(
                    "world"
                    if name == "normal-world-f32le.bin"
                    else "camera"
                    if name == "depth-f32le.bin"
                    else "semantic"
                    if name == "semantic-u32le.bin"
                    else "instance"
                    if name == "instance-u32le.bin"
                    else "mask"
                    if name == "protect-mask.png"
                    else "image"
                ),
            )
            for name, blob in files.items()
        },
        started_at_unix_ms=1,
        ended_at_unix_ms=2,
        stage_timings_ms={"total": 1.0},
        peak_rss_bytes=1024,
        exit_status="ok",
    )


def test_package_hash_is_canonical_and_excludes_self_hash() -> None:
    package = _package()
    digest = package_content_hash(package)

    stamped = _package(package_hash=digest)
    assert package_content_hash(stamped) == digest
    assert '"package_content_hash":null' in package_canonical_json(stamped)


def test_package_rejects_required_furniture_without_authoritative_transform() -> None:
    with pytest.raises(ValidationError, match="required furniture missing"):
        RenderInstanceV1(
            semantic_id="furniture:sofa",
            instance_id="furniture:slot-sofa",
            kind="furniture",
            required=True,
        )


def test_package_rejects_signed_or_absolute_asset_paths() -> None:
    with pytest.raises(ValidationError, match="object path"):
        _file_ref("https://storage.example.com/a.glb?signature=secret")
    with pytest.raises(ValidationError, match="object path"):
        _file_ref("/tmp/render.glb")


def test_bundle_requires_exact_six_outputs_and_matching_hashes() -> None:
    files = _bundle_files()
    manifest = _manifest(files)
    bundle = PbrFrameBundleV1(manifest=manifest, files=files)

    assert bundle.manifest.output_files["pbr_base.png"].sha256 == sha256_hex(
        b"\x89PNG\r\n\x1a\npng-pbr"
    )
    assert bundle_manifest_content_hash(bundle.manifest)

    bad_files = {**files, "pbr_base.png": b"changed"}
    with pytest.raises(ValidationError, match="pbr_base.png.*byte_size|sha256"):
        PbrFrameBundleV1(manifest=manifest, files=bad_files)

    missing = dict(files)
    missing.pop("protect-mask.png")
    with pytest.raises(ValidationError, match="missing"):
        PbrFrameBundleV1(manifest=manifest, files=missing)


def test_bundle_locks_gbuffer_byte_lengths() -> None:
    files = {**_bundle_files(), "depth-f32le.bin": b"\x00" * 12}
    manifest = _manifest(files)
    with pytest.raises(ValidationError, match="depth-f32le.bin length mismatch"):
        PbrFrameBundleV1(manifest=manifest, files=files)


def test_bundle_rejects_fake_png_bytes() -> None:
    files = {**_bundle_files(), "pbr_base.png": b"fake-png-pbr"}
    manifest = _manifest(files)
    with pytest.raises(ValidationError, match="pbr_base.png png signature mismatch"):
        PbrFrameBundleV1(manifest=manifest, files=files)


def test_bundle_rejects_failed_exit_status() -> None:
    files = _bundle_files()
    payload = _manifest(files).model_dump(mode="python")
    payload["exit_status"] = "failed"
    with pytest.raises(ValidationError, match="exit_status must be ok"):
        PbrFrameBundleManifestV1(**payload)


def test_pbr_object_paths_are_content_addressed_and_not_signed_urls() -> None:
    paths = pbr_bundle_object_paths(
        tenant_id="tenant-a",
        scene_spec_snapshot_id="snapshot-1",
        renderer_config_hash=HEX_A,
        package_content_hash=HEX_B,
        bundle_manifest_hash=HEX_C,
    )
    assert set(paths) == {
        "pbr_base.png",
        "depth-f32le.bin",
        "normal-world-f32le.bin",
        "semantic-u32le.bin",
        "instance-u32le.bin",
        "protect-mask.png",
    }
    for path in paths.values():
        assert path.startswith("pbr-render/tenant-a/snapshot-1/")
        assert HEX_A in path and HEX_B in path and HEX_C in path
        assert "?" not in path and "://" not in path


def test_adapter_protocol_lifecycle_and_stable_error_codes(tmp_path: Path) -> None:
    class ContractAdapter:
        def preflight(self) -> AdapterCapabilityReport:
            return AdapterCapabilityReport(
                adapter_id="blender-eevee",
                adapter_version="v1",
                engine="blender",
                engine_version="4.5.11 LTS",
                supports_gbuffer=True,
                supports_offline=True,
            )

        def render(
            self,
            scene_package: RenderScenePackageV1,
            output_dir: Path,
            timeout_s: float,
            *,
            run_id: str,
        ) -> None:
            del scene_package, output_dir, run_id
            if timeout_s <= 0:
                raise SceneRendererError(
                    SceneRendererErrorCode.TIMEOUT,
                    "render timed out",
                    details={"timeout_s": timeout_s},
                )

        def cancel(self, run_id: str) -> CancelResult:
            return CancelResult(run_id=run_id, cleaned_up=True, residual_processes=0)

        def healthcheck(self) -> AdapterHealthReport:
            return AdapterHealthReport(
                ok=True,
                adapter_id="blender-eevee",
                residual_processes=0,
                message="ok",
            )

    adapter = ContractAdapter()
    assert isinstance(adapter, SceneRendererAdapter)
    assert adapter.preflight().engine_version == "4.5.11 LTS"
    with pytest.raises(SceneRendererError) as exc:
        adapter.render(_package(), tmp_path, 0, run_id="run-1")
    assert exc.value.code is SceneRendererErrorCode.TIMEOUT
    assert adapter.cancel("run-1").cleaned_up is True


def test_production_contracts_do_not_import_renderer_spike_runtime() -> None:
    from app.integrations.scene_renderer import base, bundle

    source = inspect.getsource(base) + inspect.getsource(bundle)
    assert "scripts.renderer_spike" not in source
