"""StyleKitConfigV1 契约、canonical/hash 与默认 manifest（STYLE-001）。"""

from __future__ import annotations

import hashlib
import json
import math
from copy import deepcopy
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

STYLE_KIT_SCHEMA_VERSION = 1
STYLE_KIT_HASH_ALGORITHM = "sha256"

FallbackMaterial = Literal["empty", "category_default"]
FallbackFurniture = Literal["empty", "skip"]
LightingType = Literal["ambient", "directional", "point", "spot"]
LightingPlacement = Literal["ceiling_center", "wall_wash", "corner_fill"]


class StyleKitError(ValueError):
    """StyleKit 校验或完整性失败。"""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class MaterialSlotSelector(BaseModel):
    model_config = ConfigDict(extra="forbid")

    semantic_category: str = Field(min_length=1)
    role: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)
    fallback: FallbackMaterial = "empty"

    @field_validator("tags")
    @classmethod
    def _tags_non_empty_items(cls, value: list[str]) -> list[str]:
        for item in value:
            if not item:
                raise ValueError("tags items must be non-empty")
        return list(value)


class MaterialSlots(BaseModel):
    model_config = ConfigDict(extra="forbid")

    floor: MaterialSlotSelector
    wall: MaterialSlotSelector
    ceiling: MaterialSlotSelector


class FurnitureItemRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    semantic_category: str = Field(min_length=1)
    role: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)
    required: bool = False
    fallback: FallbackFurniture = "empty"

    @field_validator("tags")
    @classmethod
    def _tags_non_empty_items(cls, value: list[str]) -> list[str]:
        for item in value:
            if not item:
                raise ValueError("tags items must be non-empty")
        return list(value)


class FurnitureSetsByRoom(BaseModel):
    model_config = ConfigDict(extra="forbid")

    living_room: list[FurnitureItemRule]
    bedroom: list[FurnitureItemRule]


class LightingRig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_type: LightingType
    color_temperature_k: float
    intensity: float
    placement: LightingPlacement

    @field_validator("color_temperature_k", "intensity", mode="before")
    @classmethod
    def _finite(cls, value: Any, info: ValidationInfo) -> float:
        # bool 是 int 子类，Pydantic 会把 True→1.0；必须在 before 阶段拒绝
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{info.field_name} must be a finite number, not bool")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"{info.field_name} must be finite")
        return number

    @model_validator(mode="after")
    def _ranges(self) -> LightingRig:
        if not 1000.0 <= self.color_temperature_k <= 10000.0:
            raise ValueError("color_temperature_k must be in [1000, 10000]")
        if not 0.0 <= self.intensity <= 2.0:
            raise ValueError("intensity must be in [0, 2]")
        return self


class DecorationRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)
    modifies_structure: Literal[False] = False

    @field_validator("tags")
    @classmethod
    def _tags_non_empty_items(cls, value: list[str]) -> list[str]:
        for item in value:
            if not item:
                raise ValueError("tags items must be non-empty")
        return list(value)


class AiEnhancement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    prompt_compat: dict[str, Any] | None = None

    @field_validator("prompt_compat")
    @classmethod
    def _finite_prompt(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        _assert_finite_json(value, path="prompt_compat")
        return value


class StyleKitConfigV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = STYLE_KIT_SCHEMA_VERSION
    material_slots: MaterialSlots
    furniture_sets_by_room: FurnitureSetsByRoom
    lighting_rig: LightingRig
    decoration_rules: list[DecorationRule] = Field(default_factory=list)
    ai_enhancement: AiEnhancement | None = None


def _assert_finite_json(value: Any, *, path: str) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            raise StyleKitError("non_finite_number", f"{path} is not finite")
        return
    if isinstance(value, dict):
        for key, child in value.items():
            _assert_finite_json(child, path=f"{path}.{key}")
        return
    if isinstance(value, list):
        for index, child in enumerate(value):
            _assert_finite_json(child, path=f"{path}[{index}]")
        return


def parse_style_kit_config(raw: Any) -> StyleKitConfigV1:
    try:
        return StyleKitConfigV1.model_validate(raw)
    except Exception as exc:  # noqa: BLE001 — 统一为 StyleKitError
        raise StyleKitError("invalid_style_kit_config", str(exc)) from exc


def canonical_style_kit_json(config: StyleKitConfigV1) -> str:
    data = config.model_dump(mode="python")
    _assert_finite_json(data, path="style_kit")
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def style_kit_content_hash(config: StyleKitConfigV1) -> str:
    digest = hashlib.sha256(canonical_style_kit_json(config).encode("utf-8")).hexdigest()
    assert STYLE_KIT_HASH_ALGORITHM == "sha256"
    return digest


def validate_style_kit_integrity(
    *,
    config: StyleKitConfigV1 | dict[str, Any] | None,
    content_hash: str | None,
    revision: int | None,
    schema_version: int | None = STYLE_KIT_SCHEMA_VERSION,
) -> StyleKitConfigV1:
    if config is None:
        raise StyleKitError("missing_style_kit_config", "style_kit_config is required")
    if revision is None or revision < 1:
        raise StyleKitError("invalid_style_kit_revision", "revision must be >= 1")
    if schema_version != STYLE_KIT_SCHEMA_VERSION:
        raise StyleKitError(
            "unsupported_style_kit_schema_version",
            f"expected {STYLE_KIT_SCHEMA_VERSION}, got {schema_version!r}",
        )
    if not isinstance(content_hash, str) or len(content_hash) != 64:
        raise StyleKitError("invalid_style_kit_content_hash", "hash must be 64 hex chars")
    try:
        int(content_hash, 16)
    except ValueError as exc:
        raise StyleKitError(
            "invalid_style_kit_content_hash", "hash must be lowercase hex"
        ) from exc
    if content_hash != content_hash.lower():
        raise StyleKitError(
            "invalid_style_kit_content_hash", "hash must be lowercase hex"
        )

    parsed = parse_style_kit_config(config)
    expected = style_kit_content_hash(parsed)
    if expected != content_hash:
        raise StyleKitError(
            "style_kit_hash_mismatch",
            f"stored={content_hash} recomputed={expected}",
        )
    return parsed


def with_prompt_compat(
    config: StyleKitConfigV1,
    prompt_config: dict[str, Any] | None,
    *,
    enabled: bool | None = None,
) -> StyleKitConfigV1:
    """同步 AI 兼容 prompt 快照。

    - `prompt_config is None` → prompt_compat=None
    - `prompt_config == {}` → 保留空字典，不得折叠为 None
    - `enabled` 默认保留现有 ai_enhancement.enabled；无增强块时默认为 False
    """
    if prompt_config is None:
        compat: dict[str, Any] | None = None
    else:
        compat = deepcopy(prompt_config)

    previous = config.ai_enhancement
    if enabled is None:
        enabled_flag = previous.enabled if previous is not None else False
    else:
        enabled_flag = enabled

    enhancement = AiEnhancement(enabled=enabled_flag, prompt_compat=compat)
    return config.model_copy(update={"ai_enhancement": enhancement})


def _slot(
    semantic_category: str,
    role: str,
    tags: list[str],
) -> MaterialSlotSelector:
    return MaterialSlotSelector(
        semantic_category=semantic_category,
        role=role,
        tags=tags,
        fallback="category_default",
    )


def _furniture(
    semantic_category: str,
    role: str,
    tags: list[str],
    *,
    required: bool = False,
) -> FurnitureItemRule:
    return FurnitureItemRule(
        semantic_category=semantic_category,
        role=role,
        tags=tags,
        required=required,
        fallback="empty",
    )


def _base_kit(
    *,
    floor_tags: list[str],
    wall_tags: list[str],
    ceiling_tags: list[str],
    furniture_tags: list[str],
    color_temperature_k: float,
    intensity: float,
    placement: LightingPlacement,
    decor_tags: list[str],
) -> StyleKitConfigV1:
    return StyleKitConfigV1(
        material_slots=MaterialSlots(
            floor=_slot("flooring", "primary", floor_tags),
            wall=_slot("wall_finish", "primary", wall_tags),
            ceiling=_slot("ceiling_finish", "primary", ceiling_tags),
        ),
        furniture_sets_by_room=FurnitureSetsByRoom(
            living_room=[
                _furniture("sofa", "primary", furniture_tags, required=True),
                _furniture("coffee_table", "secondary", furniture_tags),
                _furniture("tv_stand", "secondary", furniture_tags),
            ],
            bedroom=[
                _furniture("bed", "primary", furniture_tags, required=True),
                _furniture("nightstand", "secondary", furniture_tags),
                _furniture("wardrobe", "secondary", furniture_tags),
            ],
        ),
        lighting_rig=LightingRig(
            primary_type="ambient",
            color_temperature_k=color_temperature_k,
            intensity=intensity,
            placement=placement,
        ),
        decoration_rules=[
            DecorationRule(category="soft_furnishing", tags=decor_tags),
            DecorationRule(category="decor", tags=decor_tags),
        ],
        ai_enhancement=AiEnhancement(enabled=False, prompt_compat=None),
    )


DEFAULT_STYLE_KIT_MANIFESTS: dict[str, StyleKitConfigV1] = {
    "modern_minimal": _base_kit(
        floor_tags=["微水泥", "浅色"],
        wall_tags=["中性色", "哑光"],
        ceiling_tags=["白色", "简洁"],
        furniture_tags=["现代", "简约", "通透"],
        color_temperature_k=5000.0,
        intensity=1.0,
        placement="ceiling_center",
        decor_tags=["低装饰", "留白"],
    ),
    "warm_wood": _base_kit(
        floor_tags=["浅木", "哑光"],
        wall_tags=["暖白", "棉麻感"],
        ceiling_tags=["暖白"],
        furniture_tags=["原木", "温暖", "自然"],
        color_temperature_k=3200.0,
        intensity=0.85,
        placement="wall_wash",
        decor_tags=["棉麻", "自然植物"],
    ),
    "light_luxury": _base_kit(
        floor_tags=["石材", "精致"],
        wall_tags=["柔和石纹", "中性"],
        ceiling_tags=["层次", "精致"],
        furniture_tags=["轻奢", "精致", "高级感"],
        color_temperature_k=4000.0,
        intensity=1.1,
        placement="corner_fill",
        decor_tags=["金属线条", "皮革点缀"],
    ),
}


def default_style_kit_for_code(
    code: str,
    *,
    prompt_config: dict[str, Any] | None = None,
) -> StyleKitConfigV1:
    base = DEFAULT_STYLE_KIT_MANIFESTS.get(code)
    if base is None:
        raise StyleKitError("unknown_style_code", f"no StyleKit manifest for {code!r}")
    return with_prompt_compat(base, prompt_config)


def apply_style_kit_to_template(
    template: Any,
    config: StyleKitConfigV1,
    *,
    bump_revision: bool,
) -> StyleKitConfigV1:
    """写入 ORM StyleTemplate 的 StyleKit 字段。

    bump_revision=False 且尚无 revision 时设为 1（首次补齐）；
    bump_revision=True 时在现有 revision 上 +1（至少变为 1）。
    """
    parsed = parse_style_kit_config(config)
    digest = style_kit_content_hash(parsed)
    current = getattr(template, "style_kit_revision", None)
    if bump_revision:
        next_revision = 1 if current is None else int(current) + 1
    else:
        next_revision = 1 if current is None else int(current)

    template.style_kit_schema_version = STYLE_KIT_SCHEMA_VERSION
    template.style_kit_revision = next_revision
    template.style_kit_config = parsed.model_dump(mode="python")
    template.style_kit_content_hash = digest
    return parsed


def template_has_style_kit(template: Any) -> bool:
    return (
        getattr(template, "style_kit_config", None) is not None
        and getattr(template, "style_kit_content_hash", None) is not None
        and getattr(template, "style_kit_revision", None) is not None
    )


def load_validated_style_kit(template: Any) -> StyleKitConfigV1:
    return validate_style_kit_integrity(
        config=getattr(template, "style_kit_config", None),
        content_hash=getattr(template, "style_kit_content_hash", None),
        revision=getattr(template, "style_kit_revision", None),
        schema_version=getattr(template, "style_kit_schema_version", None),
    )
