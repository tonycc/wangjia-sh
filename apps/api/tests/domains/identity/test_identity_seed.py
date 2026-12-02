import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.identity.models import (
    AppClient,
    IdentityUser,
    Permission,
    PlatformUserRole,
    Role,
    RolePermission,
    Tenant,
    TenantMembership,
    TenantMembershipRole,
    TenantModuleAccess,
)
from app.domains.identity.seed import (
    _DESIGN_SUPPLIER_PERMISSIONS,
    _DEV_ADMIN_EMAIL,
    _OPS_ADMIN_PERMISSIONS,
    _PERMISSIONS,
    _PLATFORM_ADMIN_PERMISSIONS,
    _RETIRED_PERMISSION_CODES,
    _TENANT_ADMIN_PERMISSIONS,
    DEFAULT_TENANT_ID,
    seed_identity,
)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    with session_factory() as session:
        yield session


class TestSeed:
    def test_creates_default_tenant(self, db_session: Session):
        seed_identity(db_session)
        tenant = db_session.scalar(
            select(Tenant).where(Tenant.id == DEFAULT_TENANT_ID)
        )
        assert tenant is not None
        assert tenant.code == "system_default"
        assert tenant.status == "active"

    def test_default_tenant_is_idempotent(self, db_session: Session):
        seed_identity(db_session)
        seed_identity(db_session)
        count = db_session.scalar(
            select(func.count(Tenant.id)).where(Tenant.id == DEFAULT_TENANT_ID)
        )
        assert count == 1

    def test_creates_5_app_clients(self, db_session: Session):
        seed_identity(db_session)
        clients = list(db_session.scalars(select(AppClient)).all())
        assert len(clients) == 5
        client_ids = {c.client_id for c in clients}
        assert "platform-admin-web" in client_ids
        assert "supply-web" in client_ids
        assert "su-plugin" in client_ids
        assert "wechat-mini-app" in client_ids
        assert "wechat-h5" in client_ids

    def test_enabled_clients_are_enabled(self, db_session: Session):
        seed_identity(db_session)
        clients = db_session.scalars(
            select(AppClient).where(AppClient.enabled.is_(True))
        ).all()
        enabled_ids = {c.client_id for c in clients}
        assert "platform-admin-web" in enabled_ids
        assert "supply-web" in enabled_ids
        assert "su-plugin" in enabled_ids

    def test_wechat_clients_are_disabled(self, db_session: Session):
        seed_identity(db_session)
        clients = db_session.scalars(
            select(AppClient).where(AppClient.enabled.is_(False))
        ).all()
        disabled_ids = {c.client_id for c in clients}
        assert "wechat-mini-app" in disabled_ids
        assert "wechat-h5" in disabled_ids

    def test_creates_all_permissions(self, db_session: Session):
        seed_identity(db_session)
        perms = list(db_session.scalars(select(Permission)).all())
        assert len(perms) == len(_PERMISSIONS)
        codes = {p.code for p in perms}
        expected_codes = {definition[0] for definition in _PERMISSIONS}
        assert codes == expected_codes

    def test_permissions_are_idempotent(self, db_session: Session):
        seed_identity(db_session)
        seed_identity(db_session)
        count = db_session.scalar(select(func.count(Permission.id)))
        assert count == len(_PERMISSIONS)

    def test_permissions_include_navigation_category_metadata(
        self, db_session: Session
    ):
        seed_identity(db_session)
        project_read = db_session.scalar(
            select(Permission).where(Permission.code == "project:read")
        )
        assert project_read is not None
        assert project_read.category == "project"
        assert project_read.category_name == "项目管理"
        assert project_read.category_order == 30

    def test_creates_seed_roles(self, db_session: Session):
        seed_identity(db_session)
        roles = db_session.scalars(
            select(Role).where(Role.is_system.is_(True))
        ).all()
        assert len(roles) == 5
        role_codes = {r.code for r in roles}
        assert "platform-admin" in role_codes
        assert "tenant-admin" in role_codes
        assert "project-ops" in role_codes
        assert "brand-party" in role_codes
        assert "design-supplier" in role_codes
        supplier = next(role for role in roles if role.code == "brand-party")
        assert supplier.name == "供应商"
        supplier.name = "品牌方"
        db_session.commit()
        seed_identity(db_session)
        db_session.refresh(supplier)
        assert supplier.name == "供应商"

    def test_design_supplier_starts_from_brand_party_permissions(self, db_session: Session):
        seed_identity(db_session)
        role = db_session.scalar(
            select(Role).where(Role.code == "design-supplier", Role.tenant_id.is_(None))
        )
        assert role is not None
        assert role.name == "设计供应商"
        assert role.is_system is True
        bound_codes = {
            db_session.scalar(select(Permission.code).where(Permission.id == item.permission_id))
            for item in db_session.scalars(
                select(RolePermission).where(RolePermission.role_id == role.id)
            ).all()
        }
        assert bound_codes == _DESIGN_SUPPLIER_PERMISSIONS
        assert {
            "project:read",
            "quantity:read",
            "quantity:sync:read",
            "quantity:ingest",
        } <= bound_codes
        assert "project:write" not in bound_codes
        assert "quantity:write" not in bound_codes

    def test_platform_admin_has_platform_permissions(self, db_session: Session):
        seed_identity(db_session)
        role = db_session.scalar(
            select(Role).where(Role.code == "platform-admin")
        )
        assert role is not None
        assert role.scope == "platform"
        assert role.tenant_id is None

        rps = db_session.scalars(
            select(RolePermission).where(RolePermission.role_id == role.id)
        ).all()
        bound_codes = {
            db_session.scalar(
                select(Permission.code).where(Permission.id == rp.permission_id)
            )
            for rp in rps
        }
        assert bound_codes == _PLATFORM_ADMIN_PERMISSIONS

    def test_tenant_admin_has_tenant_permissions(self, db_session: Session):
        seed_identity(db_session)
        role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        assert role is not None
        assert role.name == "企业管理员"
        assert role.scope == "tenant"
        assert role.tenant_id is None

        rps = db_session.scalars(
            select(RolePermission).where(RolePermission.role_id == role.id)
        ).all()
        bound_codes = {
            db_session.scalar(
                select(Permission.code).where(Permission.id == rp.permission_id)
            )
            for rp in rps
        }
        assert bound_codes == _TENANT_ADMIN_PERMISSIONS

    def test_plan_layout_write_is_bound_to_ops_admin(self, db_session: Session):
        seed_identity(db_session)
        permission = db_session.scalar(
            select(Permission).where(Permission.code == "ops:plan_layout:write")
        )
        assert permission is not None
        assert permission.scope == "tenant"
        assert permission.category == "business"
        assert permission.category_name == "业务管理"
        role_codes = set(
            db_session.scalars(
                select(Role.code)
                .join(RolePermission, RolePermission.role_id == Role.id)
                .where(RolePermission.permission_id == permission.id)
            ).all()
        )
        assert role_codes == {"project-ops"}

    def test_style_manage_is_business_category(self, db_session: Session):
        seed_identity(db_session)
        permission = db_session.scalar(select(Permission).where(Permission.code == "style:manage"))
        assert permission is not None
        assert permission.scope == "tenant"
        assert permission.category == "business"
        assert permission.category_name == "业务管理"
        role_codes = set(
            db_session.scalars(
                select(Role.code)
                .join(RolePermission, RolePermission.role_id == Role.id)
                .where(RolePermission.permission_id == permission.id)
            ).all()
        )
        assert role_codes == {"project-ops"}

    @pytest.mark.parametrize(
        ("code", "category", "category_name", "role_code"),
        [
            ("material:product:review", "material", "物料中心", "project-ops"),
            ("workflow:config:manage", "system", "系统设置", "tenant-admin"),
        ],
    )
    def test_workflow_approval_permissions_are_bound_to_default_roles(
        self, db_session: Session, code, category, category_name, role_code
    ):
        seed_identity(db_session)
        permission = db_session.scalar(select(Permission).where(Permission.code == code))
        assert permission is not None
        assert permission.scope == "tenant"
        assert permission.category == category
        assert permission.category_name == category_name
        role_codes = set(
            db_session.scalars(
                select(Role.code)
                .join(RolePermission, RolePermission.role_id == Role.id)
                .where(RolePermission.permission_id == permission.id)
            ).all()
        )
        assert role_codes == {role_code}

    def test_support_reply_is_its_own_category(self, db_session: Session):
        seed_identity(db_session)
        permission = db_session.scalar(select(Permission).where(Permission.code == "support:reply"))
        assert permission is not None
        assert permission.category == "support"
        assert permission.category_name == "客服工单"
        assert permission.category_order == 25

    def test_existing_ops_admin_receives_newly_seeded_permissions(
        self, db_session: Session
    ):
        seed_identity(db_session)
        role = db_session.scalar(
            select(Role).where(Role.code == "project-ops", Role.tenant_id.is_(None))
        )
        assert role is not None
        quantity_permissions = list(
            db_session.scalars(
                select(Permission).where(Permission.code.like("quantity:%"))
            ).all()
        )
        for permission in quantity_permissions:
            binding = db_session.scalar(
                select(RolePermission).where(
                    RolePermission.role_id == role.id,
                    RolePermission.permission_id == permission.id,
                )
            )
            assert binding is not None
            db_session.delete(binding)
        db_session.commit()

        seed_identity(db_session)

        bound_codes = set(
            db_session.scalars(
                select(Permission.code)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(RolePermission.role_id == role.id)
            ).all()
        )
        assert bound_codes == _OPS_ADMIN_PERMISSIONS

    def test_creates_supply_module_access(self, db_session: Session):
        seed_identity(db_session)
        codes = set(
            db_session.scalars(
                select(TenantModuleAccess.module_code).where(
                    TenantModuleAccess.tenant_id == DEFAULT_TENANT_ID,
                    TenantModuleAccess.enabled.is_(True),
                )
            ).all()
        )
        assert codes == {"render", "ops", "support", "project", "supplier", "material"}

    def test_app_clients_are_idempotent(self, db_session: Session):
        seed_identity(db_session)
        seed_identity(db_session)
        count = db_session.scalar(select(func.count(AppClient.id)))
        assert count == 5

    def test_dev_admin_bound_as_platform_admin(self, db_session: Session):
        seed_identity(db_session)  # local env seeds the dev admin
        admin = db_session.scalar(
            select(IdentityUser).where(IdentityUser.email == _DEV_ADMIN_EMAIL)
        )
        assert admin is not None
        platform_role = db_session.scalar(
            select(Role).where(
                Role.code == "platform-admin", Role.tenant_id.is_(None)
            )
        )
        binding = db_session.scalar(
            select(PlatformUserRole).where(
                PlatformUserRole.identity_user_id == admin.id,
                PlatformUserRole.role_id == platform_role.id,
            )
        )
        assert binding is not None
        membership = db_session.scalar(
            select(TenantMembership).where(TenantMembership.identity_user_id == admin.id)
        )
        assert membership is not None
        assert membership.headquarters is True

    def test_retired_permissions_are_removed_from_the_catalog(self, db_session: Session):
        tenant = Tenant(id="tenant-retired", code="retired", name="Retired", status="active")
        user = IdentityUser(
            id="user-retired",
            email="retired@example.com",
            password_hash="hash",
            status="active",
        )
        role = Role(
            id="role-retired",
            tenant_id=tenant.id,
            code="local-super-admin",
            scope="tenant",
            name="本地超级管理员",
            is_system=False,
        )
        db_session.add_all([tenant, user, role])
        db_session.flush()
        first_permission_id = ""
        for index, code in enumerate(sorted(_RETIRED_PERMISSION_CODES)):
            permission = Permission(
                id=f"retired-{index}",
                code=code,
                scope="tenant",
                description=code,
                category="other",
                category_name="其他",
                category_order=999,
            )
            db_session.add(permission)
            if index == 0:
                first_permission_id = permission.id
        db_session.flush()
        db_session.add(
            RolePermission(
                id="grant-retired",
                role_id=role.id,
                permission_id=first_permission_id,
            )
        )
        membership = TenantMembership(
            id="member-retired",
            tenant_id=tenant.id,
            identity_user_id=user.id,
            status="active",
            permission_version=1,
        )
        db_session.add(membership)
        db_session.flush()
        db_session.add(
            TenantMembershipRole(
                id="member-role-retired",
                membership_id=membership.id,
                role_id=role.id,
            )
        )
        db_session.commit()

        seed_identity(db_session)

        retired = list(
            db_session.scalars(
                select(Permission).where(Permission.code.in_(_RETIRED_PERMISSION_CODES))
            ).all()
        )
        assert {item.code for item in retired} == set(_RETIRED_PERMISSION_CODES)
        assert all(item.deleted_at is not None for item in retired)
        grant = db_session.get(RolePermission, "grant-retired")
        assert grant is not None
        assert grant.deleted_at is not None
        db_session.refresh(membership)
        assert membership.permission_version == 2

        seed_identity(db_session)
        db_session.refresh(membership)
        assert membership.permission_version == 2

    def test_renames_legacy_ops_admin(self, db_session: Session):
        seed_identity(db_session)
        role = db_session.scalar(
            select(Role).where(Role.code == "project-ops", Role.tenant_id.is_(None))
        )
        assert role is not None
        role.code = "ops-admin"
        role.name = "运营管理员"
        db_session.commit()
        seed_identity(db_session)
        db_session.refresh(role)
        assert role.code == "project-ops"
        assert role.name == "项目运营"

    def test_platform_admin_binding_is_idempotent(self, db_session: Session):
        seed_identity(db_session)
        seed_identity(db_session)  # re-seed must not duplicate the binding
        admin = db_session.scalar(
            select(IdentityUser).where(IdentityUser.email == _DEV_ADMIN_EMAIL)
        )
        count = db_session.scalar(
            select(func.count(PlatformUserRole.id)).where(
                PlatformUserRole.identity_user_id == admin.id
            )
        )
        assert count == 1

    def test_production_reseed_does_not_recreate_renamed_or_separated_admin(
        self, db_session: Session, monkeypatch
    ):
        from app.core.config import get_settings

        monkeypatch.setenv("AI_INTERIOR_ADMIN_LOCAL_USERNAME", "admin")
        monkeypatch.setenv("AI_INTERIOR_ADMIN_LOCAL_PASSWORD", "SecretPass123!")
        get_settings.cache_clear()
        try:
            seed_identity(db_session, environment="production")
            admin = db_session.scalar(
                select(IdentityUser).where(IdentityUser.username == "admin")
            )
            assert admin is not None
            # 模拟生产修改邮箱并将 admin 从默认租户剥离
            admin.email = "admin@wangjia.ai"
            memberships = db_session.scalars(
                select(TenantMembership).where(TenantMembership.identity_user_id == admin.id)
            ).all()
            for membership in memberships:
                for role_link in db_session.scalars(
                    select(TenantMembershipRole).where(
                        TenantMembershipRole.membership_id == membership.id
                    )
                ).all():
                    db_session.delete(role_link)
                db_session.delete(membership)
            db_session.commit()

            # 再次启动 seed 不应复活 admin@internal，也不应重新加入默认租户
            seed_identity(db_session, environment="production")
            users = db_session.scalars(select(IdentityUser)).all()
            assert len(users) == 1
            assert users[0].email == "admin@wangjia.ai"
            assert (
                db_session.scalar(
                    select(func.count(TenantMembership.id)).where(
                        TenantMembership.identity_user_id == admin.id
                    )
                )
                == 0
            )
        finally:
            get_settings.cache_clear()
