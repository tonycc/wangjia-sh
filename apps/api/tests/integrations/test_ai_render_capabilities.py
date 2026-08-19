from app.integrations.ai_render.capabilities import (
    CONTROL_MAP_ROLES,
    get_capabilities,
)


def test_role_vocabulary_covers_bundle_roles() -> None:
    # 全局词表 = 设计 §7.2 真实角色 + lineart(历史配置值,线稿/消隐类信号)
    # + appearance_ref(M4-4/B1 家具级外观参考)
    # + normal / silhouette（M4-7/B2 几何控制图；depth 已在词表内）。
    # preflight 直接按 asset.role 比对,词表是 fail-closed 的判定基准。
    assert CONTROL_MAP_ROLES == frozenset(
        {"whitebox", "semantic", "instance", "depth", "style_ref", "lineart",
         "appearance_ref", "normal", "silhouette"}
    )


def test_protocol_roles_are_subset_of_vocabulary() -> None:
    # 各协议声明的 roles 必须落在全局词表内,否则词表本身失去约束意义。
    # 阶段 D 后 ali_multimodal 是唯一渲染协议。
    for protocol in ("ali_multimodal",):
        caps = get_capabilities(protocol)
        assert caps is not None
        assert caps.roles <= CONTROL_MAP_ROLES


def test_ali_multimodal_consumes_structure_and_style_reference() -> None:
    # R5 三图协议：whitebox + semantic + style_ref，支持编辑；
    # M4-4/B1 增 appearance_ref（家具级外观参考，A1 顺序语义 + prompt 点名）；
    # M4-7/B2 协议 roles 放行 depth / normal / silhouette（装配仍由 v7 闸控制）。
    caps = get_capabilities("ali_multimodal")
    assert caps is not None
    assert caps.roles == frozenset(
        {"whitebox", "semantic", "style_ref", "appearance_ref",
         "depth", "normal", "silhouette"}
    )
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


def test_deleted_protocols_return_none() -> None:
    # 阶段 D 删除的协议不再在能力矩阵内
    assert get_capabilities("openai_images") is None
    assert get_capabilities("liblib_ultra") is None
    assert get_capabilities("no_such_protocol") is None
