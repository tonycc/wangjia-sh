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
        assert caps.max_control_images == 1


def test_unknown_protocol_returns_none() -> None:
    assert get_capabilities("no_such_protocol") is None
