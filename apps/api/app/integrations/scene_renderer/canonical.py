"""Canonical JSON helpers for renderer-boundary contracts."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any


def _sort_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _sort_keys(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_sort_keys(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"non_finite_float: {value!r}")
        return 0.0 if value == 0.0 else value
    return value


def canonical_json_bytes(payload: dict[str, Any] | list[Any]) -> bytes:
    return json.dumps(
        _sort_keys(payload),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=False,
    ).encode()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
