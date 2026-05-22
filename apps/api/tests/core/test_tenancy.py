from app.core.tenancy import (
    DEFAULT_TENANT_ID,
    DEFAULT_TENANT_NAME,
    TenantContext,
    get_default_tenant_context,
)


def test_default_tenant_constants_are_stable() -> None:
    assert DEFAULT_TENANT_ID == "system_default"
    assert DEFAULT_TENANT_NAME == "系统默认租户"


def test_default_tenant_context_is_stable() -> None:
    context = get_default_tenant_context()

    assert context == TenantContext(
        tenant_id="system_default",
        tenant_name="系统默认租户",
    )
