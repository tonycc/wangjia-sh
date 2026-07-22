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

            # Determine protected semantic IDs for mask generation
            protect_sem_ids = {
                inst.semantic_id
                for inst in scene_package.instances
                if (inst.extras or {}).get("protect", False)
            }
            opening_projections = [
                {
                    "semantic_id": op.semantic_id,
                    "x0": int(op.x0_px),
                    "y0": int(op.y0_px),
                    "x1": int(op.x1_px),
                    "y1": int(op.y1_px),
                }
                for op in (
                    scene_package.expected.opening_projections
                    or []
                )
            ]
            files = _fake_files(
                scene_package.camera.width_px,
                scene_package.camera.height_px,
                furniture_instance_ids=furniture_instance_ids,
                instance_id_to_code=scene_package.instance_id_to_code,
                semantic_id_to_code=scene_package.semantic_id_to_code,
                protect_semantic_ids=protect_sem_ids,
                opening_projections=opening_projections,
                sample_points=[
                    {
                        "x_px": sp.x_px,
                        "y_px": sp.y_px,
                        "semantic_id": sp.expected_semantic_id,
                        "instance_id": sp.expected_instance_id,
                        "depth_m": sp.expected_depth_m,
                        "normal": (
                            (sp.expected_normal.x, sp.expected_normal.y, sp.expected_normal.z)
                            if sp.expected_normal
                            else None
                        ),
                    }
                    for sp in (scene_package.expected.sample_points or [])
                ],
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
    semantic_id_to_code: dict[str, int] | None = None,
    sample_points: list[dict] | None = None,
    protect_semantic_ids: set[str] | None = None,
    opening_projections: list[dict] | None = None,
) -> dict[str, bytes]:
    """Generate fake bundle files with valid data for quality gate testing.

    Produces real PNG images (gradient for pbr_base, binary mask for protect-mask)
    and valid G-buffers so the deterministic quality gate can pass.
    """
    from io import BytesIO

    from PIL import Image

    pixels = width * height
    instance_id_to_code = instance_id_to_code or {}
    semantic_id_to_code = semantic_id_to_code or {}

    # Build a gradient PBR image that passes delivery checks
    pbr_img = Image.new("RGB", (width, height))
    for x in range(width):
        v = int(255 * x / max(1, width - 1))
        for y in range(height):
            pbr_img.putpixel((x, y), (v, v, v))
    pbr_buf = BytesIO()
    pbr_img.save(pbr_buf, format="PNG")

    # Collect opening semantic IDs to exclude from even distribution
    opening_sem_ids = {
        op.get("semantic_id", "")
        for op in (opening_projections or [])
    }

    # Build instance buffer: distribute non-opening codes evenly
    instance_buffer = bytearray(pixels * 4)
    all_instance_codes = sorted(
        code
        for iid, code in instance_id_to_code.items()
        if code > 0 and iid not in opening_sem_ids
    )
    if all_instance_codes:
        pixels_per_code = max(1, pixels // len(all_instance_codes))
        pixel_idx = 0
        for code in all_instance_codes:
            for _ in range(pixels_per_code):
                if pixel_idx >= pixels:
                    break
                struct.pack_into(
                    "<I", instance_buffer, pixel_idx * 4, code
                )
                pixel_idx += 1

    # Build semantic buffer: distribute non-opening codes evenly
    semantic_buffer = bytearray(pixels * 4)
    all_semantic_codes = sorted(
        code
        for sid, code in semantic_id_to_code.items()
        if code > 0 and sid not in opening_sem_ids
    )
    if all_semantic_codes:
        pixels_per_code = max(1, pixels // len(all_semantic_codes))
        pixel_idx = 0
        for code in all_semantic_codes:
            for _ in range(pixels_per_code):
                if pixel_idx >= pixels:
                    break
                struct.pack_into(
                    "<I", semantic_buffer, pixel_idx * 4, code
                )
                pixel_idx += 1

    # Build depth buffer with valid hit values (2.0m)
    depth_values = [2.0] * pixels

    # Build normal buffer with valid up-facing normals
    normal_values = [0.0, 1.0, 0.0] * pixels

    # Overlay sample point expectations onto buffers
    for sp in (sample_points or []):
        x, y = int(sp["x_px"]), int(sp["y_px"])
        if 0 <= x < width and 0 <= y < height:
            idx = y * width + x
            sem_code = semantic_id_to_code.get(sp.get("semantic_id", ""), 0)
            inst_code = instance_id_to_code.get(sp.get("instance_id", ""), 0)
            if sem_code > 0:
                struct.pack_into("<I", semantic_buffer, idx * 4, sem_code)
            if inst_code > 0:
                struct.pack_into("<I", instance_buffer, idx * 4, inst_code)
            if sp.get("depth_m") is not None:
                depth_values[idx] = sp["depth_m"]
            normal = sp.get("normal")
            if normal is not None:
                normal_values[idx * 3] = normal[0]
                normal_values[idx * 3 + 1] = normal[1]
                normal_values[idx * 3 + 2] = normal[2]

    # Overlay opening projection instance codes
    for op in (opening_projections or []):
        sem_id = op.get("semantic_id", "")
        inst_code = instance_id_to_code.get(sem_id, 0)
        sem_code = semantic_id_to_code.get(sem_id, 0)
        if inst_code <= 0 and sem_code <= 0:
            continue
        x0, y0 = op.get("x0", 0), op.get("y0", 0)
        x1, y1 = op.get("x1", 0), op.get("y1", 0)
        for y in range(max(0, y0), min(height, y1 + 1)):
            for x in range(max(0, x0), min(width, x1 + 1)):
                idx = y * width + x
                if inst_code > 0:
                    struct.pack_into(
                        "<I", instance_buffer, idx * 4, inst_code
                    )
                if sem_code > 0:
                    struct.pack_into(
                        "<I", semantic_buffer, idx * 4, sem_code
                    )

    # Build protect mask AFTER all overlays (sample points, openings)
    protect_semantic_ids = protect_semantic_ids or set()
    protect_codes = {
        code
        for sid, code in semantic_id_to_code.items()
        if sid in protect_semantic_ids
    }
    mask_data = [0] * pixels
    if protect_codes:
        for idx in range(pixels):
            code = struct.unpack_from(
                "<I", semantic_buffer, idx * 4
            )[0]
            if code in protect_codes:
                mask_data[idx] = 255
        dilated = mask_data[:]
        for y in range(height):
            for x in range(width):
                if mask_data[y * width + x] != 255:
                    continue
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < width and 0 <= ny < height:
                            dilated[ny * width + nx] = 255
        mask_data = dilated
    mask_img = Image.new("L", (width, height))
    mask_img.putdata(mask_data)
    mask_buf = BytesIO()
    mask_img.save(mask_buf, format="PNG")

    depth_buffer = struct.pack(f"<{pixels}f", *depth_values)
    normal_buffer = struct.pack(
        f"<{pixels * 3}f", *normal_values
    )

    return {
        "pbr_base.png": pbr_buf.getvalue(),
        "depth-f32le.bin": depth_buffer,
        "normal-world-f32le.bin": normal_buffer,
        "semantic-u32le.bin": bytes(semantic_buffer),
        "instance-u32le.bin": bytes(instance_buffer),
        "protect-mask.png": mask_buf.getvalue(),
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
