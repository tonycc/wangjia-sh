import re
import secrets
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.domains.brand_party.models import BrandParty, BrandPartyAccount
from app.domains.brand_party.schemas import (
    BrandPartyAccountCreate,
    BrandPartyAccountResponse,
    BrandPartyCreate,
    BrandPartyDetailResponse,
    BrandPartyResponse,
    BrandPartyUpdate,
    OwnSupplierAccountResponse,
    OwnSupplierResponse,
    SupplierAnalysisResponse,
    SupplierBrandUsage,
    SupplierModelUsage,
)
from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.identity.auth_service import hash_password
from app.domains.identity.models import (
    IdentityUser,
    RefreshToken,
    Role,
    TenantMembership,
    TenantMembershipRole,
    UserSession,
)

_PHONE_RE = re.compile(r"^1\d{10}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_BRAND_PARTY_ROLE = "brand-party"
_DESIGN_SUPPLIER_ROLE = "design-supplier"
_SUPPLIER_ROLE_BY_CATEGORY = {
    "product": _BRAND_PARTY_ROLE,
    "design": _DESIGN_SUPPLIER_ROLE,
}
_SUPPLIER_ROLE_CODES = frozenset(_SUPPLIER_ROLE_BY_CATEGORY.values())


class BrandPartyError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def login_blocked_by_brand_party(db: Session, identity_user_id: str) -> bool:
    row = db.execute(
        select(BrandPartyAccount.status, BrandParty.status)
        .join(BrandParty, BrandParty.id == BrandPartyAccount.brand_party_id)
        .where(
            BrandPartyAccount.identity_user_id == identity_user_id,
            BrandPartyAccount.deleted_at.is_(None),
            BrandParty.deleted_at.is_(None),
        )
    ).first()
    if row is None:
        return False
    account_status, party_status = row
    return account_status != "active" or party_status != "active"


class BrandPartyService:
    def __init__(self, db_session: Session) -> None:
        self.db = db_session
        self._audit = IdentityAuditService(db_session)

    def list_parties(
        self,
        tenant_id: str,
        *,
        keyword: str | None = None,
        status: str | None = None,
        supplier_category: str | None = None,
    ) -> list[BrandPartyResponse]:
        stmt = select(BrandParty).where(
            BrandParty.tenant_id == tenant_id,
            BrandParty.deleted_at.is_(None),
        )
        if status:
            stmt = stmt.where(BrandParty.status == status)
        if supplier_category:
            stmt = stmt.where(BrandParty.supplier_category == supplier_category)
        if keyword:
            pattern = f"%{keyword.strip()}%"
            account_party_ids = select(BrandPartyAccount.brand_party_id).join(
                IdentityUser, IdentityUser.id == BrandPartyAccount.identity_user_id
            ).where(
                BrandPartyAccount.tenant_id == tenant_id,
                BrandPartyAccount.deleted_at.is_(None),
                or_(
                    IdentityUser.email.ilike(pattern),
                    IdentityUser.phone.ilike(pattern),
                    IdentityUser.display_name.ilike(pattern),
                ),
            )
            stmt = stmt.where(
                or_(
                    BrandParty.name.ilike(pattern),
                    BrandParty.contact_name.ilike(pattern),
                    BrandParty.id.in_(account_party_ids),
                )
            )
        parties = self.db.scalars(stmt.order_by(BrandParty.created_at.desc())).all()
        return [self._to_response(party) for party in parties]

    def get_party(self, tenant_id: str, party_id: str) -> BrandPartyDetailResponse:
        party = self._get_party(tenant_id, party_id)
        return self._to_detail(party)

    def analyze_party(self, tenant_id: str, party_id: str) -> SupplierAnalysisResponse:
        self._get_party(tenant_id, party_id)
        return _supplier_analysis(self.db, tenant_id, party_id)

    def create_party(
        self, tenant_id: str, data: BrandPartyCreate, subject
    ) -> tuple[BrandPartyDetailResponse, str]:
        self._validate_contact_phone(data.contact_phone)
        email, phone = self._parse_account(data.account)
        password = self._resolve_password(data.password)
        user = self._create_login_user(
            tenant_id,
            email=email,
            phone=phone,
            display_name=data.account_name.strip(),
            password=password,
            actor_id=subject.identity_user_id,
            supplier_category=data.supplier_category,
        )
        party = BrandParty(
            id=str(uuid4()),
            tenant_id=tenant_id,
            name=data.name.strip(),
            region=(data.region or "").strip() or None,
            contact_name=data.contact_name.strip(),
            contact_phone=data.contact_phone.strip(),
            description=(data.description or "").strip() or None,
            supplier_category=data.supplier_category,
            stock_status=data.stock_status,
            is_annual_standard=data.is_annual_standard,
            status="active",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db.add(party)
        self.db.flush()
        self._add_account(party, user, subject.identity_user_id, is_admin=True)
        self._audit_action(subject, "brand_party.create", party.id)
        return self._to_detail(party), password

    def update_party(
        self, tenant_id: str, party_id: str, data: BrandPartyUpdate, subject
    ) -> BrandPartyDetailResponse:
        party = self._get_party(tenant_id, party_id)
        previous_category = party.supplier_category
        changes = data.model_dump(exclude_unset=True)
        if "contact_phone" in changes and changes["contact_phone"] is not None:
            self._validate_contact_phone(changes["contact_phone"])
        for field, value in changes.items():
            if isinstance(value, str):
                value = value.strip()
            if field in {"region", "description"} and not value:
                value = None
            if field in {"name", "contact_name", "contact_phone"} and not value:
                raise BrandPartyError("INVALID_BRAND_PARTY", "供应商名称、联系人和联系电话不能为空")
            if field == "stock_status" and value not in {"in_stock", "not_in_stock"}:
                raise BrandPartyError("INVALID_BRAND_PARTY", "在库情况只能是在库或未入库")
            if field == "supplier_category" and value not in {"product", "design"}:
                raise BrandPartyError(
                    "INVALID_BRAND_PARTY",
                    "供应商分类只能是产品供应商或设计供应商",
                )
            setattr(party, field, value)
        if party.supplier_category != previous_category:
            self._rebind_supplier_role(party, subject.identity_user_id)
        party.updated_by = subject.identity_user_id
        party.version += 1
        self.db.flush()
        self._audit_action(subject, "brand_party.update", party.id)
        return self._to_detail(party)

    def set_party_status(
        self, tenant_id: str, party_id: str, status: str, subject
    ) -> BrandPartyDetailResponse:
        party = self._get_party(tenant_id, party_id)
        party.status = status
        party.updated_by = subject.identity_user_id
        party.version += 1
        accounts = self._accounts(party.id)
        for account in accounts:
            user = self.db.get(IdentityUser, account.identity_user_id)
            if user is None:
                continue
            if status == "disabled":
                user.status = "disabled"
                self._revoke_sessions(user.id)
            elif account.status == "active":
                user.status = "active"
        self.db.flush()
        self._audit_action(subject, f"brand_party.{status}", party.id)
        return self._to_detail(party)

    def add_account(
        self, tenant_id: str, party_id: str, data: BrandPartyAccountCreate, subject
    ) -> tuple[BrandPartyAccountResponse, str]:
        party = self._get_party(tenant_id, party_id)
        if party.status != "active":
            raise BrandPartyError("BRAND_PARTY_DISABLED", "供应商已停用，不能添加登录账号")
        email, phone = self._parse_account(data.account)
        password = self._resolve_password(data.password)
        user = self._create_login_user(
            tenant_id,
            email=email,
            phone=phone,
            display_name=data.display_name.strip(),
            password=password,
            actor_id=subject.identity_user_id,
            supplier_category=party.supplier_category,
            active=True,
        )
        account = self._add_account(party, user, subject.identity_user_id)
        self._audit_action(subject, "brand_party.account_create", account.id)
        return self._to_account(account, user), password

    def set_account_status(
        self, tenant_id: str, party_id: str, account_id: str, status: str, subject
    ) -> BrandPartyAccountResponse:
        party = self._get_party(tenant_id, party_id)
        account = self._get_account(party.id, account_id)
        if status == "active" and party.status != "active":
            raise BrandPartyError("BRAND_PARTY_DISABLED", "供应商已停用，不能启用登录账号")
        account.status = status
        account.updated_by = subject.identity_user_id
        account.version += 1
        user = self.db.get(IdentityUser, account.identity_user_id)
        if user is not None:
            user.status = "active" if status == "active" else "disabled"
            if status == "disabled":
                self._revoke_sessions(user.id)
        self.db.flush()
        self._audit_action(subject, f"brand_party.account_{status}", account.id)
        return self._to_account(account, user)

    def reset_password(
        self, tenant_id: str, party_id: str, account_id: str, subject
    ) -> str:
        party = self._get_party(tenant_id, party_id)
        account = self._get_account(party.id, account_id)
        user = self.db.get(IdentityUser, account.identity_user_id)
        if user is None:
            raise BrandPartyError("ACCOUNT_NOT_FOUND", "登录账号不存在")
        password = self._generate_password()
        user.password_hash = hash_password(password)
        self._revoke_sessions(user.id)
        self.db.flush()
        self._audit_action(subject, "brand_party.password_reset", account.id)
        return password

    def list_own_accounts(self, tenant_id: str, identity_user_id: str) -> OwnSupplierResponse:
        party = self._own_party(tenant_id, identity_user_id)
        return self._to_own(party, identity_user_id)

    def add_own_account(
        self, tenant_id: str, data: BrandPartyAccountCreate, subject
    ) -> tuple[BrandPartyAccountResponse, str]:
        party = self._own_party(tenant_id, subject.identity_user_id)
        return self.add_account(tenant_id, party.id, data, subject)

    def set_own_account_status(
        self, tenant_id: str, account_id: str, status: str, subject
    ) -> BrandPartyAccountResponse:
        party = self._own_party(tenant_id, subject.identity_user_id)
        account = self._get_account(party.id, account_id)
        self._reject_self(account, subject.identity_user_id)
        return self.set_account_status(tenant_id, party.id, account_id, status, subject)

    def reset_own_password(self, tenant_id: str, account_id: str, subject) -> str:
        party = self._own_party(tenant_id, subject.identity_user_id)
        account = self._get_account(party.id, account_id)
        self._reject_self(account, subject.identity_user_id)
        return self.reset_password(tenant_id, party.id, account_id, subject)

    def _own_party(self, tenant_id: str, identity_user_id: str) -> BrandParty:
        account = self.db.scalar(
            select(BrandPartyAccount)
            .join(BrandParty, BrandParty.id == BrandPartyAccount.brand_party_id)
            .where(
                BrandPartyAccount.identity_user_id == identity_user_id,
                BrandPartyAccount.tenant_id == tenant_id,
                BrandPartyAccount.status == "active",
                BrandPartyAccount.deleted_at.is_(None),
                BrandParty.tenant_id == tenant_id,
                BrandParty.status == "active",
                BrandParty.deleted_at.is_(None),
            )
        )
        if account is None:
            raise BrandPartyError("OWN_PARTY_UNBOUND", "当前账号未绑定可用的供应商")
        if not account.is_admin:
            raise BrandPartyError("NOT_SUPPLIER_ADMIN", "只有供应商管理员可以管理内部账号")
        party = self.db.get(BrandParty, account.brand_party_id)
        if party is None:
            raise BrandPartyError("OWN_PARTY_UNBOUND", "当前账号未绑定可用的供应商")
        return party

    def _reject_self(self, account: BrandPartyAccount, identity_user_id: str) -> None:
        if account.identity_user_id == identity_user_id:
            raise BrandPartyError("CANNOT_MANAGE_SELF", "不能停用或重置自己的登录账号")

    def _to_own(self, party: BrandParty, identity_user_id: str) -> OwnSupplierResponse:
        accounts = []
        for account in self._accounts(party.id):
            user = self.db.get(IdentityUser, account.identity_user_id)
            base = self._to_account(account, user)
            accounts.append(
                OwnSupplierAccountResponse(
                    **base.model_dump(),
                    is_self=account.identity_user_id == identity_user_id,
                )
            )
        return OwnSupplierResponse(
            id=party.id,
            name=party.name,
            supplier_category=party.supplier_category,
            accounts=accounts,
        )

    def _create_login_user(
        self,
        tenant_id: str,
        *,
        email: str | None,
        phone: str | None,
        display_name: str,
        password: str,
        actor_id: str,
        supplier_category: str,
        active: bool = True,
    ) -> IdentityUser:
        self._ensure_account_available(email, phone)
        role = self._supplier_role(supplier_category)
        user = IdentityUser(
            id=str(uuid4()),
            email=email,
            phone=phone,
            display_name=display_name,
            password_hash=hash_password(password),
            status="active" if active else "disabled",
        )
        self.db.add(user)
        self.db.flush()
        membership = TenantMembership(
            id=str(uuid4()),
            tenant_id=tenant_id,
            identity_user_id=user.id,
            status="active",
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(membership)
        self.db.flush()
        self.db.add(
            TenantMembershipRole(
                id=str(uuid4()),
                membership_id=membership.id,
                role_id=role.id,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
        self.db.flush()
        return user

    def _add_account(
        self,
        party: BrandParty,
        user: IdentityUser,
        actor_id: str,
        *,
        is_admin: bool = False,
    ) -> BrandPartyAccount:
        account = BrandPartyAccount(
            id=str(uuid4()),
            tenant_id=party.tenant_id,
            brand_party_id=party.id,
            identity_user_id=user.id,
            status="active",
            is_admin=is_admin,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(account)
        self.db.flush()
        return account

    def _supplier_role(self, supplier_category: str) -> Role:
        code = _SUPPLIER_ROLE_BY_CATEGORY.get(supplier_category)
        if code is None:
            raise BrandPartyError("INVALID_BRAND_PARTY", "供应商分类只能是产品供应商或设计供应商")
        role = self.db.scalar(
            select(Role).where(
                Role.code == code,
                Role.tenant_id.is_(None),
                Role.deleted_at.is_(None),
            )
        )
        if role is None:
            label = "设计供应商" if code == _DESIGN_SUPPLIER_ROLE else "供应商"
            raise BrandPartyError("ROLE_MISSING", f"{label}角色尚未初始化")
        return role

    def _rebind_supplier_role(self, party: BrandParty, actor_id: str) -> None:
        target = self._supplier_role(party.supplier_category)
        supplier_ids = set(
            self.db.scalars(
                select(Role.id).where(
                    Role.code.in_(_SUPPLIER_ROLE_CODES),
                    Role.tenant_id.is_(None),
                    Role.deleted_at.is_(None),
                )
            ).all()
        )
        now = datetime.now(UTC)
        for account in self._accounts(party.id):
            membership = self.db.scalar(
                select(TenantMembership).where(
                    TenantMembership.identity_user_id == account.identity_user_id,
                    TenantMembership.tenant_id == party.tenant_id,
                    TenantMembership.deleted_at.is_(None),
                )
            )
            if membership is None:
                continue
            bindings = list(
                self.db.scalars(
                    select(TenantMembershipRole).where(
                        TenantMembershipRole.membership_id == membership.id,
                    )
                ).all()
            )
            changed = self._point_membership_at_supplier_role(
                bindings,
                membership.id,
                target.id,
                supplier_ids,
                actor_id,
                now,
            )
            if changed:
                membership.permission_version += 1
                membership.updated_by = actor_id
        self.db.flush()

    def _point_membership_at_supplier_role(
        self,
        bindings: list[TenantMembershipRole],
        membership_id: str,
        target_id: str,
        supplier_ids: set[str],
        actor_id: str,
        now: datetime,
    ) -> bool:
        active = [item for item in bindings if item.deleted_at is None]
        if any(item.role_id == target_id for item in active):
            return self._retire_other_supplier_bindings(
                active, target_id, supplier_ids, actor_id, now,
            )

        deleted_target = next((item for item in bindings if item.role_id == target_id), None)
        if deleted_target is not None:
            deleted_target.deleted_at = None
            deleted_target.updated_by = actor_id
            self._retire_other_supplier_bindings(active, target_id, supplier_ids, actor_id, now)
            return True

        donor = next((item for item in active if item.role_id in supplier_ids), None)
        if donor is not None:
            donor.role_id = target_id
            donor.updated_by = actor_id
            self._retire_other_supplier_bindings(
                [item for item in active if item.id != donor.id],
                target_id,
                supplier_ids,
                actor_id,
                now,
            )
            return True

        self.db.add(
            TenantMembershipRole(
                id=str(uuid4()),
                membership_id=membership_id,
                role_id=target_id,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
        return True

    def _retire_other_supplier_bindings(
        self,
        bindings: list[TenantMembershipRole],
        target_id: str,
        supplier_ids: set[str],
        actor_id: str,
        now: datetime,
    ) -> bool:
        changed = False
        for binding in bindings:
            if binding.deleted_at is not None or binding.role_id == target_id:
                continue
            if binding.role_id not in supplier_ids:
                continue
            binding.deleted_at = now
            binding.updated_by = actor_id
            changed = True
        return changed

    def _ensure_account_available(self, email: str | None, phone: str | None) -> None:
        filters = []
        if email:
            filters.append(func.lower(IdentityUser.email) == email)
        if phone:
            filters.append(IdentityUser.phone == phone)
        existing = self.db.scalar(select(IdentityUser.id).where(or_(*filters)))
        if existing is not None:
            raise BrandPartyError("ACCOUNT_TAKEN", "这个登录账号已经配置给其他账号")

    def _get_party(self, tenant_id: str, party_id: str) -> BrandParty:
        party = self.db.scalar(
            select(BrandParty).where(
                BrandParty.id == party_id,
                BrandParty.tenant_id == tenant_id,
                BrandParty.deleted_at.is_(None),
            )
        )
        if party is None:
            raise BrandPartyError("BRAND_PARTY_NOT_FOUND", "供应商不存在")
        return party

    def _get_account(self, party_id: str, account_id: str) -> BrandPartyAccount:
        account = self.db.scalar(
            select(BrandPartyAccount).where(
                BrandPartyAccount.id == account_id,
                BrandPartyAccount.brand_party_id == party_id,
                BrandPartyAccount.deleted_at.is_(None),
            )
        )
        if account is None:
            raise BrandPartyError("ACCOUNT_NOT_FOUND", "登录账号不存在")
        return account

    def _accounts(self, party_id: str) -> list[BrandPartyAccount]:
        return list(
            self.db.scalars(
                select(BrandPartyAccount)
                .where(
                    BrandPartyAccount.brand_party_id == party_id,
                    BrandPartyAccount.deleted_at.is_(None),
                )
                .order_by(BrandPartyAccount.created_at)
            ).all()
        )

    def _primary_account(self, party_id: str) -> str | None:
        accounts = self._accounts(party_id)
        chosen = next((item for item in accounts if item.status == "active"), None)
        chosen = chosen or (accounts[0] if accounts else None)
        if chosen is None:
            return None
        user = self.db.get(IdentityUser, chosen.identity_user_id)
        if user is None:
            return None
        return user.email or user.phone

    def _to_response(self, party: BrandParty) -> BrandPartyResponse:
        return BrandPartyResponse(
            id=party.id,
            name=party.name,
            region=party.region,
            contact_name=party.contact_name,
            contact_phone=party.contact_phone,
            description=party.description,
            supplier_category=party.supplier_category,
            stock_status=party.stock_status,
            is_annual_standard=party.is_annual_standard,
            status=party.status,
            primary_account=self._primary_account(party.id),
            created_at=party.created_at,
        )

    def _to_detail(self, party: BrandParty) -> BrandPartyDetailResponse:
        base = self._to_response(party)
        accounts = []
        for account in self._accounts(party.id):
            user = self.db.get(IdentityUser, account.identity_user_id)
            accounts.append(self._to_account(account, user))
        return BrandPartyDetailResponse(**base.model_dump(), accounts=accounts)

    def _to_account(
        self, account: BrandPartyAccount, user: IdentityUser | None
    ) -> BrandPartyAccountResponse:
        return BrandPartyAccountResponse(
            id=account.id,
            display_name=user.display_name if user else None,
            account=(user.email or user.phone) if user else "",
            status=account.status,
            is_admin=account.is_admin,
            last_login_at=user.last_login_at if user else None,
        )

    def _revoke_sessions(self, identity_user_id: str) -> None:
        now = datetime.now(UTC)
        session_ids = list(
            self.db.scalars(
                select(UserSession.id).where(
                    UserSession.identity_user_id == identity_user_id,
                    UserSession.revoked_at.is_(None),
                )
            ).all()
        )
        if not session_ids:
            return
        self.db.execute(
            update(UserSession)
            .where(UserSession.id.in_(session_ids))
            .values(revoked_at=now, revoked_reason="brand_party_disabled")
        )
        self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.session_id.in_(session_ids), RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

    def _audit_action(self, subject, action: str, target_id: str) -> None:
        self._audit.record_event(
            subject_scope=SubjectScope.TENANT,
            identity_user_id=subject.identity_user_id,
            client_id=subject.client_id,
            client_type=subject.client_type,
            action=action,
            result="success",
            trace_id="",
            tenant_id=subject.tenant_id,
            membership_id=subject.membership_id,
            target_type="brand_party",
            target_id=target_id,
        )

    @staticmethod
    def _validate_contact_phone(phone: str) -> None:
        if not _PHONE_RE.match(phone.strip()):
            raise BrandPartyError("INVALID_CONTACT_PHONE", "联系电话需要是 11 位手机号")

    @staticmethod
    def _parse_account(account: str) -> tuple[str | None, str | None]:
        value = account.strip()
        if _PHONE_RE.match(value):
            return None, value
        if _EMAIL_RE.match(value):
            return value.lower(), None
        raise BrandPartyError("INVALID_LOGIN_ACCOUNT", "登录账号需要是手机号或邮箱")

    @staticmethod
    def _resolve_password(password: str | None) -> str:
        if password is None or not password.strip():
            return BrandPartyService._generate_password()
        if len(password.strip()) < 6:
            raise BrandPartyError("INVALID_PASSWORD", "初始密码至少 6 位")
        return password.strip()

    @staticmethod
    def _generate_password() -> str:
        # 128 bits, shown once. Not a short prefixed numeric password.
        return secrets.token_urlsafe(16)


def _supplier_analysis(db: Session, tenant_id: str, party_id: str) -> SupplierAnalysisResponse:
    from app.domains.material.models import MaterialBrand, MaterialProduct, MaterialSku
    from app.domains.projects.models import ProjectProduct
    from app.domains.quantity.models import (
        QuantityMaterialSnapshot,
        QuantityOperationVersion,
    )

    brand_rows = list(
        db.execute(
            select(MaterialBrand.id, MaterialBrand.name)
            .where(
                MaterialBrand.tenant_id == tenant_id,
                MaterialBrand.deleted_at.is_(None),
                MaterialBrand.brand_party_id == party_id,
            )
            .order_by(MaterialBrand.name)
        ).all()
    )
    products = list(
        db.execute(
            select(
                MaterialProduct.id,
                MaterialProduct.code,
                MaterialProduct.name,
                MaterialProduct.status,
                MaterialBrand.id,
                MaterialBrand.name,
            )
            .join(MaterialBrand, MaterialBrand.id == MaterialProduct.brand_id)
            .where(
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.deleted_at.is_(None),
                MaterialBrand.tenant_id == tenant_id,
                MaterialBrand.deleted_at.is_(None),
                MaterialBrand.brand_party_id == party_id,
            )
            .order_by(MaterialProduct.name)
        ).all()
    )
    product_ids = [row[0] for row in products]
    projects_by_product: dict[str, set[str]] = {product_id: set() for product_id in product_ids}
    if product_ids:
        for product_id, project_id in db.execute(
            select(ProjectProduct.product_id, ProjectProduct.project_id).where(
                ProjectProduct.tenant_id == tenant_id,
                ProjectProduct.deleted_at.is_(None),
                ProjectProduct.product_id.in_(product_ids),
            )
        ).all():
            projects_by_product.setdefault(product_id, set()).add(project_id)

    quantity_by_product = {product_id: 0.0 for product_id in product_ids}
    if product_ids:
        latest_version = (
            select(
                QuantityOperationVersion.model_version_id.label("model_version_id"),
                func.max(QuantityOperationVersion.version_no).label("version_no"),
            )
            .where(
                QuantityOperationVersion.tenant_id == tenant_id,
                QuantityOperationVersion.deleted_at.is_(None),
            )
            .group_by(QuantityOperationVersion.model_version_id)
            .subquery()
        )
        for product_id, quantity in db.execute(
            select(MaterialSku.product_id, func.sum(QuantityMaterialSnapshot.quantity))
            .join(
                QuantityOperationVersion,
                QuantityOperationVersion.id == QuantityMaterialSnapshot.operation_version_id,
            )
            .join(
                latest_version,
                (latest_version.c.model_version_id == QuantityOperationVersion.model_version_id)
                & (latest_version.c.version_no == QuantityOperationVersion.version_no),
            )
            .join(MaterialSku, MaterialSku.id == QuantityMaterialSnapshot.sku_id)
            .where(
                QuantityMaterialSnapshot.tenant_id == tenant_id,
                QuantityMaterialSnapshot.deleted_at.is_(None),
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
                MaterialSku.product_id.in_(product_ids),
            )
            .group_by(MaterialSku.product_id)
        ).all():
            quantity_by_product[product_id] = float(quantity or 0)

    use_quantity = any(quantity > 0 for quantity in quantity_by_product.values())
    weights = []
    for product_id in product_ids:
        if use_quantity:
            weights.append(quantity_by_product[product_id])
        else:
            weights.append(float(len(projects_by_product[product_id])))
    shares = _share_percents(weights)
    models = [
        SupplierModelUsage(
            product_id=product_id,
            code=code,
            name=name,
            brand_name=brand_name,
            project_count=len(projects_by_product[product_id]),
            quantity=round(quantity_by_product[product_id], 4),
            share_percent=share,
        )
        for (product_id, code, name, _status, _brand_id, brand_name), share in zip(
            products, shares, strict=True
        )
    ]
    models.sort(key=lambda item: (-item.share_percent, item.name))

    brand_weights = {brand_id: 0.0 for brand_id, _name in brand_rows}
    brand_projects = {brand_id: set() for brand_id, _name in brand_rows}
    brand_names = {brand_id: name for brand_id, name in brand_rows}
    brand_products = {brand_id: 0 for brand_id, _name in brand_rows}
    for (product_id, _code, _name, _status, brand_id, brand_name), weight in zip(
        products, weights, strict=True
    ):
        brand_names[brand_id] = brand_name
        brand_products[brand_id] = brand_products.get(brand_id, 0) + 1
        brand_weights[brand_id] = brand_weights.get(brand_id, 0) + weight
        brand_projects.setdefault(brand_id, set()).update(projects_by_product[product_id])
    brand_ids = list(brand_names)
    brand_shares = _share_percents([brand_weights[brand_id] for brand_id in brand_ids])
    brands = [
        SupplierBrandUsage(
            brand_id=brand_id,
            name=brand_names[brand_id],
            product_count=brand_products[brand_id],
            project_count=len(brand_projects[brand_id]),
            share_percent=share,
        )
        for brand_id, share in zip(brand_ids, brand_shares, strict=True)
    ]
    brands.sort(key=lambda item: (-item.share_percent, item.name))
    covered_projects = {project_id for ids in projects_by_product.values() for project_id in ids}
    return SupplierAnalysisResponse(
        product_count=len(products),
        active_product_count=sum(1 for row in products if row[3] == "active"),
        project_count=len(covered_projects),
        used_model_count=sum(1 for weight in weights if weight > 0),
        basis="quantity" if use_quantity else "project",
        models=models,
        brands=brands,
    )


def _share_percents(weights: list[float]) -> list[float]:
    total = sum(weights)
    if total <= 0:
        return [0.0 for _weight in weights]
    return [round(weight / total * 100, 1) for weight in weights]
