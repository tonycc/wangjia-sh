"""Deterministic fake SceneRendererAdapter for pipeline tests."""

from __future__ import annotations

import struct
from pathlib import Path

from app.integrations.scene_renderer.base import (
    AdapterCapabilityReport,
    AdapterHealthReport,
    CancelResult,
    RenderScenePackageV1,
    SceneRendererError,
    SceneRendererErrorCode,
)
from app.integrations.scene_renderer.bundle import (
    BundleOutputFileV1,
    PbrFrameBundleManifestV1,
    PbrFrameBundleV1,
    pbr_bundle_object_paths,
)
from app.integrations.scene_renderer.canonical import canonical_json_bytes, sha256_hex

FAKE_ADAPTER_VERSION = "scene-renderer-fake-v1"
FAKE_ENGINE_VERSION = "fake-engine-v1"


class FakeSceneRendererAdapter:
    def __init__(
        self,
        *,
        renderer_config_hash: str = "f" * 64,
        fail_code: SceneRendererErrorCode | None = None,
    ) -> None:
        self.renderer_config_hash = renderer_config_hash
        self.fail_code = fail_code
        self.render_calls = 0
        self.active_runs: set[str] = set()

    def preflight(self) -> AdapterCapabilityReport:
        return AdapterCapabilityReport(
            adapter_id="fake",
            adapter_version=FAKE_ADAPTER_VERSION,
            engine="blender",
            engine_version=FAKE_ENGINE_VERSION,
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
    ) -> PbrFrameBundleV1:
        del output_dir
        self.render_calls += 1
        self.active_runs.add(run_id)
        try:
            if timeout_s <= 0:
                raise SceneRendererError(
                    SceneRendererErrorCode.TIMEOUT,
                    "render timed out",
                    details={"timeout_s": timeout_s},
                )
            if self.fail_code is not None:
                raise SceneRendererError(self.fail_code, self.fail_code.value)

            # Get furniture instance IDs from package
            furniture_instance_ids = [
                inst.instance_id
                for inst in scene_package.instances
                if inst.kind == "furniture"
            ]

            files = _fake_files(
                scene_package.camera.width_px,
                scene_package.camera.height_px,
                furniture_instance_ids=furniture_instance_ids,
                instance_id_to_code=scene_package.instance_id_to_code,
            )
            output_set_hash = sha256_hex(
                canonical_json_bytes(
                    {name: sha256_hex(blob) for name, blob in sorted(files.items())}
                )
            )
            paths = pbr_bundle_object_paths(
                tenant_id=scene_package.tenant_id,
                scene_spec_snapshot_id=scene_package.scene_spec_snapshot_id,
                renderer_config_hash=self.renderer_config_hash,
                package_content_hash=scene_package.package_content_hash or "",
                bundle_manifest_hash=output_set_hash,
            )
            manifest = PbrFrameBundleManifestV1(
                package_content_hash=scene_package.package_content_hash or "",
                renderer_config_hash=self.renderer_config_hash,
                adapter_id="fake",
                adapter_version=FAKE_ADAPTER_VERSION,
                engine="blender",
                engine_version=FAKE_ENGINE_VERSION,
                width_px=scene_package.camera.width_px,
                height_px=scene_package.camera.height_px,
                color_space=scene_package.lighting.color_space,
                tone_mapping=scene_package.lighting.tone_mapping,
                exposure=scene_package.lighting.exposure,
                depth_miss_value=-1.0,
                normal_background=(0.0, 0.0, 0.0),
                semantic_id_to_code=scene_package.semantic_id_to_code,
                code_to_semantic_id={
                    code: key for key, code in scene_package.semantic_id_to_code.items()
                },
                instance_id_to_code=scene_package.instance_id_to_code,
                code_to_instance_id={
                    code: key for key, code in scene_package.instance_id_to_code.items()
                },
                protect_mask_rule_version=scene_package.protect_mask_rule_version,
                protect_dilate_px=1,
                output_files={
                    name: _output_file(name, paths[name], blob)
                    for name, blob in files.items()
                },
                started_at_unix_ms=1,
                ended_at_unix_ms=2,
                stage_timings_ms={"total": 1.0},
                peak_rss_bytes=1024,
                rendered_furniture_instance_ids=sorted(furniture_instance_ids),
                exit_status="ok",
            )
            return PbrFrameBundleV1(
                manifest=manifest,
                files=files,
                expected_required_furniture_instance_ids=(
                    scene_package.expected.required_furniture_instance_ids
                ),
            )
        finally:
            self.active_runs.discard(run_id)

    def cancel(self, run_id: str) -> CancelResult:
        self.active_runs.discard(run_id)
        return CancelResult(run_id=run_id, cleaned_up=True, residual_processes=0)

    def healthcheck(self) -> AdapterHealthReport:
        return AdapterHealthReport(
            ok=not self.active_runs,
            adapter_id="fake",
            residual_processes=len(self.active_runs),
            message="ok" if not self.active_runs else "active runs present",
        )


def _fake_files(
    width: int,
    height: int,
    *,
    furniture_instance_ids: list[str] | None = None,
    instance_id_to_code: dict[str, int] | None = None,
) -> dict[str, bytes]:
    """Generate fake bundle files with valid instance buffer for furniture.

    The instance buffer is filled with furniture instance codes so that
    the bundle validator can verify furniture visibility.
    """
    pixels = width * height
    instance_id_to_code = instance_id_to_code or {}

    # Build instance buffer with furniture codes
    # Distribute pixels among furniture instances (100 pixels each)
    instance_buffer = bytearray(pixels * 4)
    if furniture_instance_ids and instance_id_to_code:
        pixels_per_furniture = 100
        pixel_idx = 0
        for furniture_id in furniture_instance_ids:
            code = instance_id_to_code.get(furniture_id, 0)
            if code > 0:
                # Fill pixels for this furniture instance
                for _ in range(pixels_per_furniture):
                    if pixel_idx >= pixels:
                        break
                    struct.pack_into("<I", instance_buffer, pixel_idx * 4, code)
                    pixel_idx += 1

    return {
        "pbr_base.png": b"\x89PNG\r\n\x1a\nfake-png-pbr",
        "depth-f32le.bin": b"\x00" * pixels * 4,
        "normal-world-f32le.bin": b"\x00" * pixels * 3 * 4,
        "semantic-u32le.bin": b"\x00" * pixels * 4,
        "instance-u32le.bin": bytes(instance_buffer),
        "protect-mask.png": b"\x89PNG\r\n\x1a\nfake-png-mask",
    }


def _output_file(name: str, object_path: str, blob: bytes) -> BundleOutputFileV1:
    dtype = "f32le" if "f32le" in name else "u32le" if "u32le" in name else "png"
    space = {
        "pbr_base.png": "image",
        "depth-f32le.bin": "camera",
        "normal-world-f32le.bin": "world",
        "semantic-u32le.bin": "semantic",
        "instance-u32le.bin": "instance",
        "protect-mask.png": "mask",
    }[name]
    return BundleOutputFileV1(
        object_path=object_path,
        sha256=sha256_hex(blob),
        byte_size=len(blob),
        content_type="image/png" if dtype == "png" else "application/octet-stream",
        dtype=dtype,
        coordinate_space=space,
    )
