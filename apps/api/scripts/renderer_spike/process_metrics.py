"""Subprocess environment and resource sampling helpers for renderer spike."""

from __future__ import annotations

import os
import subprocess
import threading
from dataclasses import dataclass


def spike_subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env["RENDER_SPIKE_OFFLINE"] = "1"
    env.setdefault("NO_PROXY", "127.0.0.1,localhost,::1")
    env.setdefault("no_proxy", "127.0.0.1,localhost,::1")
    return env


def _main_rss_bytes(pid: int) -> int | None:
    try:
        proc = subprocess.run(
            ["ps", "-o", "rss=", "-p", str(pid)],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    total_kib = 0
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            total_kib += int(line)
        except ValueError:
            continue
    return total_kib * 1024 if total_kib > 0 else None


def _process_group_rss_bytes(pid: int, pgid: int | None) -> int | None:
    if pgid is None or pgid <= 0:
        return _main_rss_bytes(pid)
    try:
        pgrep = subprocess.run(
            ["pgrep", "-g", str(pgid)],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return _main_rss_bytes(pid)
    pids = [line.strip() for line in pgrep.stdout.splitlines() if line.strip()]
    if not pids:
        return _main_rss_bytes(pid)
    total = 0
    found = False
    for raw in pids:
        try:
            child_pid = int(raw)
        except ValueError:
            continue
        rss = _main_rss_bytes(child_pid)
        if rss is not None:
            total += rss
            found = True
    return total if found else _main_rss_bytes(pid)


@dataclass(frozen=True)
class PeakRssResult:
    peak_rss_bytes: int | None
    sample_count: int
    unavailable_reason: str | None = None


class PeakRssSampler:
    def __init__(self, *, pid: int, pgid: int | None, interval_s: float = 0.05) -> None:
        self.pid = pid
        self.pgid = pgid
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._peak: int | None = None
        self._samples = 0
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> PeakRssSampler:
        self._sample_once()
        self._thread.start()
        return self

    def stop(self) -> PeakRssResult:
        self._sample_once()
        self._stop.set()
        self._thread.join(timeout=1.0)
        reason = None if self._peak is not None else "ps/pgrep rss sampling unavailable"
        return PeakRssResult(
            peak_rss_bytes=self._peak,
            sample_count=self._samples,
            unavailable_reason=reason,
        )

    def _sample_once(self) -> None:
        rss = _process_group_rss_bytes(self.pid, self.pgid)
        if rss is None:
            return
        self._samples += 1
        self._peak = rss if self._peak is None else max(self._peak, rss)

    def _run(self) -> None:
        while not self._stop.wait(self.interval_s):
            self._sample_once()


def start_peak_rss_sampler(pid: int, pgid: int | None = None) -> PeakRssSampler:
    return PeakRssSampler(pid=pid, pgid=pgid).start()
