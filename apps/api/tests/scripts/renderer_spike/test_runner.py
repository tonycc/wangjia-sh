"""RENDER-001 step 4: offline runner, CAS, JSONL, schedule seed, timeout/cancel."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from scripts.renderer_spike.adapter import FakeSceneRendererAdapter
from scripts.renderer_spike.contracts import SpikeError, SpikeErrorCode
from scripts.renderer_spike.metrics import (
    DEFAULT_SCHEDULE_SEED,
    build_schedule,
    capture_machine_snapshot,
)
from scripts.renderer_spike.runner import (
    ContentAddressedStore,
    ProcessRegistry,
    SpikeRunner,
    load_fixture_package,
    offline_network_guard,
)
from scripts.run_renderer_spike import build_parser, main

FIXTURES_ROOT = (
    Path(__file__).resolve().parents[3] / "eval" / "renderer-fixtures"
)


@pytest.fixture
def living_fixture_ready() -> str:
    path = FIXTURES_ROOT / "living-rect-openings" / "package.json"
    if not path.is_file():
        pytest.skip("renderer fixtures not built")
    return "living-rect-openings"


def test_schedule_seed_is_deterministic() -> None:
    a = build_schedule(
        candidates=["fake", "blender"],
        fixture_ids=["living-rect-openings", "living-l-shape"],
        warmups=1,
        repeats=2,
        concurrency_levels=[1, 2],
        concurrent_rounds=5,
        seed=DEFAULT_SCHEDULE_SEED,
    )
    b = build_schedule(
        candidates=["fake", "blender"],
        fixture_ids=["living-rect-openings", "living-l-shape"],
        warmups=1,
        repeats=2,
        concurrency_levels=[1, 2],
        concurrent_rounds=5,
        seed=DEFAULT_SCHEDULE_SEED,
    )
    assert [x.run_id for x in a] == [x.run_id for x in b]
    # c=1: cand×fixture×(warmup+repeats); c=2: cand×fixture×concurrent_rounds
    assert len(a) == (2 * 2 * (1 + 2)) + (2 * 2 * 5)
    assert all(x.concurrency == 1 for x in a if x.phase == "warmup")
    assert sum(1 for x in a if x.concurrency == 2) == 2 * 2 * 5
    # different seed changes order
    c = build_schedule(
        candidates=["fake", "blender"],
        fixture_ids=["living-rect-openings", "living-l-shape"],
        warmups=1,
        repeats=2,
        concurrency_levels=[1],
        seed=DEFAULT_SCHEDULE_SEED + 1,
    )
    d = build_schedule(
        candidates=["fake", "blender"],
        fixture_ids=["living-rect-openings", "living-l-shape"],
        warmups=1,
        repeats=2,
        concurrency_levels=[1],
        seed=DEFAULT_SCHEDULE_SEED,
    )
    assert [x.run_id for x in c] != [x.run_id for x in d]


def test_content_addressed_store_dedups(tmp_path: Path) -> None:
    cas = ContentAddressedStore(tmp_path)
    d1 = cas.put(b"hello-spike")
    d2 = cas.put(b"hello-spike")
    assert d1 == d2
    assert cas.path_for(d1).read_bytes() == b"hello-spike"


def test_offline_network_guard_blocks_connect() -> None:
    with offline_network_guard(True):
        with pytest.raises(SpikeError) as exc:
            socket.getaddrinfo("example.com", 80)
        assert exc.value.code == SpikeErrorCode.SPIKE_NETWORK_FORBIDDEN
        # loopback remains allowed for Chromium CDP / local job server
        infos = socket.getaddrinfo("127.0.0.1", 9)
        assert infos
        sock = socket.socket()
        try:
            with pytest.raises(SpikeError) as exc2:
                sock.connect(("1.1.1.1", 9))
            assert exc2.value.code == SpikeErrorCode.SPIKE_NETWORK_FORBIDDEN
        finally:
            sock.close()


def test_process_registry_tracks_and_clears() -> None:
    reg = ProcessRegistry()
    reg.register("r1", pid=1_000_001)
    assert reg.active_run_ids() == ["r1"]
    reg.unregister("r1")
    assert reg.active_run_ids() == []


def test_runner_smoke_fake_writes_jsonl_and_cas(
    tmp_path: Path, living_fixture_ready: str
) -> None:
    out = tmp_path / "smoke"
    runner = SpikeRunner(
        fixtures_root=FIXTURES_ROOT,
        out_root=out,
        offline=True,
        evaluate=False,
        timeout_s=5.0,
    )
    summary = runner.run_smoke(
        candidates=["fake"],
        fixture_ids=[living_fixture_ready],
    )
    assert summary["ok"] is True
    assert (out / "metrics.jsonl").is_file()
    assert (out / "machine.json").is_file()
    assert (out / "summary.json").is_file()
    events = [
        json.loads(line)
        for line in (out / "metrics.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert events[0]["event"] == "run_start"
    assert any(e.get("event") == "run_result" and e.get("ok") for e in events)
    assert (out / "cas" / "by-hash").is_dir()
    cas_files = list((out / "cas" / "by-hash").iterdir())
    assert cas_files  # fake writes six small blobs


def test_runner_timeout_records_structured_error(
    tmp_path: Path, living_fixture_ready: str
) -> None:
    runner = SpikeRunner(
        fixtures_root=FIXTURES_ROOT,
        out_root=tmp_path / "timeout",
        offline=True,
        evaluate=False,
        timeout_s=5.0,
        adapter_factories={"fake": lambda: FakeSceneRendererAdapter(force_timeout=True)},
    )
    result = runner.execute_one(
        candidate_id="fake",
        fixture_id=living_fixture_ready,
        run_id="timeout-1",
        phase="smoke",
    )
    assert result.ok is False
    assert result.error_code == SpikeErrorCode.SPIKE_TIMEOUT.value


def test_runner_cancel_before_render(
    tmp_path: Path, living_fixture_ready: str
) -> None:
    runner = SpikeRunner(
        fixtures_root=FIXTURES_ROOT,
        out_root=tmp_path / "cancel",
        offline=True,
        evaluate=False,
    )
    result = runner.execute_one(
        candidate_id="fake",
        fixture_id=living_fixture_ready,
        run_id="cancel-1",
        phase="smoke",
        cancel_before_render=True,
    )
    assert result.error_code == SpikeErrorCode.SPIKE_CANCELLED.value


def test_runner_benchmark_schedule_and_summary(
    tmp_path: Path, living_fixture_ready: str
) -> None:
    out = tmp_path / "bench"
    runner = SpikeRunner(
        fixtures_root=FIXTURES_ROOT,
        out_root=out,
        offline=True,
        evaluate=False,
        schedule_seed=DEFAULT_SCHEDULE_SEED,
    )
    summary = runner.run_benchmark(
        candidates=["fake"],
        fixture_ids=[living_fixture_ready],
        warmups=1,
        repeats=2,
        concurrency_levels=[1],
    )
    assert summary["ok"] is True
    assert summary["n_scheduled"] == 3
    assert summary["n_formal"] == 2
    schedule = json.loads((out / "schedule.json").read_text(encoding="utf-8"))
    assert len(schedule) == 3
    assert "timings_ms" in summary
    assert "peak_rss_bytes" in summary
    assert "repeatability" in summary
    assert summary["repeatability_ok"] is True


def test_load_fixture_package_hash(living_fixture_ready: str) -> None:
    pkg = load_fixture_package(FIXTURES_ROOT, living_fixture_ready)
    assert pkg.fixture_id == living_fixture_ready
    assert pkg.package_content_hash


def test_machine_snapshot_redacts_hostname() -> None:
    snap = capture_machine_snapshot()
    assert len(snap.hostname_hash) == 16
    assert "localhost" not in snap.hostname_hash


def test_cli_smoke_fake_offline(tmp_path: Path, living_fixture_ready: str) -> None:
    out = tmp_path / "cli-smoke"
    code = main(
        [
            "smoke",
            "--fixtures",
            str(FIXTURES_ROOT),
            "--candidates",
            "fake",
            "--offline",
            "--no-evaluate",
            "--fixture",
            living_fixture_ready,
            "--out",
            str(out),
        ]
    )
    assert code == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["ok"] is True


def test_cli_analyze_writes_report(tmp_path: Path, living_fixture_ready: str) -> None:
    run_dir = tmp_path / "analyze-run"
    runner = SpikeRunner(
        fixtures_root=FIXTURES_ROOT,
        out_root=run_dir,
        offline=True,
        evaluate=False,
        schedule_seed=DEFAULT_SCHEDULE_SEED,
    )
    runner.run_benchmark(
        candidates=["fake"],
        fixture_ids=[living_fixture_ready],
        warmups=0,
        repeats=1,
        concurrency_levels=[1],
    )
    scores = run_dir / "scores.csv"
    scores.write_text("candidate_id,overall\nfake,4\n", encoding="utf-8")
    out = tmp_path / "analysis.md"
    code = main(["analyze", "--run", str(run_dir), "--scores", str(scores), "--out", str(out)])
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert "RENDER-001 分析报告" in text
    assert "fake" in text


def test_cli_parser_still_exposes_contract_flags() -> None:
    parser = build_parser()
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
    assert smoke.offline is True
    assert smoke.no_evaluate is False
