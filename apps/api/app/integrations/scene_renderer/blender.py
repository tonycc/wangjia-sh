"""Blender SceneRendererAdapter process boundary."""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path
from time import time

from app.integrations.scene_renderer.base import (
    FRAME_BUNDLE_FILES,
    AdapterCapabilityReport,
    AdapterHealthReport,
    CancelResult,
    RenderScenePackageV1,
    SceneRendererError,
    SceneRendererErrorCode,
    package_content_hash,
)
from app.integrations.scene_renderer.bundle import (
    BundleOutputFileV1,
    PbrFrameBundleManifestV1,
    PbrFrameBundleV1,
    _count_instance_pixels,
    pbr_bundle_object_paths,
)
from app.integrations.scene_renderer.canonical import canonical_json_bytes, sha256_hex

# Minimum visible pixel ratio for required furniture to be considered rendered.
MIN_FURNITURE_VISIBLE_PIXELS = 16

BLENDER_ADAPTER_VERSION = "scene-renderer-blender-v1"
REQUIRED_BLENDER_VERSION_FRAGMENT = "4.5.11"


class BlenderSceneRendererAdapter:
    def __init__(
        self,
        *,
        blender_path: str,
        driver_path: str | None = None,
        renderer_config_hash: str | None = None,
    ) -> None:
        self.blender_path = blender_path
        self.driver_path = driver_path or str(Path(__file__).with_name("blender_driver.py"))
        self.driver_content_hash = sha256_hex(Path(self.driver_path).read_bytes())
        self.renderer_config_hash = renderer_config_hash or sha256_hex(
            canonical_json_bytes(
                {
                    "adapter_version": BLENDER_ADAPTER_VERSION,
                    "driver_content_hash": self.driver_content_hash,
                    "engine_version": REQUIRED_BLENDER_VERSION_FRAGMENT,
                    "gbuffer_extractor": "camera_ray_cast_v1",
                    "render_engine": "BLENDER_EEVEE_NEXT",
                }
            )
        )
        self._processes: dict[str, subprocess.Popen] = {}

    def preflight(self) -> AdapterCapabilityReport:
        if not self.blender_path:
            raise SceneRendererError(
                SceneRendererErrorCode.PREFLIGHT_FAILED,
                "blender_path is required",
            )
        try:
            proc = subprocess.run(
                [self.blender_path, "--version"],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except Exception as exc:  # noqa: BLE001
            raise SceneRendererError(
                SceneRendererErrorCode.PREFLIGHT_FAILED,
                str(exc),
            ) from exc
        output = f"{proc.stdout}\n{proc.stderr}"
        if proc.returncode != 0 or REQUIRED_BLENDER_VERSION_FRAGMENT not in output:
            raise SceneRendererError(
                SceneRendererErrorCode.PREFLIGHT_FAILED,
                "Blender 4.5.11 LTS is required",
                details={"returncode": proc.returncode, "version_output": output[:256]},
            )
        return AdapterCapabilityReport(
            adapter_id="blender-eevee",
            adapter_version=BLENDER_ADAPTER_VERSION,
            engine="blender",
            engine_version=REQUIRED_BLENDER_VERSION_FRAGMENT,
            supports_gbuffer=True,
            supports_offline=True,
            details={"driver_content_hash": self.driver_content_hash},
        )

    def render(
        self,
        scene_package: RenderScenePackageV1,
        output_dir: Path,
        timeout_s: float,
        *,
        run_id: str,
    ) -> PbrFrameBundleV1:
        if timeout_s <= 0:
            raise SceneRendererError(SceneRendererErrorCode.TIMEOUT, "render timed out")
        self.preflight()
        output_dir.mkdir(parents=True, exist_ok=True)
        package_path = output_dir / "render-package.json"
        package_path.write_text(scene_package.model_dump_json(), encoding="utf-8")
        started = int(time() * 1000)
        cmd = [
            self.blender_path,
            "--background",
            "--python",
            self.driver_path,
            "--",
            str(package_path),
            str(output_dir),
        ]
        proc = subprocess.Popen(  # noqa: S603
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        self._processes[run_id] = proc
        try:
            stdout, stderr = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            self.cancel(run_id)
            raise SceneRendererError(
                SceneRendererErrorCode.TIMEOUT,
                "Blender render timed out",
                details={"run_id": run_id},
            ) from exc
        finally:
            self._processes.pop(run_id, None)
        if proc.returncode != 0:
            raise SceneRendererError(
                SceneRendererErrorCode.ENGINE_CRASH,
                "Blender render failed",
                details={
                    "returncode": proc.returncode,
                    "stdout": (stdout or "")[-512:],
                    "stderr": (stderr or "")[-512:],
                },
            )
        ended = int(time() * 1000)
        try:
            files = {name: (output_dir / name).read_bytes() for name in FRAME_BUNDLE_FILES}
        except OSError as exc:
            raise SceneRendererError(
                SceneRendererErrorCode.OUTPUT_INVALID,
                "Blender output bundle is incomplete",
                details={"output_dir": str(output_dir), "error": str(exc)},
            ) from exc
        pkg_hash = scene_package.package_content_hash or package_content_hash(scene_package)
        output_set_hash = sha256_hex(
            canonical_json_bytes(
                {name: sha256_hex(blob) for name, blob in sorted(files.items())}
            )
        )
        paths = pbr_bundle_object_paths(
            tenant_id=scene_package.tenant_id,
            scene_spec_snapshot_id=scene_package.scene_spec_snapshot_id,
            renderer_config_hash=self.renderer_config_hash,
            package_content_hash=pkg_hash,
            bundle_manifest_hash=output_set_hash,
        )

        # Derive rendered furniture instance IDs from actual instance buffer
        instance_buffer = files.get("instance-u32le.bin", b"")
        rendered_counts = _count_instance_pixels(instance_buffer)
        code_to_instance = {
            code: key for key, code in scene_package.instance_id_to_code.items()
        }

        # Validate all non-zero codes in buffer exist in mapping table
        for code in rendered_counts:
            if code not in code_to_instance:
                raise SceneRendererError(
                    SceneRendererErrorCode.OUTPUT_INVALID,
                    f"instance buffer contains unknown code {code} not in mapping table",
                )

        # Build set of furniture instance IDs from package for quick lookup
        furniture_instance_ids = {
            inst.instance_id for inst in scene_package.instances if inst.kind == "furniture"
        }

        # Identify furniture instance IDs that are actually visible with sufficient pixels
        rendered_furniture_ids: list[str] = []
        for code, count in rendered_counts.items():
            if count < MIN_FURNITURE_VISIBLE_PIXELS:
                continue
            instance_id = code_to_instance.get(code)
            if instance_id is None:
                continue
            # Only include if this is a furniture instance
            if instance_id in furniture_instance_ids:
                rendered_furniture_ids.append(instance_id)

        manifest = PbrFrameBundleManifestV1(
            package_content_hash=pkg_hash,
            renderer_config_hash=self.renderer_config_hash,
            adapter_id="blender-eevee",
            adapter_version=BLENDER_ADAPTER_VERSION,
            engine="blender",
            engine_version=REQUIRED_BLENDER_VERSION_FRAGMENT,
            width_px=scene_package.camera.width_px,
            height_px=scene_package.camera.height_px,
            color_space=scene_package.lighting.color_space,
            tone_mapping=scene_package.lighting.tone_mapping,
            exposure=scene_package.lighting.exposure,
            depth_miss_value=-1.0,
            normal_background=(0.0, 1.0, 0.0),
            semantic_id_to_code=scene_package.semantic_id_to_code,
            code_to_semantic_id={
                code: key for key, code in scene_package.semantic_id_to_code.items()
            },
            instance_id_to_code=scene_package.instance_id_to_code,
            code_to_instance_id=code_to_instance,
            protect_mask_rule_version=scene_package.protect_mask_rule_version,
            protect_dilate_px=1,
            output_files={
                name: _output_file(name, paths[name], blob)
                for name, blob in files.items()
            },
            started_at_unix_ms=started,
            ended_at_unix_ms=ended,
            stage_timings_ms={"total": float(max(0, ended - started))},
            peak_rss_bytes=None,
            rendered_furniture_instance_ids=sorted(set(rendered_furniture_ids)),
            exit_status="ok",
        )
        return PbrFrameBundleV1(
            manifest=manifest,
            files=files,
            expected_required_furniture_instance_ids=(
                scene_package.expected.required_furniture_instance_ids
            ),
        )

    def cancel(self, run_id: str) -> CancelResult:
        proc = self._processes.pop(run_id, None)
        if proc is None:
            return CancelResult(run_id=run_id, cleaned_up=True, residual_processes=0)
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:  # noqa: BLE001
                pass
        residual = 0 if proc.poll() is not None else 1
        return CancelResult(
            run_id=run_id, cleaned_up=residual == 0, residual_processes=residual
        )

    def healthcheck(self) -> AdapterHealthReport:
        active = [run_id for run_id, proc in self._processes.items() if proc.poll() is None]
        return AdapterHealthReport(
            ok=not active,
            adapter_id="blender-eevee",
            residual_processes=len(active),
            message="ok" if not active else "active runs present",
        )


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
