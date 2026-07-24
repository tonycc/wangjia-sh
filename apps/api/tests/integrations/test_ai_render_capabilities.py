from app.integrations.ai_render.capabilities import (
    CONTROL_MAP_ROLES,
    get_capabilities,
)


def test_role_vocabulary_covers_bundle_roles() -> None:
    # 全局词表 = 设计 §7.2 真实角色 + lineart(历史配置值,线稿/消隐类信号)。
    # preflight 直接按 asset.role 比对,词表是 fail-closed 的判定基准。
    assert CONTROL_MAP_ROLES == frozenset(
        {"whitebox", "semantic", "instance", "depth", "style_ref", "lineart"}
    )


def test_protocol_roles_are_subset_of_vocabulary() -> None:
    # 各协议声明的 roles 必须落在全局词表内,否则词表本身失去约束意义
    for protocol in ("openai_images", "ali_multimodal", "liblib_ultra"):
        caps = get_capabilities(protocol)
        assert caps is not None
        assert caps.roles <= CONTROL_MAP_ROLES


def test_ali_multimodal_consumes_whitebox_and_semantic() -> None:
    # 实测(wan2.7-image-pro):消费 whitebox + semantic 双图,支持编辑
    caps = get_capabilities("ali_multimodal")
    assert caps is not None
    assert caps.roles == frozenset({"whitebox", "semantic"})
    assert caps.supports_edit is True


def test_openai_images_roles_and_edit() -> None:
    # gpt-image 系编辑调用消费线稿/语义类控制信号
    caps = get_capabilities("openai_images")
    assert caps is not None
    assert caps.roles == frozenset({"lineart", "semantic"})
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


def test_liblib_ultra_consumes_whitebox_single_image() -> None:
    # 托管 controlType=line 的 solid 消隐图 = whitebox 白模几何图;单控制图、无编辑
    caps = get_capabilities("liblib_ultra")
    assert caps is not None
    assert caps.roles == frozenset({"whitebox"})
    assert caps.supports_edit is False
    assert caps.max_control_images == 1


def test_unknown_protocol_returns_none() -> None:
    assert get_capabilities("no_such_protocol") is None
