from app.domains.design_assets.artifact_profiles import (
    ARTIFACT_PROFILE_BY_PURPOSE,
    ARTIFACT_PROFILES,
    DERIVATION_PROFILE_VERSION,
    SOURCE_ASSET_PROFILE,
    derivation_profile_document,
    derivation_profile_hash,
)


def test_derivation_profile_accepts_fbx_obj_and_excludes_legacy_purposes() -> None:
    assert DERIVATION_PROFILE_VERSION == "design-model-derivation-v1"
    assert SOURCE_ASSET_PROFILE.accepted_extensions == ("fbx", "obj", "zip")
    assert SOURCE_ASSET_PROFILE.zip_model_file_count == 1
    assert SOURCE_ASSET_PROFILE.zip_fbx_file_count == 1
    assert SOURCE_ASSET_PROFILE.external_upload is True

    purposes = tuple(profile.purpose for profile in ARTIFACT_PROFILES)
    assert purposes == (
        "canonical",
        "plan_2d",
        "preview_lod1",
        "preview_lod2",
        "ai_control",
        "appearance_ref",
    )
    assert {"preview_lod0", "preview", "render"}.isdisjoint(purposes)
    assert all(profile.external_upload is False for profile in ARTIFACT_PROFILES)


def test_mobile_profiles_enforce_the_agreed_size_and_complexity_budgets() -> None:
    canonical = ARTIFACT_PROFILE_BY_PURPOSE["canonical"]
    assert canonical.max_byte_size == 50 * 1024 * 1024
    assert canonical.max_texture_edge_px is None

    lod1 = ARTIFACT_PROFILE_BY_PURPOSE["preview_lod1"]
    assert lod1.target_byte_size == 2 * 1024 * 1024
    assert lod1.max_byte_size == 3 * 1024 * 1024
    assert lod1.target_triangle_count == 30_000
    assert lod1.max_triangle_count == 50_000
    assert lod1.max_texture_edge_px == 1024
    assert lod1.max_material_count == 8
    assert lod1.max_draw_calls == 20

    lod2 = ARTIFACT_PROFILE_BY_PURPOSE["preview_lod2"]
    assert lod2.target_byte_size == 800 * 1024
    assert lod2.max_byte_size == 1024 * 1024
    assert lod2.target_triangle_count == 10_000
    assert lod2.max_triangle_count == 15_000
    assert lod2.max_texture_edge_px == 512
    assert lod2.max_material_count == 4
    assert lod2.max_draw_calls == 10

    mobile_purposes = {
        profile.purpose for profile in ARTIFACT_PROFILES if profile.delivery_scope == "miniapp"
    }
    assert mobile_purposes == {"plan_2d", "preview_lod1", "preview_lod2"}


def test_ai_control_is_private_textureless_and_separate_from_appearance() -> None:
    control = ARTIFACT_PROFILE_BY_PURPOSE["ai_control"]
    appearance = ARTIFACT_PROFILE_BY_PURPOSE["appearance_ref"]

    assert control.delivery_scope == "internal"
    assert control.storage_visibility == "private"
    assert control.max_texture_edge_px == 0
    assert control.readiness_dimensions == ("ai_ready",)

    assert appearance.allowed_formats == ("webp",)
    assert appearance.max_variant_count == 4
    assert appearance.readiness_dimensions == ("ai_ready",)


def test_profile_document_and_hash_are_deterministic() -> None:
    first = derivation_profile_document()
    second = derivation_profile_document()

    assert first == second
    assert derivation_profile_hash() == (
        "404f53bcc8b8f04b880538dcc371ae14e86c151dc0c79123304844419cd10732"
    )
