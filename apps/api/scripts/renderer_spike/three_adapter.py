"""Three.js + pinned Chromium adapter for RENDER-001."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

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
from scripts.renderer_spike.evaluator import (
    PROTECT_DILATE_PX,
    PROTECT_MASK_RULE_VERSION,
    build_protect_mask_png,
)
from scripts.renderer_spike.process_metrics import (
    spike_subprocess_env,
    start_peak_rss_sampler,
)

THREE_ADAPTER_VERSION = "three-adapter-v3-furniture-authority"
REQUIRED_THREE_VERSION = "0.185.1"


def _resolve_local_uri(uri: str | None, *, relative_to: Path | None = None) -> Path | None:
    if not uri:
        return None
    text = str(uri)
    if text.startswith("file://"):
        path = Path(text[7:])
    else:
        path = Path(text)
        if not path.is_absolute() and relative_to is not None:
            path = (relative_to / path).resolve()
    return path if path.is_file() else None


def _copy_verified(src: Path, dst: Path, expected_sha256: str | None = None) -> Path:
    digest = sha256_hex(src.read_bytes())
    if expected_sha256 and digest != expected_sha256:
        raise SpikeError(
            SpikeErrorCode.SPIKE_ASSET_HASH_MISMATCH,
            f"asset hash mismatch for {src.name}",
            details={"expected": expected_sha256, "got": digest, "path": str(src)},
        )
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return dst


def package_root() -> Path:
    # apps/api/scripts/renderer_spike -> repo root packages/renderer-spike-three
    api_root = Path(__file__).resolve().parents[2]
    return api_root.parents[1] / "packages" / "renderer-spike-three"


def three_module_dir(package_dir: Path | None = None) -> Path | None:
    """Resolve hoisted or local node_modules/three."""
    root = package_dir or package_root()
    candidates = [
        root / "node_modules" / "three",
        root.parent.parent / "node_modules" / "three",
    ]
    for path in candidates:
        if path.is_dir():
            return path
    return None


def resolve_node_bin() -> Path:
    env = os.environ.get("RENDER_SPIKE_NODE_BIN", "").strip()
    if env:
        path = Path(env)
        if path.is_file():
            return path
    which = shutil.which("node")
    if which:
        return Path(which)
    raise SpikeError(
        SpikeErrorCode.SPIKE_PREFLIGHT_FAILED,
        "node binary not found; set RENDER_SPIKE_NODE_BIN or install Node >= 20",
    )


class ThreeSceneRendererAdapter:
    def __init__(
        self,
        *,
        fixtures_root: Path | None = None,
        package_dir: Path | None = None,
        process_registry: Any | None = None,
    ) -> None:
        self.fixtures_root = Path(fixtures_root) if fixtures_root else None
        self.package_dir = Path(package_dir) if package_dir else package_root()
        self.process_registry = process_registry
        self._active: dict[str, subprocess.Popen[str]] = {}
        self._engine_version = "unknown"

    def _cli(self) -> Path:
        return self.package_dir / "src" / "cli.mjs"

    def preflight(self) -> AdapterCapabilityReport:
        node = resolve_node_bin()
        cli = self._cli()
        if not cli.is_file():
            raise SpikeError(
                SpikeErrorCode.SPIKE_PREFLIGHT_FAILED,
                f"missing three spike CLI: {cli}",
            )
        pkg_json = self.package_dir / "package.json"
        if not pkg_json.is_file():
            raise SpikeError(
                SpikeErrorCode.SPIKE_PREFLIGHT_FAILED,
                f"missing package.json under {self.package_dir}",
            )
        pkg = json.loads(pkg_json.read_text(encoding="utf-8"))
        three_ver = str((pkg.get("dependencies") or {}).get("three") or "")
        if three_ver != REQUIRED_THREE_VERSION:
            raise SpikeError(
                SpikeErrorCode.SPIKE_PREFLIGHT_FAILED,
                f"require three@{REQUIRED_THREE_VERSION}, got {three_ver!r}",
            )
        if three_module_dir(self.package_dir) is None:
            raise SpikeError(
                SpikeErrorCode.SPIKE_PREFLIGHT_FAILED,
                "three package not installed; run npm install at repo root "
                "(workspace) or in packages/renderer-spike-three",
            )
        try:
            proc = subprocess.run(
                [str(node), str(cli), "preflight"],
                check=False,
                capture_output=True,
                text=True,
                timeout=120,
                cwd=str(self.package_dir),
                env=spike_subprocess_env(),
            )
        except subprocess.TimeoutExpired as exc:
            raise SpikeError(
                SpikeErrorCode.SPIKE_PREFLIGHT_FAILED,
                "three preflight timed out",
            ) from exc
        if proc.returncode != 0:
            raise SpikeError(
                SpikeErrorCode.SPIKE_PREFLIGHT_FAILED,
                f"three preflight failed rc={proc.returncode}",
                details={
                    "stderr": (proc.stderr or "")[-1500:],
                    "stdout": (proc.stdout or "")[-1500:],
                },
            )
        try:
            info = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise SpikeError(
                SpikeErrorCode.SPIKE_PREFLIGHT_FAILED,
                "three preflight returned non-JSON",
                details={"stdout": (proc.stdout or "")[-1000:]},
            ) from exc
        if not info.get("ok"):
            raise SpikeError(
                SpikeErrorCode.SPIKE_PREFLIGHT_FAILED,
                "three preflight reported not ok",
                details=info,
            )
        chromium_version = str(info.get("chromium_version") or "unknown")
        self._engine_version = f"chromium:{chromium_version}+three:{REQUIRED_THREE_VERSION}"
        return AdapterCapabilityReport(
            candidate_id="three",
            adapter_version=THREE_ADAPTER_VERSION,
            engine_version=self._engine_version,
            supports_gbuffer=True,
            supports_offline=True,
            details={
                "three_version": REQUIRED_THREE_VERSION,
                "playwright_version": info.get("playwright_version"),
                "chromium_version": chromium_version,
                "chromium_executable": info.get("chromium_executable"),
                "webgl2": info.get("webgl2"),
                "package_dir": str(self.package_dir),
            },
        )

    def _fixture_dir(self, package: SpikeScenePackageV1) -> Path:
        if self.fixtures_root is None:
            raise SpikeError(
                SpikeErrorCode.SPIKE_PACKAGE_INVALID,
                "fixtures_root required to resolve package assets",
            )
        path = self.fixtures_root / package.fixture_id
        if not path.is_dir():
            raise SpikeError(
                SpikeErrorCode.SPIKE_PACKAGE_INVALID,
                f"fixture dir missing: {path}",
            )
        return path

    def _stage_job(self, package: SpikeScenePackageV1, work_dir: Path) -> Path:
        fixture_dir = self._fixture_dir(package)
        assets_dir = work_dir / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        preview_ref = next((a for a in package.assets if a.kind == "preview_glb"), None)
        if preview_ref is None:
            raise SpikeError(
                SpikeErrorCode.SPIKE_PACKAGE_INVALID,
                "package missing preview_glb asset",
            )
        preview_src = (fixture_dir / preview_ref.path).resolve()
        if not preview_src.is_file():
            raise SpikeError(
                SpikeErrorCode.SPIKE_ASSET_HASH_MISMATCH,
                f"preview glb missing: {preview_src}",
            )
        digest = sha256_hex(preview_src.read_bytes())
        if digest != preview_ref.sha256:
            raise SpikeError(
                SpikeErrorCode.SPIKE_ASSET_HASH_MISMATCH,
                "preview glb hash mismatch",
            )
        preview_dst = assets_dir / "preview.glb"
        shutil.copy2(preview_src, preview_dst)

        pbr_basecolor_by_kind: dict[str, str] = {}
        pbr_maps_by_kind: dict[str, dict[str, Any]] = {}
        slot_to_kind = {"floor": "floor", "wall": "wall_solid", "ceiling": "ceiling"}
        try:
            manifest = json.loads(package.compiler_manifest_canonical_json)
        except json.JSONDecodeError:
            manifest = {}
        for binding in manifest.get("material_bindings") or []:
            slot = str(binding.get("slot") or "")
            kind = slot_to_kind.get(slot)
            if not kind:
                continue
            maps: dict[str, Any] = {}
            for key, field in (
                ("basecolor", "base_color_uri"),
                ("normal", "normal_uri"),
                ("roughness", "roughness_uri"),
                ("metallic", "metallic_uri"),
                ("ao", "ao_uri"),
            ):
                src = _resolve_local_uri(binding.get(field), relative_to=fixture_dir)
                if src is None:
                    continue
                dst = assets_dir / "pbr" / kind / f"{key}{src.suffix.lower() or '.bin'}"
                _copy_verified(src, dst)
                maps[key] = {
                    "path": str(dst.resolve()),
                    "url": f"/pbr/{kind}/{key}",
                }
            params = binding.get("render_params") or {}
            tile = params.get("tile_assumption_mm")
            if isinstance(tile, (list, tuple)) and len(tile) >= 2:
                maps["tile_mm"] = [float(tile[0]), float(tile[1])]
            else:
                w_mm = binding.get("physical_width_mm")
                h_mm = binding.get("physical_height_mm")
                if w_mm and h_mm:
                    maps["tile_mm"] = [float(w_mm), float(h_mm)]
            if maps:
                pbr_maps_by_kind[kind] = maps
                if "basecolor" in maps:
                    pbr_basecolor_by_kind[kind] = maps["basecolor"]["path"]

        slot_to_lod_hash: dict[str, str] = {}
        for binding in manifest.get("furniture_bindings") or []:
            lod = binding.get("render_lod") or {}
            content_hash = lod.get("content_hash")
            slot_id = binding.get("slot_id")
            if slot_id and content_hash:
                slot_to_lod_hash[str(slot_id)] = str(content_hash)
        hash_to_asset = {
            a.sha256: a for a in package.assets if a.kind == "render_lod"
        }

        semantic_ids = sorted(package.expected.visible_semantic_ids)
        instance_ids = sorted(package.expected.visible_instance_ids)
        instances_payload = []
        for inst in package.instances:
            staged_asset: str | None = None
            asset_url: str | None = None
            lod_hash = (inst.extras or {}).get("render_lod_hash") or slot_to_lod_hash.get(
                inst.semantic_id
            )
            if inst.kind == "furniture":
                src: Path | None = None
                expected_hash: str | None = None
                if inst.asset_path:
                    candidate = (fixture_dir / inst.asset_path).resolve()
                    if candidate.is_file():
                        src = candidate
                        expected_hash = next(
                            (a.sha256 for a in package.assets if a.path == inst.asset_path),
                            None,
                        )
                if src is None and lod_hash and lod_hash in hash_to_asset:
                    ref = hash_to_asset[lod_hash]
                    candidate = (fixture_dir / ref.path).resolve()
                    if candidate.is_file():
                        src = candidate
                        expected_hash = ref.sha256
                if src is not None:
                    filename = f"{(expected_hash or src.stem)[:24]}.glb"
                    dst = assets_dir / "lod" / filename
                    _copy_verified(src, dst, expected_hash)
                    staged_asset = str(dst.resolve())
                    asset_url = f"/lod/{filename}"
                if inst.required and asset_url is None:
                    raise SpikeError(
                        SpikeErrorCode.SPIKE_PACKAGE_INVALID,
                        f"required furniture LOD unavailable: {inst.instance_id}",
                    )
            instances_payload.append(
                {
                    "instance_id": inst.instance_id,
                    "semantic_id": inst.semantic_id,
                    "kind": inst.kind,
                    "kind_detail": (inst.extras or {}).get("kind"),
                    "design_asset_code": (inst.extras or {}).get("design_asset_code"),
                    "required": inst.required,
                    "canonical_frame_version": inst.canonical_frame_version,
                    "source_to_canonical_matrix": inst.source_to_canonical_matrix,
                    "world_matrix": inst.world_matrix,
                    "source_to_world_matrix": inst.source_to_world_matrix,
                    "forward_world": (
                        inst.forward_world.model_dump() if inst.forward_world else None
                    ),
                    "canonical_bounds_min_m": (
                        inst.canonical_bounds_min_m.model_dump()
                        if inst.canonical_bounds_min_m
                        else None
                    ),
                    "canonical_bounds_max_m": (
                        inst.canonical_bounds_max_m.model_dump()
                        if inst.canonical_bounds_max_m
                        else None
                    ),
                    "relation_ids": inst.relation_ids,
                    "translation_m": inst.translation_m.model_dump(),
                    "rotation_deg": inst.rotation_deg.model_dump(),
                    "scale": inst.scale.model_dump(),
                    "asset_path": staged_asset,
                    "asset_url": asset_url,
                }
            )
        job = {
            "package_content_hash": package.package_content_hash
            or package_content_hash(package),
            "fixture_id": package.fixture_id,
            "preview_glb": str(preview_dst.resolve()),
            "output_dir": str(work_dir.resolve()),
            "camera": package.camera.model_dump(mode="python"),
            "lighting": package.lighting.model_dump(mode="python"),
            "semantic_id_to_code": {sid: idx + 1 for idx, sid in enumerate(semantic_ids)},
            "instance_id_to_code": {iid: idx + 1 for idx, iid in enumerate(instance_ids)},
            "instances": instances_payload,
            "pbr_basecolor_by_kind": pbr_basecolor_by_kind,
            "pbr_maps_by_kind": pbr_maps_by_kind,
            "look_pass": "three_furniture_authority_v3",
            "enable_furniture_lod": True,
        }
        job_path = work_dir / "job.json"
        job_path.write_text(json.dumps(job, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return job_path

    def render(
        self,
        scene_package: SpikeScenePackageV1,
        output_dir: Path,
        timeout_s: float,
        *,
        run_id: str,
    ) -> SpikeFrameBundleV1:
        if timeout_s <= 0:
            raise SpikeError(
                SpikeErrorCode.SPIKE_TIMEOUT,
                f"render timed out after {timeout_s}s",
                details={"run_id": run_id},
            )
        node = resolve_node_bin()
        work_dir = Path(output_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        job_path = self._stage_job(scene_package, work_dir)
        # CLI cwd is the JS package dir; always pass absolute paths.
        job_abs = str(job_path.resolve())
        out_abs = str(work_dir.resolve())
        cmd = [
            str(node),
            str(self._cli()),
            "render",
            "--job",
            job_abs,
            "--out",
            out_abs,
            "--timeout-ms",
            str(int(timeout_s * 1000)),
        ]
        started = int(time.time() * 1000)
        t0 = time.perf_counter()
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
                cwd=str(self.package_dir),
                env=spike_subprocess_env(),
            )
        except OSError as exc:
            raise SpikeError(
                SpikeErrorCode.SPIKE_ENGINE_CRASH,
                f"failed to spawn three driver: {exc}",
                details={"run_id": run_id},
            ) from exc

        self._active[run_id] = proc
        pgid: int | None = None
        if self.process_registry is not None:
            try:
                pgid = os.getpgid(proc.pid)
                self.process_registry.register(run_id, pid=proc.pid, pgid=pgid)
            except Exception:  # noqa: BLE001
                self.process_registry.register(run_id, pid=proc.pid, pgid=None)
        elif proc.pid > 0:
            try:
                pgid = os.getpgid(proc.pid)
            except Exception:  # noqa: BLE001
                pgid = None
        rss_sampler = start_peak_rss_sampler(proc.pid, pgid)

        try:
            try:
                stdout, stderr = proc.communicate(timeout=timeout_s)
            except subprocess.TimeoutExpired as exc:
                self._terminate_run(run_id)
                raise SpikeError(
                    SpikeErrorCode.SPIKE_TIMEOUT,
                    f"three render timed out after {timeout_s}s",
                    details={"run_id": run_id},
                ) from exc
        finally:
            rss_sample = rss_sampler.stop()
            self._active.pop(run_id, None)
            if self.process_registry is not None:
                self.process_registry.unregister(run_id)

        if proc.returncode != 0:
            raise SpikeError(
                SpikeErrorCode.SPIKE_ENGINE_CRASH,
                f"three driver exited rc={proc.returncode}",
                details={
                    "run_id": run_id,
                    "stderr": (stderr or "")[-2000:],
                    "stdout": (stdout or "")[-1000:],
                },
            )

        files = self._load_outputs(scene_package, work_dir)
        ended = int(time.time() * 1000)
        duration_ms = (time.perf_counter() - t0) * 1000.0
        semantic_ids = sorted(scene_package.expected.visible_semantic_ids)
        instance_ids = sorted(scene_package.expected.visible_instance_ids)
        semantic_id_to_code = {sid: idx + 1 for idx, sid in enumerate(semantic_ids)}
        instance_id_to_code = {iid: idx + 1 for idx, iid in enumerate(instance_ids)}
        stage_timings = {"total": duration_ms}
        meta_path = work_dir / "driver_meta.json"
        engine_version = self._engine_version
        rendered_furniture_ids: list[str] = []
        if meta_path.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            stage_timings.update(meta.get("timings_ms") or {})
            chromium_version = str(meta.get("chromium_version") or "unknown")
            engine_version = f"chromium:{chromium_version}+three:{REQUIRED_THREE_VERSION}"
            self._engine_version = engine_version
            rendered_furniture_ids = sorted(
                str(detail["instance_id"])
                for detail in (meta.get("lod_stats") or {}).get("details") or []
                if detail.get("status") == "replaced" and detail.get("instance_id")
            )
        warnings: list[str] = []
        if rss_sample.unavailable_reason is not None:
            warnings.append(rss_sample.unavailable_reason)

        manifest = SpikeFrameBundleManifestV1(
            package_content_hash=scene_package.package_content_hash
            or package_content_hash(scene_package),
            candidate_id="three",
            adapter_version=THREE_ADAPTER_VERSION,
            engine_version=engine_version,
            width_px=scene_package.camera.width_px,
            height_px=scene_package.camera.height_px,
            color_space=scene_package.lighting.color_space,
            tone_mapping=scene_package.lighting.tone_mapping,
            exposure=scene_package.lighting.exposure,
            depth_miss_value=-1.0,
            normal_background=(0.0, 0.0, 0.0),
            semantic_id_to_code=semantic_id_to_code,
            code_to_semantic_id={c: s for s, c in semantic_id_to_code.items()},
            instance_id_to_code=instance_id_to_code,
            code_to_instance_id={c: i for i, c in instance_id_to_code.items()},
            protect_mask_rule_version=PROTECT_MASK_RULE_VERSION,
            protect_dilate_px=PROTECT_DILATE_PX,
            output_files={name: sha256_hex(blob) for name, blob in files.items()},
            started_at_unix_ms=started,
            ended_at_unix_ms=ended,
            stage_timings_ms=stage_timings,
            peak_rss_bytes=rss_sample.peak_rss_bytes,
            warnings=warnings,
            rendered_furniture_instance_ids=rendered_furniture_ids,
            exit_status="ok",
            device_info={
                "package_dir": str(self.package_dir),
                "rss_sample_count": rss_sample.sample_count,
            },
        )
        return SpikeFrameBundleV1(manifest=manifest, files=files)

    def _load_outputs(
        self, package: SpikeScenePackageV1, out: Path
    ) -> dict[str, bytes]:
        required = [
            "pbr_base.png",
            "depth-f32le.bin",
            "normal-world-f32le.bin",
            "semantic-u32le.bin",
            "instance-u32le.bin",
        ]
        files: dict[str, bytes] = {}
        for name in required:
            path = out / name
            if not path.is_file():
                raise SpikeError(
                    SpikeErrorCode.SPIKE_OUTPUT_INVALID,
                    f"missing three output {name}",
                    details={"output_dir": str(out)},
                )
            files[name] = path.read_bytes()
        semantic_ids = sorted(package.expected.visible_semantic_ids)
        semantic_id_to_code = {sid: idx + 1 for idx, sid in enumerate(semantic_ids)}
        files["protect-mask.png"] = build_protect_mask_png(
            semantic_u32le=files["semantic-u32le.bin"],
            width=package.camera.width_px,
            height=package.camera.height_px,
            code_to_semantic_id={c: s for s, c in semantic_id_to_code.items()},
            protect_semantic_ids=set(semantic_ids),
            dilate_px=PROTECT_DILATE_PX,
        )
        missing = [name for name in FRAME_BUNDLE_FILES if name not in files]
        if missing:
            raise SpikeError(
                SpikeErrorCode.SPIKE_OUTPUT_INVALID,
                f"incomplete frame bundle: {missing}",
            )
        return files

    def _terminate_run(self, run_id: str) -> None:
        proc = self._active.get(run_id)
        if proc is None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
            proc.wait(timeout=5)

    def cancel(self, run_id: str) -> CancelResult:
        if run_id in self._active:
            self._terminate_run(run_id)
            self._active.pop(run_id, None)
            if self.process_registry is not None:
                self.process_registry.unregister(run_id)
            return CancelResult(run_id=run_id, cleaned_up=True, residual_processes=0)
        return CancelResult(
            run_id=run_id,
            cleaned_up=True,
            residual_processes=0,
            message="no active three run",
        )

    def healthcheck(self) -> AdapterHealthReport:
        alive = 0
        for run_id, proc in list(self._active.items()):
            if proc.poll() is None:
                alive += 1
            else:
                self._active.pop(run_id, None)
        return AdapterHealthReport(
            ok=alive == 0,
            candidate_id="three",
            residual_processes=alive,
            message="ok" if alive == 0 else f"{alive} active three processes",
        )
