from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.styles.style_kit import (
    STYLE_KIT_SCHEMA_VERSION,
    apply_style_kit_to_template,
    default_style_kit_for_code,
    style_kit_content_hash,
    template_has_style_kit,
)

DEFAULT_STYLE_TEMPLATE_ORDER = ("modern_minimal", "warm_wood", "light_luxury")

DEFAULT_STYLE_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "id": "style-modern-minimal",
        "code": "modern_minimal",
        "name": "现代简约",
        "description": "以明亮中性色、利落线条和低装饰度呈现通透的现代居住感。",
        "enabled": True,
        "prompt_config": {
            "style_keywords": ["现代", "简约", "通透"],
            "material_keywords": ["微水泥", "浅色木饰面", "哑光金属"],
            "lighting": "明亮自然光",
            "negative_prompt": "复杂装饰、厚重深色、杂乱陈设",
        },
    },
    {
        "id": "style-warm-wood",
        "code": "warm_wood",
        "name": "温暖原木",
        "description": "以自然木色、暖光和柔和材质营造放松的居住氛围。",
        "enabled": True,
        "prompt_config": {
            "style_keywords": ["原木", "温暖", "自然"],
            "material_keywords": ["浅木饰面", "棉麻", "哑光砖"],
            "lighting": "柔和暖光",
            "negative_prompt": "冷硬金属、强烈反光、过度奢华",
        },
    },
    {
        "id": "style-light-luxury",
        "code": "light_luxury",
        "name": "轻奢质感",
        "description": "以精致材质、柔和石材纹理和少量金属点缀提升空间品质感。",
        "enabled": True,
        "prompt_config": {
            "style_keywords": ["轻奢", "精致", "高级感"],
            "material_keywords": ["石材", "金属线条", "皮革"],
            "lighting": "层次化灯光",
            "negative_prompt": "廉价塑料、拥挤陈设、过度金色",
        },
    },
)


def _style_kit_fields_for_template(template_data: dict[str, Any]) -> dict[str, Any]:
    kit = default_style_kit_for_code(
        template_data["code"],
        prompt_config=template_data["prompt_config"],
    )
    return {
        "style_kit_schema_version": STYLE_KIT_SCHEMA_VERSION,
        "style_kit_revision": 1,
        "style_kit_config": kit.model_dump(mode="python"),
        "style_kit_content_hash": style_kit_content_hash(kit),
    }


def seed_default_style_templates(db_session: Session) -> list[db_models.StyleTemplate]:
    existing_by_code = {
        template.code: template
        for template in db_session.scalars(select(db_models.StyleTemplate)).all()
    }
    dirty = False

    for template_data in DEFAULT_STYLE_TEMPLATES:
        code = template_data["code"]
        existing = existing_by_code.get(code)
        if existing is None:
            row = {
                **template_data,
                **_style_kit_fields_for_template(template_data),
            }
            db_session.add(db_models.StyleTemplate(**row))
            dirty = True
            continue

        # 只为缺失 StyleKit 的默认模板补齐；不覆盖名称/启停/prompt/已有 kit
        if not template_has_style_kit(existing):
            kit = default_style_kit_for_code(
                code,
                prompt_config=existing.prompt_config,
            )
            apply_style_kit_to_template(existing, kit, bump_revision=False)
            dirty = True

    # 只 flush，把事务边界交给调用方（lifespan 启动钩子或请求级 session 依赖）。
    if dirty:
        db_session.flush()

    return _select_default_templates_in_order(db_session)


def _select_default_templates_in_order(
    db_session: Session,
) -> list[db_models.StyleTemplate]:
    templates = db_session.scalars(
        select(db_models.StyleTemplate).where(
            db_models.StyleTemplate.code.in_(DEFAULT_STYLE_TEMPLATE_ORDER)
        )
    ).all()
    templates_by_code = {template.code: template for template in templates}
    return [
        templates_by_code[code]
        for code in DEFAULT_STYLE_TEMPLATE_ORDER
        if code in templates_by_code
    ]
