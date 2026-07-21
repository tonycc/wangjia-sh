"""Unified SceneRendererAdapter boundary for RENDER-001 candidates."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from scripts.renderer_spike.canonical import package_content_hash, sha256_hex
from scripts.renderer_spike.contracts import (
    FRAME_BUNDLE_FILES,
    AdapterCapabilityReport,
    AdapterHealthReport,
    CancelResult,
    SpikeError,
    SpikeErrorCode,
    SpikeFrameBundleManifestV1,
    SpikeFrameBundleV1,
    SpikeScenePackageV1,
)

FAKE_ADAPTER_VERSION = "fake-adapter-v1"
FAKE_ENGINE_VERSION = "fake-engine-v1"


@runtime_checkable
class SceneRendererAdapter(Protocol):
    def preflight(self) -> AdapterCapabilityReport: ...

    def render(
        self,
        scene_package: SpikeScenePackageV1,
        output_dir: Path,
        timeout_s: float,
        *,
        run_id: str,
    ) -> SpikeFrameBundleV1: ...

    def cancel(self, run_id: str) -> CancelResult: ...

    def healthcheck(self) -> AdapterHealthReport: ...


class FakeSceneRendererAdapter:
    """Contract-only adapter used by unit tests; not a real renderer candidate."""

    def __init__(
        self,
        *,
        force_timeout: bool = False,
        force_cancel_on_render: bool = False,
    ) -> None:
        self.force_timeout = force_timeout
        self.force_cancel_on_render = force_cancel_on_render
        self._active_runs: set[str] = set()

    def preflight(self) -> AdapterCapabilityReport:
        return AdapterCapabilityReport(
            candidate_id="fake",
            adapter_version=FAKE_ADAPTER_VERSION,
            engine_version=FAKE_ENGINE_VERSION,
            supports_gbuffer=True,
            supports_offline=True,
            details={"role": "contract_fixture"},
        )

    def render(
        self,
        scene_package: SpikeScenePackageV1,
        output_dir: Path,
        timeout_s: float,
        *,
        run_id: str,
    ) -> SpikeFrameBundleV1:
        del output_dir  # fake adapter does not write; real adapters must use isolated dirs
        if timeout_s <= 0 or self.force_timeout:
            raise SpikeError(
                SpikeErrorCode.SPIKE_TIMEOUT,
                f"render timed out after {timeout_s}s",
                details={"run_id": run_id},
            )
        if self.force_cancel_on_render:
            raise SpikeError(
                SpikeErrorCode.SPIKE_CANCELLED,
                "render cancelled before completion",
                details={"run_id": run_id},
            )

        self._active_runs.add(run_id)
        pkg_hash = package_content_hash(scene_package)
        files = {name: f"fake:{name}".encode() for name in FRAME_BUNDLE_FILES}
        output_hashes = {name: sha256_hex(blob) for name, blob in files.items()}
        semantic_ids = sorted(scene_package.expected.visible_semantic_ids)
        instance_ids = sorted(scene_package.expected.visible_instance_ids)
        semantic_id_to_code = {sid: idx + 1 for idx, sid in enumerate(semantic_ids)}
        instance_id_to_code = {iid: idx + 1 for idx, iid in enumerate(instance_ids)}
        manifest = SpikeFrameBundleManifestV1(
            package_content_hash=pkg_hash,
            candidate_id="fake",
            adapter_version=FAKE_ADAPTER_VERSION,
            engine_version=FAKE_ENGINE_VERSION,
            width_px=scene_package.camera.width_px,
            height_px=scene_package.camera.height_px,
            color_space=scene_package.lighting.color_space,
            tone_mapping=scene_package.lighting.tone_mapping,
            exposure=scene_package.lighting.exposure,
            depth_miss_value=-1.0,
            normal_background=(0.0, 0.0, 0.0),
            semantic_id_to_code=semantic_id_to_code,
            code_to_semantic_id={code: sid for sid, code in semantic_id_to_code.items()},
            instance_id_to_code=instance_id_to_code,
            code_to_instance_id={code: iid for iid, code in instance_id_to_code.items()},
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
        self._active_runs.discard(run_id)
        return SpikeFrameBundleV1(manifest=manifest, files=files)

    def cancel(self, run_id: str) -> CancelResult:
        self._active_runs.discard(run_id)
        return CancelResult(run_id=run_id, cleaned_up=True, residual_processes=0)

    def healthcheck(self) -> AdapterHealthReport:
        return AdapterHealthReport(
            ok=len(self._active_runs) == 0,
            candidate_id="fake",
            residual_processes=len(self._active_runs),
            message="ok" if not self._active_runs else "active runs present",
        )
