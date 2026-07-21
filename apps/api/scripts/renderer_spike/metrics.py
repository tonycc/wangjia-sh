"""Machine snapshot, deterministic schedules, and JSONL metrics for RENDER-001."""

from __future__ import annotations

import json
import os
import platform
import random
import sys
import time
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_SCHEDULE_SEED = 20260719


@dataclass(frozen=True)
class MachineSnapshot:
    captured_at_unix_ms: int
    platform: str
    platform_release: str
    machine: str
    processor: str
    python_version: str
    cpu_count: int | None
    hostname_hash: str
    env_flags: dict[str, str] = field(default_factory=dict)
    extras: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ScheduledRun:
    sequence: int
    candidate_id: str
    fixture_id: str
    phase: str  # warmup | formal
    repeat_index: int
    concurrency: int
    run_id: str


def _sha16(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def capture_machine_snapshot(*, extras: dict[str, Any] | None = None) -> MachineSnapshot:
    hostname = platform.node() or "unknown"
    env_flags = {
        key: os.environ[key]
        for key in sorted(os.environ)
        if key.startswith("RENDER_SPIKE_")
    }
    return MachineSnapshot(
        captured_at_unix_ms=int(time.time() * 1000),
        platform=platform.system(),
        platform_release=platform.release(),
        machine=platform.machine(),
        processor=platform.processor() or "",
        python_version=sys.version.split()[0],
        cpu_count=os.cpu_count(),
        hostname_hash=_sha16(hostname),
        env_flags=env_flags,
        extras=extras or {},
    )


def build_schedule(
    *,
    candidates: list[str],
    fixture_ids: list[str],
    warmups: int,
    repeats: int,
    concurrency_levels: list[int],
    seed: int = DEFAULT_SCHEDULE_SEED,
    concurrent_rounds: int = 5,
) -> list[ScheduledRun]:
    """Build a deterministic interleaved schedule (candidate×fixture×phase×repeat).

    Concurrency 1 uses ``warmups`` + ``repeats`` formal runs per candidate×fixture.
    Levels >1 add ``concurrent_rounds`` formal runs per candidate×fixture (extra
    capacity evidence; not another full 20× repeat block).
    """
    if not candidates or not fixture_ids:
        raise ValueError("candidates and fixture_ids must be non-empty")
    if warmups < 0 or repeats < 1:
        raise ValueError("warmups >= 0 and repeats >= 1 required")
    if concurrent_rounds < 1:
        raise ValueError("concurrent_rounds >= 1 required")
    levels = concurrency_levels or [1]
    if any(c < 1 for c in levels):
        raise ValueError("concurrency levels must be >= 1")

    rng = random.Random(seed)
    slots: list[tuple[str, str, str, int, int]] = []
    for concurrency in levels:
        for fixture_id in fixture_ids:
            for candidate_id in candidates:
                if concurrency == 1:
                    for wi in range(warmups):
                        slots.append((candidate_id, fixture_id, "warmup", wi, concurrency))
                    for ri in range(repeats):
                        slots.append((candidate_id, fixture_id, "formal", ri, concurrency))
                else:
                    for ri in range(concurrent_rounds):
                        slots.append((candidate_id, fixture_id, "formal", ri, concurrency))

    # Stable shuffle: shuffle within each concurrency block to interleave candidates
    # while remaining fully reproducible from seed.
    out: list[ScheduledRun] = []
    offset = 0
    for concurrency in levels:
        block = [s for s in slots if s[4] == concurrency]
        order = list(range(len(block)))
        rng.shuffle(order)
        for local_i, idx in enumerate(order):
            candidate_id, fixture_id, phase, repeat_index, conc = block[idx]
            seq = offset + local_i
            run_id = (
                f"s{seed:08x}-{seq:05d}-{candidate_id}-{fixture_id}-"
                f"{phase}-{repeat_index}-c{conc}"
            )
            out.append(
                ScheduledRun(
                    sequence=seq,
                    candidate_id=candidate_id,
                    fixture_id=fixture_id,
                    phase=phase,
                    repeat_index=repeat_index,
                    concurrency=conc,
                    run_id=run_id,
                )
            )
        offset += len(block)
    return out


def partition_schedule_waves(schedule: list[ScheduledRun]) -> list[list[ScheduledRun]]:
    """Group consecutive same-concurrency slots into waves of size ``concurrency``."""
    waves: list[list[ScheduledRun]] = []
    i = 0
    while i < len(schedule):
        item = schedule[i]
        conc = max(1, item.concurrency)
        if conc <= 1:
            waves.append([item])
            i += 1
            continue
        wave = [item]
        i += 1
        while i < len(schedule) and len(wave) < conc and schedule[i].concurrency == conc:
            wave.append(schedule[i])
            i += 1
        waves.append(wave)
    return waves


class JsonlWriter:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fp = self.path.open("a", encoding="utf-8")

    def write(self, event: dict[str, Any]) -> None:
        payload = dict(event)
        payload.setdefault("ts_unix_ms", int(time.time() * 1000))
        self._fp.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
        self._fp.flush()

    def close(self) -> None:
        self._fp.close()

    def __enter__(self) -> JsonlWriter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def write_json(path: Path, payload: dict[str, Any] | list[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def machine_snapshot_dict(snapshot: MachineSnapshot) -> dict[str, Any]:
    return asdict(snapshot)


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as fp:
        for line in fp:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def summarize_timings_ms(values: Iterable[float]) -> dict[str, float]:
    data = sorted(float(v) for v in values)
    if not data:
        return {"count": 0.0, "p50": 0.0, "p95": 0.0, "min": 0.0, "max": 0.0}

    def _pct(p: float) -> float:
        if len(data) == 1:
            return data[0]
        idx = min(len(data) - 1, max(0, int(round((p / 100.0) * (len(data) - 1)))))
        return data[idx]

    return {
        "count": float(len(data)),
        "p50": _pct(50),
        "p95": _pct(95),
        "min": data[0],
        "max": data[-1],
    }
