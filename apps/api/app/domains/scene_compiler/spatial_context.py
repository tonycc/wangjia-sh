"""场景绑定共用的规范空间上下文。

空间上下文是房间/功能区的事实投影，不等同于资产的适用空间字段。这里仅消费
已存在的 room_id、room_type 和布局 zone，不解析可编辑名称，也不把类别推荐空间
自动写入资产；匹配器会用本模块的标准化结果校验资产已保存的适用空间。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from app.domains.design_assets.category_registry import (
    ROOM_TYPES,
    ZONE_TYPES,
)

SPATIAL_CONTEXT_SCHEMA_VERSION = "semantic-layout-spatial-context-v1"
SPATIAL_CONTEXT_RULE_VERSION = "semantic-layout-spatial-rules-v1"


def _normalize_text(value: str | None) -> str:
    return " ".join(str(value or "").strip().casefold().replace("_", " ").split())


_ROOM_TYPE_ALIASES: dict[str, str] = {}
for _definition in ROOM_TYPES:
    for _value in (_definition.code, _definition.label, *_definition.legacy_aliases):
        _ROOM_TYPE_ALIASES[_normalize_text(_value)] = _definition.code
_ROOM_TYPE_ALIASES.update(
    {
        "living-dining": "living_dining",
        "living dining room": "living_dining",
        "客餐厅": "living_dining",
        "餐厅": "dining",
        "餐 dining": "dining",
        "主卧室": "master_bedroom",
        "次卧室": "guest_bedroom",
        "儿童卧室": "children_room",
        "study room": "study",
        "dining room": "dining",
        "bath room": "bathroom",
    }
)

_ZONE_TYPE_ALIASES: dict[str, str] = {}
for _definition in ZONE_TYPES:
    _ZONE_TYPE_ALIASES[_normalize_text(_definition.code)] = _definition.code
    _ZONE_TYPE_ALIASES[_normalize_text(_definition.label)] = _definition.code
_ZONE_TYPE_ALIASES.update(
    {
        "living": "meeting",
        "会客": "meeting",
        "sleeping": "sleep",
        "kitchen": "cooking",
        "bath": "washing",
        "general": "",
    }
)


def normalize_room_type(value: str | None) -> str | None:
    """按精确、版本化词表归一化房间类型，不使用中文子串推断。"""

    normalized = _normalize_text(value)
    if not normalized:
        return None
    return _ROOM_TYPE_ALIASES.get(normalized)


def normalize_zone_type(value: str | None) -> str | None:
    normalized = _normalize_text(value)
    if not normalized:
        return None
    return _ZONE_TYPE_ALIASES.get(normalized) or None


@dataclass(frozen=True, slots=True)
class SpatialContext:
    """实际房间/功能区的稳定绑定身份。

    ``condition_status`` 默认为 unknown：未知必要条件不会被当作已满足；未知的
    普通空间偏好只影响排序，不会阻断同类别候选。
    """

    room_id: str | None
    room_type_code: str | None
    zone_id: str | None
    zone_type_code: str | None
    condition_status: str
    condition_source: str
    condition_version: str
    normalization_source: str = "semantic-layout-spatial-context-v1"

    def identity_document(self) -> dict[str, str | None]:
        return {
            "schema_version": SPATIAL_CONTEXT_SCHEMA_VERSION,
            "rule_version": SPATIAL_CONTEXT_RULE_VERSION,
            "room_id": self.room_id,
            "room_type_code": self.room_type_code,
            "zone_id": self.zone_id,
            "zone_type_code": self.zone_type_code,
            "condition_status": self.condition_status,
            "condition_source": self.condition_source,
            "condition_version": self.condition_version,
            "normalization_source": self.normalization_source,
        }

    @property
    def content_hash(self) -> str:
        payload = json.dumps(
            self.identity_document(),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def normalize_spatial_context(
    *,
    room_id: str | None,
    room_type: str | None,
    zone_id: str | None = None,
    zone_type: str | None = None,
    condition_status: str = "unknown",
    condition_source: str = "structure_snapshot",
    condition_version: str = "unknown",
) -> SpatialContext:
    """统一构造上下文；未知值保留为 None，而不是伪造默认空间。"""

    normalized_room_type = normalize_room_type(room_type)
    normalized_zone_type = normalize_zone_type(zone_type)
    resolved_zone_id = zone_id or (
        f"{room_id}:{normalized_zone_type}" if room_id and normalized_zone_type else None
    )
    return SpatialContext(
        room_id=room_id,
        room_type_code=normalized_room_type,
        zone_id=resolved_zone_id,
        zone_type_code=normalized_zone_type,
        condition_status=condition_status,
        condition_source=condition_source,
        condition_version=condition_version,
    )


def spatial_context_set_document(contexts: list[SpatialContext]) -> list[dict]:
    """为全屋 prepare/提交复核生成稳定、按房间隔离的上下文投影。"""

    return [
        context.identity_document()
        for context in sorted(
            contexts,
            key=lambda item: (
                item.room_id or "",
                item.zone_id or "",
                item.content_hash,
            ),
        )
    ]


__all__ = [
    "SPATIAL_CONTEXT_RULE_VERSION",
    "SPATIAL_CONTEXT_SCHEMA_VERSION",
    "SpatialContext",
    "normalize_room_type",
    "normalize_spatial_context",
    "normalize_zone_type",
    "spatial_context_set_document",
]
