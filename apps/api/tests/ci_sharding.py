"""Deterministically partition the complete pytest collection across CI runners."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping, Sequence
from typing import Protocol

import pytest


class _CollectedItem(Protocol):
    nodeid: str


def shard_for_nodeid(nodeid: str, total: int) -> int:
    """Return a stable shard for a pytest node ID."""

    digest = hashlib.sha256(nodeid.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big") % total


def shard_settings(environ: Mapping[str, str]) -> tuple[int, int] | None:
    """Read and validate zero-based CI shard settings."""

    raw_index = environ.get("PYTEST_SHARD_INDEX")
    raw_total = environ.get("PYTEST_SHARD_TOTAL")
    if raw_index is None and raw_total is None:
        return None
    if raw_index is None or raw_total is None:
        raise pytest.UsageError(
            "PYTEST_SHARD_INDEX and PYTEST_SHARD_TOTAL must be configured together"
        )
    try:
        index = int(raw_index)
        total = int(raw_total)
    except ValueError as error:
        raise pytest.UsageError("pytest shard settings must be integers") from error
    if total < 1:
        raise pytest.UsageError("PYTEST_SHARD_TOTAL must be at least 1")
    if index < 0 or index >= total:
        raise pytest.UsageError("PYTEST_SHARD_INDEX must be in [0, PYTEST_SHARD_TOTAL)")
    return index, total


def select_shard(
    items: Sequence[_CollectedItem], index: int, total: int
) -> tuple[list[_CollectedItem], list[_CollectedItem]]:
    """Split collected items into selected and deselected lists."""

    selected: list[_CollectedItem] = []
    deselected: list[_CollectedItem] = []
    for item in items:
        target = selected if shard_for_nodeid(item.nodeid, total) == index else deselected
        target.append(item)
    return selected, deselected


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    settings = shard_settings(os.environ)
    if settings is None:
        return
    index, total = settings
    selected, deselected = select_shard(items, index, total)
    items[:] = selected
    config.hook.pytest_deselected(items=deselected)
