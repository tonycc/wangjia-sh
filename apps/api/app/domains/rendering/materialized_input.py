"""渲染输入唯一事实源：物化清单 → Bundle / Prompt / 实发图 / provenance / Q0。

冻结产物校验装载之后，所有下游只消费这份类型化清单，禁止再按字段白名单
复制或凭缺失字段猜测 schema。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.domains.rendering.control_bundle import (
    DELIVERY_MODEL_INPUT,
    ControlMapAsset,
)

CONTROL_MAPS_SENT_SCHEMA_V1 = "control-maps-sent-v1"
CONTROL_MAPS_SENT_SCHEMA_V3 = "control-maps-sent-v3"
CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY = "control_maps_sent_schema_version"

V3_REQUIRED_FIELDS = (
    "order",
    "map_id",
    "role",
    "delivery",
    "content_hash",
    "object_path",
)

_LIST_SOURCE_KEYS = frozenset(
    {
        "slot_ids",
        "source_content_hashes",
        "real_geometry_slot_ids",
        "footprint_slot_ids",
    }
)


def source_from_parameters(parameters: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """把 ControlMapAsset.parameters 全量写入 source，列表字段拆成数组。"""
    source: dict[str, Any] = {}
    for key, value in parameters:
        if key in _LIST_SOURCE_KEYS:
            source[key] = [part for part in value.split(",") if part]
        else:
            source[key] = value
    return source


@dataclass(frozen=True)
class MaterializedControlMap:
    order: int
    map_id: str
    role: str
    delivery: str
    content_hash: str
    object_path: str | None = None
    source: dict[str, Any] | None = None

    def to_provenance_entry(self) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "order": self.order,
            "map_id": self.map_id,
            "role": self.role,
            "delivery": self.delivery,
            "content_hash": self.content_hash,
        }
        if self.object_path:
            entry["object_path"] = self.object_path
        if self.source:
            entry["source"] = dict(self.source)
        return entry

    def require_v3_object_path(self) -> None:
        if not isinstance(self.object_path, str) or not self.object_path:
            raise ValueError(
                f"v3 model_input 缺少 object_path: map_id={self.map_id!r}"
            )

    def identity_tuple(self) -> tuple[int, str, str, str, str]:
        return (self.order, self.map_id, self.role, self.delivery, self.content_hash)


@dataclass(frozen=True)
class MaterializedRenderInput:
    schema_version: str
    maps: tuple[MaterializedControlMap, ...]
    geometry_mode: str
    real_geometry_slot_ids: tuple[str, ...] = ()
    footprint_slot_ids: tuple[str, ...] = ()

    @property
    def model_input_maps(self) -> tuple[MaterializedControlMap, ...]:
        return tuple(item for item in self.maps if item.delivery == DELIVERY_MODEL_INPUT)

    def to_provenance(self) -> dict[str, Any]:
        if self.schema_version == CONTROL_MAPS_SENT_SCHEMA_V3:
            for item in self.model_input_maps:
                item.require_v3_object_path()
        return {
            CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY: self.schema_version,
            "control_maps_sent": [
                item.to_provenance_entry() for item in self.model_input_maps
            ],
        }

    @classmethod
    def from_sent_assets(
        cls,
        assets: Sequence[ControlMapAsset],
        *,
        object_path_by_map_id: dict[str, str] | None = None,
        real_geometry_slot_ids: tuple[str, ...] = (),
        footprint_slot_ids: tuple[str, ...] = (),
        schema_version: str = CONTROL_MAPS_SENT_SCHEMA_V3,
    ) -> MaterializedRenderInput:
        paths = object_path_by_map_id or {}
        maps = tuple(
            MaterializedControlMap(
                order=order,
                map_id=asset.map_id,
                role=asset.role,
                delivery=asset.delivery,
                content_hash=asset.content_hash,
                object_path=paths.get(asset.map_id),
                source=source_from_parameters(asset.parameters) or None,
            )
            for order, asset in enumerate(assets)
        )
        real = tuple(real_geometry_slot_ids)
        footprint = tuple(footprint_slot_ids)
        if real and footprint:
            geometry_mode = "mixed"
        elif real:
            geometry_mode = "real"
        else:
            geometry_mode = "footprint"
        return cls(
            schema_version=schema_version,
            maps=maps,
            geometry_mode=geometry_mode,
            real_geometry_slot_ids=real,
            footprint_slot_ids=footprint,
        )
