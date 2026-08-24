"""Preview manifest / 绑定集合 canonical JSON 与 hash。"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from app.domains.scene_compiler.schemas import (
    DesignAssetBinding,
    PreviewManifestV1,
    binding_fingerprint_payload,
)


class CompilerCanonicalError(ValueError):
    pass


def _sort_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _sort_keys(value[key]) for key in sorted(value.keys())}
    if isinstance(value, list):
        return [_sort_keys(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CompilerCanonicalError(f"non_finite_float: {value!r}")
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


def manifest_canonical_json(manifest: PreviewManifestV1) -> str:
    data = manifest.model_dump(mode="python")
    return canonical_json_bytes(data).decode("utf-8")


def manifest_content_hash(manifest: PreviewManifestV1) -> str:
    return sha256_hex(manifest_canonical_json(manifest).encode("utf-8"))


def asset_bindings_hash(bindings: list[DesignAssetBinding]) -> str:
    rows = [
        binding_fingerprint_payload(b)
        for b in sorted(bindings, key=lambda x: x.slot_id)
    ]
    return sha256_hex(canonical_json_bytes(rows))


def compile_bindings_hash(
    furniture_bindings: list[DesignAssetBinding],
) -> str:
    """家具绑定生成输入哈希，避免资产目录变化却复用旧预览。"""
    payload = {
        "furniture_bindings": [
            binding_fingerprint_payload(b)
            for b in sorted(furniture_bindings, key=lambda x: x.slot_id)
        ],
    }
    return sha256_hex(canonical_json_bytes(payload))


def compile_input_hash(
    *,
    scene_spec_content_hash: str,
    compiler_version: str,
    geometry_rules_version: str,
    asset_match_rules_version: str,
    glb_writer_version: str,
    bindings_hash: str,
    resolver_context_hash: str,
) -> str:
    payload = {
        "asset_bindings_hash": bindings_hash,
        "asset_match_rules_version": asset_match_rules_version,
        "compiler_version": compiler_version,
        "geometry_rules_version": geometry_rules_version,
        "glb_writer_version": glb_writer_version,
        "resolver_context_hash": resolver_context_hash,
        "scene_spec_content_hash": scene_spec_content_hash,
    }
    return sha256_hex(canonical_json_bytes(payload))
