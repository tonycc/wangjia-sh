"""Preview manifest / 绑定集合 canonical JSON 与 hash。"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from app.domains.scene_compiler.schemas import (
    DesignAssetBinding,
    PbrMaterialBinding,
    PreviewManifestV1,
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
    rows = [b.model_dump(mode="python") for b in sorted(bindings, key=lambda x: x.slot_id)]
    return sha256_hex(canonical_json_bytes(rows))


def compile_bindings_hash(
    furniture_bindings: list[DesignAssetBinding],
    material_bindings: list[PbrMaterialBinding],
) -> str:
    """家具 + PBR 绑定共同生成输入绑定哈希，避免材质目录变化却复用旧 input hash。"""
    payload = {
        "furniture_bindings": [
            b.model_dump(mode="python")
            for b in sorted(furniture_bindings, key=lambda x: x.slot_id)
        ],
        "material_bindings": [
            b.model_dump(mode="python")
            for b in sorted(material_bindings, key=lambda x: x.slot)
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
) -> str:
    payload = {
        "asset_bindings_hash": bindings_hash,
        "asset_match_rules_version": asset_match_rules_version,
        "compiler_version": compiler_version,
        "geometry_rules_version": geometry_rules_version,
        "glb_writer_version": glb_writer_version,
        "scene_spec_content_hash": scene_spec_content_hash,
    }
    return sha256_hex(canonical_json_bytes(payload))
