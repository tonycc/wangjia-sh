"""直通单跳生图与多轮对话微调提示词构建器（精炼、无冲突、显式点名素模类别）。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

RENDER_PROMPT_TEMPLATE_VERSION = "direct-render-v1"
STYLE_KIT_PROMPT_COMPILER_VERSION = "direct-style-v1"
_TEMPLATE_BODY = (
    "direct-4x3-l1-clay-and-real-model-v1|refinement-v1"
)
RENDER_PROMPT_TEMPLATE_HASH = hashlib.sha256(_TEMPLATE_BODY.encode("utf-8")).hexdigest()[:16]

DEFAULT_NEGATIVE_PROMPT = (
    "变形门窗、多余门洞、悬浮家具、畸变透视、文字水印标签、人物、模糊低清"
)


@dataclass(frozen=True)
class RenderedPrompt:
    prompt: str
    negative_prompt: str
    template_version: str = RENDER_PROMPT_TEMPLATE_VERSION
    template_hash: str = RENDER_PROMPT_TEMPLATE_HASH


def _extract_style_clauses(
    style_prompt_config: dict[str, Any] | None,
) -> tuple[str, str, str]:
    cfg = style_prompt_config if isinstance(style_prompt_config, dict) else {}
    keywords = _clean_text(cfg.get("style_keywords") or cfg.get("keywords"))
    materials = _clean_text(cfg.get("material_hints") or cfg.get("materials"))
    lighting = _clean_text(cfg.get("lighting_hints") or cfg.get("lighting"))
    negative = _clean_text(cfg.get("negative_prompt"))

    mat_light_parts = [part for part in (materials, lighting) if part]
    mat_light = (
        "；".join(mat_light_parts)
        if mat_light_parts
        else "自然日光与柔和室内主辅光，材质细腻真实"
    )
    return keywords, mat_light, negative


def _clean_text(value: Any) -> str:
    if isinstance(value, list):
        return "、".join(str(item).strip() for item in value if str(item).strip())
    if isinstance(value, str):
        return " ".join(value.strip().split())
    return ""


def build_direct_render_prompt(
    *,
    room_label: str,
    style_name: str,
    style_prompt_config: dict[str, Any] | None = None,
    clay_categories: list[str] | None = None,
    has_style_ref: bool = False,
    user_prompt: str | None = None,
    is_refinement: bool = False,
) -> RenderedPrompt:
    """构建无冲突、约 200-280 字的中文写实室内渲染/微调提示词。"""
    room = _clean_text(room_label) or "室内空间"
    style = _clean_text(style_name) or "现代简约"
    keywords, mat_light, extra_negative = _extract_style_clauses(style_prompt_config)
    user_note = _clean_text(user_prompt)

    style_desc = f"{style}（{keywords}）" if keywords else style
    style_ref_intro = "，图2为目标风格与材质氛围参考图" if has_style_ref else ""

    if is_refinement:
        parts = [
            f"输入图1是当前{room}的效果图{style_ref_intro}。",
            "请严格保持图1的相机视角、墙体门窗结构、家具摆位与未提及区域的细节不变，",
            f"仅按用户要求进行局部微调：{user_note or '优化整体光影层次与材质质感'}。",
            f"整体延续{style_desc}风格，材质与光影要求：{mat_light}。",
            "保持写实摄影质感、自然接触明暗与画面整洁，不得擅自增删门窗或移动大型家具。",
        ]
    else:
        clean_clay = [
            item.strip()
            for item in (clay_categories or [])
            if isinstance(item, str) and item.strip()
        ][:20]
        clay_clause = (
            f"画面中的灰白素模占位家具包含：{'、'.join(clean_clay)}——请按各自位置、体量与朝向将其渲染为符合所选风格的真实对应家具；"
            if clean_clay
            else ""
        )
        user_clause = f"用户补充偏好：{user_note}。" if user_note else ""
        parts = [
            f"输入图1是目标{room}的三维空间透视底图{style_ref_intro}。",
            "请严格保持图1的相机视角、墙体门窗结构与家具摆位遮挡关系，将其渲染为写实室内设计效果图。",
            f"风格：{style_desc}；材质与光影：{mat_light}。",
            (
                f"{clay_clause}画面中已带有真实材质纹理与色彩的成品家具及定制墙地面饰面，"
                "必须保持其原有造型结构、颜色与材质特征，不得增删门窗或大型物件，"
                "并统一全屋自然采光与柔和接触明暗。"
            ),
            user_clause,
        ]

    negative_parts = [DEFAULT_NEGATIVE_PROMPT]
    if extra_negative:
        negative_parts.append(extra_negative)
    negative_prompt = "、".join(dict.fromkeys(part for part in negative_parts if part))

    return RenderedPrompt(
        prompt="".join(parts),
        negative_prompt=negative_prompt,
    )


class RenderPromptBuilder:
    """兼容平台风格预览路由的轻量包装器。"""

    def build_preview(
        self,
        *,
        room_label: str,
        style_name: str,
        style_prompt_config: dict[str, Any] | None = None,
        clay_categories: list[str] | None = None,
        has_style_ref: bool = False,
    ) -> RenderedPrompt:
        return build_direct_render_prompt(
            room_label=room_label,
            style_name=style_name,
            style_prompt_config=style_prompt_config,
            clay_categories=clay_categories,
            has_style_ref=has_style_ref,
        )
