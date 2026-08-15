"""受控的设计资产语义类别目录。"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

SEMANTIC_CATEGORY_CATALOG_VERSION = "design-asset-semantic-categories-v1"


@dataclass(frozen=True, slots=True)
class SemanticCategory:
    code: str
    label: str


SEMANTIC_CATEGORIES: tuple[SemanticCategory, ...] = (
    SemanticCategory("sofa", "沙发"),
    SemanticCategory("chair", "椅子"),
    SemanticCategory("coffee_table", "茶几"),
    SemanticCategory("table", "桌类（通用）"),
    SemanticCategory("tv_stand", "电视柜"),
    SemanticCategory("bed", "床"),
    SemanticCategory("nightstand", "床头柜"),
    SemanticCategory("wardrobe", "衣柜"),
    SemanticCategory("dining", "餐桌椅"),
    SemanticCategory("sideboard", "餐边柜"),
    SemanticCategory("vanity", "浴室柜"),
    SemanticCategory("lighting", "灯具"),
    SemanticCategory("toilet", "马桶"),
)

SEMANTIC_CATEGORY_CODES = frozenset(item.code for item in SEMANTIC_CATEGORIES)

# 只用于兼容已有数据和历史调用；管理端不展示这些别名。
SEMANTIC_CATEGORY_ALIASES: dict[str, str] = {
    "bathroom": "toilet",
    "closet": "wardrobe",
    "lamp": "lighting",
}


def normalize_semantic_category(value: str) -> str:
    normalized = value.strip().lower()
    normalized = SEMANTIC_CATEGORY_ALIASES.get(normalized, normalized)
    if normalized not in SEMANTIC_CATEGORY_CODES:
        raise ValueError(f"unsupported semantic category: {value!r}")
    return normalized


def semantic_category_catalog_document() -> dict[str, Any]:
    return {
        "schema_version": SEMANTIC_CATEGORY_CATALOG_VERSION,
        "categories": [asdict(item) for item in SEMANTIC_CATEGORIES],
    }
