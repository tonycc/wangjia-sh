import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.styles.schemas import UpdateStyleTemplateRequest
from app.domains.styles.seed import seed_default_style_templates
from app.domains.styles.service import (
    StyleTemplateNotFoundError,
    StyleTemplateService,
)
from app.domains.styles.style_kit import (
    STYLE_KIT_SCHEMA_VERSION,
    load_validated_style_kit,
    style_kit_content_hash,
    validate_style_kit_integrity,
)


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def test_seed_default_style_templates_creates_three_initial_templates(
    db_session: Session,
) -> None:
    templates = seed_default_style_templates(db_session)

    template_count = db_session.scalar(select(func.count()).select_from(db_models.StyleTemplate))
    codes = [template.code for template in templates]

    assert template_count == 3
    assert codes == ["modern_minimal", "warm_wood", "light_luxury"]
    assert [template.id for template in templates] == [
        "style-modern-minimal",
        "style-warm-wood",
        "style-light-luxury",
    ]
    assert templates[0].name == "现代简约"
    assert templates[0].enabled is True
    assert templates[0].prompt_config["style_keywords"] == ["现代", "简约", "通透"]
    for template in templates:
        assert template.style_kit_schema_version == STYLE_KIT_SCHEMA_VERSION
        assert template.style_kit_revision == 1
        kit = load_validated_style_kit(template)
        assert kit.ai_enhancement is not None
        assert kit.ai_enhancement.prompt_compat == template.prompt_config
        assert style_kit_content_hash(kit) == template.style_kit_content_hash


def test_seed_default_style_templates_is_idempotent(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    existing = db_session.scalar(
        select(db_models.StyleTemplate).where(
            db_models.StyleTemplate.code == "modern_minimal",
        )
    )
    assert existing is not None
    existing.name = "管理端改名"
    existing.enabled = False
    original_hash = existing.style_kit_content_hash
    original_revision = existing.style_kit_revision
    db_session.commit()

    templates = seed_default_style_templates(db_session)
    template_count = db_session.scalar(select(func.count()).select_from(db_models.StyleTemplate))
    modern_minimal = next(template for template in templates if template.code == "modern_minimal")

    assert template_count == 3
    assert modern_minimal.name == "管理端改名"
    assert modern_minimal.enabled is False
    assert modern_minimal.style_kit_revision == original_revision
    assert modern_minimal.style_kit_content_hash == original_hash


def test_seed_backfills_missing_style_kit_from_current_prompt(
    db_session: Session,
) -> None:
    seed_default_style_templates(db_session)
    row = db_session.get(db_models.StyleTemplate, "style-warm-wood")
    assert row is not None
    row.prompt_config = {
        "style_keywords": ["已改 prompt"],
        "material_keywords": ["手工"],
        "lighting": "自定义",
        "negative_prompt": "无",
    }
    row.style_kit_schema_version = None
    row.style_kit_revision = None
    row.style_kit_config = None
    row.style_kit_content_hash = None
    row.name = "保留名称"
    db_session.commit()

    seed_default_style_templates(db_session)
    reloaded = db_session.get(db_models.StyleTemplate, "style-warm-wood")
    assert reloaded is not None
    assert reloaded.name == "保留名称"
    assert reloaded.prompt_config["style_keywords"] == ["已改 prompt"]
    assert reloaded.style_kit_revision == 1
    kit = load_validated_style_kit(reloaded)
    assert kit.ai_enhancement is not None
    assert kit.ai_enhancement.prompt_compat == reloaded.prompt_config


def test_list_enabled_templates_returns_only_enabled_templates(
    db_session: Session,
) -> None:
    seed_default_style_templates(db_session)
    warm_wood = db_session.scalar(
        select(db_models.StyleTemplate).where(
            db_models.StyleTemplate.code == "warm_wood",
        )
    )
    assert warm_wood is not None
    warm_wood.enabled = False
    db_session.commit()
    service = StyleTemplateService(db_session=db_session)

    templates = service.list_enabled_templates()

    assert [template.code for template in templates] == ["modern_minimal", "light_luxury"]


def test_update_template_updates_admin_editable_fields(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)

    updated = service.update_template(
        "style-modern-minimal",
        UpdateStyleTemplateRequest(
            name="明亮简约",
            description="适合小户型的明亮风格。",
            enabled=False,
            prompt_config={
                "style_keywords": ["明亮", "简洁"],
                "material_keywords": ["微水泥"],
                "lighting": "自然光",
                "negative_prompt": "杂乱",
            },
        ),
    )

    stored = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert stored is not None
    assert updated.code == "modern_minimal"
    assert updated.name == "明亮简约"
    assert updated.description == "适合小户型的明亮风格。"
    assert updated.enabled is False
    assert updated.prompt_config["material_keywords"] == ["微水泥"]
    assert stored.name == "明亮简约"
    assert stored.style_kit_revision == 2
    kit = validate_style_kit_integrity(
        config=stored.style_kit_config,
        content_hash=stored.style_kit_content_hash,
        revision=stored.style_kit_revision,
        schema_version=stored.style_kit_schema_version,
    )
    assert kit.ai_enhancement is not None
    assert kit.ai_enhancement.prompt_compat == stored.prompt_config


def test_update_prompt_preserves_ai_enhancement_enabled(
    db_session: Session,
) -> None:
    seed_default_style_templates(db_session)
    row = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert row is not None
    kit = load_validated_style_kit(row)
    enabled_kit = kit.model_copy(
        update={
            "ai_enhancement": kit.ai_enhancement.model_copy(update={"enabled": True})
            if kit.ai_enhancement is not None
            else None
        }
    )
    from app.domains.styles.style_kit import apply_style_kit_to_template

    apply_style_kit_to_template(row, enabled_kit, bump_revision=False)
    db_session.commit()

    service = StyleTemplateService(db_session=db_session)
    service.update_template(
        "style-modern-minimal",
        UpdateStyleTemplateRequest(prompt_config={}),
    )
    reloaded = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert reloaded is not None
    synced = load_validated_style_kit(reloaded)
    assert synced.ai_enhancement is not None
    assert synced.ai_enhancement.enabled is True
    assert synced.ai_enhancement.prompt_compat == {}


def test_update_template_keeps_fields_omitted_from_request(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)
    before = db_session.get(db_models.StyleTemplate, "style-warm-wood")
    assert before is not None
    revision_before = before.style_kit_revision
    hash_before = before.style_kit_content_hash

    updated = service.update_template(
        "style-warm-wood",
        UpdateStyleTemplateRequest(enabled=False),
    )

    assert updated.code == "warm_wood"
    assert updated.name == "温暖原木"
    assert updated.description == "以自然木色、暖光和柔和材质营造放松的居住氛围。"
    assert updated.enabled is False
    assert updated.prompt_config["material_keywords"] == ["浅木饰面", "棉麻", "哑光砖"]
    after = db_session.get(db_models.StyleTemplate, "style-warm-wood")
    assert after is not None
    assert after.style_kit_revision == revision_before
    assert after.style_kit_content_hash == hash_before


def test_update_template_raises_not_found_for_unknown_template(
    db_session: Session,
) -> None:
    service = StyleTemplateService(db_session=db_session)

    with pytest.raises(StyleTemplateNotFoundError):
        service.update_template(
            "not-found",
            UpdateStyleTemplateRequest(name="不存在"),
        )
