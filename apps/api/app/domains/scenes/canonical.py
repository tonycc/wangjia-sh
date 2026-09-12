"""SceneSpec V1/V2 canonical JSON 与 content_hash（SCENE-001 / AI-RENDER-620 R2）。

规则版本冻结为 scene-canonical-v1：
- 排除 content_hash 自身及任何时间戳类字段；
- 映射键字典序；
- 集合语义数组按稳定 ID 排序；
- 多边形/曲线点序保留几何语义；
- 浮点量化：FLOAT_DECIMALS 位，half-away-from-zero（不用 Python round/银行家舍入）；
- ±0.0 归一为 +0.0；非有限数拒绝；
- hash = SHA-256(canonical UTF-8 bytes) 十六进制小写。
"""

from __future__ import annotations

import hashlib
import json
import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.domains.scenes.schemas import HASH_ALGORITHM, SceneSpecV1
from app.domains.scenes.schemas_v2 import SceneSpecV2

SceneSpec = SceneSpecV1 | SceneSpecV2

FLOAT_DECIMALS = 3
# 契约级舍入模式：远离零的一半进位。跨语言须实现同一规则，禁止依赖宿主 round()。
FLOAT_ROUNDING_MODE = "half_away_from_zero"
# 先格式化为 decimals+8 位定点字符串，再 half-away-from-zero，
# 避免 binary float 把 1.2345 变成 1.2344999… 后被截成 1.234。
_FLOAT_FORMAT_GUARD_DIGITS = 8

# 进入 hash 前从 metadata 剔除的字段
_HASH_EXCLUDED_METADATA_KEYS = frozenset({"content_hash"})

# STYLE-001 新增可选字段：值为 None 时从 canonical 省略，避免改变历史 hash。
# 不得省略既有可空字段（如 style_prompt_config），其 null 已写入 golden。
_OMIT_WHEN_NONE_DESIGN_KEYS = frozenset({"style_kit"})
_OMIT_WHEN_NONE_METADATA_KEYS = frozenset({"style_kit_revision", "style_kit_content_hash"})

# 集合语义数组：按稳定 ID 排序
_ID_SORTED_PATHS = frozenset(
    {
        ("structure", "rooms"),
        ("structure", "walls"),
        ("structure", "openings"),
        ("structure", "structural_elements"),
        ("design", "furniture_instances"),
    }
)

_ID_KEY_BY_PATH = {
    ("structure", "rooms"): "id",
    ("structure", "walls"): "id",
    ("structure", "openings"): "id",
    ("structure", "structural_elements"): "id",
    ("design", "furniture_instances"): "slot_id",
}


class CanonicalError(ValueError):
    """canonical 序列化失败（如非有限浮点）。"""


def round_half_away_from_zero(value: float, decimals: int = FLOAT_DECIMALS) -> float:
    """跨语言可复现的定点舍入：恰好一半时远离 0。

    例：1.2345→1.235，1.2344→1.234，-1.2345→-1.235。
    不用 Python round()（银行家舍入）或 JS Math.round（负半边朝 +∞）。

    算法（任意语言须一致）：
    1. 将 float64 格式化为 decimals+8 位定点十进制字符串；
    2. 对该十进制值做 half-away-from-zero 量化到 decimals 位；
    3. ±0 归一为 +0.0。
    """
    if decimals < 0:
        raise CanonicalError(f"decimals must be >= 0, got {decimals}")
    if not math.isfinite(value):
        raise CanonicalError(f"non_finite_float: {value!r}")
    guard = decimals + _FLOAT_FORMAT_GUARD_DIGITS
    as_decimal = Decimal(f"{value:.{guard}f}")
    quantum = Decimal("1").scaleb(-decimals)
    quantized = float(as_decimal.quantize(quantum, rounding=ROUND_HALF_UP))
    if quantized == 0.0:
        return 0.0
    return quantized


def quantize_floats(value: Any, *, path: str = "") -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CanonicalError(f"non_finite_float at {path or 'root'}: {value!r}")
        return round_half_away_from_zero(value, FLOAT_DECIMALS)
    if isinstance(value, dict):
        return {
            key: quantize_floats(child, path=f"{path}.{key}" if path else str(key))
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [
            quantize_floats(child, path=f"{path}[{index}]") for index, child in enumerate(value)
        ]
    return value


def _sort_keys(obj: Any, path: tuple[str, ...] = ()) -> Any:
    if isinstance(obj, dict):
        items = []
        for key in sorted(obj.keys()):
            child_path = (*path, key)
            items.append((key, _sort_keys(obj[key], child_path)))
        return dict(items)
    if isinstance(obj, list):
        items = [_sort_keys(item, path) for item in obj]
        if path in _ID_SORTED_PATHS:
            id_key = _ID_KEY_BY_PATH[path]
            return sorted(items, key=lambda item: str(item.get(id_key, "")))
        return items
    return obj


def _omit_new_optional_nones(data: dict[str, Any]) -> dict[str, Any]:
    design = dict(data.get("design") or {})
    for key in _OMIT_WHEN_NONE_DESIGN_KEYS:
        if design.get(key) is None:
            design.pop(key, None)
    data["design"] = design

    # 新类别/空间上下文字段在历史 SceneSpec 中不存在。读取旧快照时保持其原有
    # canonical/hash；新布局只要字段有值就会自然进入身份。
    furniture_instances = []
    for item in design.get("furniture_instances") or []:
        normalized_item = dict(item)
        for key in (
            "required_category",
            "room_type_code",
            "zone_id",
            "zone_type_code",
            "spatial_context_hash",
            "mounting_mode",
            "base_elevation_mm",
            "support_slot_id",
            "placement_profile",
            "placement_rule_version",
            "group_id",
            "parent_slot_id",
            "seat_index",
            "dining_rule_version",
            "sofa_geometry",
        ):
            if normalized_item.get(key) is None:
                normalized_item.pop(key, None)
        furniture_instances.append(normalized_item)
    if "furniture_instances" in design:
        design["furniture_instances"] = furniture_instances
    data["design"] = design

    # 新增逐房顶面与逐墙标高在旧冻结记录中不存在；None 不改变历史 hash。
    structure = dict(data.get("structure") or {})
    for collection, keys in (("rooms", ("ceiling",)), ("walls", ("bottom_mm", "top_mm"))):
        if collection in structure:
            structure[collection] = [
                {key: value for key, value in item.items() if key not in keys or value is not None}
                for item in structure[collection]
            ]
    data["structure"] = structure

    metadata = dict(data.get("metadata") or {})
    for key in _OMIT_WHEN_NONE_METADATA_KEYS:
        if metadata.get(key) is None:
            metadata.pop(key, None)
    data["metadata"] = metadata
    return data


def hash_payload(spec: SceneSpec) -> dict[str, Any]:
    """生成参与 content_hash 的 payload（不含 content_hash 自身）。

    使用 mode="python" 保留 float，避免 mode="json" 把 NaN/Inf 变成 null。
    """
    data = spec.model_dump(mode="python")
    data = _omit_new_optional_nones(data)
    metadata = dict(data.get("metadata") or {})
    for key in _HASH_EXCLUDED_METADATA_KEYS:
        metadata.pop(key, None)
    data["metadata"] = metadata
    return _sort_keys(quantize_floats(data))


def canonical_json(spec: SceneSpec) -> str:
    """稳定 JSON 字符串：键排序、浮点量化、集合数组按 ID 排序。"""
    payload = hash_payload(spec)
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=False)


def content_hash(spec: SceneSpec) -> str:
    digest = hashlib.sha256(canonical_json(spec).encode("utf-8")).hexdigest()
    assert HASH_ALGORITHM == "sha256"
    return digest


def with_content_hash(spec: SceneSpec) -> SceneSpec:
    """返回填入 content_hash 的新 SceneSpec（原对象不变）。"""
    digest = content_hash(spec)
    return spec.model_copy(
        update={"metadata": spec.metadata.model_copy(update={"content_hash": digest})}
    )
