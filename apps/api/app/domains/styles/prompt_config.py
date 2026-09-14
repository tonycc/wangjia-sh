"""运营风格提示词配置的消费校验与诊断。"""

from __future__ import annotations

from typing import Any

STYLE_PROMPT_CONFIG_KEYS = frozenset(
    {"style_keywords", "material_keywords", "lighting", "negative_prompt"}
)


class StylePromptConfigError(ValueError):
    """已声明字段无法被生产提示词编译器消费。"""


def _is_string_list(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, str) and bool(item.strip()) for item in value
    )


def validate_style_prompt_config(config: dict[str, Any]) -> dict[str, Any]:
    """拒绝已知字段的无效类型；未知字段留给存量兼容和显式告警。"""
    for key in ("style_keywords", "material_keywords"):
        if key in config and not _is_string_list(config[key]):
            raise StylePromptConfigError(f"{key} 必须是非空字符串数组")
    for key in ("lighting", "negative_prompt"):
        if key in config and not isinstance(config[key], str):
            raise StylePromptConfigError(f"{key} 必须是字符串")
    return config


def style_prompt_config_warnings(
    config: dict[str, Any] | None,
    *,
    has_structured_lighting: bool,
) -> list[str]:
    if not config:
        return []
    warnings = [
        f"未知字段 {key} 不会被当前提示词编译器消费，已原样保留"
        for key in sorted(set(config) - STYLE_PROMPT_CONFIG_KEYS)
    ]
    if (
        has_structured_lighting
        and isinstance(config.get("lighting"), str)
        and config["lighting"].strip()
    ):
        warnings.append("lighting 与结构化灯光同时存在；生成时以结构化灯光为准")
    return warnings
