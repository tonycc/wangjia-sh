"""Canonical JSON and content hashes for RENDER-001 spike packages / bundles."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from scripts.renderer_spike.contracts import SpikeFrameBundleV1, SpikeScenePackageV1


class SpikeCanonicalError(ValueError):
    pass


def _sort_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _sort_keys(value[key]) for key in sorted(value.keys())}
    if isinstance(value, list):
        return [_sort_keys(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise SpikeCanonicalError(f"non_finite_float: {value!r}")
        if value == 0.0:
            return 0.0
        return value
    return value


def canonical_json_bytes(payload: dict[str, Any] | list[Any]) -> bytes:
    ordered = _sort_keys(payload)
    text = json.dumps(ordered, ensure_ascii=False, separators=(",", ":"), sort_keys=False)
    return text.encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _package_payload(package: SpikeScenePackageV1) -> dict[str, Any]:
    data = package.model_dump(mode="python", exclude={"package_content_hash"})
    data["assets"] = sorted(data["assets"], key=lambda row: row["path"])
    data["instances"] = sorted(data["instances"], key=lambda row: row["instance_id"])
    expected = data["expected"]
    expected["visible_semantic_ids"] = sorted(expected["visible_semantic_ids"])
    expected["visible_instance_ids"] = sorted(expected["visible_instance_ids"])
    expected["opening_projections"] = sorted(
        expected["opening_projections"], key=lambda row: row["opening_id"]
    )
    expected["structure_sample_points"] = sorted(
        expected["structure_sample_points"], key=lambda row: row["sample_id"]
    )
    expected["required_furniture_instance_ids"] = sorted(
        expected["required_furniture_instance_ids"]
    )
    expected["visible_instance_min_pixels"] = {
        key: expected["visible_instance_min_pixels"][key]
        for key in sorted(expected["visible_instance_min_pixels"])
    }
    expected["furniture_relations"] = sorted(
        expected["furniture_relations"], key=lambda row: row["relation_id"]
    )
    data["expected"] = expected
    return data


def package_canonical_json(package: SpikeScenePackageV1) -> str:
    return canonical_json_bytes(_package_payload(package)).decode("utf-8")


def package_content_hash(package: SpikeScenePackageV1) -> str:
    return sha256_hex(package_canonical_json(package).encode("utf-8"))


def frame_bundle_content_hash(bundle: SpikeFrameBundleV1) -> str:
    file_hashes = {
        name: sha256_hex(bundle.files[name]) for name in sorted(bundle.files.keys())
    }
    payload = {
        "files": file_hashes,
        "manifest": bundle.manifest.model_dump(mode="python"),
    }
    return sha256_hex(canonical_json_bytes(payload))
