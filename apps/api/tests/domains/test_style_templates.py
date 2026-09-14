import uuid

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.styles.schemas import (
    CreateStyleTemplateRequest,
    UpdateStyleTemplateRequest,
)
from app.domains.styles.seed import seed_default_style_templates
from app.domains.styles.service import (
    StyleTemplateBaseNotFoundError,
    StyleTemplateCodeConflictError,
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


def test_update_template_replaces_style_kit_and_bumps_revision(
    db_session: Session,
) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)
    before = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert before is not None
    assert before.style_kit_revision == 1
    kit = load_validated_style_kit(before)

    new_kit = kit.model_dump(mode="python")
    new_kit["lighting_rig"]["color_temperature_k"] = 6500.0
    new_kit["lighting_rig"]["intensity"] = 1.5

    updated = service.update_template(
        "style-modern-minimal",
        UpdateStyleTemplateRequest(style_kit_config=new_kit),
    )

    assert updated.style_kit_config is not None
    assert updated.style_kit_revision == 2
    stored = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert stored is not None
    synced = load_validated_style_kit(stored)
    assert synced.lighting_rig.color_temperature_k == 6500.0
    assert synced.lighting_rig.intensity == 1.5
    # prompt_compat 仍与当前 prompt_config 一致
    assert synced.ai_enhancement is not None
    assert synced.ai_enhancement.prompt_compat == stored.prompt_config


def test_update_template_with_same_prompt_and_style_kit_keeps_revision(
    db_session: Session,
) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)
    before = service.list_all_templates()[0]

    updated = service.update_template(
        before.id,
        UpdateStyleTemplateRequest(
            prompt_config=before.prompt_config,
            style_kit_config=before.style_kit_config,
        ),
    )

    assert updated.style_kit_revision == before.style_kit_revision
    assert updated.style_kit_content_hash == before.style_kit_content_hash


def test_update_template_rejects_invalid_style_kit(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)
    from app.domains.styles.style_kit import StyleKitError

    with pytest.raises(StyleKitError):
        service.update_template(
            "style-modern-minimal",
            UpdateStyleTemplateRequest(style_kit_config={"bad": "kit"}),
        )


def test_update_template_applies_prompt_and_style_kit_together(
    db_session: Session,
) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)
    before = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert before is not None
    kit = load_validated_style_kit(before).model_dump(mode="python")
    kit["lighting_rig"]["intensity"] = 1.8
    new_prompt = {"style_keywords": ["新关键词"]}

    updated = service.update_template(
        "style-modern-minimal",
        UpdateStyleTemplateRequest(prompt_config=new_prompt, style_kit_config=kit),
    )

    stored = db_session.get(db_models.StyleTemplate, updated.id)
    assert stored is not None
    # prompt 与 kit 同时生效，且 prompt_compat 反映新 prompt
    assert stored.prompt_config == new_prompt
    synced = load_validated_style_kit(stored)
    assert synced.lighting_rig.intensity == 1.8
    assert synced.ai_enhancement is not None
    assert synced.ai_enhancement.prompt_compat == new_prompt


def test_create_template_with_custom_style_kit(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)
    base = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert base is not None
    kit = load_validated_style_kit(base).model_dump(mode="python")
    kit["lighting_rig"]["color_temperature_k"] = 5000.0

    created = service.create_template(
        CreateStyleTemplateRequest(
            code="custom_kit_style",
            name="自定义风格",
            style_kit_config=kit,
        )
    )

    assert created.style_kit_config is not None
    stored = db_session.get(db_models.StyleTemplate, created.id)
    assert stored is not None
    synced = load_validated_style_kit(stored)
    assert synced.lighting_rig.color_temperature_k == 5000.0
    assert synced.ai_enhancement is not None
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


def test_read_paths_do_not_seed_implicitly(db_session: Session) -> None:
    """seed 已移至 lifespan 启动钩子，读/更新路径不得再隐式写库。"""
    service = StyleTemplateService(db_session=db_session)

    assert service.list_all_templates() == []
    assert service.list_enabled_templates() == []
    assert service.list_enabled_public_templates() == []
    with pytest.raises(StyleTemplateNotFoundError):
        service.update_template(
            "style-modern-minimal",
            UpdateStyleTemplateRequest(enabled=False),
        )

    template_count = db_session.scalar(
        select(func.count()).select_from(db_models.StyleTemplate)
    )
    assert template_count == 0


class _MemoryStorage:
    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.example/{path}?expires={expires_seconds}"


def test_create_template_with_default_base(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)

    created = service.create_template(
        CreateStyleTemplateRequest(
            code="french_retro",
            name="法式复古",
            description="雕花线条与暖色调。",
            enabled=True,
            prompt_config={"style_keywords": ["法式", "复古"]},
        )
    )

    assert len(created.id) <= 36
    uuid.UUID(created.id)
    assert created.code == "french_retro"
    assert created.enabled is True
    stored = db_session.get(db_models.StyleTemplate, created.id)
    assert stored is not None
    assert stored.style_kit_revision == 1
    kit = load_validated_style_kit(stored)
    assert kit.ai_enhancement is not None
    assert kit.ai_enhancement.prompt_compat == {"style_keywords": ["法式", "复古"]}


def test_create_template_inherits_base_style_kit(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)

    created = service.create_template(
        CreateStyleTemplateRequest(
            code="japanese_zen",
            name="日式禅意",
            base_template_id="style-warm-wood",
        )
    )

    stored = db_session.get(db_models.StyleTemplate, created.id)
    base = db_session.get(db_models.StyleTemplate, "style-warm-wood")
    assert stored is not None and base is not None
    stored_kit = load_validated_style_kit(stored)
    base_kit = load_validated_style_kit(base)
    # 复制基底的材料/灯光，但 prompt_compat 来自新模板自己的 prompt_config
    assert stored_kit.lighting_rig == base_kit.lighting_rig
    assert stored_kit.material_slots.floor.tags == base_kit.material_slots.floor.tags


def test_create_template_duplicate_code_conflict(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)

    with pytest.raises(StyleTemplateCodeConflictError):
        service.create_template(
            CreateStyleTemplateRequest(code="modern_minimal", name="重复")
        )


def test_create_template_unknown_base_raises(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)

    with pytest.raises(StyleTemplateBaseNotFoundError):
        service.create_template(
            CreateStyleTemplateRequest(
                code="x_style",
                name="x",
                base_template_id="not-exist",
            )
        )


def test_public_list_includes_enabled_custom_template(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)
    service.create_template(
        CreateStyleTemplateRequest(code="custom_a", name="自定义 A", enabled=True)
    )
    service.create_template(
        CreateStyleTemplateRequest(code="custom_off", name="未启用", enabled=False)
    )

    public = service.list_enabled_public_templates()
    codes = [t.code for t in public]

    assert "custom_a" in codes
    assert "custom_off" not in codes
    # 默认 3 个仍在前
    assert codes[:3] == ["modern_minimal", "warm_wood", "light_luxury"]


def test_public_templates_include_cover_image_url(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    cover = db_models.StyleTemplateCoverAsset(
        id="cover-1",
        style_template_id="style-modern-minimal",
        object_path="style-covers/style-modern-minimal/" + "a" * 64 + ".png",
        content_hash="a" * 64,
        mime_type="image/png",
        width=320,
        height=256,
        byte_size=100,
        source_type="upload",
    )
    db_session.add(cover)
    db_session.flush()
    template = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert template is not None
    template.active_cover_asset_id = "cover-1"
    db_session.commit()

    service = StyleTemplateService(db_session=db_session, storage=_MemoryStorage())
    templates = service.list_enabled_public_templates()
    modern = next(t for t in templates if t.code == "modern_minimal")
    others = [t for t in templates if t.code != "modern_minimal"]

    assert modern.cover_image_url is not None
    assert modern.cover_image_url.startswith("https://assets.example/style-covers/")
    assert modern.cover_content_hash == "a" * 64
    for t in others:
        assert t.cover_image_url is None


def _template_audit_events(db_session):
    from app.domains.identity.models import IdentityAuditEvent

    return [
        e
        for e in db_session.scalars(select(IdentityAuditEvent)).all()
        if e.target_type == "style_template"
    ]


def _auth():
    from app.domains.styles.service import TemplateAuditContext

    return TemplateAuditContext(
        identity_user_id="iu-1", client_id="admin-web",
        client_type="web", trace_id="trace-1",
    )


def test_create_template_records_audit(db_session: Session) -> None:
    # P1-4：全局模板创建写 create 审计（同事务）
    service = StyleTemplateService(db_session=db_session)
    created = service.create_template(
        CreateStyleTemplateRequest(
            code=f"audit_{uuid.uuid4().hex[:8]}", name="审计模板",
            description="d", enabled=True, prompt_config={},
        ),
        commit=True,
        auth=_auth(),
    )
    events = _template_audit_events(db_session)
    creates = [e for e in events if e.action == "style_template.create"]
    assert len(creates) == 1
    assert creates[0].target_id == created.id
    assert creates[0].result == "success"
    assert creates[0].identity_user_id == "iu-1"


def test_update_template_records_update_and_disable_audit(db_session: Session) -> None:
    # P1-4：update 记 update 审计；enabled 变化单独记 enable/disable 审计
    seed_default_style_templates(db_session)
    service = StyleTemplateService(db_session=db_session)
    service.update_template(
        "style-modern-minimal",
        UpdateStyleTemplateRequest(name="新名称", enabled=False),
        commit=True,
        auth=_auth(),
    )
    events = _template_audit_events(db_session)
    actions = {e.action for e in events}
    assert "style_template.update" in actions
    assert "style_template.disable" in actions
    # 再启用 → enable 审计
    service.update_template(
        "style-modern-minimal",
        UpdateStyleTemplateRequest(enabled=True),
        commit=True,
        auth=_auth(),
    )
    actions2 = {e.action for e in _template_audit_events(db_session)}
    assert "style_template.enable" in actions2
