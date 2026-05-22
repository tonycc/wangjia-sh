from dataclasses import dataclass

DEFAULT_TENANT_ID = "system_default"
DEFAULT_TENANT_NAME = "系统默认租户"


@dataclass(frozen=True, slots=True)
class TenantContext:
    tenant_id: str
    tenant_name: str


def get_default_tenant_context() -> TenantContext:
    return TenantContext(
        tenant_id=DEFAULT_TENANT_ID,
        tenant_name=DEFAULT_TENANT_NAME,
    )
