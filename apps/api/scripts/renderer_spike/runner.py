"""Offline spike runner: isolation, CAS outputs, JSONL metrics, timeout/cancel."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image

from scripts.renderer_spike.adapter import FakeSceneRendererAdapter, SceneRendererAdapter
from scripts.renderer_spike.blender_adapter import BlenderSceneRendererAdapter
from scripts.renderer_spike.canonical import package_content_hash, sha256_hex
from scripts.renderer_spike.contracts import (
    AdapterCapabilityReport,
    SpikeError,
    SpikeErrorCode,
    SpikeFrameBundleV1,
    SpikeScenePackageV1,
)
from scripts.renderer_spike.evaluator import EvalReport, evaluate_frame_bundle
from scripts.renderer_spike.metrics import (
    DEFAULT_SCHEDULE_SEED,
    JsonlWriter,
    ScheduledRun,
    build_schedule,
    capture_machine_snapshot,
    machine_snapshot_dict,
    partition_schedule_waves,
    summarize_timings_ms,
    utc_now_iso,
    write_json,
)
from scripts.renderer_spike.three_adapter import ThreeSceneRendererAdapter

RUNNER_VERSION = "renderer-spike-runner-v1"
RESIDUAL_CHECK_GRACE_S = 10.0
REPEATABILITY_MIN_FORMAL_RUNS = 20
PBR_REPEATABILITY_MIN_SSIM = 0.9995
GBUFFER_REPEATABILITY_MAX_ABS_DIFF = 1e-5


@dataclass
class TrackedProcess:
    run_id: str
    pid: int
    pgid: int | None
    started_at_unix_ms: int


@dataclass
class ProcessRegistry:
    """Tracks child PIDs/process-groups for timeout/cancel residual checks."""

    _lock: threading.Lock = field(default_factory=threading.Lock)
    _by_run: dict[str, TrackedProcess] = field(default_factory=dict)

    def register(self, run_id: str, pid: int, pgid: int | None = None) -> None:
        with self._lock:
            self._by_run[run_id] = TrackedProcess(
                run_id=run_id,
                pid=pid,
                pgid=pgid,
                started_at_unix_ms=int(time.time() * 1000),
            )

    def unregister(self, run_id: str) -> None:
        with self._lock:
            self._by_run.pop(run_id, None)

    def active_run_ids(self) -> list[str]:
        with self._lock:
            return sorted(self._by_run)

    def kill_run(self, run_id: str, *, sig: int = signal.SIGTERM) -> bool:
        with self._lock:
            tracked = self._by_run.get(run_id)
        if tracked is None:
            return False
        # In-process / sentinel registrations use pid<=0 and must never be signaled.
        if tracked.pid <= 0:
            self.unregister(run_id)
            return True
        try:
            if tracked.pgid is not None and tracked.pgid > 0:
                os.killpg(tracked.pgid, sig)
            else:
                os.kill(tracked.pid, sig)
        except ProcessLookupError:
            self.unregister(run_id)
            return True
        return True

    def residual_pids(self) -> list[int]:
        alive: list[int] = []
        with self._lock:
            items = list(self._by_run.values())
        for tracked in items:
            if tracked.pid <= 0:
                # still-active in-process run counts as residual until unregistered
                alive.append(tracked.pid)
                continue
            try:
                os.kill(tracked.pid, 0)
            except ProcessLookupError:
                self.unregister(tracked.run_id)
                continue
            except PermissionError:
                alive.append(tracked.pid)
                continue
            else:
                alive.append(tracked.pid)
        return alive


class ContentAddressedStore:
    """Content-addressed blob store under ``<root>/cas/by-hash/<sha256>``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.cas_dir = root / "cas" / "by-hash"
        self.cas_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def put(self, data: bytes) -> str:
        digest = sha256_hex(data)
        dest = self.cas_dir / digest
        with self._lock:
            if not dest.exists():
                tmp = dest.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
                tmp.write_bytes(data)
                tmp.replace(dest)
        return digest

    def path_for(self, digest: str) -> Path:
        return self.cas_dir / digest

    def put_bundle_files(self, bundle: SpikeFrameBundleV1) -> dict[str, str]:
        return {name: self.put(blob) for name, blob in sorted(bundle.files.items())}


def _is_loopback_address(address: Any) -> bool:  # noqa: ANN401
    host: str | None = None
    if isinstance(address, tuple) and address:
        host = str(address[0])
    elif isinstance(address, str):
        host = address.split("%", 1)[0]
    if host is None:
        return False
    return host in {"127.0.0.1", "::1", "localhost"}


@contextmanager
def offline_network_guard(enabled: bool) -> Iterator[None]:
    """Block outbound DNS/TCP when offline; loopback remains allowed (CDP/WebGL)."""
    if not enabled:
        yield
        return

    original_connect = socket.socket.connect
    original_getaddrinfo = socket.getaddrinfo

    def _blocked_connect(self: socket.socket, address: Any) -> None:  # noqa: ANN401
        if _is_loopback_address(address):
            return original_connect(self, address)
        raise SpikeError(
            SpikeErrorCode.SPIKE_NETWORK_FORBIDDEN,
            f"offline mode forbids network connect to {address!r}",
            details={"address": repr(address)},
        )

    def _blocked_getaddrinfo(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        host = str(args[0]) if args else ""
        if host in {"127.0.0.1", "::1", "localhost"}:
            return original_getaddrinfo(*args, **kwargs)
        raise SpikeError(
            SpikeErrorCode.SPIKE_NETWORK_FORBIDDEN,
            f"offline mode forbids DNS/getaddrinfo args={args!r}",
            details={"args": repr(args)},
        )

    socket.socket.connect = _blocked_connect  # type: ignore[method-assign]
    socket.getaddrinfo = _blocked_getaddrinfo  # type: ignore[assignment]
    try:
        yield
    finally:
        socket.socket.connect = original_connect  # type: ignore[method-assign]
        socket.getaddrinfo = original_getaddrinfo  # type: ignore[assignment]


def load_fixture_package(fixtures_root: Path, fixture_id: str) -> SpikeScenePackageV1:
    path = fixtures_root / fixture_id / "package.json"
    if not path.is_file():
        raise SpikeError(
            SpikeErrorCode.SPIKE_PACKAGE_INVALID,
            f"missing package.json for fixture {fixture_id}",
            details={"path": str(path)},
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    package = SpikeScenePackageV1.model_validate(data)
    if package.package_content_hash is None:
        package = package.model_copy(
            update={"package_content_hash": package_content_hash(package)}
        )
    computed = package_content_hash(package)
    if package.package_content_hash != computed:
        raise SpikeError(
            SpikeErrorCode.SPIKE_PACKAGE_INVALID,
            f"package_content_hash mismatch for {fixture_id}",
            details={"stored": package.package_content_hash, "computed": computed},
        )
    return package


def list_fixture_ids(fixtures_root: Path) -> list[str]:
    index = fixtures_root / "index.json"
    if index.is_file():
        payload = json.loads(index.read_text(encoding="utf-8"))
        return [row["fixture_id"] for row in payload.get("fixtures", [])]
    return sorted(
        p.name
        for p in fixtures_root.iterdir()
        if p.is_dir() and (p / "package.json").is_file()
    )


class UnsupportedAdapter:
    """Placeholder for Blender/Three until steps 5–6 implement them."""

    def __init__(self, candidate_id: str) -> None:
        self.candidate_id = candidate_id

    def preflight(self) -> AdapterCapabilityReport:
        raise SpikeError(
            SpikeErrorCode.SPIKE_UNSUPPORTED,
            f"candidate {self.candidate_id!r} adapter not implemented yet",
            details={"candidate_id": self.candidate_id},
        )

    def render(
        self,
        scene_package: SpikeScenePackageV1,
        output_dir: Path,
        timeout_s: float,
        *,
        run_id: str,
    ) -> SpikeFrameBundleV1:
        del scene_package, output_dir, timeout_s, run_id
        raise SpikeError(
            SpikeErrorCode.SPIKE_UNSUPPORTED,
            f"candidate {self.candidate_id!r} adapter not implemented yet",
            details={"candidate_id": self.candidate_id},
        )

    def cancel(self, run_id: str) -> Any:
        del run_id
        raise SpikeError(
            SpikeErrorCode.SPIKE_UNSUPPORTED,
            f"candidate {self.candidate_id!r} adapter not implemented yet",
        )

    def healthcheck(self) -> Any:
        raise SpikeError(
            SpikeErrorCode.SPIKE_UNSUPPORTED,
            f"candidate {self.candidate_id!r} adapter not implemented yet",
        )


AdapterFactory = Callable[[], SceneRendererAdapter]


def default_adapter_factories(
    *,
    fixtures_root: Path | None = None,
    process_registry: ProcessRegistry | None = None,
) -> dict[str, AdapterFactory]:
    return {
        "fake": FakeSceneRendererAdapter,
        "blender": lambda: BlenderSceneRendererAdapter(
            fixtures_root=fixtures_root,
            process_registry=process_registry,
        ),
        "three": lambda: ThreeSceneRendererAdapter(
            fixtures_root=fixtures_root,
            process_registry=process_registry,
        ),
    }


@dataclass
class RunResult:
    run_id: str
    candidate_id: str
    fixture_id: str
    phase: str
    ok: bool
    error_code: str | None
    error_message: str | None
    duration_ms: float
    package_content_hash: str
    output_dir: str
    cas_files: dict[str, str]
    eval_ok: bool | None
    eval_issues: list[str]
    metrics: dict[str, Any]


@dataclass(frozen=True)
class ScheduledRunResult:
    item: ScheduledRun
    result: RunResult


def _f32_values(blob: bytes) -> tuple[float, ...]:
    count = len(blob) // 4
    if len(blob) % 4:
        return ()
    import struct

    return struct.unpack(f"<{count}f", blob)


def _max_abs_f32_diff(a: bytes, b: bytes) -> float | None:
    if len(a) != len(b) or len(a) % 4:
        return None
    av = _f32_values(a)
    bv = _f32_values(b)
    if len(av) != len(bv):
        return None
    return max((abs(x - y) for x, y in zip(av, bv, strict=True)), default=0.0)


def _global_ssim_png(a: bytes, b: bytes) -> float | None:
    try:
        img_a = Image.open(BytesIO(a)).convert("L")
        img_b = Image.open(BytesIO(b)).convert("L")
    except Exception:  # noqa: BLE001
        return None
    if img_a.size != img_b.size:
        return None
    vals_a = [v / 255.0 for v in img_a.tobytes()]
    vals_b = [v / 255.0 for v in img_b.tobytes()]
    n = len(vals_a)
    if n == 0:
        return None
    mean_a = sum(vals_a) / n
    mean_b = sum(vals_b) / n
    var_a = sum((v - mean_a) ** 2 for v in vals_a) / n
    var_b = sum((v - mean_b) ** 2 for v in vals_b) / n
    cov = sum((x - mean_a) * (y - mean_b) for x, y in zip(vals_a, vals_b, strict=True)) / n
    c1 = 0.01**2
    c2 = 0.03**2
    denom = (mean_a**2 + mean_b**2 + c1) * (var_a + var_b + c2)
    if denom <= 0.0:
        return 1.0 if vals_a == vals_b else 0.0
    return ((2 * mean_a * mean_b + c1) * (2 * cov + c2)) / denom


def _cas_blob(cas: ContentAddressedStore, files: dict[str, str], name: str) -> bytes | None:
    digest = files.get(name)
    if not digest:
        return None
    path = cas.path_for(digest)
    if not path.is_file():
        return None
    return path.read_bytes()


def _summarize_repeatability(
    cas: ContentAddressedStore,
    scheduled_results: list[ScheduledRunResult],
    *,
    min_formal_runs: int = REPEATABILITY_MIN_FORMAL_RUNS,
) -> tuple[dict[str, Any], bool]:
    groups: dict[str, list[ScheduledRunResult]] = {}
    for row in scheduled_results:
        if row.item.phase != "formal" or row.item.concurrency != 1:
            continue
        key = f"{row.item.candidate_id}|{row.item.fixture_id}"
        groups.setdefault(key, []).append(row)

    summary: dict[str, Any] = {}
    all_ok = True
    for key, rows in sorted(groups.items()):
        rows = sorted(rows, key=lambda r: r.item.repeat_index)
        issues: list[str] = []
        if len(rows) < min_formal_runs:
            issues.append(f"formal_repeat_count {len(rows)} < {min_formal_runs}")
        failed = [r.result.run_id for r in rows if not r.result.ok]
        if failed:
            issues.append(f"failed_runs={failed[:5]}")
        ok_rows = [r for r in rows if r.result.ok and r.result.cas_files]
        baseline = ok_rows[0] if ok_rows else None
        semantic_exact = True
        instance_exact = True
        protect_exact = True
        min_pbr_ssim = 1.0
        max_depth_diff = 0.0
        max_normal_diff = 0.0
        if baseline is None:
            issues.append("no successful baseline run")
        else:
            base_files = baseline.result.cas_files
            base_pbr = _cas_blob(cas, base_files, "pbr_base.png")
            base_depth = _cas_blob(cas, base_files, "depth-f32le.bin")
            base_normal = _cas_blob(cas, base_files, "normal-world-f32le.bin")
            for row in ok_rows[1:]:
                files = row.result.cas_files
                if files.get("semantic-u32le.bin") != base_files.get("semantic-u32le.bin"):
                    semantic_exact = False
                if files.get("instance-u32le.bin") != base_files.get("instance-u32le.bin"):
                    instance_exact = False
                if files.get("protect-mask.png") != base_files.get("protect-mask.png"):
                    protect_exact = False
                pbr = _cas_blob(cas, files, "pbr_base.png")
                depth = _cas_blob(cas, files, "depth-f32le.bin")
                normal = _cas_blob(cas, files, "normal-world-f32le.bin")
                ssim = (
                    _global_ssim_png(base_pbr, pbr)
                    if base_pbr is not None and pbr is not None
                    else None
                )
                if ssim is None:
                    issues.append(f"{row.result.run_id}:pbr_ssim_unavailable")
                else:
                    min_pbr_ssim = min(min_pbr_ssim, ssim)
                depth_diff = (
                    _max_abs_f32_diff(base_depth, depth)
                    if base_depth is not None and depth is not None
                    else None
                )
                normal_diff = (
                    _max_abs_f32_diff(base_normal, normal)
                    if base_normal is not None and normal is not None
                    else None
                )
                if depth_diff is None:
                    issues.append(f"{row.result.run_id}:depth_diff_unavailable")
                else:
                    max_depth_diff = max(max_depth_diff, depth_diff)
                if normal_diff is None:
                    issues.append(f"{row.result.run_id}:normal_diff_unavailable")
                else:
                    max_normal_diff = max(max_normal_diff, normal_diff)
        if not semantic_exact:
            issues.append("semantic hash differs")
        if not instance_exact:
            issues.append("instance hash differs")
        if not protect_exact:
            issues.append("protect mask hash differs")
        if min_pbr_ssim < PBR_REPEATABILITY_MIN_SSIM:
            issues.append(
                f"pbr min_ssim {min_pbr_ssim:.6f} < {PBR_REPEATABILITY_MIN_SSIM}"
            )
        if max_depth_diff > GBUFFER_REPEATABILITY_MAX_ABS_DIFF:
            issues.append(
                f"depth max_abs_diff {max_depth_diff:.8g} > "
                f"{GBUFFER_REPEATABILITY_MAX_ABS_DIFF}"
            )
        if max_normal_diff > GBUFFER_REPEATABILITY_MAX_ABS_DIFF:
            issues.append(
                f"normal max_abs_diff {max_normal_diff:.8g} > "
                f"{GBUFFER_REPEATABILITY_MAX_ABS_DIFF}"
            )
        passed = not issues
        all_ok = all_ok and passed
        summary[key] = {
            "ok": passed,
            "formal_runs": len(rows),
            "semantic_exact_hash": semantic_exact,
            "instance_exact_hash": instance_exact,
            "protect_exact_hash": protect_exact,
            "min_pbr_ssim": min_pbr_ssim,
            "max_depth_abs_diff": max_depth_diff,
            "max_normal_abs_diff": max_normal_diff,
            "issues": issues,
        }
    return summary, all_ok


class SpikeRunner:
    def __init__(
        self,
        *,
        fixtures_root: Path,
        out_root: Path,
        offline: bool = True,
        timeout_s: float = 120.0,
        schedule_seed: int = DEFAULT_SCHEDULE_SEED,
        adapter_factories: dict[str, AdapterFactory] | None = None,
        evaluate: bool = True,
        keep_work: bool = False,
        process_registry: ProcessRegistry | None = None,
    ) -> None:
        self.fixtures_root = fixtures_root
        self.out_root = out_root
        self.offline = offline
        self.timeout_s = timeout_s
        self.schedule_seed = schedule_seed
        self.evaluate = evaluate
        self.keep_work = keep_work
        self.registry = process_registry or ProcessRegistry()
        self.adapter_factories = adapter_factories or default_adapter_factories(
            fixtures_root=fixtures_root,
            process_registry=self.registry,
        )
        self._cas: ContentAddressedStore | None = None
        self.work_root = out_root / "work"

    @property
    def cas(self) -> ContentAddressedStore:
        if self._cas is None:
            self._cas = ContentAddressedStore(self.out_root)
        return self._cas

    def _ensure_work_root(self) -> None:
        self.work_root.mkdir(parents=True, exist_ok=True)

    def resolve_adapter(self, candidate_id: str) -> SceneRendererAdapter:
        factory = self.adapter_factories.get(candidate_id)
        if factory is None:
            raise SpikeError(
                SpikeErrorCode.SPIKE_UNSUPPORTED,
                f"unknown candidate {candidate_id!r}",
                details={"known": sorted(self.adapter_factories)},
            )
        return factory()

    def preflight(self, candidates: list[str]) -> list[dict[str, Any]]:
        reports: list[dict[str, Any]] = []
        for candidate_id in candidates:
            adapter = self.resolve_adapter(candidate_id)
            try:
                with offline_network_guard(self.offline):
                    cap = adapter.preflight()
                reports.append(
                    {
                        "candidate_id": candidate_id,
                        "ok": True,
                        "capability": cap.model_dump(mode="python"),
                    }
                )
            except SpikeError as exc:
                reports.append(
                    {
                        "candidate_id": candidate_id,
                        "ok": False,
                        "error_code": exc.code.value,
                        "error_message": exc.message,
                        "details": exc.details,
                    }
                )
        return reports

    def _isolated_workdir(self, run_id: str) -> Path:
        # sanitize run_id for filesystem
        safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in run_id)
        path = self.work_root / safe
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _cleanup_workdir(self, path: Path) -> None:
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)

    def cancel(self, run_id: str, adapter: SceneRendererAdapter | None = None) -> dict[str, Any]:
        killed = self.registry.kill_run(run_id)
        cancel_result = None
        if adapter is not None:
            try:
                cancel_result = adapter.cancel(run_id).model_dump(mode="python")
            except SpikeError as exc:
                cancel_result = {
                    "error_code": exc.code.value,
                    "error_message": exc.message,
                }
        # wait briefly then check residuals for this run
        deadline = time.time() + RESIDUAL_CHECK_GRACE_S
        while time.time() < deadline:
            if run_id not in self.registry.active_run_ids():
                break
            time.sleep(0.05)
        residuals = self.registry.residual_pids()
        return {
            "run_id": run_id,
            "signal_sent": killed,
            "adapter_cancel": cancel_result,
            "residual_pids": residuals,
            "cleaned_up": len(residuals) == 0,
        }

    def check_residuals(self) -> None:
        residuals = self.registry.residual_pids()
        if residuals:
            raise SpikeError(
                SpikeErrorCode.SPIKE_RESIDUAL_PROCESS,
                f"residual processes after run: {residuals}",
                details={"pids": residuals},
            )

    def execute_one(
        self,
        *,
        candidate_id: str,
        fixture_id: str,
        run_id: str,
        phase: str = "formal",
        cancel_before_render: bool = False,
        apply_offline_guard: bool = True,
    ) -> RunResult:
        package = load_fixture_package(self.fixtures_root, fixture_id)
        adapter = self.resolve_adapter(candidate_id)
        self._ensure_work_root()
        workdir = self._isolated_workdir(run_id)
        output_dir = workdir / "output"
        output_dir.mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        cas_files: dict[str, str] = {}
        eval_ok: bool | None = None
        eval_issues: list[str] = []
        metrics: dict[str, Any] = {}
        error_code: str | None = None
        error_message: str | None = None
        ok = False
        resource_ok = True

        # Sentinel pid (<=0) marks an in-process run; never os.kill the runner itself.
        self.registry.register(run_id, pid=-1, pgid=None)
        try:
            if cancel_before_render:
                self.cancel(run_id, adapter)
                raise SpikeError(
                    SpikeErrorCode.SPIKE_CANCELLED,
                    "run cancelled before render",
                    details={"run_id": run_id},
                )

            def _render() -> SpikeFrameBundleV1:
                return adapter.render(
                    package,
                    output_dir,
                    timeout_s=self.timeout_s,
                    run_id=run_id,
                )

            if apply_offline_guard:
                with offline_network_guard(self.offline):
                    bundle = _render()
            else:
                bundle = _render()
            metrics["peak_rss_bytes"] = bundle.manifest.peak_rss_bytes
            if bundle.manifest.peak_rss_bytes is None:
                resource_ok = False
                eval_issues.append("missing_peak_rss:manifest peak_rss_bytes is unavailable")
            cas_files = self.cas.put_bundle_files(bundle)
            # write lightweight pointer manifest (hashes only)
            write_json(
                output_dir / "frame-bundle.cas.json",
                {
                    "package_content_hash": package.package_content_hash,
                    "candidate_id": candidate_id,
                    "files": cas_files,
                    "manifest": bundle.manifest.model_dump(mode="python"),
                },
            )
            adapter_ok = True
            if self.evaluate:
                try:
                    report: EvalReport = evaluate_frame_bundle(package, bundle)
                    eval_ok = report.hard_gate_passed
                    eval_issues.extend(f"{i.code}:{i.message}" for i in report.issues)
                    metrics.update(report.metrics)
                except SpikeError as exc:
                    eval_ok = False
                    eval_issues.append(f"{exc.code.value}:{exc.message}")
            if self.evaluate:
                ok = adapter_ok and bool(eval_ok) and resource_ok
            else:
                ok = adapter_ok
        except SpikeError as exc:
            error_code = exc.code.value
            error_message = exc.message
            ok = False
        finally:
            self.registry.unregister(run_id)
            duration_ms = (time.perf_counter() - started) * 1000.0
            # keep workdir for failed runs (and when explicitly requested for
            # inspection); delete successful work blobs to save space otherwise
            if ok and not self.keep_work:
                self._cleanup_workdir(workdir)

        return RunResult(
            run_id=run_id,
            candidate_id=candidate_id,
            fixture_id=fixture_id,
            phase=phase,
            ok=ok,
            error_code=error_code,
            error_message=error_message,
            duration_ms=duration_ms,
            package_content_hash=package.package_content_hash or "",
            output_dir=str(output_dir),
            cas_files=cas_files,
            eval_ok=eval_ok,
            eval_issues=eval_issues,
            metrics=metrics,
        )

    def run_smoke(
        self,
        *,
        candidates: list[str],
        fixture_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        fixtures = fixture_ids or list_fixture_ids(self.fixtures_root)
        self.out_root.mkdir(parents=True, exist_ok=True)
        snapshot = capture_machine_snapshot(
            extras={"runner_version": RUNNER_VERSION, "mode": "smoke"}
        )
        write_json(self.out_root / "machine.json", machine_snapshot_dict(snapshot))
        write_json(
            self.out_root / "run-config.json",
            {
                "mode": "smoke",
                "candidates": candidates,
                "fixtures": fixtures,
                "offline": self.offline,
                "timeout_s": self.timeout_s,
                "schedule_seed": self.schedule_seed,
                "runner_version": RUNNER_VERSION,
                "started_at": utc_now_iso(),
            },
        )
        results: list[RunResult] = []
        with JsonlWriter(self.out_root / "metrics.jsonl") as writer:
            writer.write({"event": "run_start", "mode": "smoke"})
            for candidate_id in candidates:
                for fixture_id in fixtures:
                    run_id = f"smoke-{candidate_id}-{fixture_id}"
                    result = self.execute_one(
                        candidate_id=candidate_id,
                        fixture_id=fixture_id,
                        run_id=run_id,
                        phase="smoke",
                    )
                    results.append(result)
                    writer.write(
                        {
                            "event": "run_result",
                            "run_id": result.run_id,
                            "candidate_id": result.candidate_id,
                            "fixture_id": result.fixture_id,
                            "phase": result.phase,
                            "ok": result.ok,
                            "error_code": result.error_code,
                            "error_message": result.error_message,
                            "duration_ms": result.duration_ms,
                            "package_content_hash": result.package_content_hash,
                            "cas_files": result.cas_files,
                            "eval_ok": result.eval_ok,
                            "eval_issues": result.eval_issues,
                            "metrics": result.metrics,
                        }
                    )
            try:
                self.check_residuals()
                residual_ok = True
                residual_error = None
            except SpikeError as exc:
                residual_ok = False
                residual_error = {"code": exc.code.value, "message": exc.message}
            writer.write(
                {
                    "event": "run_end",
                    "mode": "smoke",
                    "residual_ok": residual_ok,
                    "residual_error": residual_error,
                }
            )

        summary = {
            "mode": "smoke",
            "ok": all(r.ok for r in results) and residual_ok,
            "results": [
                {
                    "run_id": r.run_id,
                    "candidate_id": r.candidate_id,
                    "fixture_id": r.fixture_id,
                    "ok": r.ok,
                    "error_code": r.error_code,
                    "duration_ms": r.duration_ms,
                    "eval_ok": r.eval_ok,
                }
                for r in results
            ],
            "residual_ok": residual_ok,
        }
        write_json(self.out_root / "summary.json", summary)
        return summary

    def run_benchmark(
        self,
        *,
        candidates: list[str],
        fixture_ids: list[str] | None = None,
        warmups: int = 1,
        repeats: int = 20,
        concurrency_levels: list[int] | None = None,
        concurrent_rounds: int = 5,
    ) -> dict[str, Any]:
        fixtures = fixture_ids or list_fixture_ids(self.fixtures_root)
        levels = concurrency_levels or [1]
        schedule = build_schedule(
            candidates=candidates,
            fixture_ids=fixtures,
            warmups=warmups,
            repeats=repeats,
            concurrency_levels=levels,
            seed=self.schedule_seed,
            concurrent_rounds=concurrent_rounds,
        )
        waves = partition_schedule_waves(schedule)
        self.out_root.mkdir(parents=True, exist_ok=True)
        snapshot = capture_machine_snapshot(
            extras={"runner_version": RUNNER_VERSION, "mode": "benchmark"}
        )
        write_json(self.out_root / "machine.json", machine_snapshot_dict(snapshot))
        write_json(
            self.out_root / "schedule.json",
            [
                {
                    "sequence": s.sequence,
                    "candidate_id": s.candidate_id,
                    "fixture_id": s.fixture_id,
                    "phase": s.phase,
                    "repeat_index": s.repeat_index,
                    "concurrency": s.concurrency,
                    "run_id": s.run_id,
                }
                for s in schedule
            ],
        )
        write_json(
            self.out_root / "run-config.json",
            {
                "mode": "benchmark",
                "candidates": candidates,
                "fixtures": fixtures,
                "warmups": warmups,
                "repeats": repeats,
                "concurrency_levels": levels,
                "concurrent_rounds": concurrent_rounds,
                "offline": self.offline,
                "timeout_s": self.timeout_s,
                "schedule_seed": self.schedule_seed,
                "runner_version": RUNNER_VERSION,
                "started_at": utc_now_iso(),
            },
        )

        results: list[RunResult] = []
        scheduled_results: list[ScheduledRunResult] = []
        with JsonlWriter(self.out_root / "metrics.jsonl") as writer:
            writer.write(
                {
                    "event": "run_start",
                    "mode": "benchmark",
                    "n": len(schedule),
                    "waves": len(waves),
                }
            )
            # Outer offline guard covers concurrent waves (socket monkeypatch is
            # process-global and must not be entered/exited per thread).
            with offline_network_guard(self.offline):
                for wave in waves:
                    wave_started = time.perf_counter()
                    if len(wave) == 1:
                        wave_results = [
                            self._execute_scheduled(wave[0], apply_offline_guard=False)
                        ]
                    else:
                        with ThreadPoolExecutor(max_workers=len(wave)) as pool:
                            futures = {
                                pool.submit(
                                    self._execute_scheduled,
                                    item,
                                    apply_offline_guard=False,
                                ): item
                                for item in wave
                            }
                            by_run_id: dict[str, RunResult] = {}
                            for fut in as_completed(futures):
                                item = futures[fut]
                                by_run_id[item.run_id] = fut.result()
                            wave_results = [by_run_id[item.run_id] for item in wave]
                    wave_ms = (time.perf_counter() - wave_started) * 1000.0
                    writer.write(
                        {
                            "event": "wave_end",
                            "concurrency": wave[0].concurrency,
                            "size": len(wave),
                            "run_ids": [item.run_id for item in wave],
                            "duration_ms": wave_ms,
                            "ok": all(r.ok for r in wave_results),
                        }
                    )
                    for item, result in zip(wave, wave_results, strict=True):
                        results.append(result)
                        scheduled_results.append(ScheduledRunResult(item=item, result=result))
                        writer.write(
                            {
                                "event": "run_result",
                                "sequence": item.sequence,
                                "run_id": result.run_id,
                                "candidate_id": result.candidate_id,
                                "fixture_id": result.fixture_id,
                                "phase": result.phase,
                                "repeat_index": item.repeat_index,
                                "concurrency": item.concurrency,
                                "ok": result.ok,
                                "error_code": result.error_code,
                                "error_message": result.error_message,
                                "duration_ms": result.duration_ms,
                                "package_content_hash": result.package_content_hash,
                                "cas_files": result.cas_files,
                                "eval_ok": result.eval_ok,
                                "eval_issues": result.eval_issues,
                                "metrics": result.metrics,
                            }
                        )
            try:
                self.check_residuals()
                residual_ok = True
                residual_error = None
            except SpikeError as exc:
                residual_ok = False
                residual_error = {"code": exc.code.value, "message": exc.message}
            writer.write(
                {
                    "event": "run_end",
                    "mode": "benchmark",
                    "residual_ok": residual_ok,
                    "residual_error": residual_error,
                }
            )

        formal = [r for r in results if r.phase == "formal"]
        c1_formal = [
            row.result
            for row in scheduled_results
            if row.item.concurrency == 1 and row.item.phase == "formal"
        ]
        by_key: dict[str, list[float]] = {}
        for r in c1_formal:
            key = f"{r.candidate_id}|{r.fixture_id}"
            by_key.setdefault(key, []).append(r.duration_ms)
        timing_summary = {
            key: summarize_timings_ms(vals) for key, vals in sorted(by_key.items())
        }
        rss_by_key: dict[str, list[int]] = {}
        missing_rss: list[str] = []
        for row in scheduled_results:
            if row.item.phase != "formal" or row.item.concurrency != 1:
                continue
            peak = row.result.metrics.get("peak_rss_bytes")
            if isinstance(peak, int) and peak > 0:
                key = f"{row.item.candidate_id}|{row.item.fixture_id}"
                rss_by_key.setdefault(key, []).append(peak)
            else:
                missing_rss.append(row.result.run_id)
        rss_summary = {
            key: summarize_timings_ms(vals) for key, vals in sorted(rss_by_key.items())
        }
        repeatability, repeatability_ok = (
            _summarize_repeatability(self.cas, scheduled_results)
            if self.evaluate
            else ({}, True)
        )
        rss_ok = not missing_rss if self.evaluate else True
        summary = {
            "mode": "benchmark",
            "ok": all(r.ok for r in formal) and residual_ok and rss_ok and repeatability_ok,
            "schedule_seed": self.schedule_seed,
            "n_scheduled": len(schedule),
            "n_formal_ok": sum(1 for r in formal if r.ok),
            "n_formal": len(formal),
            "timings_ms": timing_summary,
            "peak_rss_bytes": rss_summary,
            "missing_peak_rss_run_ids": missing_rss,
            "repeatability": repeatability,
            "repeatability_ok": repeatability_ok,
            "residual_ok": residual_ok,
        }
        write_json(self.out_root / "summary.json", summary)
        return summary

    def _execute_scheduled(
        self, item: ScheduledRun, *, apply_offline_guard: bool = True
    ) -> RunResult:
        return self.execute_one(
            candidate_id=item.candidate_id,
            fixture_id=item.fixture_id,
            run_id=item.run_id,
            phase=item.phase,
            apply_offline_guard=apply_offline_guard,
        )


def make_temp_run_root(prefix: str = "render-001-") -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))
