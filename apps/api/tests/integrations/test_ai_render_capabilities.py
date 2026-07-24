from app.integrations.ai_render.capabilities import (
    CONTROL_MAP_ROLES,
    get_capabilities,
)


def test_known_protocols_support_both_roles_and_edit() -> None:
    for protocol in ("openai_images", "ali_multimodal"):
        caps = get_capabilities(protocol)
        assert caps is not None
        assert caps.roles == CONTROL_MAP_ROLES
        assert caps.supports_edit is True


def test_ali_multimodal_supports_multi_image_and_bbox() -> None:
    # 阶段 0 spike 实测(wan2.7-image-pro):多图 + bbox,无 mask、无 seed。
    caps = get_capabilities("ali_multimodal")
    assert caps is not None
    assert caps.supports_multi_image is True
    assert caps.max_control_images == 9
    assert caps.supports_bbox_edit is True
    assert caps.supports_mask_edit is False
    assert caps.supports_seed is False


def test_openai_images_single_control_image() -> None:
    caps = get_capabilities("openai_images")
    assert caps is not None
    assert caps.max_control_images == 1
    assert caps.supports_multi_image is False
    assert caps.supports_bbox_edit is False


def test_unknown_protocol_returns_none() -> None:
    assert get_capabilities("no_such_protocol") is None
