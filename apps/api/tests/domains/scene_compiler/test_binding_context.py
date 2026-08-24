"""BINDING-CONTEXT-001-A：统一解析上下文、结果指纹与 bnd2 primitive 测试。"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.design_assets.binding_token import (
    BINDING_TOKEN_VERSION,
    BINDING_TOKEN_VERSION_V2,
    binding_set_token_document,
    binding_token_document,
    compute_binding_set_token,
    compute_binding_token,
    detect_binding_token_version,
    parse_binding_set_token,
    verify_binding_set_token,
    verify_binding_token,
)
from app.domains.scene_compiler.assets import NAME_HINTS_V1, SEMANTIC_CATEGORY_ALIASES_V1
from app.domains.scene_compiler.binding_context import (
    BINDING_RECIPE_VERSION,
    BindingContextError,
    build_binding_resolver_context,
    compute_binding_result_hash,
    compute_resolver_context_hash,
)
from app.domains.styles.style_kit import style_kit_content_hash

SECRET = "test-secret"


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()


def _seed_template(
    session: Session, *, template_id: str, with_kit: bool = True
) -> db_models.StyleTemplate:
    style_kit_config = None
    revision = None
    content_hash = None
    schema_version = None
    if with_kit:
        from app.domains.styles.style_kit import (
            STYLE_KIT_SCHEMA_VERSION,
            default_style_kit_for_code,
        )

        kit = default_style_kit_for_code(
            "modern_minimal", prompt_config={}
        )
        style_kit_config = kit.model_dump(mode="python")
        revision = 1
        content_hash = style_kit_content_hash(kit)
        schema_version = STYLE_KIT_SCHEMA_VERSION
    template = db_models.StyleTemplate(
        id=template_id,
        code=f"code-{template_id}",
        name=f"模板{template_id}",
        description="d",
        enabled=True,
        prompt_config={},
        style_kit_schema_version=schema_version,
        style_kit_config=style_kit_config,
        style_kit_revision=revision,
        style_kit_content_hash=content_hash,
    )
    session.add(template)
    session.commit()
    return template


def test_context_hash_deterministic_and_style_aware(db_session: Session) -> None:
    _seed_template(db_session, template_id="style-a")
    ctx1 = build_binding_resolver_context(
        db_session, tenant_id="t1", style_template_id="style-a"
    )
    ctx2 = build_binding_resolver_context(
        db_session, tenant_id="t1", style_template_id="style-a"
    )
    assert ctx1.resolver_context_hash == ctx2.resolver_context_hash
    assert ctx1.style_kit_content_hash is not None


def test_context_hash_changes_with_identity_fields() -> None:
    base = dict(
        tenant_id="t1",
        style_template_id="s1",
        style_kit_revision=1,
        style_kit_content_hash="a" * 64,
        category_map={"sofa": ("sofa",)},
        name_hints=(("沙发", "sofa"),),
    )
    h = compute_resolver_context_hash(**base)
    # tenant 变化
    assert compute_resolver_context_hash(**{**base, "tenant_id": "t2"}) != h
    # style 变化
    assert compute_resolver_context_hash(**{**base, "style_template_id": "s2"}) != h
    # StyleKit hash 变化
    assert (
        compute_resolver_context_hash(**{**base, "style_kit_content_hash": "b" * 64})
        != h
    )
    # 类别映射变化
    assert (
        compute_resolver_context_hash(**{**base, "category_map": {"sofa": ("sofa", "c")}})
        != h
    )
    # 名称提示变化
    assert (
        compute_resolver_context_hash(**{**base, "name_hints": (("沙发", "c"),)}) != h
    )


def test_context_hash_category_key_order_insensitive() -> None:
    # category_map 的 dict key 顺序不影响 hash（canonical 按 key 排序）
    h1 = compute_resolver_context_hash(
        tenant_id="t",
        style_template_id=None,
        style_kit_revision=None,
        style_kit_content_hash=None,
        category_map={"a": ("a",), "b": ("b",)},
        name_hints=(),
    )
    h2 = compute_resolver_context_hash(
        tenant_id="t",
        style_template_id=None,
        style_kit_revision=None,
        style_kit_content_hash=None,
        category_map={"b": ("b",), "a": ("a",)},
        name_hints=(),
    )
    assert h1 == h2


def test_no_style_context_uses_explicit_null(db_session: Session) -> None:
    ctx = build_binding_resolver_context(
        db_session, tenant_id="t1", style_template_id=None
    )
    assert ctx.style_template_id is None
    assert ctx.style_kit_config is None
    assert ctx.style_kit_revision is None
    assert ctx.style_kit_content_hash is None
    # 与有风格 context hash 不同（显式 null 而非省略字段）
    _seed_template(db_session, template_id="style-b")
    styled = build_binding_resolver_context(
        db_session, tenant_id="t1", style_template_id="style-b"
    )
    assert styled.resolver_context_hash != ctx.resolver_context_hash


def test_context_fail_closed_on_style_kit_hash_mismatch(db_session: Session) -> None:
    template = _seed_template(db_session, template_id="style-bad")
    template.style_kit_content_hash = "0" * 64  # 破坏 hash
    db_session.commit()
    with pytest.raises(BindingContextError):
        build_binding_resolver_context(
            db_session, tenant_id="t1", style_template_id="style-bad"
        )


def test_context_missing_template_fail_closed(db_session: Session) -> None:
    with pytest.raises(BindingContextError):
        build_binding_resolver_context(
            db_session, tenant_id="t1", style_template_id="missing"
        )


def test_legacy_template_without_kit_treated_as_no_style(db_session: Session) -> None:
    _seed_template(db_session, template_id="style-legacy", with_kit=False)
    ctx = build_binding_resolver_context(
        db_session, tenant_id="t1", style_template_id="style-legacy"
    )
    assert ctx.style_template_id == "style-legacy"
    assert ctx.style_kit_config is None
    assert ctx.style_kit_content_hash is None


def test_binding_result_hash_excludes_token() -> None:
    from app.domains.scene_compiler.schemas import DesignAssetBinding

    binding = DesignAssetBinding(
        slot_id="s1",
        status="resolved",
        semantic_category="sofa",
        design_asset_id="a1",
    )
    h1 = compute_binding_result_hash(binding)
    # 同内容重算一致
    assert compute_binding_result_hash(binding) == h1
    # 资产变化 → hash 变化
    other = binding.model_copy(update={"design_asset_id": "a2"})
    assert compute_binding_result_hash(other) != h1
    # resolved → unresolved → hash 变化
    unresolved = binding.model_copy(update={"status": "unresolved"})
    assert compute_binding_result_hash(unresolved) != h1


def _set_doc(**overrides):
    doc = binding_set_token_document(
        preparation_id="prep-1",
        tenant_id="t1",
        identity_user_id="u1",
        structure_snapshot_id="snap1",
        layout_revision=1,
        solver_version="solver-v1",
        style_template_id="style-a",
        resolver_context_hash="d" * 64,
        binding_set_hash="e" * 64,
        expires_at="2026-08-24T00:00:00+00:00",
    )
    doc.update(overrides)
    return doc


def test_bnd2_set_roundtrip_and_deterministic() -> None:
    doc = _set_doc()
    t1 = compute_binding_set_token(doc, SECRET)
    t2 = compute_binding_set_token(doc, SECRET)
    assert t1 == t2
    assert t1.startswith("bnd2.prep-1.")
    assert verify_binding_set_token(t1, doc, SECRET)


def test_bnd2_set_drifts_fail_closed() -> None:
    doc = _set_doc()
    token = compute_binding_set_token(doc, SECRET)
    # 任一身份字段漂移 → 校验失败
    assert not verify_binding_set_token(token, _set_doc(style_template_id="style-b"), SECRET)
    assert not verify_binding_set_token(
        token, _set_doc(resolver_context_hash="9" * 64), SECRET
    )
    assert not verify_binding_set_token(token, _set_doc(binding_set_hash="9" * 64), SECRET)
    # preparation_id 不匹配
    assert not verify_binding_set_token(token, _set_doc(preparation_id="prep-2"), SECRET)


def test_binding_set_token_parse() -> None:
    assert parse_binding_set_token("bnd2.prep-1.abcd") == ("prep-1", "abcd")
    assert parse_binding_set_token("bnd1.x.y") is None
    assert parse_binding_set_token("garbage") is None
    assert parse_binding_set_token("bnd2.only-two") is None


def test_version_dispatch_explicit() -> None:
    set_token = compute_binding_set_token(_set_doc(), SECRET)
    v1_doc = binding_token_document(
        tenant_id="t1",
        structure_snapshot_id="snap1",
        room_id="r1",
        slot_id="s1",
        status="resolved",
        asset_id="a1",
        design_asset_version_id="v1",
        derivation_job_id="j1",
        profile_hash="p",
        artifact_hashes={("canonical", "glb"): "f" * 64},
    )
    v1_token = compute_binding_token(v1_doc, SECRET)

    assert detect_binding_token_version(set_token) == BINDING_TOKEN_VERSION_V2
    assert detect_binding_token_version(v1_token) == BINDING_TOKEN_VERSION
    assert detect_binding_token_version("garbage") is None

    # 交叉校验：旧 verifier 不认 bnd2 set token，set verifier 不认 bnd1
    assert not verify_binding_token(set_token, v1_doc, SECRET)
    assert not verify_binding_set_token(v1_token, _set_doc(), SECRET)


def test_binding_recipe_version_bumped() -> None:
    assert BINDING_RECIPE_VERSION == "binding-recipe-v2"


def test_compile_input_hash_context_only_drift() -> None:
    # context-only 漂移：同 scene/bindings，仅 resolver_context_hash 变化 → input hash 变。
    # 这是缓存漂移校验改用完整 compile_input_hash 而非仅 asset_bindings_hash 的核心依据。
    from app.domains.scene_compiler.canonical import compile_input_hash

    base = dict(
        scene_spec_content_hash="a" * 64,
        compiler_version="v",
        geometry_rules_version="g",
        asset_match_rules_version="m",
        glb_writer_version="w",
        bindings_hash="b" * 64,
    )
    h1 = compile_input_hash(**base, resolver_context_hash="c" * 64)
    h2 = compile_input_hash(**base, resolver_context_hash="d" * 64)
    assert h1 != h2


def test_binding_result_hash_stable_across_signed_urls() -> None:
    from app.domains.scene_compiler.schemas import DesignAssetBinding, LodBinding

    def _lod(uri: str) -> LodBinding:
        return LodBinding(
            lod_id="lod-1",
            purpose="preview_lod1",
            uri=uri,
            content_hash="h" * 64,
            content_version="1",
            format="glb",
            byte_size=100,
            license_id="lic",
            quality_version="1",
        )

    base = dict(
        slot_id="s1",
        status="resolved",
        semantic_category="sofa",
        design_asset_id="a1",
    )
    # storage handle 相同、签名 URL 不同 → hash 相同（签名 URL 不入摘要）
    b_handle = DesignAssetBinding(**base, preview_lod=_lod("storage://x.glb"))
    b_signed1 = DesignAssetBinding(
        **base, preview_lod=_lod("https://cdn.example.com/x.glb?sig=1&exp=100")
    )
    b_signed2 = DesignAssetBinding(
        **base, preview_lod=_lod("https://cdn.example.com/x.glb?sig=2&exp=200")
    )
    assert compute_binding_result_hash(b_signed1) == compute_binding_result_hash(
        b_signed2
    )
    # 签名 URL 被剔除（None）≠ storage handle，二者内容身份不同
    assert compute_binding_result_hash(b_handle) != compute_binding_result_hash(b_signed1)
    # 内容 hash 变化 → result hash 变化
    changed = b_signed1.model_copy(deep=True)
    changed.preview_lod.content_hash = "9" * 64
    assert compute_binding_result_hash(changed) != compute_binding_result_hash(b_signed1)


def test_bnd2_set_null_vs_omitted_field_in_digest() -> None:
    # 缺失字段以 null 入摘要：与显式 None 一致，与省略该 key 不同
    doc_full = _set_doc(style_template_id="style-a")
    doc_null = _set_doc(style_template_id=None)
    doc_omitted = _set_doc()
    del doc_omitted["style_template_id"]
    assert compute_binding_set_token(doc_full, SECRET) != compute_binding_set_token(
        doc_null, SECRET
    )
    assert compute_binding_set_token(doc_null, SECRET) != compute_binding_set_token(
        doc_omitted, SECRET
    )


def _seed_custom_category(
    session: Session,
    *,
    tenant_id: str,
    code: str,
    label: str,
    layout_category: str,
) -> None:
    import uuid

    from app.domains.design_assets.models import DesignAssetSemanticCategory

    session.add(
        DesignAssetSemanticCategory(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            code=code,
            label=label,
            layout_category=layout_category,
            aliases_json=[],
            enabled=True,
            sort_order=0,
        )
    )
    session.commit()


def test_custom_category_and_name_hint_via_context(db_session: Session) -> None:
    """自定义类别映射与名称提示经统一 context 加载并生效（#5 §4.1 动态上下文）。"""
    from app.domains.scene_compiler.assets import resolve_slot_binding
    from app.domains.scene_compiler.catalog import load_ready_design_assets
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    tenant_id = "tenant-x"
    _seed_template(db_session, template_id="style-a")
    # 自定义类别 tea_table 桥接回受控布局词汇 coffee_table
    _seed_custom_category(
        db_session,
        tenant_id=tenant_id,
        code="tea_table",
        label="茶几",
        layout_category="coffee_table",
    )
    seed_ready_asset(
        db_session, tenant_id=tenant_id, asset_id="a-tea",
        code="t1", semantic_category="tea_table",
    )

    ctx = build_binding_resolver_context(
        db_session, tenant_id=tenant_id, style_template_id="style-a"
    )
    # 自定义类别映射经统一 context 加载（layout_category 桥接回 coffee_table）
    assert "tea_table" in ctx.category_map.get("coffee_table", ())
    # 自定义名称提示（label 茶几 → tea_table）经 context 生效
    assert ("茶几", "tea_table") in ctx.name_hints

    ready = load_ready_design_assets(db_session, tenant_id=tenant_id)
    binding = resolve_slot_binding(
        slot_id="s1",
        name="茶几",
        role="coffee_table",
        asset_id=None,
        width_mm=2000.0,
        depth_mm=900.0,
        height_mm=800.0,
        room_type="客厅",
        ready_assets=ready,
        context=ctx,
    )
    assert binding.status == "resolved"
    assert binding.design_asset_id == "a-tea"
    assert binding.semantic_category == "tea_table"


def test_style_ranking_specific_over_generic_over_other() -> None:
    """风格专属 > 通用 > 其它风格（#5 §4 排序语义，纯 resolver 单元口径）。"""
    from app.domains.scene_compiler.assets import ReadyDesignAsset, ReadyLod, resolve_slot_binding
    from app.domains.scene_compiler.binding_context import (
        BindingResolverContextV2,
        compute_resolver_context_hash,
    )

    def _lod() -> ReadyLod:
        return ReadyLod(
            id="l1", purpose="preview_lod1", uri="storage://a.glb",
            content_hash="h", content_version="1", format="glb",
        )

    def _asset(asset_id: str, style_ids: tuple[str, ...]) -> ReadyDesignAsset:
        lod = _lod()
        return ReadyDesignAsset(
            id=asset_id, code=asset_id, content_version="1",
            semantic_category="sofa", width_mm=2000.0, depth_mm=900.0,
            height_mm=800.0, default_orientation_deg=0,
            preview_lod=lod, render_lod=lod, style_template_ids=style_ids,
        )

    specific = _asset("a-own", ("style-a",))
    generic = _asset("a-generic", ())
    other = _asset("a-other", ("style-b",))

    ctx_hash = compute_resolver_context_hash(
        tenant_id="t", style_template_id="style-a", style_kit_revision=1,
        style_kit_content_hash="c" * 64,
        category_map=SEMANTIC_CATEGORY_ALIASES_V1, name_hints=NAME_HINTS_V1,
    )
    ctx = BindingResolverContextV2(
        tenant_id="t", style_template_id="style-a", style_kit_config=None,
        style_kit_revision=1, style_kit_content_hash="c" * 64,
        category_map=SEMANTIC_CATEGORY_ALIASES_V1, name_hints=NAME_HINTS_V1,
        resolver_context_hash=ctx_hash,
    )

    def _pick(assets):
        return resolve_slot_binding(
            slot_id="s1", name="沙发", role="sofa", asset_id=None,
            width_mm=2000.0, depth_mm=900.0, height_mm=800.0,
            room_type="客厅", ready_assets=assets, context=ctx,
        ).design_asset_id

    # 专属 > 通用 > 其它
    assert _pick([other, generic, specific]) == "a-own"
    # 无专属时通用 > 其它
    assert _pick([other, generic]) == "a-generic"
